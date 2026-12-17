"""Browser OIDC for the React SPA (Enterprise SSO).

Flow:
  GET /oauth/login?provider=google
    → redirect to IdP authorize URL
  GET /oauth/callback?code=…&state=…
    → exchange code, verify id_token, store desktop_auth_code
    → 302 /app/?desktop_auth_code=…

The SPA already exchanges ``desktop_auth_code`` via ``POST /ui/desktop-exchange``.
Streamlit browser SSO (``st.login`` / ``:8501/oauth2callback``) is unchanged.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any
from urllib.parse import quote, urlencode

import requests
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from docking_pro.logging_config import get_logger
from docking_pro.shared.desktop_sso import (
    IdTokenVerificationError,
    _store_desktop_auth_code,
    require_verified_email_claim,
    verify_desktop_id_token,
)
from docking_pro.shared.sso import configured_provider_names, sso_active

logger = get_logger(__name__)

_PENDING_COOKIE = "arene_oauth_pending"
_PENDING_TTL_SECS = 600
_BROWSER_REDIRECT_ENV = "DOCKING_PRO_SSO_BROWSER_REDIRECT_URI"
_DEFAULT_BROWSER_REDIRECT = "http://127.0.0.1:8000/oauth/callback"


def _first_header_value(request: Request, name: str) -> str:
    return (request.headers.get(name) or "").split(",")[0].strip()


def _opened_origin(request: Request) -> str | None:
    """``scheme://host[:port]`` the user actually opened.

    Behind the Vite dev proxy or a TLS terminator the ``Host`` seen here is the
    upstream one, so ``X-Forwarded-Host`` / ``X-Forwarded-Proto`` win when sent.
    """
    host = _first_header_value(request, "x-forwarded-host") or _first_header_value(request, "host")
    if not host or any(ch in host for ch in "/\\@ ?#"):
        return None
    scheme = (_first_header_value(request, "x-forwarded-proto") or request.url.scheme or "http").lower()
    if scheme not in {"http", "https"}:
        scheme = "http"
    port = _first_header_value(request, "x-forwarded-port")
    if port.isdigit() and ":" not in host.rsplit("]", 1)[-1]:
        default = "443" if scheme == "https" else "80"
        if port != default:
            host = f"{host}:{port}"
    return f"{scheme}://{host}"


def browser_redirect_uri(request: Request | None = None) -> str:
    """OAuth ``redirect_uri``: the env override, else the host the user opened."""
    configured = os.environ.get(_BROWSER_REDIRECT_ENV, "").strip()
    if configured:
        return configured
    if request is not None:
        origin = _opened_origin(request)
        if origin:
            return f"{origin}/oauth/callback"
    return _DEFAULT_BROWSER_REDIRECT


def _client_secret_for_provider(provider: str) -> str | None:
    key = f"DOCKING_PRO_SSO_{provider.upper()}_CLIENT_SECRET"
    val = os.environ.get(key, "").strip()
    return val or None


def _client_id_for_provider(provider: str) -> str | None:
    key = f"DOCKING_PRO_SSO_{provider.upper()}_CLIENT_ID"
    val = os.environ.get(key, "").strip()
    return val or None


def _metadata_url_for_provider(provider: str) -> str | None:
    from docking_pro.shared.desktop_sso import _server_metadata_url_for_provider

    return _server_metadata_url_for_provider(provider)


def _cookie_secret() -> bytes:
    raw = (os.environ.get("DOCKING_PRO_SSO_COOKIE_SECRET") or "").strip()
    if len(raw) < 16:
        # Fall back so local/dev still works; production SSO_SETUP requires ≥32.
        raw = "docking-pro-dev-oauth-pending"
    return raw.encode("utf-8")


def _sign_pending(payload: dict[str, Any]) -> str:
    body = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii")
    sig = hmac.new(_cookie_secret(), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def _unsign_pending(token: str) -> dict[str, Any] | None:
    try:
        body, sig = token.rsplit(".", 1)
    except ValueError:
        return None
    expected = hmac.new(_cookie_secret(), body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(body.encode("ascii")))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    exp = float(data.get("exp") or 0)
    if time.time() > exp:
        return None
    return data


def _discover(provider: str) -> dict[str, Any]:
    metadata_url = _metadata_url_for_provider(provider)
    if not metadata_url:
        raise HTTPException(status_code=400, detail=f"No OIDC discovery URL for '{provider}'")
    try:
        resp = requests.get(metadata_url, timeout=10)
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Failed to fetch OIDC metadata for '{provider}': {exc}"
        ) from exc


def _sso_error_redirect(exc: HTTPException) -> RedirectResponse:
    """Send a browser SSO failure back to the SPA login card instead of raw JSON."""
    detail = exc.detail if isinstance(exc.detail, str) else json.dumps(exc.detail)
    response = RedirectResponse(url=f"/app/?sso_error={quote(detail, safe='')}", status_code=302)
    response.delete_cookie(_PENDING_COOKIE, path="/")
    return response


def create_oauth_browser_router() -> APIRouter:
    router = APIRouter(tags=["oauth-browser"])

    @router.get("/oauth/login")
    def oauth_login(provider: str, request: Request) -> RedirectResponse:
        if not sso_active():
            raise HTTPException(status_code=403, detail="Enterprise SSO is not enabled on this server")
        try:
            return _oauth_login(provider, request)
        except HTTPException as exc:
            return _sso_error_redirect(exc)

    def _oauth_login(provider: str, request: Request) -> RedirectResponse:
        name = (provider or "").strip().lower()
        allowed = configured_provider_names()
        if name not in allowed:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown SSO provider '{provider}'. Configured: {', '.join(allowed) or '(none)'}",
            )
        client_id = _client_id_for_provider(name)
        client_secret = _client_secret_for_provider(name)
        if not client_id or not client_secret:
            raise HTTPException(
                status_code=500,
                detail=f"Missing CLIENT_ID/CLIENT_SECRET for provider '{name}'",
            )

        discovery = _discover(name)
        authorize_url = discovery.get("authorization_endpoint")
        if not authorize_url:
            raise HTTPException(status_code=502, detail="OIDC discovery missing authorization_endpoint")

        state = secrets.token_urlsafe(24)
        nonce = secrets.token_urlsafe(24)
        redirect_uri = browser_redirect_uri(request)
        params = {
            "client_id": client_id,
            "response_type": "code",
            "scope": "openid email profile",
            "redirect_uri": redirect_uri,
            "state": state,
            "nonce": nonce,
        }
        # Google sometimes requires this for refresh; harmless for others.
        if name == "google":
            params["access_type"] = "online"
            params["prompt"] = "select_account"

        pending = _sign_pending(
            {
                "state": state,
                "nonce": nonce,
                "provider": name,
                # The token exchange must repeat the exact redirect_uri sent here.
                "redirect_uri": redirect_uri,
                "exp": time.time() + _PENDING_TTL_SECS,
            }
        )
        response = RedirectResponse(
            url=f"{authorize_url}?{urlencode(params)}",
            status_code=302,
        )
        response.set_cookie(
            key=_PENDING_COOKIE,
            value=pending,
            max_age=_PENDING_TTL_SECS,
            httponly=True,
            samesite="lax",
            path="/",
            # Secure when request is HTTPS or TLS terminates upstream (BETA-SEC-004).
            secure=request.url.scheme == "https"
            or (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
            == "https",
        )
        return response

    @router.get("/oauth/callback")
    def oauth_callback(
        request: Request,
        code: str | None = None,
        state: str | None = None,
        error: str | None = None,
        error_description: str | None = None,
    ) -> RedirectResponse:
        if not sso_active():
            raise HTTPException(status_code=403, detail="Enterprise SSO is not enabled on this server")
        try:
            return _oauth_callback(request, code, state, error, error_description)
        except HTTPException as exc:
            return _sso_error_redirect(exc)

    def _oauth_callback(
        request: Request,
        code: str | None,
        state: str | None,
        error: str | None,
        error_description: str | None,
    ) -> RedirectResponse:
        if error:
            detail = error_description or error
            raise HTTPException(status_code=401, detail=f"SSO provider error: {detail}")
        if not code or not state:
            raise HTTPException(status_code=400, detail="Missing OAuth code/state")

        pending_raw = request.cookies.get(_PENDING_COOKIE) or ""
        pending = _unsign_pending(pending_raw)
        if pending is None or pending.get("state") != state:
            raise HTTPException(status_code=401, detail="SSO login expired or state mismatch — try again")

        provider = str(pending.get("provider") or "").strip().lower()
        nonce = str(pending.get("nonce") or "")
        client_id = _client_id_for_provider(provider)
        client_secret = _client_secret_for_provider(provider)
        if not client_id or not client_secret:
            raise HTTPException(status_code=500, detail=f"Missing credentials for '{provider}'")

        discovery = _discover(provider)
        token_url = discovery.get("token_endpoint")
        if not token_url:
            raise HTTPException(status_code=502, detail="OIDC discovery missing token_endpoint")

        redirect_uri = str(pending.get("redirect_uri") or "") or browser_redirect_uri(request)
        try:
            token_resp = requests.post(
                token_url,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": client_id,
                    "client_secret": client_secret,
                },
                timeout=15,
                # A 307/308 would replay the form, client_secret included, to
                # wherever the redirect points. Token endpoints do not redirect.
                allow_redirects=False,
            )
            if token_resp.is_redirect or 300 <= token_resp.status_code < 400:
                raise RuntimeError(
                    f"token endpoint answered with a redirect ({token_resp.status_code}); not followed"
                )
            token_resp.raise_for_status()
            token_payload = token_resp.json()
        except Exception as exc:
            logger.warning("Browser SSO token exchange failed for %s: %s", provider, exc)
            raise HTTPException(status_code=401, detail=f"SSO token exchange failed: {exc}") from exc

        id_token = token_payload.get("id_token")
        if not id_token:
            raise HTTPException(status_code=401, detail="SSO response missing id_token")

        try:
            claims = verify_desktop_id_token(provider, str(id_token), nonce)
            require_verified_email_claim(claims, context="Browser SSO", require_claim=True)
        except IdTokenVerificationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

        auth_code = _store_desktop_auth_code(claims)
        response = RedirectResponse(
            url=f"/app/?desktop_auth_code={auth_code}",
            status_code=302,
        )
        response.delete_cookie(_PENDING_COOKIE, path="/")
        return response

    return router


def mount_oauth_browser_routes(app: Any) -> None:
    """Attach browser OAuth routes (must be registered before the React SPA catch-all)."""
    app.include_router(create_oauth_browser_router())
    logger.info(
        "Mounted browser OAuth at /oauth/login and /oauth/callback (redirect_uri=%s)",
        os.environ.get(_BROWSER_REDIRECT_ENV, "").strip() or "<host the browser opened>/oauth/callback",
    )

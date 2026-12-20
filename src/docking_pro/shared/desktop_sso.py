"""Desktop OAuth helper: id_token verification and short-lived auth code store.

Streamlit-free. Used by the Enterprise desktop SSO flow (Model C from ADR-001)
and FastAPI ``/desktop/*`` endpoints. Not involved in browser OIDC
(``st.login()`` / ``docking_pro.ui.auth``).

Flow (server side of ADR-001 step 9–14):
    POST /desktop/auth  (FastAPI, port 8000)
        body: { provider, id_token, nonce }
        → verify id_token via IdP JWKS
        → store short-lived desktop_auth_code (UUID, 60 s TTL, one-use) in SQLite
        → return { desktop_auth_code }

    UI (React or Streamlit) exchanges ``?desktop_auth_code=<uuid>``, calls
    ``consume_desktop_auth_code()`` / ``resolve_identity_from_desktop_auth_code()``,
    and continues with a persisted identity.

FastAPI and any UI process read the same shared SQLite team DB so the code
persists across process boundaries.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import time
import threading
import uuid
from typing import Any

import warnings as _warnings

# Authlib is always installed (see requirements.txt).  The authlib.jose module
# emits a DeprecationWarning in Authlib ≥1.4 encouraging migration to joserfc;
# suppress it here since we are pinned to >=1.3.2,<2.0 in requirements.txt.
with _warnings.catch_warnings():
    _warnings.simplefilter("ignore", DeprecationWarning)
    from authlib.jose import JsonWebKey, jwt as authlib_jwt

import requests as _requests

from docking_pro.db.workspace_db import (
    consume_desktop_auth_code as _db_consume,
    get_desktop_session_token as _db_get_session,
    get_user,
    revoke_desktop_session_token as _db_revoke_session,
    store_desktop_auth_code as _db_store,
    store_desktop_session_token as _db_store_session,
    upsert_user,
)
from docking_pro.licensing.rbac import Role, parse_bootstrap_admin_emails, resolve_login_role

_AUTH_CODE_TTL_SECS = 60
_DEFAULT_SESSION_TTL_DAYS = 30


class IdTokenVerificationError(Exception):
    """Raised when the desktop id_token fails cryptographic or claims verification."""


def _email_verified_ok(claims: dict[str, Any], *, require_claim: bool = True) -> bool:
    """True when the IdP asserts a verified email (or unverified emails are allowed).

    When ``require_claim`` is False (browser Streamlit path), a *missing*
    ``email_verified`` claim is tolerated — Streamlit's ``st.user`` dict does
    not always surface it — but an explicit ``false`` is still rejected.
    Desktop JWKS verification keeps ``require_claim=True``.
    """
    allow_unverified = os.environ.get("DOCKING_PRO_SSO_ALLOW_UNVERIFIED_EMAIL", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if allow_unverified:
        return True
    if "email_verified" not in claims:
        return not require_claim
    verified = claims.get("email_verified")
    if verified is True:
        return True
    if isinstance(verified, str) and verified.strip().lower() in {"true", "1", "yes"}:
        return True
    return False


def require_verified_email_claim(
    claims: dict[str, Any],
    *,
    context: str = "SSO",
    require_claim: bool = True,
) -> None:
    """Raise if email_verified is missing/false (unless allow-unverified env is set)."""
    if _email_verified_ok(claims, require_claim=require_claim):
        return
    verified = claims.get("email_verified")
    if verified is False or (isinstance(verified, str) and verified.strip().lower() in {"false", "0", "no"}):
        raise IdTokenVerificationError(
            f"{context}: email is not verified — sign in with a verified email address"
        )
    raise IdTokenVerificationError(
        f"{context}: missing or invalid email_verified claim — "
        "ensure the IdP returns email_verified=true, or set "
        "DOCKING_PRO_SSO_ALLOW_UNVERIFIED_EMAIL=1 for non-production IdPs"
    )


def desktop_session_ttl_days() -> int:
    raw = os.environ.get("DOCKING_PRO_DESKTOP_SESSION_DAYS", "").strip()
    if not raw:
        return _DEFAULT_SESSION_TTL_DAYS
    try:
        days = int(raw)
    except ValueError:
        return _DEFAULT_SESSION_TTL_DAYS
    return max(1, min(days, 90))


def _hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _store_desktop_auth_code(claims: dict[str, Any]) -> str:
    """Store verified identity claims and return a one-use desktop_auth_code UUID."""
    code = str(uuid.uuid4())
    _db_store(code, claims, ttl_secs=_AUTH_CODE_TTL_SECS)
    return code


def consume_desktop_auth_code(code: str) -> dict[str, Any] | None:
    """Look up and remove a desktop_auth_code from the SQLite store.

    Returns the verified claims dict if the code exists and has not expired,
    or ``None`` if the code is unknown, already used, or expired.
    """
    return _db_consume(code)


def _ensure_user_row_for_claims(claims: dict[str, Any]) -> dict[str, Any]:
    """Provision/lookup the users-table row so remember-me can bind to updated_at."""
    email = str(claims.get("email") or "").strip()
    if not email:
        raise IdTokenVerificationError("id_token does not include an email claim")
    display_name = claims.get("name") or None
    existing = get_user(email)
    existing_role = Role(existing["role"]) if existing else None
    bootstrap_admins = parse_bootstrap_admin_emails(os.environ.get("DOCKING_PRO_SSO_BOOTSTRAP_ADMINS"))
    role = resolve_login_role(email, existing_role=existing_role, bootstrap_admin_emails=bootstrap_admins)
    # First-time provision only — do not touch_login here (that is Streamlit's job
    # when the auth code is consumed). Avoid bumping updated_at on every refresh.
    if existing is None:
        upsert_user(email=email, role=role.value, display_name=display_name, touch_login=False)
    row = get_user(email)
    if row is None:
        raise IdTokenVerificationError("Failed to provision user for desktop session")
    return row


def _claims_with_user_version(claims: dict[str, Any]) -> dict[str, Any]:
    """Attach ``_user_updated_at`` from the users table (required for remember-me)."""
    row = _ensure_user_row_for_claims(claims)
    enriched = dict(claims)
    updated_at = row.get("updated_at")
    if not updated_at:
        raise IdTokenVerificationError("User row missing updated_at — cannot issue saved login")
    enriched["_user_updated_at"] = updated_at
    return enriched


def issue_desktop_session_token(provider: str, claims: dict[str, Any]) -> str:
    """Create a long-lived remember-me token and store only its hash server-side."""
    token = secrets.token_urlsafe(32)
    ttl_days = desktop_session_ttl_days()
    expires_at = time.time() + (ttl_days * 86400)
    _db_store_session(
        _hash_session_token(token),
        provider=provider,
        claims=_claims_with_user_version(claims),
        expires_at=expires_at,
    )
    return token


def validate_desktop_session_token(token: str) -> dict[str, Any] | None:
    """Return verified claims for a remember-me token, or None if invalid/expired."""
    token = token.strip()
    if not token:
        return None
    return _db_get_session(_hash_session_token(token))


def revoke_desktop_session_token(token: str) -> bool:
    """Revoke a remember-me token (logout / device removal)."""
    token = token.strip()
    if not token:
        return False
    return _db_revoke_session(_hash_session_token(token))


def handle_desktop_session_refresh(session_token: str) -> str:
    """Exchange a valid remember-me token for a fresh one-use desktop_auth_code."""
    claims = validate_desktop_session_token(session_token)
    if claims is None:
        raise IdTokenVerificationError("Saved login expired or was revoked — sign in again.")

    email = str(claims.get("email") or "").strip().lower()
    if not email:
        raise IdTokenVerificationError("Saved login missing email — sign in again.")

    row = get_user(email)
    if row is None:
        revoke_desktop_session_token(session_token)
        raise IdTokenVerificationError("Account no longer exists — sign in again.")

    role = Role(row["role"])
    if role == Role.PENDING:
        revoke_desktop_session_token(session_token)
        raise IdTokenVerificationError(
            "Account pending admin approval — sign in again after an administrator assigns a role."
        )

    stored_updated_at = claims.get("_user_updated_at")
    current_updated_at = row.get("updated_at")
    # Fail closed: missing stamp (legacy tokens) or mismatch ⇒ revoke.
    if not stored_updated_at or not current_updated_at or stored_updated_at != current_updated_at:
        revoke_desktop_session_token(session_token)
        raise IdTokenVerificationError("Your account changed — sign in again.")

    return _store_desktop_auth_code(claims)


def parse_remember_me_flag(raw: Any) -> bool:
    """Parse remember-me from JSON bodies (Rust sends bool; HTML forms send strings)."""
    if isinstance(raw, bool):
        return raw
    if raw is None:
        return False
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


# ── JWKS cache ───────────────────────────────────────────────────────────────

_JWKS_CACHE: dict[str, tuple[Any, float]] = {}
_JWKS_CACHE_TTL = 3600  # re-fetch public keys at most once per hour
_JWKS_LOCK = threading.Lock()


def _get_jwks(jwks_uri: str) -> Any:
    now = time.monotonic()
    with _JWKS_LOCK:
        entry = _JWKS_CACHE.get(jwks_uri)
        if entry and now < entry[1]:
            return entry[0]

    resp = _requests.get(jwks_uri, timeout=10)
    resp.raise_for_status()
    keyset = JsonWebKey.import_key_set(resp.json())
    with _JWKS_LOCK:
        _JWKS_CACHE[jwks_uri] = (keyset, now + _JWKS_CACHE_TTL)
    return keyset


def _discover_jwks_uri(server_metadata_url: str) -> str:
    resp = _requests.get(server_metadata_url, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    jwks_uri = data.get("jwks_uri")
    if not jwks_uri:
        raise ValueError(f"No jwks_uri in OIDC discovery document at {server_metadata_url}")
    return jwks_uri


# ── id_token verification ────────────────────────────────────────────────────

_PROVIDER_METADATA_URL: dict[str, str] = {
    "google": "https://accounts.google.com/.well-known/openid-configuration",
}

_LEEWAY_SECS = 60  # clock-skew tolerance


def _server_metadata_url_for_provider(provider: str) -> str | None:
    """Return the OIDC discovery URL for a known provider, or from env vars."""
    key = f"DOCKING_PRO_SSO_{provider.upper()}_SERVER_METADATA_URL"
    from_env = os.environ.get(key, "").strip()
    if from_env:
        return from_env
    return _PROVIDER_METADATA_URL.get(provider.lower())


def _client_id_for_provider(provider: str) -> str | None:
    key = f"DOCKING_PRO_SSO_{provider.upper()}_CLIENT_ID"
    val = os.environ.get(key, "").strip()
    return val or None


def verify_desktop_id_token(
    provider: str,
    id_token: str,
    nonce: str,
) -> dict[str, Any]:
    """Verify a desktop-submitted OIDC id_token and return its verified claims.

    Checks:
    - Signature against IdP's JWKS (RS256 / ES256)
    - ``iss`` matches the IdP's issuer
    - ``aud`` matches our configured ``CLIENT_ID`` for this provider
    - ``exp`` is in the future (with leeway)
    - ``nonce`` matches the expected value

    Returns the decoded claims dict on success.
    Raises :class:`IdTokenVerificationError` on any failure.
    """
    metadata_url = _server_metadata_url_for_provider(provider)
    if not metadata_url:
        raise IdTokenVerificationError(
            f"No OIDC discovery URL configured for provider '{provider}'"
        )

    client_id = _client_id_for_provider(provider)
    if not client_id:
        raise IdTokenVerificationError(
            f"No CLIENT_ID configured for provider '{provider}'"
        )

    try:
        # Fetch discovery document for iss + jwks_uri.
        disc_resp = _requests.get(metadata_url, timeout=10)
        disc_resp.raise_for_status()
        discovery = disc_resp.json()
        expected_issuer = discovery.get("issuer", "")
        jwks_uri = discovery.get("jwks_uri", "")
        if not jwks_uri:
            raise IdTokenVerificationError("No jwks_uri in OIDC discovery document")

        keyset = _get_jwks(jwks_uri)
    except IdTokenVerificationError:
        raise
    except Exception as exc:
        raise IdTokenVerificationError(
            f"Failed to fetch OIDC metadata for provider '{provider}': {exc}"
        ) from exc

    try:
        claims = authlib_jwt.decode(
            id_token,
            keyset,
            claims_options={
                "iss": {"essential": True, "value": expected_issuer},
                "aud": {"essential": True, "value": client_id},
                "exp": {"essential": True},
                "iat": {"essential": False},
            },
        )
        claims.validate(leeway=_LEEWAY_SECS)
    except Exception as exc:
        raise IdTokenVerificationError(f"id_token validation failed: {exc}") from exc

    # Verify nonce.
    token_nonce = claims.get("nonce", "")
    if not token_nonce or token_nonce != nonce:
        raise IdTokenVerificationError(
            "id_token nonce mismatch — possible replay attack"
        )

    # Require email claim.
    email = str(claims.get("email") or "").strip()
    if not email:
        raise IdTokenVerificationError(
            "id_token does not include an email claim — "
            "ensure the IdP app requests the 'email' scope"
        )

    require_verified_email_claim(dict(claims), context="id_token")

    return dict(claims)


# ── Public API for the /api/desktop/auth handler ─────────────────────────────

def handle_desktop_auth_request(
    provider: str,
    id_token: str,
    nonce: str,
    *,
    remember_me: bool = False,
) -> tuple[str, str | None]:
    """Verify the id_token and return a desktop_auth_code.

    This is the server-side handler for ``POST /desktop/auth``.  It:
    1. Verifies the id_token cryptographically.
    2. Stores the verified claims with a 60-second TTL.
    3. Returns the desktop_auth_code UUID.
    4. Optionally issues a long-lived remember-me session token.

    Raises :class:`IdTokenVerificationError` on failure.
    """
    claims = verify_desktop_id_token(provider, id_token, nonce)
    _spend_id_token_once(claims)
    auth_code = _store_desktop_auth_code(claims)
    session_token = issue_desktop_session_token(provider, claims) if remember_me else None
    return auth_code, session_token


def _id_token_identity(claims: Any) -> str:
    """A stable id for the token itself, for the replay store (01#5).

    ``jti`` when the IdP sends one. Otherwise issuer, subject and issued-at
    together, which identifies one issuance of one token: two genuine logins by
    the same user differ in ``iat``. Never the nonce — the caller supplies that,
    which is the whole problem.
    """
    jti = str(claims.get("jti") or "").strip()
    if jti:
        return f"jti:{jti}"
    issuer = str(claims.get("iss") or "").strip()
    subject = str(claims.get("sub") or "").strip()
    issued_at = str(claims.get("iat") or "").strip()
    return f"iss:{issuer}|sub:{subject}|iat:{issued_at}"


def _spend_id_token_once(claims: Any) -> None:
    """Refuse an id_token that has already been exchanged here (01#5).

    The endpoint is unauthenticated apart from a rate limit and checks the
    token's nonce against a value from the same request, so the mismatch branch
    cannot fire for whoever presents the token. Spending each token once means a
    copy captured from a log or a proxy is refused, because the desktop's own
    exchange already consumed it.
    """
    from docking_pro.db.workspace_db import claim_desktop_id_token

    try:
        expires_at = float(claims.get("exp") or 0.0)
    except (TypeError, ValueError):
        expires_at = 0.0
    if expires_at <= 0:
        # Verification already requires exp, so this should not happen; keep the
        # row long enough to be useful rather than dropping the guard.
        expires_at = time.time() + 3600.0

    if not claim_desktop_id_token(_id_token_identity(claims), expires_at):
        raise IdTokenVerificationError(
            "id_token has already been used — possible replay attack"
        )

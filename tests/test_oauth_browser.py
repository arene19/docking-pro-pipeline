"""Browser OAuth routes for React SPA SSO."""

from __future__ import annotations

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_path_caches():
    yield
    try:
        from docking_pro.api import server

        server._reset_job_runtime()
    except Exception:
        pass


def test_oauth_login_forbidden_when_sso_inactive(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    monkeypatch.delenv("DOCKING_PRO_SSO_ENABLED", raising=False)
    monkeypatch.delenv("DOCKING_PRO_API_REQUIRE_KEY", raising=False)
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app())
    resp = client.get("/oauth/login?provider=google", follow_redirects=False)
    assert resp.status_code == 403
    assert "SSO" in (resp.json().get("detail") or "")


def test_oauth_callback_forbidden_when_sso_inactive(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    monkeypatch.delenv("DOCKING_PRO_SSO_ENABLED", raising=False)
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app())
    resp = client.get("/oauth/callback?code=x&state=y", follow_redirects=False)
    assert resp.status_code == 403


def test_browser_redirect_uri_default(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_SSO_BROWSER_REDIRECT_URI", raising=False)
    from docking_pro.api.oauth_browser import browser_redirect_uri

    assert browser_redirect_uri() == "http://127.0.0.1:8000/oauth/callback"


def test_browser_redirect_uri_override(monkeypatch) -> None:
    monkeypatch.setenv(
        "DOCKING_PRO_SSO_BROWSER_REDIRECT_URI",
        "https://arene.lab.example.com/oauth/callback",
    )
    from docking_pro.api.oauth_browser import browser_redirect_uri

    assert browser_redirect_uri() == "https://arene.lab.example.com/oauth/callback"


def test_oauth_callback_state_mismatch_redirects_to_login_card(monkeypatch) -> None:
    """Browser SSO failures land on /app/ with the server detail, not raw JSON."""
    from urllib.parse import parse_qs, urlparse

    from docking_pro.api import oauth_browser
    from fastapi import FastAPI

    monkeypatch.setattr(oauth_browser, "sso_active", lambda *a, **k: True)
    app = FastAPI()
    app.include_router(oauth_browser.create_oauth_browser_router())
    client = TestClient(app)
    resp = client.get("/oauth/callback?code=x&state=y", follow_redirects=False)
    assert resp.status_code == 302
    loc = urlparse(resp.headers["location"])
    assert loc.path == "/app/"
    assert parse_qs(loc.query)["sso_error"] == ["SSO login expired or state mismatch — try again"]


def _request_with_headers(headers: dict[str, str], scheme: str = "http"):
    from starlette.requests import Request

    raw = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers.items()]
    return Request({"type": "http", "scheme": scheme, "headers": raw, "path": "/oauth/login"})


def test_browser_redirect_uri_uses_opened_host(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_SSO_BROWSER_REDIRECT_URI", raising=False)
    from docking_pro.api.oauth_browser import browser_redirect_uri

    req = _request_with_headers({"host": "127.0.0.1:8001"})
    assert browser_redirect_uri(req) == "http://127.0.0.1:8001/oauth/callback"
    req = _request_with_headers({"host": "lab-box.local:8000"})
    assert browser_redirect_uri(req) == "http://lab-box.local:8000/oauth/callback"


def test_browser_redirect_uri_prefers_forwarded_host(monkeypatch) -> None:
    """Vite proxy (xfwd) / TLS terminator: return to the origin the user opened."""
    monkeypatch.delenv("DOCKING_PRO_SSO_BROWSER_REDIRECT_URI", raising=False)
    from docking_pro.api.oauth_browser import browser_redirect_uri

    req = _request_with_headers(
        {"host": "127.0.0.1:8000", "x-forwarded-host": "127.0.0.1:5173", "x-forwarded-proto": "http"}
    )
    assert browser_redirect_uri(req) == "http://127.0.0.1:5173/oauth/callback"
    req = _request_with_headers(
        {"host": "api:8000", "x-forwarded-host": "arene.lab.example.com", "x-forwarded-proto": "https"}
    )
    assert browser_redirect_uri(req) == "https://arene.lab.example.com/oauth/callback"


def test_browser_redirect_uri_env_override_beats_host(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_SSO_BROWSER_REDIRECT_URI", "https://fixed.example.com/oauth/callback")
    from docking_pro.api.oauth_browser import browser_redirect_uri

    req = _request_with_headers({"host": "127.0.0.1:8001"})
    assert browser_redirect_uri(req) == "https://fixed.example.com/oauth/callback"


def test_oauth_login_redirect_uri_follows_host_and_is_kept_for_callback(monkeypatch) -> None:
    from urllib.parse import parse_qs, urlparse

    from docking_pro.api import oauth_browser
    from fastapi import FastAPI

    monkeypatch.delenv("DOCKING_PRO_SSO_BROWSER_REDIRECT_URI", raising=False)
    monkeypatch.setattr(oauth_browser, "sso_active", lambda *a, **k: True)
    monkeypatch.setattr(oauth_browser, "configured_provider_names", lambda: ["google"])
    monkeypatch.setattr(oauth_browser, "_client_id_for_provider", lambda p: "cid")
    monkeypatch.setattr(oauth_browser, "_client_secret_for_provider", lambda p: "secret")
    monkeypatch.setattr(
        oauth_browser, "_discover", lambda p: {"authorization_endpoint": "https://idp.example/auth"}
    )
    app = FastAPI()
    oauth_browser.mount_oauth_browser_routes(app)
    client = TestClient(app, base_url="http://127.0.0.1:8001")
    resp = client.get("/oauth/login?provider=google", follow_redirects=False)
    assert resp.status_code == 302
    q = parse_qs(urlparse(resp.headers["location"]).query)
    assert q["redirect_uri"] == ["http://127.0.0.1:8001/oauth/callback"]
    # base64 '=' padding makes Set-Cookie quote the value (only for some payload
    # lengths, so this was flaky); the server unquotes on read, so do the same here.
    raw = client.cookies.get(oauth_browser._PENDING_COOKIE) or ""
    pending = oauth_browser._unsign_pending(raw.strip('"'))
    assert pending["redirect_uri"] == "http://127.0.0.1:8001/oauth/callback"

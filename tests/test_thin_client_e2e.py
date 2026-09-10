"""Thin-client E2E tests (ADR-001 Model C, remote-server mode).

Covers the scenario where DOCKING_PRO_DESKTOP_SERVER_URL is set and the
desktop connects to a central lab server rather than a local Docker stack.

Flow under test:
  Desktop (Rust) detects RemoteServer mode
    → skips Docker startup
    → POSTs id_token to <remote_server_url:8000>/desktop/auth
    → receives desktop_auth_code
    → navigates WebView to <remote_server_url:8501>/?desktop_auth_code=<code>
    → Streamlit enforce_sso_gate() consumes the code, establishes session

The Python tests here cover steps 3–6: the FastAPI endpoint on the remote
server, the auth-code handoff, and Streamlit session establishment.  The
Rust-side RemoteServer detection (steps 1–2) is covered in the Rust unit
tests inside server_config.rs.

All network calls (JWKS / OIDC discovery) are mocked.
"""

from __future__ import annotations

import re
import time
import warnings
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

fastapi = pytest.importorskip("fastapi")
pytest.importorskip("rdkit")  # requires Docker environment
from fastapi.testclient import TestClient  # noqa: E402

# ── Test RSA key pair (same pattern as test_desktop_auth_endpoint.py) ─────────

from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.asymmetric import rsa

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    from authlib.jose import JsonWebKey
    from authlib.jose import jwt as _authlib_jwt

_KID = "tc-key"
_ISSUER = "https://accounts.tc-provider.example.com"
_CLIENT_ID = "tc-client-id"
_METADATA_URL = f"{_ISSUER}/.well-known/openid-configuration"
_JWKS_URI = f"{_ISSUER}/.well-known/jwks.json"

_PRIV = rsa.generate_private_key(public_exponent=65537, key_size=2048, backend=default_backend())
_JWK_PRIV = JsonWebKey.import_key(_PRIV, {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": _KID})
_JWK_PUB = JsonWebKey.import_key(_PRIV.public_key(), {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": _KID})
_JWKS = {"keys": [dict(_JWK_PUB)]}
_DISCOVERY = {
    "issuer": _ISSUER,
    "jwks_uri": _JWKS_URI,
    "authorization_endpoint": f"{_ISSUER}/authorize",
    "token_endpoint": f"{_ISSUER}/token",
}


def _token(nonce: str = "tc-nonce", email: str = "lab@example.com", exp_offset: int = 3600) -> str:
    now = int(time.time())
    payload = {
        "iss": _ISSUER,
        "sub": "tc-uid",
        "aud": _CLIENT_ID,
        "iat": now,
        "exp": now + exp_offset,
        "email": email,
        "email_verified": True,
        "name": "Lab User",
        "nonce": nonce,
    }
    header = {"alg": "RS256", "kid": _KID}
    t = _authlib_jwt.encode(header, payload, _JWK_PRIV)
    return t if isinstance(t, str) else t.decode()


def _mock_get(url: str, **kw: Any) -> MagicMock:
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    if "openid-configuration" in url:
        resp.json.return_value = _DISCOVERY
    elif "/jwks" in url:
        resp.json.return_value = _JWKS
    else:
        resp.raise_for_status.side_effect = Exception(f"Unexpected URL: {url}")
    return resp


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _reset_caches():
    yield
    try:
        from docking_pro.paths import clear_paths_cache, get_project_root
        get_project_root.cache_clear()
        clear_paths_cache()
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _clear_jwks_cache(monkeypatch):
    import docking_pro.ui.desktop_sso as _dss
    monkeypatch.setattr(_dss, "_JWKS_CACHE", {})


@pytest.fixture()
def remote_server_client(tmp_path, monkeypatch):
    """
    Simulates a central lab FastAPI server with enterprise SSO enabled.
    DOCKING_PRO_DESKTOP_SERVER_URL would point here in production.
    """
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-desktop-key")
    monkeypatch.setenv("DOCKING_PRO_SSO_ENABLED", "1")
    monkeypatch.setenv("DOCKING_PRO_SSO_PROVIDER", "tcprovider")
    monkeypatch.setenv("DOCKING_PRO_SSO_BOOTSTRAP_ADMINS", "lab@example.com")
    monkeypatch.setenv("DOCKING_PRO_SSO_TCPROVIDER_CLIENT_ID", _CLIENT_ID)
    monkeypatch.setenv("DOCKING_PRO_SSO_TCPROVIDER_CLIENT_SECRET", "tc-client-secret")
    monkeypatch.setenv("DOCKING_PRO_SSO_TCPROVIDER_SERVER_METADATA_URL", _METADATA_URL)
    monkeypatch.setenv("DOCKING_PRO_SSO_COOKIE_SECRET", "unit-test-sso-cookie-secret-32chars!!")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    (tmp_path / "workspaces").mkdir(parents=True)

    from docking_pro.db.workspace_db import init_team_db
    from docking_pro.paths import get_project_root
    get_project_root.cache_clear()
    init_team_db()

    from docking_pro.api import server
    server._reset_job_runtime()
    return TestClient(server.create_app())


# ── API URL mapping (mirrors Rust server_config::api_url_from_server_url) ─────


@pytest.mark.parametrize("server_url,expected_api_url", [
    ("http://127.0.0.1:8501", "http://127.0.0.1:8000"),
    ("http://localhost:8501", "http://localhost:8000"),
    ("https://arene.lab.example.com:8501", "https://arene.lab.example.com:8000"),
    ("https://arene.lab.example.com:8501/", "https://arene.lab.example.com:8000"),
    # Non-standard port: should still replace 8501 → 8000
    ("http://192.168.1.100:8501", "http://192.168.1.100:8000"),
])
def test_api_url_from_server_url(server_url: str, expected_api_url: str) -> None:
    """
    Python mirror of Rust server_config::api_url_from_server_url.
    Verifies the port-substitution rule used by the desktop to find the API.
    """
    from urllib.parse import urlparse, urlunparse

    parsed = urlparse(server_url)
    new_netloc = parsed.hostname + ":8000"
    api_url = urlunparse(parsed._replace(netloc=new_netloc, path="")).rstrip("/")
    assert api_url == expected_api_url, f"For {server_url!r}: expected {expected_api_url!r}, got {api_url!r}"


# ── Full thin-client handoff (steps 3–6) ─────────────────────────────────────


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_get)
def test_thin_client_post_desktop_auth_and_consume(mock_get, remote_server_client, tmp_path, monkeypatch) -> None:
    """
    Full thin-client flow:
      1. Desktop POSTs id_token to remote server's /desktop/auth
      2. Gets desktop_auth_code (UUID)
      3. Streamlit on the remote server consumes the code and establishes session
    """
    # Step 1 & 2: POST id_token, receive desktop_auth_code
    nonce = "tc-flow-nonce"
    tok = _token(nonce=nonce, email="lab@example.com")

    resp = remote_server_client.post(
        "/desktop/auth",
        json={"provider": "tcprovider", "id_token": tok, "nonce": nonce},
    )
    assert resp.status_code == 200
    code = resp.json()["desktop_auth_code"]
    assert re.fullmatch(r"[0-9a-f-]{36}", code)

    # Step 3: Streamlit enforce_sso_gate consumes the code, establishes session
    from docking_pro.licensing.tier_manager import ProductTier, TierManager
    from docking_pro.ui import auth as ui_auth

    enterprise = TierManager(ProductTier.ENTERPRISE)
    with patch("docking_pro.ui.auth.st") as mock_st, patch(
        "docking_pro.ui.auth._is_desktop_webview", return_value=True
    ):
        mock_st.session_state = {}
        mock_st.query_params = {"desktop_auth_code": code}
        mock_st.button.return_value = False

        identity = ui_auth.enforce_sso_gate(enterprise)

    assert identity is not None
    assert identity.email == "lab@example.com"


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_get)
def test_thin_client_auth_code_is_one_use(mock_get, remote_server_client) -> None:
    """The code from a remote server is one-use."""
    nonce = "tc-one-use"
    tok = _token(nonce=nonce)

    resp = remote_server_client.post(
        "/desktop/auth",
        json={"provider": "tcprovider", "id_token": tok, "nonce": nonce},
    )
    code = resp.json()["desktop_auth_code"]

    from docking_pro.db.workspace_db import consume_desktop_auth_code
    assert consume_desktop_auth_code(code) is not None
    assert consume_desktop_auth_code(code) is None


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_get)
def test_thin_client_expired_auth_code_shows_error(mock_get, remote_server_client, tmp_path, monkeypatch) -> None:
    """If the desktop_auth_code from a remote server expires, Streamlit shows an error."""
    from docking_pro.db.workspace_db import init_team_db, store_desktop_auth_code
    from docking_pro.licensing.tier_manager import ProductTier, TierManager
    from docking_pro.ui import auth as ui_auth

    # Manually inject an already-expired code.
    store_desktop_auth_code("tc-expired", {"email": "x@example.com"}, ttl_secs=-1)

    enterprise = TierManager(ProductTier.ENTERPRISE)
    with patch("docking_pro.ui.auth.st") as mock_st, patch(
        "docking_pro.ui.auth._is_desktop_webview", return_value=True
    ):
        mock_st.session_state = {}
        mock_st.query_params = {"desktop_auth_code": "tc-expired"}
        mock_st.button.return_value = False

        result = ui_auth.enforce_sso_gate(enterprise)

    assert result is None
    mock_st.error.assert_called_once()
    mock_st.stop.assert_called_once()


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_get)
def test_thin_client_non_enterprise_server_rejects(mock_get, tmp_path, monkeypatch) -> None:
    """A non-enterprise remote server rejects /desktop/auth with 403."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-desktop-key")
    monkeypatch.delenv("DOCKING_PRO_SSO_ENABLED", raising=False)
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    (tmp_path / "workspaces").mkdir(parents=True)

    from docking_pro.db.workspace_db import init_team_db
    from docking_pro.paths import get_project_root
    get_project_root.cache_clear()
    init_team_db()

    from docking_pro.api import server
    server._reset_job_runtime()
    client = TestClient(server.create_app())

    resp = client.post(
        "/desktop/auth",
        json={"provider": "tcprovider", "id_token": "tok", "nonce": "n"},
    )
    assert resp.status_code == 403


# ── Logout verification ───────────────────────────────────────────────────────


def test_logout_clears_session_identity() -> None:
    """st.logout() in auth.py first pops the identity from session_state."""
    from docking_pro.licensing.rbac import Role, UserIdentity
    from docking_pro.ui import auth as ui_auth

    with patch("docking_pro.ui.auth.st") as mock_st:
        identity = UserIdentity(email="user@example.com", role=Role.CHEMIST)
        mock_st.session_state = {"_docking_pro_identity": identity}
        mock_st.button.return_value = True  # simulate clicking "Log out"

        ui_auth.render_identity_sidebar(identity)

    # Session identity must be cleared before logout call.
    assert "_docking_pro_identity" not in mock_st.session_state
    mock_st.logout.assert_called_once()


def test_logout_interceptor_passes_through_logout_path() -> None:
    """
    Verify the Tauri navigation interceptor logic: paths not ending in
    /auth/login pass through (return true = allow navigation).

    This is the logic in lib.rs on_navigation:
        if !url.path().ends_with("/auth/login") { return true; }

    Covered here in Python as a regression guard — the Rust version is
    tested in the Rust test suite (server_config + oauth_callback tests).
    """
    # Paths that should be INTERCEPTED (return false = cancel):
    intercepted_paths = [
        "/_stcore/auth/login",
        "/_stcore/auth/login?provider=google",
    ]
    # Paths that should PASS THROUGH (return true = allow):
    passthrough_paths = [
        "/_stcore/auth/logout",
        "/_stcore/health",
        "/",
        "/?desktop_auth_code=abc",
        "/_stcore/stream",
        "/_stcore/allowed-message-origins",
        "/some/other/path",
    ]

    def _would_intercept(path: str) -> bool:
        """Python mirror of the Rust on_navigation guard condition."""
        # Strip query string to match Rust's url.path()
        path_only = path.split("?")[0]
        return path_only.endswith("/auth/login")

    for path in intercepted_paths:
        assert _would_intercept(path), f"Expected {path!r} to be intercepted"
    for path in passthrough_paths:
        assert not _would_intercept(path), f"Expected {path!r} to pass through"

"""Integration tests for POST /desktop/auth (FastAPI endpoint).

Tests the full endpoint: SSO gate check, field validation, id_token
verification (via mocked JWKS), auth-code generation, and error handling.

Fixtures use FastAPI TestClient from test_api_server.py patterns.
The JWKS verification path is exercised by patching requests.get (the same
technique used in test_desktop_sso.py) so no live IdP is required.
"""

from __future__ import annotations

import json
import time
import warnings
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

fastapi = pytest.importorskip("fastapi")
pytest.importorskip("rdkit")  # requires Docker environment
from fastapi.testclient import TestClient  # noqa: E402

# ── Reuse the test RSA key from test_desktop_sso setup ───────────────────────

from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.asymmetric import rsa

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    from authlib.jose import JsonWebKey
    from authlib.jose import jwt as _authlib_jwt

_TEST_KID = "ep-test-key"
_TEST_ISSUER = "https://accounts.ep-testprovider.example.com"
_TEST_CLIENT_ID = "ep-test-client-id"
_TEST_METADATA_URL = (
    "https://accounts.ep-testprovider.example.com/.well-known/openid-configuration"
)
_TEST_JWKS_URI = (
    "https://accounts.ep-testprovider.example.com/.well-known/jwks.json"
)

_PRIVATE_KEY = rsa.generate_private_key(
    public_exponent=65537,
    key_size=2048,
    backend=default_backend(),
)
_JWK_PRIVATE = JsonWebKey.import_key(
    _PRIVATE_KEY, {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": _TEST_KID}
)
_JWK_PUBLIC = JsonWebKey.import_key(
    _PRIVATE_KEY.public_key(),
    {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": _TEST_KID},
)
_TEST_JWKS = {"keys": [dict(_JWK_PUBLIC)]}
_TEST_DISCOVERY = {
    "issuer": _TEST_ISSUER,
    "jwks_uri": _TEST_JWKS_URI,
    "authorization_endpoint": f"{_TEST_ISSUER}/authorize",
    "token_endpoint": f"{_TEST_ISSUER}/token",
}


def _make_token(
    nonce: str = "ep-nonce",
    email: str = "user@example.com",
    aud: str = _TEST_CLIENT_ID,
    iss: str = _TEST_ISSUER,
    exp_offset: int = 3600,
) -> str:
    now = int(time.time())
    payload = {
        "iss": iss,
        "sub": "ep-uid-123",
        "aud": aud,
        "iat": now,
        "exp": now + exp_offset,
        "email": email,
        "email_verified": True,
        "name": "EP Test User",
        "nonce": nonce,
    }
    header = {"alg": "RS256", "kid": _TEST_KID}
    token = _authlib_jwt.encode(header, payload, _JWK_PRIVATE)
    return token if isinstance(token, str) else token.decode()


def _mock_requests_get(url: str, **kwargs: Any) -> MagicMock:
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    if url == _TEST_METADATA_URL or "openid-configuration" in url:
        resp.json.return_value = _TEST_DISCOVERY
    elif url == _TEST_JWKS_URI or "/jwks" in url:
        resp.json.return_value = _TEST_JWKS
    else:
        resp.raise_for_status.side_effect = Exception(f"Unexpected URL: {url}")
    return resp


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _reset_path_caches():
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
def desktop_auth_client(tmp_path, monkeypatch):
    """FastAPI TestClient configured for enterprise SSO + testprovider."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-desktop-key")
    monkeypatch.setenv("DOCKING_PRO_SSO_ENABLED", "1")
    monkeypatch.setenv("DOCKING_PRO_SSO_PROVIDER", "testprovider")
    monkeypatch.setenv("DOCKING_PRO_SSO_BOOTSTRAP_ADMINS", "admin@example.com")
    monkeypatch.setenv(
        "DOCKING_PRO_SSO_TESTPROVIDER_CLIENT_ID", _TEST_CLIENT_ID
    )
    monkeypatch.setenv(
        "DOCKING_PRO_SSO_TESTPROVIDER_CLIENT_SECRET", "test-client-secret"
    )
    monkeypatch.setenv(
        "DOCKING_PRO_SSO_TESTPROVIDER_SERVER_METADATA_URL", _TEST_METADATA_URL
    )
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


@pytest.fixture()
def no_sso_client(tmp_path, monkeypatch):
    """FastAPI TestClient where enterprise SSO is NOT active (academic tier)."""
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
    return TestClient(server.create_app())


# ── SSO gate / auth guard ─────────────────────────────────────────────────────


def test_desktop_auth_403_when_sso_inactive(no_sso_client) -> None:
    """POST /desktop/auth returns 403 when Enterprise SSO is not active."""
    resp = no_sso_client.post(
        "/desktop/auth",
        json={"provider": "google", "id_token": "any.token", "nonce": "n"},
    )
    assert resp.status_code == 403
    assert "Enterprise SSO" in resp.json()["detail"]


# ── Field validation ──────────────────────────────────────────────────────────


def test_desktop_auth_400_missing_provider(desktop_auth_client) -> None:
    resp = desktop_auth_client.post(
        "/desktop/auth", json={"id_token": "tok", "nonce": "n"}
    )
    assert resp.status_code == 400
    assert "provider" in resp.json()["detail"].lower()


def test_desktop_auth_400_missing_id_token(desktop_auth_client) -> None:
    resp = desktop_auth_client.post(
        "/desktop/auth", json={"provider": "google", "nonce": "n"}
    )
    assert resp.status_code == 400
    assert "id_token" in resp.json()["detail"].lower()


def test_desktop_auth_400_missing_nonce(desktop_auth_client) -> None:
    resp = desktop_auth_client.post(
        "/desktop/auth", json={"provider": "google", "id_token": "tok"}
    )
    assert resp.status_code == 400
    assert "nonce" in resp.json()["detail"].lower()


def test_desktop_auth_400_empty_strings(desktop_auth_client) -> None:
    resp = desktop_auth_client.post(
        "/desktop/auth",
        json={"provider": "", "id_token": "", "nonce": ""},
    )
    assert resp.status_code == 400


# ── Token verification errors ─────────────────────────────────────────────────


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_desktop_auth_401_bad_token(mock_get, desktop_auth_client) -> None:
    """A token that fails JWKS verification returns 401."""
    resp = desktop_auth_client.post(
        "/desktop/auth",
        json={
            "provider": "testprovider",
            "id_token": "not.a.valid.jwt",
            "nonce": "n",
        },
    )
    assert resp.status_code == 401


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_desktop_auth_401_expired_token(mock_get, desktop_auth_client) -> None:
    """An expired token returns 401."""
    token = _make_token(exp_offset=-3600)
    resp = desktop_auth_client.post(
        "/desktop/auth",
        json={"provider": "testprovider", "id_token": token, "nonce": "ep-nonce"},
    )
    assert resp.status_code == 401


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_desktop_auth_401_nonce_mismatch(mock_get, desktop_auth_client) -> None:
    """A token with a nonce that doesn't match returns 401."""
    token = _make_token(nonce="real-nonce")
    resp = desktop_auth_client.post(
        "/desktop/auth",
        json={
            "provider": "testprovider",
            "id_token": token,
            "nonce": "wrong-nonce",
        },
    )
    assert resp.status_code == 401
    assert "nonce" in resp.json()["detail"].lower()


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_desktop_auth_401_wrong_audience(mock_get, desktop_auth_client) -> None:
    """A token signed for a different audience returns 401."""
    token = _make_token(aud="wrong-client-id")
    resp = desktop_auth_client.post(
        "/desktop/auth",
        json={"provider": "testprovider", "id_token": token, "nonce": "ep-nonce"},
    )
    assert resp.status_code == 401


# ── Happy path ────────────────────────────────────────────────────────────────


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_desktop_auth_200_returns_auth_code(mock_get, desktop_auth_client) -> None:
    """Valid token returns 200 with a desktop_auth_code UUID."""
    import re

    nonce = "valid-nonce-abc"
    token = _make_token(nonce=nonce, email="deskuser@example.com")
    resp = desktop_auth_client.post(
        "/desktop/auth",
        json={"provider": "testprovider", "id_token": token, "nonce": nonce},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "desktop_auth_code" in body
    code = body["desktop_auth_code"]
    assert re.fullmatch(r"[0-9a-f-]{36}", code), f"Expected UUID, got: {code}"


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_desktop_auth_code_is_consumable_by_streamlit(
    mock_get, desktop_auth_client, tmp_path, monkeypatch
) -> None:
    """The auth code returned by POST /desktop/auth can be consumed by enforce_sso_gate."""
    nonce = "streamlit-nonce"
    token = _make_token(nonce=nonce, email="admin@example.com")

    resp = desktop_auth_client.post(
        "/desktop/auth",
        json={"provider": "testprovider", "id_token": token, "nonce": nonce},
    )
    assert resp.status_code == 200
    code = resp.json()["desktop_auth_code"]

    # Now simulate Streamlit consuming the code via enforce_sso_gate.
    from unittest.mock import patch as _patch

    from docking_pro.licensing.tier_manager import ProductTier, TierManager
    from docking_pro.ui import auth as ui_auth

    monkeypatch.setenv(
        "DOCKING_PRO_SSO_COOKIE_SECRET",
        "desktop-auth-endpoint-cookie-secret-32c",
    )
    enterprise = TierManager(ProductTier.ENTERPRISE)
    with _patch("docking_pro.ui.auth.st") as mock_st:
        mock_st.session_state = {}
        mock_st.query_params = {"desktop_auth_code": code}
        mock_st.button.return_value = False
        mock_st.context.headers.get.return_value = "Mozilla/5.0 (AreneDesktop/1.0 Tauri)"

        identity = ui_auth.enforce_sso_gate(enterprise)

    assert identity is not None
    assert identity.email == "admin@example.com"


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_desktop_auth_code_is_one_use(mock_get, desktop_auth_client) -> None:
    """The same desktop_auth_code cannot be used twice."""
    nonce = "one-use-nonce"
    token = _make_token(nonce=nonce, email="u@example.com")

    resp = desktop_auth_client.post(
        "/desktop/auth",
        json={"provider": "testprovider", "id_token": token, "nonce": nonce},
    )
    code = resp.json()["desktop_auth_code"]

    from docking_pro.db.workspace_db import consume_desktop_auth_code
    first = consume_desktop_auth_code(code)
    second = consume_desktop_auth_code(code)

    assert first is not None
    assert second is None


def test_consume_auth_code_expired_not_replayable(tmp_path, monkeypatch) -> None:
    """Expired auth codes are rejected and purged so they cannot be replayed."""
    from docking_pro.db import workspace_db as _db
    from docking_pro.paths import get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    (tmp_path / "workspaces").mkdir(parents=True)
    _db.init_team_db()

    _db.store_desktop_auth_code("expired-replay", {"email": "x@example.com"}, ttl_secs=-1)

    assert _db.consume_desktop_auth_code("expired-replay") is None
    assert _db.consume_desktop_auth_code("expired-replay") is None

    with _db._connect() as conn:
        row = conn.execute(
            "SELECT code FROM desktop_auth_codes WHERE code = ?", ("expired-replay",)
        ).fetchone()
    assert row is None


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_desktop_auth_remember_me_accepts_json_boolean(mock_get, desktop_auth_client) -> None:
    """Rust sends remember_me as JSON boolean; API must accept it."""
    nonce = "bool-nonce"
    token = _make_token(nonce=nonce, email="bool@example.com")
    resp = desktop_auth_client.post(
        "/desktop/auth",
        json={
            "provider": "testprovider",
            "id_token": token,
            "nonce": nonce,
            "remember_me": True,
        },
    )
    assert resp.status_code == 200, resp.text
    assert "desktop_session_token" in resp.json()


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_desktop_auth_remember_me_returns_session_token(mock_get, desktop_auth_client) -> None:
    nonce = "remember-nonce"
    token = _make_token(nonce=nonce, email="remember@example.com")
    resp = desktop_auth_client.post(
        "/desktop/auth",
        json={
            "provider": "testprovider",
            "id_token": token,
            "nonce": nonce,
            "remember_me": "1",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "desktop_auth_code" in body
    assert "desktop_session_token" in body


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_desktop_session_refresh_returns_auth_code(mock_get, desktop_auth_client) -> None:
    from docking_pro.db.workspace_db import upsert_user

    upsert_user(email="saved@example.com", role="chemist", display_name="Saved")

    nonce = "saved-nonce"
    token = _make_token(nonce=nonce, email="saved@example.com")
    auth_resp = desktop_auth_client.post(
        "/desktop/auth",
        json={
            "provider": "testprovider",
            "id_token": token,
            "nonce": nonce,
            "remember_me": True,
        },
    )
    assert auth_resp.status_code == 200
    session_token = auth_resp.json()["desktop_session_token"]

    refresh_resp = desktop_auth_client.post(
        "/desktop/session",
        json={"desktop_session_token": session_token},
    )
    assert refresh_resp.status_code == 200
    assert "desktop_auth_code" in refresh_resp.json()


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_desktop_session_revoke_invalidates_token(mock_get, desktop_auth_client) -> None:
    nonce = "revoke-nonce"
    token = _make_token(nonce=nonce, email="revoke@example.com")
    auth_resp = desktop_auth_client.post(
        "/desktop/auth",
        json={
            "provider": "testprovider",
            "id_token": token,
            "nonce": nonce,
            "remember_me": True,
        },
    )
    session_token = auth_resp.json()["desktop_session_token"]

    revoke_resp = desktop_auth_client.post(
        "/desktop/session/revoke",
        json={"desktop_session_token": session_token},
    )
    assert revoke_resp.status_code == 200
    assert revoke_resp.json()["revoked"] is True

    refresh_resp = desktop_auth_client.post(
        "/desktop/session",
        json={"desktop_session_token": session_token},
    )
    assert refresh_resp.status_code == 401


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_desktop_auth_x_arene_header_accepted(mock_get, desktop_auth_client) -> None:
    """The X-Arene-Desktop header is accepted (Tauri always sends it)."""
    nonce = "header-nonce"
    token = _make_token(nonce=nonce)

    resp = desktop_auth_client.post(
        "/desktop/auth",
        json={"provider": "testprovider", "id_token": token, "nonce": nonce},
        headers={"X-Arene-Desktop": "1"},
    )
    assert resp.status_code == 200

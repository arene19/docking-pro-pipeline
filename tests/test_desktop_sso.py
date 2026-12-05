"""Unit tests for docking_pro.ui.desktop_sso — JWKS id_token verification.

Uses real RSA key generation (via cryptography) and authlib to produce
properly-signed JWTs, then patches requests.get to serve the fake discovery
document and JWKS without any network traffic.

Coverage targets:
  - verify_desktop_id_token: happy path, expired token, wrong audience,
    nonce mismatch, missing email, unknown provider, no CLIENT_ID, JWKS
    fetch failure
  - handle_desktop_auth_request: wires verify + store; returns UUID string
  - consume_desktop_auth_code: TTL and one-use guarantees (DB layer)
"""

from __future__ import annotations

import json
import time
import warnings
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

# ── RSA test key pair (generated once per session) ────────────────────────────

from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.asymmetric import rsa

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    from authlib.jose import JsonWebKey
    from authlib.jose import jwt as _authlib_jwt

_TEST_KID = "test-key-1"
_TEST_ISSUER = "https://accounts.testprovider.example.com"
_TEST_CLIENT_ID = "test-client-id-xyz"
_TEST_METADATA_URL = "https://accounts.testprovider.example.com/.well-known/openid-configuration"
_TEST_JWKS_URI = "https://accounts.testprovider.example.com/.well-known/jwks.json"

_PRIVATE_KEY = rsa.generate_private_key(
    public_exponent=65537,
    key_size=2048,
    backend=default_backend(),
)
_JWK_PRIVATE = JsonWebKey.import_key(_PRIVATE_KEY, {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": _TEST_KID})
_JWK_PUBLIC = JsonWebKey.import_key(_PRIVATE_KEY.public_key(), {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": _TEST_KID})
_TEST_JWKS = {"keys": [dict(_JWK_PUBLIC)]}
_TEST_DISCOVERY = {
    "issuer": _TEST_ISSUER,
    "jwks_uri": _TEST_JWKS_URI,
    "authorization_endpoint": f"{_TEST_ISSUER}/authorize",
    "token_endpoint": f"{_TEST_ISSUER}/token",
}


def _make_id_token(
    nonce: str = "test-nonce",
    email: str = "user@example.com",
    aud: str = _TEST_CLIENT_ID,
    iss: str = _TEST_ISSUER,
    exp_offset: int = 3600,
    extra: dict[str, Any] | None = None,
) -> str:
    """Sign a JWT id_token with the test RSA private key."""
    now = int(time.time())
    payload: dict[str, Any] = {
        "iss": iss,
        "sub": "uid-abc123",
        "aud": aud,
        "iat": now,
        "exp": now + exp_offset,
        "email": email,
        "email_verified": True,
        "name": "Test User",
        "nonce": nonce,
    }
    if extra:
        payload.update(extra)
    header = {"alg": "RS256", "kid": _TEST_KID}
    token = _authlib_jwt.encode(header, payload, _JWK_PRIVATE)
    return token if isinstance(token, str) else token.decode()


def _mock_requests_get(url: str, **kwargs: Any) -> MagicMock:
    """Return a fake requests.Response for OIDC discovery or JWKS requests."""
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    if url == _TEST_METADATA_URL or "openid-configuration" in url:
        resp.json.return_value = _TEST_DISCOVERY
    elif url == _TEST_JWKS_URI or "/jwks" in url:
        resp.json.return_value = _TEST_JWKS
    else:
        resp.raise_for_status.side_effect = Exception(f"Unexpected URL: {url}")
    return resp


@pytest.fixture(autouse=True)
def _clear_jwks_cache(monkeypatch):
    """Clear the module-level JWKS cache before each test."""
    import docking_pro.ui.desktop_sso as _dss
    monkeypatch.setattr(_dss, "_JWKS_CACHE", {})


@pytest.fixture(autouse=True)
def _set_provider_env(monkeypatch):
    """Inject test provider credentials into the environment."""
    monkeypatch.setenv(f"DOCKING_PRO_SSO_TESTPROVIDER_CLIENT_ID", _TEST_CLIENT_ID)
    monkeypatch.setenv(
        f"DOCKING_PRO_SSO_TESTPROVIDER_SERVER_METADATA_URL", _TEST_METADATA_URL
    )


# ── verify_desktop_id_token: happy path ──────────────────────────────────────


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_verify_valid_id_token_returns_claims(mock_get) -> None:
    """A properly-signed token with matching aud, iss, nonce returns claims."""
    from docking_pro.ui.desktop_sso import verify_desktop_id_token

    nonce = "fresh-nonce"
    token = _make_id_token(nonce=nonce, email="user@example.com")
    claims = verify_desktop_id_token("testprovider", token, nonce)

    assert claims["email"] == "user@example.com"
    assert claims["iss"] == _TEST_ISSUER
    assert claims["nonce"] == nonce


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_verify_valid_token_discovery_called(mock_get) -> None:
    """verify_desktop_id_token makes at least two GET requests (discovery + JWKS)."""
    from docking_pro.ui.desktop_sso import verify_desktop_id_token

    token = _make_id_token()
    verify_desktop_id_token("testprovider", token, "test-nonce")

    urls_fetched = [call.args[0] for call in mock_get.call_args_list]
    assert any(_TEST_METADATA_URL in u for u in urls_fetched)
    assert any(_TEST_JWKS_URI in u for u in urls_fetched)


# ── verify_desktop_id_token: failure modes ───────────────────────────────────


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_verify_expired_token_raises(mock_get) -> None:
    from docking_pro.ui.desktop_sso import IdTokenVerificationError, verify_desktop_id_token

    token = _make_id_token(exp_offset=-3600)  # expired 1 hour ago
    with pytest.raises(IdTokenVerificationError, match="id_token validation failed"):
        verify_desktop_id_token("testprovider", token, "test-nonce")


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_verify_wrong_audience_raises(mock_get) -> None:
    from docking_pro.ui.desktop_sso import IdTokenVerificationError, verify_desktop_id_token

    token = _make_id_token(aud="wrong-client-id")
    with pytest.raises(IdTokenVerificationError):
        verify_desktop_id_token("testprovider", token, "test-nonce")


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_verify_nonce_mismatch_raises(mock_get) -> None:
    from docking_pro.ui.desktop_sso import IdTokenVerificationError, verify_desktop_id_token

    token = _make_id_token(nonce="real-nonce")
    with pytest.raises(IdTokenVerificationError, match="nonce mismatch"):
        verify_desktop_id_token("testprovider", token, "wrong-nonce")


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_verify_missing_email_raises(mock_get) -> None:
    from docking_pro.ui.desktop_sso import IdTokenVerificationError, verify_desktop_id_token

    token = _make_id_token(email="", extra={"email": ""})
    with pytest.raises(IdTokenVerificationError, match="email"):
        verify_desktop_id_token("testprovider", token, "test-nonce")


def test_verify_unknown_provider_raises(monkeypatch) -> None:
    """Provider with no configured metadata URL is rejected before any network calls."""
    from docking_pro.ui.desktop_sso import IdTokenVerificationError, verify_desktop_id_token

    monkeypatch.delenv("DOCKING_PRO_SSO_TESTPROVIDER_SERVER_METADATA_URL", raising=False)
    with pytest.raises(IdTokenVerificationError, match="No OIDC discovery URL"):
        verify_desktop_id_token("unknownprovider", "any.token.here", "nonce")


def test_verify_no_client_id_raises(monkeypatch) -> None:
    from docking_pro.ui.desktop_sso import IdTokenVerificationError, verify_desktop_id_token

    monkeypatch.delenv("DOCKING_PRO_SSO_TESTPROVIDER_CLIENT_ID", raising=False)
    with pytest.raises(IdTokenVerificationError, match="No CLIENT_ID"):
        verify_desktop_id_token("testprovider", "any.token.here", "nonce")


@patch("docking_pro.ui.desktop_sso._requests.get")
def test_verify_jwks_fetch_failure_raises(mock_get) -> None:
    from docking_pro.ui.desktop_sso import IdTokenVerificationError, verify_desktop_id_token

    mock_get.side_effect = Exception("network error")
    with pytest.raises(IdTokenVerificationError, match="Failed to fetch OIDC metadata"):
        verify_desktop_id_token("testprovider", "any.token.here", "nonce")


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_verify_wrong_issuer_raises(mock_get) -> None:
    from docking_pro.ui.desktop_sso import IdTokenVerificationError, verify_desktop_id_token

    token = _make_id_token(iss="https://evil-issuer.example.com")
    with pytest.raises(IdTokenVerificationError):
        verify_desktop_id_token("testprovider", token, "test-nonce")


# ── JWKS cache ────────────────────────────────────────────────────────────────


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_jwks_is_cached_between_calls(mock_get) -> None:
    """JWKS is fetched once and cached for subsequent verifications."""
    from docking_pro.ui.desktop_sso import verify_desktop_id_token

    for i in range(3):
        nonce = f"nonce-{i}"
        token = _make_id_token(nonce=nonce)
        verify_desktop_id_token("testprovider", token, nonce)

    # Discovery is called every time (not cached here), JWKS is cached.
    jwks_calls = [c for c in mock_get.call_args_list if _TEST_JWKS_URI in c.args[0]]
    assert len(jwks_calls) == 1, "JWKS should be fetched only once (cached)"


# ── handle_desktop_auth_request ───────────────────────────────────────────────


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_handle_desktop_auth_request_returns_uuid(mock_get, tmp_path, monkeypatch) -> None:
    """handle_desktop_auth_request verifies token and returns a UUID auth code."""
    import re

    from docking_pro.db.workspace_db import init_team_db
    from docking_pro.paths import get_project_root
    from docking_pro.ui.desktop_sso import handle_desktop_auth_request

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    (tmp_path / "workspaces").mkdir(parents=True)
    init_team_db()

    nonce = "handle-nonce"
    token = _make_id_token(nonce=nonce, email="desktop@example.com")
    code, session_token = handle_desktop_auth_request("testprovider", token, nonce)

    assert isinstance(code, str)
    assert session_token is None
    assert re.fullmatch(r"[0-9a-f-]{36}", code), "Expected UUID format"


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_handle_desktop_auth_request_code_is_consumable(mock_get, tmp_path, monkeypatch) -> None:
    """Auth code returned by handle_desktop_auth_request can be consumed once."""
    from docking_pro.db.workspace_db import consume_desktop_auth_code, init_team_db
    from docking_pro.paths import get_project_root
    from docking_pro.ui.desktop_sso import handle_desktop_auth_request

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    (tmp_path / "workspaces").mkdir(parents=True)
    init_team_db()

    nonce = "consume-nonce"
    token = _make_id_token(nonce=nonce, email="consumer@example.com")
    code, _session_token = handle_desktop_auth_request("testprovider", token, nonce)

    # First consumption returns claims.
    claims = consume_desktop_auth_code(code)
    assert claims is not None
    assert claims["email"] == "consumer@example.com"

    # Second consumption returns None (one-use).
    assert consume_desktop_auth_code(code) is None


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_handle_desktop_auth_request_bad_token_raises(mock_get, tmp_path, monkeypatch) -> None:
    from docking_pro.ui.desktop_sso import IdTokenVerificationError, handle_desktop_auth_request

    with pytest.raises(IdTokenVerificationError):
        handle_desktop_auth_request("testprovider", "not.a.valid.jwt", "nonce")


# ── consume_desktop_auth_code: DB layer ───────────────────────────────────────


def test_consume_auth_code_returns_none_for_unknown(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import consume_desktop_auth_code, init_team_db
    from docking_pro.paths import get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    (tmp_path / "workspaces").mkdir(parents=True)
    init_team_db()

    assert consume_desktop_auth_code("no-such-code") is None


def test_consume_auth_code_ttl_expired(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import consume_desktop_auth_code, init_team_db, store_desktop_auth_code
    from docking_pro.paths import get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    (tmp_path / "workspaces").mkdir(parents=True)
    init_team_db()

    store_desktop_auth_code("expired-code", {"email": "x@example.com"}, ttl_secs=-1)
    assert consume_desktop_auth_code("expired-code") is None


def test_consume_auth_code_one_use(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import consume_desktop_auth_code, init_team_db, store_desktop_auth_code
    from docking_pro.paths import get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    (tmp_path / "workspaces").mkdir(parents=True)
    init_team_db()

    store_desktop_auth_code("once", {"email": "once@example.com"}, ttl_secs=60)
    claims1 = consume_desktop_auth_code("once")
    claims2 = consume_desktop_auth_code("once")

    assert claims1 is not None
    assert claims1["email"] == "once@example.com"
    assert claims2 is None


def test_consume_auth_code_purges_expired_opportunistically(tmp_path, monkeypatch) -> None:
    """Storing a new code purges expired codes from the table."""
    from docking_pro.db import workspace_db as _db
    from docking_pro.paths import get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    (tmp_path / "workspaces").mkdir(parents=True)
    _db.init_team_db()

    # Write an expired code directly.
    _db.store_desktop_auth_code("stale", {"email": "stale@example.com"}, ttl_secs=-1)

    # Write a fresh code — this should purge the expired one.
    _db.store_desktop_auth_code("fresh", {"email": "fresh@example.com"}, ttl_secs=60)

    # The stale code is gone.
    assert _db.consume_desktop_auth_code("stale") is None
    # The fresh code is still there.
    assert _db.consume_desktop_auth_code("fresh") is not None


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_handle_desktop_auth_request_remember_me_issues_session_token(
    mock_get, tmp_path, monkeypatch
) -> None:
    from docking_pro.db.workspace_db import init_team_db
    from docking_pro.paths import get_project_root
    from docking_pro.ui.desktop_sso import (
        handle_desktop_auth_request,
        validate_desktop_session_token,
    )

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    (tmp_path / "workspaces").mkdir(parents=True)
    init_team_db()

    nonce = "remember-nonce"
    token = _make_id_token(nonce=nonce, email="remember@example.com")
    code, session_token = handle_desktop_auth_request(
        "testprovider", token, nonce, remember_me=True
    )

    assert code
    assert session_token
    claims = validate_desktop_session_token(session_token)
    assert claims is not None
    assert claims["email"] == "remember@example.com"


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_handle_desktop_session_refresh_returns_auth_code(mock_get, tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import consume_desktop_auth_code, init_team_db
    from docking_pro.paths import get_project_root
    from docking_pro.ui.desktop_sso import (
        handle_desktop_auth_request,
        handle_desktop_session_refresh,
    )

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    (tmp_path / "workspaces").mkdir(parents=True)
    init_team_db()

    from docking_pro.db.workspace_db import upsert_user

    # Provision an approved role *before* issuing remember-me so refresh is allowed
    # and updated_at stays stable across the refresh call.
    upsert_user(email="refresh@example.com", role="admin", display_name="Refresh User")

    nonce = "refresh-nonce"
    token = _make_id_token(nonce=nonce, email="refresh@example.com")
    _, session_token = handle_desktop_auth_request(
        "testprovider", token, nonce, remember_me=True
    )
    assert session_token

    auth_code = handle_desktop_session_refresh(session_token)
    claims = consume_desktop_auth_code(auth_code)
    assert claims is not None
    assert claims["email"] == "refresh@example.com"


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_session_refresh_rejects_pending_user(mock_get, tmp_path, monkeypatch) -> None:
    from docking_pro.paths import get_project_root
    from docking_pro.ui.desktop_sso import (
        IdTokenVerificationError,
        handle_desktop_auth_request,
        handle_desktop_session_refresh,
        validate_desktop_session_token,
    )

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_SSO_BOOTSTRAP_ADMINS", raising=False)
    get_project_root.cache_clear()
    (tmp_path / "workspaces").mkdir(parents=True)
    from docking_pro.db.workspace_db import init_team_db

    init_team_db()

    # First remember-me login provisions as PENDING (no bootstrap admins).
    nonce = "pending-refresh-nonce"
    token = _make_id_token(nonce=nonce, email="pending@example.com")
    _, session_token = handle_desktop_auth_request(
        "testprovider", token, nonce, remember_me=True
    )
    assert session_token

    with pytest.raises(IdTokenVerificationError, match="pending admin approval"):
        handle_desktop_session_refresh(session_token)

    assert validate_desktop_session_token(session_token) is None


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_session_refresh_rejects_role_change_via_updated_at(mock_get, tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import init_team_db, set_user_role
    from docking_pro.paths import get_project_root
    from docking_pro.ui.desktop_sso import (
        IdTokenVerificationError,
        handle_desktop_auth_request,
        handle_desktop_session_refresh,
        validate_desktop_session_token,
    )

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    (tmp_path / "workspaces").mkdir(parents=True)
    init_team_db()

    nonce = "role-change-nonce"
    token = _make_id_token(nonce=nonce, email="chemist@example.com")
    _, session_token = handle_desktop_auth_request(
        "testprovider", token, nonce, remember_me=True
    )
    assert session_token

    # Promote then demote to a non-pending role — updated_at must invalidate remember-me.
    set_user_role("chemist@example.com", "chemist")
    set_user_role("chemist@example.com", "manager")

    with pytest.raises(IdTokenVerificationError, match="account changed"):
        handle_desktop_session_refresh(session_token)

    assert validate_desktop_session_token(session_token) is None


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_verify_rejects_unverified_email(mock_get, monkeypatch) -> None:
    from docking_pro.ui.desktop_sso import IdTokenVerificationError, verify_desktop_id_token

    monkeypatch.delenv("DOCKING_PRO_SSO_ALLOW_UNVERIFIED_EMAIL", raising=False)
    token = _make_id_token(email="bad@example.com", extra={"email_verified": False})
    with pytest.raises(IdTokenVerificationError, match="not verified"):
        verify_desktop_id_token("testprovider", token, "test-nonce")


@patch("docking_pro.ui.desktop_sso._requests.get", side_effect=_mock_requests_get)
def test_session_refresh_rejects_missing_user_updated_at(mock_get, tmp_path, monkeypatch) -> None:
    """Legacy tokens without _user_updated_at must fail closed."""
    from docking_pro.db.workspace_db import init_team_db, store_desktop_session_token, upsert_user
    from docking_pro.paths import get_project_root
    from docking_pro.ui.desktop_sso import (
        IdTokenVerificationError,
        _hash_session_token,
        handle_desktop_session_refresh,
    )

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    (tmp_path / "workspaces").mkdir(parents=True)
    init_team_db()
    upsert_user(email="legacy@example.com", role="chemist", touch_login=False)

    raw = "legacy-remember-token-value-32chars!!"
    store_desktop_session_token(
        _hash_session_token(raw),
        provider="testprovider",
        claims={"email": "legacy@example.com", "name": "Legacy"},
        expires_at=time.time() + 86400,
    )

    with pytest.raises(IdTokenVerificationError, match="account changed"):
        handle_desktop_session_refresh(raw)

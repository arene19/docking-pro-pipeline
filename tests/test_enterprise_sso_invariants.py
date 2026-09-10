"""Enterprise SSO fail-closed invariants for shared-lab installs."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


def _enterprise_sso_env(monkeypatch, tmp_path, *, complete: bool = True) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_SSO_ENABLED", "1")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "shared-env-key-should-not-leak")
    if complete:
        monkeypatch.setenv("DOCKING_PRO_SSO_COOKIE_SECRET", "unit-test-sso-cookie-secret-32chars!!")
        monkeypatch.setenv("DOCKING_PRO_SSO_PROVIDER", "google")
        monkeypatch.setenv("DOCKING_PRO_SSO_GOOGLE_CLIENT_ID", "client-id")
        monkeypatch.setenv("DOCKING_PRO_SSO_GOOGLE_CLIENT_SECRET", "client-secret")
        monkeypatch.setenv(
            "DOCKING_PRO_SSO_GOOGLE_SERVER_METADATA_URL",
            "https://accounts.google.com/.well-known/openid-configuration",
        )
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()


def test_sso_misconfiguration_requires_cookie_and_idp(monkeypatch, tmp_path) -> None:
    from docking_pro.shared.sso import sso_misconfiguration_error

    _enterprise_sso_env(monkeypatch, tmp_path, complete=False)
    monkeypatch.delenv("DOCKING_PRO_SSO_COOKIE_SECRET", raising=False)
    monkeypatch.delenv("DOCKING_PRO_SSO_PROVIDER", raising=False)
    err = sso_misconfiguration_error()
    assert err is not None
    assert "DOCKING_PRO_SSO_COOKIE_SECRET" in err

    monkeypatch.setenv("DOCKING_PRO_SSO_COOKIE_SECRET", "x" * 32)
    err = sso_misconfiguration_error()
    assert err is not None
    assert "identity provider" in err.lower() or "SSO_PROVIDER" in err

    monkeypatch.setenv("DOCKING_PRO_SSO_PROVIDER", "google")
    err = sso_misconfiguration_error()
    assert err is not None
    assert "CLIENT_ID" in err or "missing" in err.lower()

    monkeypatch.setenv("DOCKING_PRO_SSO_GOOGLE_CLIENT_ID", "id")
    monkeypatch.setenv("DOCKING_PRO_SSO_GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv(
        "DOCKING_PRO_SSO_GOOGLE_SERVER_METADATA_URL",
        "https://accounts.google.com/.well-known/openid-configuration",
    )
    assert sso_misconfiguration_error() is None


def test_startup_api_security_error_surfaces_sso_gaps(monkeypatch, tmp_path) -> None:
    from docking_pro.api.auth import startup_api_security_error

    _enterprise_sso_env(monkeypatch, tmp_path, complete=False)
    monkeypatch.delenv("DOCKING_PRO_SSO_COOKIE_SECRET", raising=False)
    err = startup_api_security_error()
    assert err is not None
    assert "COOKIE_SECRET" in err


def test_client_config_omits_local_api_key_when_sso_on(monkeypatch, tmp_path) -> None:
    _enterprise_sso_env(monkeypatch, tmp_path, complete=True)
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    client = TestClient(app)
    res = client.get("/ui/client-config")
    assert res.status_code == 200
    body = res.json()
    assert body["sso_enabled"] is True
    assert "local_api_key" not in body
    assert "google" in body.get("sso_providers", [])


def test_assert_api_caller_can_export_rejects_pending() -> None:
    from fastapi import HTTPException

    from docking_pro.api.auth import ApiCaller, assert_api_caller_can_export
    from docking_pro.licensing.rbac import Role

    pending = ApiCaller(
        email="pending@example.com",
        role=Role.PENDING,
        granted_station_ids=frozenset(),
        api_key="k",
        rbac_enforced=True,
    )
    with pytest.raises(HTTPException) as exc:
        assert_api_caller_can_export(pending)
    assert exc.value.status_code == 403
    assert "pending" in str(exc.value.detail).lower()

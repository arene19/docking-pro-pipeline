"""Enterprise Admin routes for React UI (Prompt 4)."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture()
def enterprise_client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


@pytest.fixture()
def pro_client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


HEADERS = {"X-API-Key": "test-workspace-key"}


def test_admin_capabilities_enterprise(enterprise_client) -> None:
    res = enterprise_client.get("/admin/capabilities", headers=HEADERS)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["features"]["audit_trail"] is True
    assert body["features"]["team_workspace"] is True
    assert body["features"]["eln_connectors"] is True
    assert "permissions" in body


def test_admin_capabilities_pro_lacks_enterprise(pro_client) -> None:
    res = pro_client.get("/admin/capabilities", headers=HEADERS)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["features"]["audit_trail"] is False
    assert body["features"]["team_workspace"] is False


def test_retention_config_and_preview(enterprise_client) -> None:
    cfg = enterprise_client.get("/admin/retention/config", headers=HEADERS)
    assert cfg.status_code == 200, cfg.text
    assert "default_days" in cfg.json()

    preview = enterprise_client.post(
        "/admin/retention/preview",
        headers=HEADERS,
        json={"retention_days": 90, "station_id": None},
    )
    assert preview.status_code == 200, preview.text
    assert "candidates" in preview.json()


def test_audit_prepare_empty_range(enterprise_client) -> None:
    res = enterprise_client.post(
        "/admin/audit/events/prepare",
        headers=HEADERS,
        json={
            "start": "2099-01-01T00:00:00+00:00",
            "end": "2099-01-02T00:00:00+00:00",
            "fmt": "jsonl",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["total"] == 0
    assert body["integrity_error"] is None
    # An empty range is not a failed verification: nothing in it can fail to verify.
    assert body["ok"] is True
    assert body["empty"] is True


def test_the_saml_route_names_itself_when_the_tier_refuses(pro_client) -> None:
    res = pro_client.get("/admin/identity/saml-readiness", headers=HEADERS)
    assert res.status_code == 403, res.text
    assert "SAML readiness" in res.text
    assert "Identity metering" not in res.text


def test_eln_connectors_list(enterprise_client) -> None:
    res = enterprise_client.get("/admin/eln/connectors", headers=HEADERS)
    assert res.status_code == 200, res.text
    assert "connectors" in res.json()


def test_identity_scim_status(enterprise_client) -> None:
    res = enterprise_client.get("/admin/identity/scim", headers=HEADERS)
    assert res.status_code == 200, res.text
    body = res.json()
    assert "enabled" in body
    assert "base_path" in body


def test_users_list_enterprise(enterprise_client) -> None:
    res = enterprise_client.get("/admin/users", headers=HEADERS)
    assert res.status_code == 200, res.text
    assert "users" in res.json()


def test_pro_blocked_from_team_runs(pro_client) -> None:
    res = pro_client.get("/admin/team-runs", headers=HEADERS)
    assert res.status_code == 403


def test_patch_user_role_none_result_is_success(enterprise_client) -> None:
    """A clean set_user_role returns None. That is a saved role, not a missing user."""
    from docking_pro.db.workspace_db import get_user, upsert_user

    upsert_user(email="pending@example.com", role="pending", touch_login=True)
    upsert_user(email="chemist@example.com", role="chemist", touch_login=True)

    approved = enterprise_client.patch(
        "/admin/users/pending@example.com/role",
        headers=HEADERS,
        json={"role": "manager"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["ok"] is True
    assert approved.json()["result"] is None
    assert get_user("pending@example.com")["role"] == "manager"

    again = enterprise_client.patch(
        "/admin/users/pending@example.com/role",
        headers=HEADERS,
        json={"role": "manager"},
    )
    assert again.status_code == 200, again.text
    assert get_user("pending@example.com")["role"] == "manager"

    saved = enterprise_client.patch(
        "/admin/users/chemist@example.com/role",
        headers=HEADERS,
        json={"role": "admin"},
    )
    assert saved.status_code == 200, saved.text
    assert get_user("chemist@example.com")["role"] == "admin"


def test_patch_user_role_missing_email_is_user_not_found(enterprise_client) -> None:
    res = enterprise_client.patch(
        "/admin/users/ghost@example.com/role",
        headers=HEADERS,
        json={"role": "chemist"},
    )
    assert res.status_code == 404
    assert res.json()["detail"] == "User not found"


def test_patch_user_role_seat_limit_is_not_user_not_found(enterprise_client, monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", raising=False)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SEATS", "1")
    from docking_pro.db.workspace_db import get_user, upsert_user

    upsert_user(email="admin@example.com", role="admin", touch_login=True)
    upsert_user(email="pending@example.com", role="pending", touch_login=True)

    res = enterprise_client.patch(
        "/admin/users/pending@example.com/role",
        headers=HEADERS,
        json={"role": "chemist"},
    )
    assert res.status_code == 400, res.text
    detail = res.json()["detail"]
    assert "seat limit" in detail.lower()
    assert detail != "User not found"
    assert get_user("pending@example.com")["role"] == "pending"


def test_patch_user_role_last_admin_keeps_its_message(enterprise_client) -> None:
    from docking_pro.db.workspace_db import get_user, upsert_user

    upsert_user(email="sole@example.com", role="admin", touch_login=True)
    res = enterprise_client.patch(
        "/admin/users/sole@example.com/role",
        headers=HEADERS,
        json={"role": "manager"},
    )
    assert res.status_code == 400, res.text
    assert "last Admin" in res.json()["detail"]
    assert res.json()["detail"] != "User not found"
    assert get_user("sole@example.com")["role"] == "admin"

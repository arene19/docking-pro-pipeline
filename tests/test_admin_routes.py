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

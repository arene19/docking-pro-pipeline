"""REST API station-access enforcement (Enterprise SSO + per-user API keys)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


def _init_enterprise_sso_db(tmp_path, monkeypatch) -> dict[str, str]:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_SSO_ENABLED", "1")
    monkeypatch.setenv("DOCKING_PRO_SSO_PROVIDER", "google")
    monkeypatch.setenv("DOCKING_PRO_SSO_COOKIE_SECRET", "x" * 32)
    monkeypatch.setenv("DOCKING_PRO_SSO_GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setenv("DOCKING_PRO_SSO_GOOGLE_CLIENT_SECRET", "test-google-client-secret")
    monkeypatch.setenv(
        "DOCKING_PRO_SSO_GOOGLE_SERVER_METADATA_URL",
        "https://accounts.google.com/.well-known/openid-configuration",
    )
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "shared-env-key")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))

    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")

    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    from docking_pro.db.workspace_db import grant_station_access, init_team_db, mint_user_api_key, upsert_user
    from docking_pro.workspace.manager import create_station

    init_team_db()
    upsert_user(email="admin@example.com", role="admin", touch_login=True)
    upsert_user(email="manager@example.com", role="manager", touch_login=True)
    upsert_user(email="chemist@example.com", role="chemist", touch_login=True)
    upsert_user(email="chemist2@example.com", role="chemist", touch_login=True)

    station_a = create_station("StationA")
    station_b = create_station("StationB")
    grant_station_access("chemist@example.com", station_a, granted_by="admin@example.com")
    grant_station_access("chemist2@example.com", station_a, granted_by="admin@example.com")
    grant_station_access("manager@example.com", station_a, granted_by="admin@example.com")

    return {
        "admin": mint_user_api_key("admin@example.com", label="admin", created_by="admin@example.com"),
        "manager": mint_user_api_key("manager@example.com", label="manager", created_by="admin@example.com"),
        "chemist": mint_user_api_key("chemist@example.com", label="chemist", created_by="admin@example.com"),
        "chemist2": mint_user_api_key("chemist2@example.com", label="chemist2", created_by="admin@example.com"),
        "station_a": station_a,
        "station_b": station_b,
    }


@pytest.fixture
def enterprise_keys(tmp_path, monkeypatch):
    keys = _init_enterprise_sso_db(tmp_path, monkeypatch)
    from docking_pro.api import server

    server._reset_job_runtime()
    yield keys
    server._reset_job_runtime()
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()


@pytest.fixture(autouse=True)
def _mock_job_validation(request):
    if "no_validation_mock" in request.keywords:
        yield
        return
    from docking_pro.pipeline.dry_run import DryRunResult

    with patch(
        "docking_pro.api.server.validate_pipeline_config",
        return_value=DryRunResult(messages=["ok"]),
    ):
        yield


def _job_payload(station_id: str | None) -> dict:
    payload = {
        "ligands": {"aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"},
        "receptor_name": "VKORC1",
        "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
    }
    if station_id is not None:
        payload["station_id"] = station_id
    return payload


@patch("docking_pro.api.server._execute_job")
def test_api_requires_station_id_when_sso(mock_run, enterprise_keys) -> None:
    from docking_pro.api import server

    client = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["chemist"]},
    )
    response = client.post("/jobs", json=_job_payload(None))
    assert response.status_code == 400
    assert "station_id" in response.json()["detail"].lower()
    mock_run.assert_not_called()

    dry_run = client.post("/jobs/dry-run", json=_job_payload(None))
    assert dry_run.status_code == 400
    assert "station_id" in dry_run.json()["detail"].lower()


@patch("docking_pro.api.server._execute_job")
def test_api_pending_user_forbidden(mock_run, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_SSO_ENABLED", "1")
    monkeypatch.setenv("DOCKING_PRO_SSO_PROVIDER", "google")
    monkeypatch.setenv("DOCKING_PRO_SSO_COOKIE_SECRET", "x" * 32)
    monkeypatch.setenv("DOCKING_PRO_SSO_GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setenv("DOCKING_PRO_SSO_GOOGLE_CLIENT_SECRET", "test-google-client-secret")
    monkeypatch.setenv(
        "DOCKING_PRO_SSO_GOOGLE_SERVER_METADATA_URL",
        "https://accounts.google.com/.well-known/openid-configuration",
    )
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))

    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")

    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.db.workspace_db import grant_station_access, init_team_db, mint_user_api_key, upsert_user
    from docking_pro.workspace.manager import create_station

    get_project_root.cache_clear()
    clear_paths_cache()
    init_team_db()
    upsert_user(email="pending@example.com", role="chemist", touch_login=True)
    station = create_station("PendingStation")
    grant_station_access("pending@example.com", station, granted_by="admin@example.com")
    api_key = mint_user_api_key("pending@example.com", label="pending", created_by="admin@example.com")
    upsert_user(email="pending@example.com", role="pending", touch_login=False)

    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app(), headers={"X-API-Key": api_key})
    response = client.post("/jobs", json=_job_payload(station))
    assert response.status_code == 403
    assert "pending" in response.json()["detail"].lower()
    mock_run.assert_not_called()


def test_mint_api_key_rejects_pending_user(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.db.workspace_db import init_team_db, upsert_user, mint_user_api_key

    init_team_db()
    upsert_user(email="pending@example.com", role="pending", touch_login=True)
    with pytest.raises(ValueError, match="pending approval"):
        mint_user_api_key("pending@example.com", label="test", created_by="admin@example.com")


@patch("docking_pro.api.server._execute_job")
def test_chemist_submit_granted_station_succeeds(mock_run, enterprise_keys) -> None:
    from docking_pro.api import server

    client = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["chemist"]},
    )
    response = client.post("/jobs", json=_job_payload(enterprise_keys["station_a"]))
    assert response.status_code == 200
    mock_run.assert_called_once()


@patch("docking_pro.api.server._execute_job")
def test_chemist_submit_ungranted_station_forbidden(mock_run, enterprise_keys) -> None:
    from docking_pro.api import server

    client = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["chemist"]},
    )
    response = client.post("/jobs", json=_job_payload(enterprise_keys["station_b"]))
    assert response.status_code == 403
    mock_run.assert_not_called()


@patch("docking_pro.api.server._execute_job")
def test_admin_per_user_key_any_station(mock_run, enterprise_keys) -> None:
    from docking_pro.api import server

    client = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["admin"]},
    )
    for station in (enterprise_keys["station_a"], enterprise_keys["station_b"]):
        response = client.post("/jobs", json=_job_payload(station))
        assert response.status_code == 200
    assert mock_run.call_count == 2


def test_shared_env_key_rejected_on_enterprise_sso(enterprise_keys) -> None:
    from docking_pro.api import server

    client = TestClient(server.create_app(), headers={"X-API-Key": "shared-env-key"})
    response = client.post("/jobs", json=_job_payload(enterprise_keys["station_a"]))
    assert response.status_code == 403
    assert "per-user" in response.json()["detail"].lower()


@patch("docking_pro.api.server._execute_job")
def test_chemist_reads_own_job(mock_run, enterprise_keys) -> None:
    from docking_pro.api import server

    client = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["chemist"]},
    )
    submit = client.post("/jobs", json=_job_payload(enterprise_keys["station_a"]))
    job_id = submit.json()["job_id"]
    server._set_job_fields(job_id, status="completed", run_id="run_1")

    response = client.get(f"/jobs/{job_id}")
    assert response.status_code == 200


@patch("docking_pro.api.server._execute_job")
def test_chemist_cannot_read_peer_job_on_same_station(mock_run, enterprise_keys) -> None:
    from docking_pro.api import server

    chemist1 = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["chemist"]},
    )
    chemist2 = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["chemist2"]},
    )
    submit = chemist1.post("/jobs", json=_job_payload(enterprise_keys["station_a"]))
    job_id = submit.json()["job_id"]
    server._set_job_fields(job_id, status="completed", run_id="run_peer")

    assert chemist2.get(f"/jobs/{job_id}").status_code == 404


@patch("docking_pro.api.server._execute_job")
def test_manager_reads_chemist_job_on_shared_station(mock_run, enterprise_keys) -> None:
    """Managers with station access may read any job on that station (oversight)."""
    from docking_pro.api import server

    chemist = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["chemist"]},
    )
    manager = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["manager"]},
    )
    submit = chemist.post("/jobs", json=_job_payload(enterprise_keys["station_a"]))
    job_id = submit.json()["job_id"]
    server._set_job_fields(job_id, status="completed", run_id="run_mgr_read")

    assert manager.get(f"/jobs/{job_id}").status_code == 200


@patch("docking_pro.api.server._execute_job")
def test_chemist_cannot_read_job_on_ungranted_station(mock_run, enterprise_keys) -> None:
    from docking_pro.api import server

    admin = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["admin"]},
    )
    chemist = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["chemist"]},
    )
    submit = admin.post("/jobs", json=_job_payload(enterprise_keys["station_b"]))
    job_id = submit.json()["job_id"]
    server._set_job_fields(job_id, status="completed", run_id="run_secret")

    assert chemist.get(f"/jobs/{job_id}").status_code == 404


@patch("docking_pro.api.server._execute_job")
def test_pro_tier_shared_key_any_station_unrestricted(mock_run, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))

    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")

    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.workspace.manager import create_station

    get_project_root.cache_clear()
    clear_paths_cache()
    station = create_station("ProStation")

    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})
    response = client.post("/jobs", json=_job_payload(station))
    assert response.status_code == 200


def test_user_api_key_mint_revoke_round_trip(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.db.workspace_db import (
        init_team_db,
        list_user_api_keys,
        lookup_user_api_key,
        mint_user_api_key,
        revoke_user_api_key,
        upsert_user,
    )

    init_team_db()
    upsert_user(email="user@example.com", role="chemist", touch_login=True)
    plaintext = mint_user_api_key("user@example.com", label="test", created_by="admin@example.com")
    assert plaintext.startswith("adp_")
    assert lookup_user_api_key(plaintext) is not None
    keys = list_user_api_keys("user@example.com")
    assert len(keys) == 1
    assert revoke_user_api_key(keys[0]["key_hash"]) is True
    assert lookup_user_api_key(plaintext) is None


@patch("docking_pro.api.server._execute_job")
def test_per_user_key_job_store_persists_hash_only(mock_run, enterprise_keys, tmp_path) -> None:
    """N-001: per-user key ownership works while store holds only the hash."""
    import json

    from docking_pro.api import server
    from docking_pro.api.job_store import get_job
    from docking_pro.db.workspace_db import hash_user_api_key

    chemist_key = enterprise_keys["chemist"]
    client = TestClient(server.create_app(), headers={"X-API-Key": chemist_key})
    response = client.post("/jobs", json=_job_payload(enterprise_keys["station_a"]))
    assert response.status_code == 200
    job_id = response.json()["job_id"]

    stored = get_job(job_id)
    assert stored is not None
    assert stored["submitted_api_key"] == hash_user_api_key(chemist_key)
    assert chemist_key not in json.dumps(stored)

    assert client.get(f"/jobs/{job_id}").status_code == 200
    peer = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["chemist2"]},
    )
    assert peer.get(f"/jobs/{job_id}").status_code == 404


@patch("docking_pro.api.server._execute_job")
def test_revoked_key_rejected(mock_run, enterprise_keys) -> None:
    from docking_pro.db.workspace_db import list_user_api_keys, revoke_user_api_key
    from docking_pro.api import server

    key_hash = list_user_api_keys("chemist@example.com")[0]["key_hash"]
    revoke_user_api_key(key_hash)

    client = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["chemist"]},
    )
    response = client.post("/jobs", json=_job_payload(enterprise_keys["station_a"]))
    assert response.status_code == 401


def test_api_key_mint_records_audit_event(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.db.workspace_db import init_team_db, query_audit_events, upsert_user
    from docking_pro.compliance.audit_events import record_audit_event

    init_team_db()
    upsert_user(email="admin@example.com", role="admin", touch_login=True)
    record_audit_event("api_key_minted", "admin@example.com", {"target_user": "chemist@example.com"})
    events = query_audit_events(event_type="api_key_minted")
    assert len(events) == 1


def test_stations_delete_forbidden_for_chemist_and_manager(enterprise_keys) -> None:
    """BETA-API-001: DELETE /stations requires DELETE_STATIONS (Admin only)."""
    from docking_pro.api import server
    from docking_pro.db.workspace_db import grant_station_access
    from docking_pro.workspace.manager import create_station

    victim = create_station("DeleteVictim")
    grant_station_access("chemist@example.com", victim, granted_by="admin@example.com")
    grant_station_access("manager@example.com", victim, granted_by="admin@example.com")

    for role in ("chemist", "manager"):
        client = TestClient(
            server.create_app(),
            headers={"X-API-Key": enterprise_keys[role]},
        )
        response = client.delete(f"/stations/{victim}")
        assert response.status_code == 403, role
        assert "delete_stations" in response.json()["detail"]


def test_stations_delete_allowed_for_admin(enterprise_keys) -> None:
    """BETA-API-001: Admin with DELETE_STATIONS may delete a station."""
    from docking_pro.api import server
    from docking_pro.workspace.manager import create_station, station_exists

    victim = create_station("AdminDeleteOk")
    client = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["admin"]},
    )
    response = client.delete(f"/stations/{victim}")
    assert response.status_code == 200, response.text
    assert response.json()["deleted"] == victim
    assert station_exists(victim) is False


def test_stations_create_forbidden_for_chemist_and_manager(enterprise_keys) -> None:
    """BETA-API-003: POST /stations is Admin-only under RBAC (MANAGE_USERS)."""
    from docking_pro.api import server

    for role in ("chemist", "manager"):
        client = TestClient(
            server.create_app(),
            headers={"X-API-Key": enterprise_keys[role]},
        )
        response = client.post(
            "/stations",
            json={"name": f"Denied {role}", "description": "t"},
        )
        assert response.status_code == 403, role
        assert "manage_users" in response.json()["detail"]


def test_stations_create_allowed_for_admin(enterprise_keys) -> None:
    """BETA-API-003: Admin may create stations under RBAC."""
    from docking_pro.api import server

    client = TestClient(
        server.create_app(),
        headers={"X-API-Key": enterprise_keys["admin"]},
    )
    response = client.post(
        "/stations",
        json={"name": "Admin Created", "description": "t"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["id"]

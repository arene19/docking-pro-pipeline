"""Pro guided first-run (first paid hour) persistence + status API."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from docking_pro.shared.onboarding import (
    build_first_run_status,
    mark_first_paid_hour_completed,
    mark_first_paid_hour_skipped,
    reset_first_paid_hour,
)
from docking_pro.workspace.manager import create_station, load_station_meta


def _setup_station(tmp_path, monkeypatch) -> str:
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    station_id = create_station("First Run Station")
    clear_paths_cache()
    return station_id


def test_first_paid_hour_complete_skip_reset_round_trip(tmp_path, monkeypatch) -> None:
    station_id = _setup_station(tmp_path, monkeypatch)
    status = build_first_run_status(station_id, master={})
    assert status["prompt_eligible"] is True
    assert status["completed"] is False
    assert status["suggested_step"] == 1

    mark_first_paid_hour_skipped(station_id)
    status = build_first_run_status(station_id, master={})
    assert status["skipped"] is True
    assert status["prompt_eligible"] is False
    assert load_station_meta(station_id).get("first_paid_hour_skipped_at")

    mark_first_paid_hour_completed(station_id)
    status = build_first_run_status(station_id, master={})
    assert status["completed"] is True
    assert status["skipped"] is False
    assert status["prompt_eligible"] is False
    assert "first_paid_hour_skipped_at" not in load_station_meta(station_id)

    reset_first_paid_hour(station_id)
    status = build_first_run_status(station_id, master={})
    assert status["prompt_eligible"] is True
    assert status["completed"] is False


def test_suggested_step_advances_with_master_state(tmp_path, monkeypatch) -> None:
    station_id = _setup_station(tmp_path, monkeypatch)
    master = {
        "receptors": {
            "T1": {
                "active": True,
                "pdb_id": "1HSG",
                "force_center": [1.0, 2.0, 3.0],
                "force_size": [20.0, 20.0, 20.0],
                "native_ligand_resname": "MK1",
            }
        },
        "ligands": {"L1": {"smiles": "CCO", "active": True}},
    }
    status = build_first_run_status(station_id, master=master, has_results=False)
    assert status["suggested_step"] == 3
    assert status["can_redock"] is True
    assert status["has_binding_site"] is True

    status = build_first_run_status(station_id, master=master, has_results=True)
    assert status["suggested_step"] == 4


@pytest.fixture()
def client(monkeypatch, tmp_path):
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


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_first_run_status_api_complete_skip_reset(client) -> None:
    headers = {"X-API-Key": "test-workspace-key"}
    created = client.post(
        "/stations",
        json={"name": "Guided Hour", "description": ""},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]

    get0 = client.get(f"/stations/{station_id}/first-run/status", headers=headers)
    assert get0.status_code == 200, get0.text
    body0 = get0.json()
    assert body0["prompt_eligible"] is True
    assert body0["completed"] is False

    skip = client.post(
        f"/stations/{station_id}/first-run/status",
        headers=headers,
        json={"action": "skip"},
    )
    assert skip.status_code == 200, skip.text
    assert skip.json()["skipped"] is True
    assert skip.json()["prompt_eligible"] is False

    reset = client.post(
        f"/stations/{station_id}/first-run/status",
        headers=headers,
        json={"action": "reset"},
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["prompt_eligible"] is True

    done = client.post(
        f"/stations/{station_id}/first-run/status",
        headers=headers,
        json={"action": "complete"},
    )
    assert done.status_code == 200, done.text
    assert done.json()["completed"] is True
    assert done.json()["prompt_eligible"] is False

    bad = client.post(
        f"/stations/{station_id}/first-run/status",
        headers=headers,
        json={"action": "nope"},
    )
    assert bad.status_code == 400


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_first_run_status_academic_tier_still_returns(monkeypatch, tmp_path) -> None:
    """Academic may call status for UI teasers; no Feature gate / mid-flow 403."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    client = TestClient(app)
    headers = {"X-API-Key": "test-workspace-key"}
    created = client.post(
        "/stations",
        json={"name": "Academic Teaser", "description": ""},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]
    res = client.get(f"/stations/{station_id}/first-run/status", headers=headers)
    assert res.status_code == 200, res.text
    assert res.json()["prompt_eligible"] is True

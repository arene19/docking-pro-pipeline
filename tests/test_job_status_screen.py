"""Run-page job status: restore after refresh, cancel race, corrupt / unwritable store."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

JOB_BODY = {
    "ligands": {"lig1": "CCO"},
    "receptor_name": "T1",
    "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
    "enable_plip": False,
}


@pytest.fixture
def station_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.workspace.manager import create_station

    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(
        template.read_text(encoding="utf-8"), encoding="utf-8"
    )
    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("JobScreenStation")
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})
    with patch(
        "docking_pro.api.server.validate_pipeline_config",
        return_value=__import__(
            "docking_pro.pipeline.dry_run", fromlist=["DryRunResult"]
        ).DryRunResult(messages=["ok"]),
    ):
        yield client, station_id, tmp_path
    server._reset_job_runtime()
    get_project_root.cache_clear()
    clear_paths_cache()


def test_lock_holder_message_is_plain_text() -> None:
    from docking_pro.pipeline.run_lock import format_pipeline_lock_holder

    message = format_pipeline_lock_holder({"station_id": "S1", "run_id": "run_1", "pid": 42})
    assert message == "Pipeline already running — station S1, run run_1, pid 42."
    assert "*" not in message and "`" not in message


@patch("docking_pro.api.server._execute_job")
def test_active_job_restores_queued_job_for_station(mock_execute, station_env) -> None:
    client, station_id, _ = station_env
    job_id = client.post("/jobs", json={**JOB_BODY, "station_id": station_id}).json()["job_id"]

    from docking_pro.api import server

    # Simulate an API restart: in-memory rows gone, only the station store remains.
    server._jobs.clear()
    body = client.get("/jobs/active", params={"station_id": station_id}).json()
    assert body["job"]["job_id"] == job_id
    assert body["job"]["status"] == "queued"
    assert "submitted_api_key" not in body["job"]

    server._set_job_fields(job_id, status="running")
    body = client.get("/jobs/active", params={"station_id": station_id}).json()
    assert body["job"]["status"] == "running"

    server._set_job_fields(job_id, status="cancelled")
    assert client.get("/jobs/active", params={"station_id": station_id}).json() == {"job": None}


def test_active_job_route_does_not_shadow_job_lookup(station_env) -> None:
    client, _, _ = station_env
    assert client.get("/jobs/does-not-exist").status_code == 404


@patch("docking_pro.api.server.run_pipeline")
def test_cancel_during_successful_run_stays_cancelled(mock_pipeline, station_env) -> None:
    client, station_id, tmp_path = station_env
    from docking_pro.api import server

    def fake_pipeline(**kwargs):
        from docking_pro.paths import rel

        run_dir = rel("runs", "run_race")
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "manifest.json").write_text(
            json.dumps({"run_id": "run_race", "status": "in_progress"}), encoding="utf-8"
        )
        # Cancel lands after the pipeline's last cooperative check.
        job_id = server._current_job_id or next(iter(server._jobs))
        server._set_job_fields(
            job_id, cancel_requested=True, status="cancelled", pipeline_status="cancelled"
        )
        kwargs["outcome"].update({"run_id": "run_race", "status": "completed", "error": None})
        return {}

    mock_pipeline.side_effect = fake_pipeline
    job_id = client.post("/jobs", json={**JOB_BODY, "station_id": station_id}).json()["job_id"]
    status = client.get(f"/jobs/{job_id}").json()
    assert status["status"] == "cancelled"
    assert status["pipeline_status"] == "cancelled"
    manifest = json.loads(
        (tmp_path / "workspaces" / station_id / "runs" / "run_race" / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["status"] == "cancelled"


def test_corrupt_store_submit_names_the_store(station_env) -> None:
    client, station_id, tmp_path = station_env
    store = tmp_path / "workspaces" / station_id / ".api_jobs.json"
    store.write_text("{not-json", encoding="utf-8")

    response = client.post("/jobs", json={**JOB_BODY, "station_id": station_id})
    assert response.status_code == 503
    detail = response.json()["detail"]
    assert str(store) in detail
    assert "corrupt" in detail


def test_unwritable_station_store_fails_in_station_dir(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.api import job_store
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    (tmp_path / "workspaces" / "St1").mkdir(parents=True)

    real_write_text = Path.write_text

    def deny(self, *args, **kwargs):
        if self.name.startswith(".api_jobs.json"):
            raise PermissionError(13, "Permission denied")
        return real_write_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", deny)
    with pytest.raises(job_store.JobStoreWriteError) as info:
        job_store.upsert_job("j1", {"job_id": "j1", "station_id": "St1", "status": "queued"})
    assert str(tmp_path / "workspaces" / "St1" / ".api_jobs.json") in str(info.value)
    fallback = job_store._fallback_store_path(tmp_path / "workspaces" / "St1" / ".api_jobs.json")
    assert not fallback.exists()
    get_project_root.cache_clear()
    clear_paths_cache()

"""Batch + cloud routes for React UI (Prompt 4)."""

from __future__ import annotations

import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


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


HEADERS = {"X-API-Key": "test-workspace-key"}


def _make_station(client: TestClient, name: str = "Batch Station") -> str:
    created = client.post("/stations", json={"name": name, "description": "t"}, headers=HEADERS)
    assert created.status_code == 201, created.text
    return created.json()["id"]


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_batch_capabilities_pro(client) -> None:
    station_id = _make_station(client)
    caps = client.get(f"/stations/{station_id}/batch/capabilities", headers=HEADERS)
    assert caps.status_code == 200, caps.text
    body = caps.json()
    assert body["features"]["local_batch"] is True
    assert body["features"]["cloud_batch"] is False
    assert "local" in body["cloud_backends"]


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_batch_checkpoint_empty_and_clear(client) -> None:
    station_id = _make_station(client, "Ckpt Station")
    ck = client.get(f"/stations/{station_id}/batch/checkpoint", headers=HEADERS)
    assert ck.status_code == 200, ck.text
    assert ck.json()["checkpoint"] is None

    cleared = client.delete(f"/stations/{station_id}/batch/checkpoint", headers=HEADERS)
    assert cleared.status_code == 200
    assert cleared.json()["ok"] is True


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_batch_csv_parse(client) -> None:
    station_id = _make_station(client, "CSV Station")
    csv_bytes = b"ligand_id,smiles\nligA,CCO\nligB,CCN\n"
    res = client.post(
        f"/stations/{station_id}/batch/csv/parse",
        headers=HEADERS,
        files={"file": ("batch.csv", io.BytesIO(csv_bytes), "text/csv")},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["count"] == 2
    assert "ligA" in body["ligands"]
    assert "ligB" in body["ligands"]


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_cloud_batch_requires_enterprise(client) -> None:
    station_id = _make_station(client, "Cloud Deny")
    res = client.get(f"/stations/{station_id}/cloud/jobs", headers=HEADERS)
    assert res.status_code == 403


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_cloud_jobs_list_enterprise(enterprise_client) -> None:
    station_id = _make_station(enterprise_client, "Cloud OK")
    caps = enterprise_client.get(
        f"/stations/{station_id}/batch/capabilities", headers=HEADERS
    )
    assert caps.status_code == 200
    assert caps.json()["features"]["cloud_batch"] is True

    jobs = enterprise_client.get(f"/stations/{station_id}/cloud/jobs", headers=HEADERS)
    assert jobs.status_code == 200, jobs.text
    assert jobs.json()["jobs"] == []


def test_batch_capabilities_missing_or_invalid_station(client) -> None:
    missing = client.get("/stations/NoSuchStation/batch/capabilities", headers=HEADERS)
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Station not found"

    invalid = client.get("/stations/bad!id/batch/capabilities", headers=HEADERS)
    assert invalid.status_code == 400
    assert "Invalid station_id" in invalid.json()["detail"]


def _arm_receptor(client, station_id: str) -> None:
    saved = client.put(
        f"/stations/{station_id}/config",
        json={"receptors": {"T1": {"pdb_id": "1ABC", "active": True}}},
        headers=HEADERS,
    )
    assert saved.status_code == 200, saved.text


def _wait_batch_done(client, station_id: str) -> dict:
    import time

    last: dict = {}
    deadline = time.time() + 5
    while time.time() < deadline:
        res = client.get(f"/stations/{station_id}/batch/status", headers=HEADERS)
        assert res.status_code == 200, res.text
        last = res.json()
        if last.get("done"):
            return last
        time.sleep(0.02)
    raise AssertionError(last)


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_local_start_does_not_clear_dock_cancel_and_cloud_local_stays_off(client, monkeypatch) -> None:
    import pandas as pd

    from docking_pro.pipeline.cancel import clear_cancel, is_cancelled, request_cancel

    station_id = _make_station(client, "Local Start")
    _arm_receptor(client, station_id)
    calls: list[bool] = []

    def fake_queue(*_args, **_kwargs):
        calls.append(True)
        return pd.DataFrame([{"ligand_id": "a", "status": "success"}])

    monkeypatch.setattr("docking_pro.api.batch_routes.run_batch_queue", fake_queue)
    request_cancel()
    started = client.post(
        f"/stations/{station_id}/batch/start",
        json={
            "receptor_name": "T1",
            "ligands": {"a": "CCO"},
            "cloud": False,
            "cloud_backend": "local",
            "skip_pre_dock_filter": True,
            "enable_plip": False,
        },
        headers=HEADERS,
    )
    assert started.status_code == 200, started.text
    assert started.json()["mode"] == "local"
    body = _wait_batch_done(client, station_id)
    assert body["outcome"] == "completed"
    assert is_cancelled()
    clear_cancel()

    denied = client.post(
        f"/stations/{station_id}/batch/start",
        json={
            "receptor_name": "T1",
            "ligands": {"a": "CCO"},
            "cloud": True,
            "cloud_backend": "local",
            "skip_pre_dock_filter": True,
        },
        headers=HEADERS,
    )
    assert denied.status_code == 400
    assert "Slurm or AWS" in denied.json()["detail"]
    assert len(calls) == 1


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_batch_cancel_lock_and_download_do_not_reuse_old_csv(client, monkeypatch) -> None:
    from docking_pro.paths import active_station_context, clear_paths_cache, rel
    from docking_pro.pipeline.cancel import (
        PipelineCancelledError,
        batch_cancel_scope,
        clear_cancel,
        is_batch_cancelled,
        is_cancelled,
        request_batch_cancel,
    )
    from docking_pro.pipeline.run_lock import PipelineLockError

    station_id = _make_station(client, "Cancel Lock")
    _arm_receptor(client, station_id)
    with active_station_context(station_id):
        clear_paths_cache()
        old_csv = rel("results", "batch_results.csv")
        old_csv.parent.mkdir(parents=True, exist_ok=True)
        old_csv.write_text("ligand_id,status\nold,success\n", encoding="utf-8")

    def raise_cancel(*_args, **_kwargs):
        raise PipelineCancelledError("Batch queue cancelled by user")

    monkeypatch.setattr("docking_pro.api.batch_routes.run_batch_queue", raise_cancel)
    clear_cancel()
    started = client.post(
        f"/stations/{station_id}/batch/start",
        json={
            "receptor_name": "T1",
            "ligands": {"a": "CCO"},
            "cloud": False,
            "cloud_backend": "local",
            "skip_pre_dock_filter": True,
        },
        headers=HEADERS,
    )
    assert started.status_code == 200, started.text
    body = _wait_batch_done(client, station_id)
    assert body["outcome"] == "cancelled"
    assert "cancelled" in (body.get("error") or "").lower()
    assert "**" not in (body.get("error") or "")
    downloaded = client.get(
        f"/stations/{station_id}/batch/results/download",
        headers=HEADERS,
    )
    assert downloaded.status_code == 404
    assert not old_csv.is_file()
    assert not is_cancelled()

    def raise_lock(*_args, **_kwargs):
        raise PipelineLockError(
            {"station_id": station_id, "run_id": "run_9", "pid": 42, "user": "ada"}
        )

    monkeypatch.setattr("docking_pro.api.batch_routes.run_batch_queue", raise_lock)
    old_csv.parent.mkdir(parents=True, exist_ok=True)
    old_csv.write_text("ligand_id,status\nold,success\n", encoding="utf-8")
    locked = client.post(
        f"/stations/{station_id}/batch/start",
        json={
            "receptor_name": "T1",
            "ligands": {"a": "CCO"},
            "cloud": False,
            "cloud_backend": "local",
            "skip_pre_dock_filter": True,
        },
        headers=HEADERS,
    )
    assert locked.status_code == 200, locked.text
    locked_body = _wait_batch_done(client, station_id)
    assert locked_body["outcome"] == "locked"
    error = locked_body.get("error") or ""
    assert "Pipeline already running" in error
    assert "**" not in error
    assert "`" not in error
    again = client.get(f"/stations/{station_id}/batch/results/download", headers=HEADERS)
    assert again.status_code == 404

    # No batch is running on the station any more: cancel state is per run
    # (D4), so a late cancel reaches nothing and does not linger.
    assert request_batch_cancel(station_id) is False
    assert not is_batch_cancelled()
    assert not is_cancelled()
    with batch_cancel_scope(station_id):
        assert not is_cancelled()
        clear_cancel()
    assert not is_batch_cancelled()


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_stub_cloud_poll_fails_and_matches_list_status(enterprise_client, monkeypatch) -> None:
    station_id = _make_station(enterprise_client, "Stub Cloud")
    _arm_receptor(enterprise_client, station_id)
    monkeypatch.setattr("docking_pro.cloud.job_submitter.shutil.which", lambda _name: None)
    started = enterprise_client.post(
        f"/stations/{station_id}/batch/start",
        json={
            "receptor_name": "T1",
            "ligands": {"a": "CCO"},
            "cloud": True,
            "cloud_backend": "slurm",
            "skip_pre_dock_filter": True,
            "enable_plip": False,
        },
        headers=HEADERS,
    )
    assert started.status_code == 200, started.text
    submission = started.json()["submission"]
    assert submission["status"] == "submitted_stub"
    job_id = submission["job_id"]
    polled = enterprise_client.post(
        f"/stations/{station_id}/cloud/jobs/{job_id}/poll",
        headers=HEADERS,
    )
    assert polled.status_code == 200, polled.text
    status = polled.json()["status"]
    assert status["status"] == "failed"
    assert status["message"]
    assert "Missing Slurm" not in status["message"] or submission["message"] in status["message"]
    assert submission["message"] in status["message"]
    listed = enterprise_client.get(f"/stations/{station_id}/cloud/jobs", headers=HEADERS)
    job = listed.json()["jobs"][0]
    assert job["status"] == "failed"
    assert job["poll_status"]["status"] == "failed"


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_worker_counts_as_running_until_its_thread_has_started(client, monkeypatch) -> None:
    """KNOWN-PROBLEMS #26: a status/cancel poll between registration and
    Thread.start() must still see the batch as running, or it de-registers it."""
    import threading

    import pandas as pd

    from docking_pro.api import batch_routes

    station_id = _make_station(client, "Start Race")
    _arm_receptor(client, station_id)
    monkeypatch.setattr(
        "docking_pro.api.batch_routes.run_batch_queue",
        lambda *_a, **_k: pd.DataFrame([{"ligand_id": "a", "status": "success"}]),
    )
    seen: list[bool] = []
    real_start = threading.Thread.start

    def spying_start(self):
        worker = batch_routes._batch_workers.get(station_id)
        if worker is not None:
            seen.append(worker.running)
        return real_start(self)

    monkeypatch.setattr(threading.Thread, "start", spying_start)
    res = client.post(
        f"/stations/{station_id}/batch/start",
        json={
            "receptor_name": "T1",
            "ligands": {"a": "CCO"},
            "cloud": False,
            "cloud_backend": "local",
            "skip_pre_dock_filter": True,
            "enable_plip": False,
        },
        headers=HEADERS,
    )
    assert res.status_code == 200, res.text
    assert seen == [True]
    _wait_batch_done(client, station_id)

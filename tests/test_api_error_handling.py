"""API error handling: what failures tell callers, and what they do to the worker.

Review 02#7 (a store write error ended the worker thread), 02#9 (the results
``warning`` skipped N-009 redaction) and 02#10 (503 details held server paths).
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

# api/job_store.py imports fcntl at module level.
pytestmark = pytest.mark.skipif(importlib.util.find_spec("fcntl") is None, reason="api.server needs fcntl (POSIX)")


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_API_REDACT_JOBS", raising=False)
    from docking_pro.api import server as api_server
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    api_server._reset_job_runtime()
    yield api_server
    api_server._reset_job_runtime()
    get_project_root.cache_clear()
    clear_paths_cache()


@pytest.mark.parametrize("shutting_down", [False, True])
def test_worker_outlives_an_unwritable_job_store(server, tmp_path, monkeypatch, shutting_down) -> None:
    def unwritable(*_args, **_kwargs):
        raise server.JobStoreWriteError("The job store could not be written (disk full).")

    def boom(*_args, **_kwargs):
        raise RuntimeError("worker exploded")

    monkeypatch.setattr(server, "upsert_job", unwritable)
    monkeypatch.setattr(server, "_execute_job", boom)
    monkeypatch.setattr(server, "_job_queue", server._FairJobQueue())
    monkeypatch.setattr(server, "_api_shutdown_requested", shutting_down)

    configs = []
    for job_id in ("job_1", "job_2"):
        config = tmp_path / f"{job_id}.yaml"
        config.write_text("project_name: test\n", encoding="utf-8")
        configs.append(config)
        server._jobs[job_id] = {"job_id": job_id, "status": "queued"}
        server._job_queue.put((job_id, str(config), SimpleNamespace(), None), None)
    server._job_queue.request_shutdown()

    server._worker_loop()

    assert [server._jobs[job_id]["status"] for job_id in ("job_1", "job_2")] == ["failed", "failed"]
    assert not any(config.exists() for config in configs)


def _completed_with_errors(server, tmp_path, error: str) -> str:
    finished = datetime.now(timezone.utc) - timedelta(hours=1)
    server._jobs["job_w"] = {
        "job_id": "job_w",
        "status": "completed_with_errors",
        "run_id": "run_w",
        "error": error,
        "completed_at": finished.isoformat(),
        "submitted_api_key": "secret-key",
        "request": {"ligands": {"lig1": "c1ccccc1O"}},
    }
    summary = tmp_path / "runs" / "run_w" / "docking_summary_report.txt"
    summary.parent.mkdir(parents=True)
    summary.write_text("summary", encoding="utf-8")
    return "job_w"


@pytest.mark.parametrize("redact", ["1", "0"])
def test_results_warning_follows_error_redaction(server, tmp_path, monkeypatch, redact) -> None:
    monkeypatch.setenv("DOCKING_PRO_API_REDACT_JOBS", redact)
    error = "Ligand c1ccccc1O failed: /srv/docking/workspaces/St1/lig1.pdbqt missing"
    job_id = _completed_with_errors(server, tmp_path, error)
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})

    warning = client.get(f"/jobs/{job_id}/results").json()["warning"]

    if redact == "1":
        assert "c1ccccc1O" not in warning
        assert "/srv/docking" not in warning
        assert warning == client.get(f"/jobs/{job_id}").json()["error"]
    else:
        assert warning == error


def _store_errors(server):
    from docking_pro.compliance.pack.retention_policy import LegalHoldStoreError
    from docking_pro.compliance.retention import LegalHoldCheckError

    return (
        server.CorruptJobStoreError,
        server.JobStoreWriteError,
        LegalHoldStoreError,
        LegalHoldCheckError,
    )


@pytest.mark.parametrize("redact", ["1", "0"])
def test_store_failures_keep_server_paths_in_the_log(server, monkeypatch, caplog, redact) -> None:
    monkeypatch.setenv("DOCKING_PRO_API_REDACT_JOBS", redact)
    app = server.create_app()
    path = "/srv/docking/workspaces/St1/.api_jobs.json"
    for error_type in _store_errors(server):
        caplog.clear()
        with caplog.at_level(logging.ERROR, logger=server.logger.name):
            response = asyncio.run(app.exception_handlers[error_type](None, error_type(f"{path}: denied")))

        detail = json.loads(response.body)["detail"]
        assert response.status_code == 503
        assert (path in detail) is (redact == "0"), error_type.__name__
        assert path in caplog.text, error_type.__name__

"""Tests for async REST API server."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def api_client(monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    from docking_pro.api import server

    server._reset_job_runtime()
    return TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})


@pytest.fixture
def api_client_with_key(monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    from docking_pro.api import server

    server._reset_job_runtime()
    return TestClient(server.create_app())


@pytest.fixture(autouse=True)
def _reset_path_caches_after_api_tests():
    yield
    try:
        from docking_pro.paths import clear_paths_cache, get_project_root

        get_project_root.cache_clear()
        clear_paths_cache()
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _mock_job_validation(request):
    """POST /jobs validates by default; skip real dry-run in non-validation tests."""
    if request.node.name == "test_submit_job_validates_by_default":
        yield
        return
    from docking_pro.pipeline.dry_run import DryRunResult

    with patch(
        "docking_pro.api.server.validate_pipeline_config",
        return_value=DryRunResult(messages=["ok"]),
    ):
        yield


def test_health_endpoint(api_client) -> None:
    response = api_client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "tier" not in body


def test_health_endpoint_shows_tier_when_configured(api_client, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_HEALTH_SHOW_TIER", "1")
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["tier"] == "pro"


def test_submit_job_requires_auth_when_api_key_set(api_client_with_key) -> None:
    response = api_client_with_key.post(
        "/jobs",
        json={
            "ligands": {"aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"},
            "receptor_name": "VKORC1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
    )
    assert response.status_code == 401


@patch("docking_pro.api.server._execute_job")
def test_submit_job_with_valid_api_key(mock_run, api_client_with_key) -> None:
    response = api_client_with_key.post(
        "/jobs",
        headers={"X-API-Key": "secret-key"},
        json={
            "ligands": {"aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"},
            "receptor_name": "VKORC1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
    )
    assert response.status_code == 200
    assert response.json()["status"] == "queued"
    mock_run.assert_called_once()


@patch("docking_pro.api.server._execute_job")
def test_submit_job_persists_api_key_hash_only(mock_run, api_client_with_key, tmp_path, monkeypatch) -> None:
    """N-001: job store must contain SHA-256 of the key, never plaintext."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.api import server
    from docking_pro.api.job_store import get_job
    from docking_pro.db.workspace_db import hash_user_api_key
    from docking_pro.paths import clear_paths_cache, get_project_root

    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")

    get_project_root.cache_clear()
    clear_paths_cache()
    server._reset_job_runtime()
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})

    response = client.post(
        "/jobs",
        json={
            "ligands": {"aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"},
            "receptor_name": "VKORC1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
    )
    assert response.status_code == 200
    job_id = response.json()["job_id"]
    expected_hash = hash_user_api_key("secret-key")

    stored = get_job(job_id)
    assert stored is not None
    assert stored["submitted_api_key"] == expected_hash
    assert "secret-key" not in json.dumps(stored)

    store_files = list((tmp_path / "workspaces").rglob(".api_jobs.json"))
    assert store_files
    raw = "\n".join(path.read_text(encoding="utf-8") for path in store_files)
    assert "secret-key" not in raw
    assert expected_hash in raw

    # Ownership still works with the plaintext key presented at request time.
    status = client.get(f"/jobs/{job_id}")
    assert status.status_code == 200
    assert "submitted_api_key" not in status.json()


def test_submit_job_academic_tier_forbidden(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    # React UI mode intentionally allows Academic job routes for the SPA;
    # Streamlit rollback still gates REST-style job API behind Pro.
    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app())
    response = client.post(
        "/jobs",
        json={
            "ligands": {"aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"},
            "receptor_name": "VKORC1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
    )
    assert response.status_code == 403


@patch("docking_pro.api.server._execute_job")
def test_submit_job_returns_queued(mock_run, api_client) -> None:
    response = api_client.post(
        "/jobs",
        json={
            "ligands": {"aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"},
            "receptor_name": "VKORC1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "queued"
    assert body["job_id"]
    assert len(body["job_id"]) == 36


def test_job_poll_lifecycle(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()
    server._reset_job_runtime()
    job_id = "job123456789"
    # Relative: a fixed date ages past the job TTL.
    finished = datetime.now(timezone.utc) - timedelta(hours=1)
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "run_id": "run_20260101_120000",
        "error": None,
        "created_at": (finished - timedelta(minutes=1)).isoformat(),
        "completed_at": finished.isoformat(),
        "submitted_api_key": "secret-key",
    }
    summary = rel("runs", "run_20260101_120000", "docking_summary_report.txt")
    summary.parent.mkdir(parents=True, exist_ok=True)
    summary.write_text("summary", encoding="utf-8")
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})
    status = client.get(f"/jobs/{job_id}").json()
    assert status["status"] == "completed"
    assert status["run_id"] == "run_20260101_120000"
    results = client.get(f"/jobs/{job_id}/results")
    assert results.status_code == 200
    assert results.json()["run_id"] == "run_20260101_120000"


@patch("docking_pro.api.server.run_pipeline")
def test_api_job_uses_station_workspace(mock_pipeline, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station
    from docking_pro.workspace.manager import create_station, delete_station

    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")

    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("ApiJobStation")
    set_active_station(station_id)

    captured: dict[str, str | None] = {}

    def fake_pipeline(**kwargs) -> dict:
        from docking_pro.paths import get_active_station

        captured["station"] = get_active_station()
        outcome = kwargs.get("outcome")
        if outcome is not None:
            outcome.update({"run_id": "run_api_test", "status": "completed", "error": None})
        return {}

    mock_pipeline.side_effect = fake_pipeline

    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})
    response = client.post(
        "/jobs",
        json={
            "ligands": {"lig1": "CCO"},
            "receptor_name": "T1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
            "station_id": station_id,
            "enable_plip": False,
        },
    )
    assert response.status_code == 200
    job_id = response.json()["job_id"]
    status = client.get(f"/jobs/{job_id}").json()
    assert status["status"] == "completed"
    assert captured["station"] == station_id

    set_active_station(None)
    delete_station(station_id)
    get_project_root.cache_clear()
    clear_paths_cache()


@patch("docking_pro.api.server._execute_job")
def test_sequential_api_jobs_get_distinct_job_ids(mock_execute, api_client) -> None:
    response_a = api_client.post(
        "/jobs",
        json={
            "ligands": {"a": "CCO"},
            "receptor_name": "T1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
    )
    response_b = api_client.post(
        "/jobs",
        json={
            "ligands": {"b": "CCN"},
            "receptor_name": "T1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
    )
    assert response_a.json()["job_id"] != response_b.json()["job_id"]
    assert len(response_a.json()["job_id"]) == 36
    assert len(response_b.json()["job_id"]) == 36
    assert mock_execute.call_count == 2


@patch("docking_pro.api.server.run_pipeline")
def test_api_job_failed_status_from_outcome(mock_pipeline, api_client) -> None:
    def fake_pipeline(**kwargs):
        outcome = kwargs.get("outcome")
        if outcome is not None:
            outcome.update({"run_id": "run_fail", "status": "failed", "error": "missing PDB"})
        raise RuntimeError("missing PDB")

    mock_pipeline.side_effect = fake_pipeline

    response = api_client.post(
        "/jobs",
        json={
            "ligands": {"a": "CCO"},
            "receptor_name": "T1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
    )
    job_id = response.json()["job_id"]
    status = api_client.get(f"/jobs/{job_id}").json()
    assert status["status"] == "failed"
    assert status["run_id"] == "run_fail"
    assert "missing PDB" in (status.get("error") or "")


@patch("docking_pro.api.server.run_pipeline")
def test_api_job_completed_with_errors(mock_pipeline, api_client) -> None:
    def fake_pipeline(**kwargs):
        outcome = kwargs.get("outcome")
        if outcome is not None:
            outcome.update(
                {
                    "run_id": "run_partial",
                    "status": "completed_with_errors",
                    "error": "Target VKORC1 failed",
                }
            )
        return {}

    mock_pipeline.side_effect = fake_pipeline

    response = api_client.post(
        "/jobs",
        json={
            "ligands": {"a": "CCO"},
            "receptor_name": "T1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
    )
    job_id = response.json()["job_id"]
    status = api_client.get(f"/jobs/{job_id}").json()
    assert status["status"] == "completed_with_errors"
    assert status["pipeline_status"] == "completed_with_errors"


def test_submit_job_rejects_unknown_station(api_client) -> None:
    response = api_client.post(
        "/jobs",
        json={
            "ligands": {"a": "CCO"},
            "receptor_name": "T1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
            "station_id": "nonexistent_station_xyz",
        },
    )
    assert response.status_code == 400


@patch("docking_pro.api.server.run_pipeline")
def test_api_station_not_leaked_between_jobs(mock_pipeline, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    from docking_pro.paths import clear_paths_cache, get_active_station, get_project_root
    from docking_pro.workspace.manager import create_station, delete_station

    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")

    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("LeakTestStation")

    stations_seen: list[str | None] = []

    def fake_pipeline(**kwargs):
        from docking_pro.paths import get_active_station

        stations_seen.append(get_active_station())
        outcome = kwargs.get("outcome")
        if outcome is not None:
            outcome.update({"run_id": "run_x", "status": "completed", "error": None})
        return {}

    mock_pipeline.side_effect = fake_pipeline

    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})

    client.post(
        "/jobs",
        json={
            "ligands": {"a": "CCO"},
            "receptor_name": "T1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
            "station_id": station_id,
        },
    )
    client.post(
        "/jobs",
        json={
            "ligands": {"b": "CCN"},
            "receptor_name": "T1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
    )

    assert stations_seen == [station_id, None]
    assert get_active_station() is None

    delete_station(station_id)
    get_project_root.cache_clear()
    clear_paths_cache()


def test_get_job_requires_auth_when_api_key_set(api_client_with_key) -> None:
    response = api_client_with_key.get("/jobs/anyjob")
    assert response.status_code == 401


def test_get_job_results_409_while_running(api_client) -> None:
    from docking_pro.api import server

    job_id = "running01"
    server._jobs[job_id] = {"job_id": job_id, "status": "running", "submitted_api_key": "secret-key"}
    response = api_client.get(f"/jobs/{job_id}/results")
    assert response.status_code == 409


def test_get_job_results_404_missing_summary(api_client, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    job_id = "done_no_summary"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "run_id": "run_x",
        "submitted_api_key": "secret-key",
    }
    response = api_client.get(f"/jobs/{job_id}/results")
    assert response.status_code == 404


def test_job_events_sse_stream(api_client) -> None:
    from docking_pro.api import server

    job_id = "sse_job01"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "run_id": "run_sse",
        "pipeline_status": "completed",
        "submitted_api_key": "secret-key",
    }
    response = api_client.get(f"/jobs/{job_id}/events")
    assert response.status_code == 200
    assert "completed" in response.text


@patch("docking_pro.api.server._execute_job")
def test_async_worker_enqueues_job(mock_execute, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_API_SYNC", raising=False)
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")

    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    server._reset_job_runtime()

    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})
    response = client.post(
        "/jobs",
        json={
            "ligands": {"a": "CCO"},
            "receptor_name": "T1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
    )
    assert response.status_code == 200
    job_id = response.json()["job_id"]
    import time

    deadline = time.time() + 5
    while time.time() < deadline and mock_execute.call_count == 0:
        time.sleep(0.1)
    assert mock_execute.call_count == 1
    assert mock_execute.call_args[0][0] == job_id


def test_create_app_emits_no_userwarning(monkeypatch) -> None:
    """P8-07 regression: `DockJobRequestModel` used to declare a field named
    `validate`, which shadows Pydantic v2's `BaseModel.validate()` classmethod
    and emitted a `UserWarning` on every model/app creation. The field was
    renamed to `run_validation` (with `validate` kept only as an input alias
    for backward compatibility), so app creation must be warning-free."""
    import warnings

    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    from docking_pro.api import server

    server._reset_job_runtime()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        server.create_app()
    shadow_warnings = [w for w in caught if issubclass(w.category, UserWarning) and "shadows" in str(w.message)]
    assert not shadow_warnings, [str(w.message) for w in shadow_warnings]


def test_validate_alias_still_accepted_for_backward_compatibility(api_client) -> None:
    """The legacy `validate` field name must still work as an input alias for
    `run_validation` so existing integrations aren't broken by the rename."""
    from docking_pro.api import server

    payload = server.DockJobRequestModel.model_validate(
        {
            "ligands": {"a": "CCO"},
            "receptor_name": "T1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
            "validate": False,
        }
    )
    assert payload.run_validation is False


def test_pro_api_blocks_without_secret_by_default(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.delenv("DOCKING_PRO_API_REQUIRE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_API_KEY", raising=False)
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app())
    response = client.post(
        "/jobs",
        json={
            "ligands": {"a": "CCO"},
            "receptor_name": "T1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
    )
    assert response.status_code == 503


@patch("docking_pro.api.server._execute_job")
def test_submit_job_validates_by_default(mock_run, api_client) -> None:
    with patch("docking_pro.api.server.validate_pipeline_config") as mock_validate:
        from docking_pro.pipeline.dry_run import DryRunResult

        mock_validate.return_value = DryRunResult(errors=["bad config"])
        response = api_client.post(
            "/jobs",
            json={
                "ligands": {"a": "CCO"},
                "receptor_name": "T1",
                "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
            },
        )
        assert response.status_code == 400
        mock_run.assert_not_called()


@patch("docking_pro.api.server._execute_job")
def test_get_job_screening_results(mock_execute, api_client, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()
    pose_dir = rel("results", "docked_poses", "TargetA")
    pose_dir.mkdir(parents=True)
    import pandas as pd

    pd.DataFrame(
        [{"ligand_name": "aspirin", "best_affinity": -7.0, "run_id": "run_x"}]
    ).to_csv(pose_dir / "TargetA_screening_results.csv", index=False)

    job_id = "screen01"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "run_id": "run_x",
        "submitted_api_key": "secret-key",
    }
    response = api_client.get(f"/jobs/{job_id}/results/screening")
    assert response.status_code == 200
    body = response.json()
    assert body["row_count"] == 1
    assert body["screening_results"][0]["ligand_name"] == "aspirin"


@patch("docking_pro.api.server._execute_job")
def test_screening_results_fail_closed_without_run_id_column(
    mock_execute, api_client, tmp_path, monkeypatch
) -> None:
    """N-003: job has run_id but legacy CSV lacks the column — never leak other runs."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()
    pose_dir = rel("results", "docked_poses", "TargetA")
    pose_dir.mkdir(parents=True)
    import pandas as pd

    pd.DataFrame(
        [
            {"ligand_name": "other_run_lig", "best_affinity": -9.0},
            {"ligand_name": "peer_lig", "best_affinity": -8.0},
        ]
    ).to_csv(pose_dir / "TargetA_screening_results.csv", index=False)

    job_id = "screen-legacy"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "run_id": "run_mine",
        "submitted_api_key": "secret-key",
    }
    response = api_client.get(f"/jobs/{job_id}/results/screening")
    assert response.status_code == 200
    body = response.json()
    assert body["row_count"] == 0
    assert body["screening_results"] == []


def test_screening_results_redacted_when_env_set(api_client, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_API_REDACT_JOBS", "1")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()
    pose_dir = rel("results", "docked_poses", "TargetA")
    pose_dir.mkdir(parents=True)
    import pandas as pd

    pd.DataFrame(
        [{"ligand_name": "aspirin", "smiles": "CCO", "best_affinity": -7.0, "run_id": "run_x"}]
    ).to_csv(pose_dir / "TargetA_screening_results.csv", index=False)

    job_id = "screen_redact"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "run_id": "run_x",
        "submitted_api_key": "secret-key",
    }
    response = api_client.get(f"/jobs/{job_id}/results/screening")
    assert response.status_code == 200
    row = response.json()["screening_results"][0]
    assert row["smiles"] == "[redacted]"
    assert row["ligand_name"] == "aspirin"


def test_job_results_summary_redacts_smiles_when_env_set(api_client, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_API_REDACT_JOBS", "1")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()
    run_dir = rel("runs", "run_summary")
    run_dir.mkdir(parents=True)
    (run_dir / "docking_summary_report.txt").write_text(
        "Best binder: aspirin\nSMILES = CCO\nAlso saw CC(=O)Oc1ccccc1C(=O)O\n",
        encoding="utf-8",
    )

    job_id = "summary_redact"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "run_id": "run_summary",
        "submitted_api_key": "secret-key",
        "request": {
            "ligands": {"aspirin": "CC(=O)Oc1ccccc1C(=O)O"},
            "receptor_name": "T1",
        },
    }
    response = api_client.get(f"/jobs/{job_id}/results")
    assert response.status_code == 200
    report = response.json()["summary_report"]
    assert "CC(=O)Oc1ccccc1C(=O)O" not in report
    assert "SMILES = [redacted]" in report
    assert "aspirin" in report


def test_graceful_shutdown_requests_cancel(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    from docking_pro.api import server
    from docking_pro.pipeline.cancel import clear_cancel, is_cancelled

    clear_cancel()
    server._reset_job_runtime()
    job_id = "shutdown_inflight"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "running",
        "submitted_api_key": "secret-key",
    }
    server._initiate_graceful_shutdown()
    assert is_cancelled()
    assert server._jobs[job_id]["status"] == "failed"
    assert "shutting down" in server._jobs[job_id]["error"]
    clear_cancel()
    server._reset_job_runtime()


def test_execute_job_keeps_failed_status_after_shutdown_race(monkeypatch) -> None:
    """If shutdown marks a job failed while run_pipeline is finishing, keep failed."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    import tempfile
    from pathlib import Path

    from docking_pro.api import server
    from docking_pro.pipeline.cancel import clear_cancel

    clear_cancel()
    server._reset_job_runtime()
    job_id = "shutdown_race"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "running",
        "submitted_api_key": "secret-key",
    }
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
        handle.write("project_name: t\n")
        temp_config = handle.name

    def _complete(**kwargs):
        # Mimic SIGTERM arriving while the pipeline is still returning.
        server._api_shutdown_requested = True
        kwargs["outcome"].update({"status": "completed", "run_id": "run_x"})
        return {}

    with patch("docking_pro.api.server.run_pipeline", side_effect=_complete):
        server._execute_job(job_id, temp_config, server.PipelineRunOptions(), None)

    assert server._jobs[job_id]["status"] == "failed"
    assert "shutting down" in server._jobs[job_id]["error"]
    Path(temp_config).unlink(missing_ok=True)
    clear_cancel()
    server._reset_job_runtime()


def test_execute_job_maps_pipeline_cancelled_to_cancelled(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    import tempfile
    from pathlib import Path

    from docking_pro.api import server
    from docking_pro.pipeline.cancel import PipelineCancelledError, clear_cancel

    clear_cancel()
    server._reset_job_runtime()
    job_id = "cancel_job"
    server._jobs[job_id] = {"job_id": job_id, "status": "queued", "submitted_api_key": "secret-key"}
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
        handle.write("project_name: t\n")
        temp_config = handle.name
    with patch(
        "docking_pro.api.server.run_pipeline",
        side_effect=PipelineCancelledError("cancelled"),
    ):
        server._execute_job(job_id, temp_config, server.PipelineRunOptions(), None)
    assert server._jobs[job_id]["status"] == "cancelled"
    assert "Cancelled by user" in server._jobs[job_id]["error"]
    Path(temp_config).unlink(missing_ok=True)
    clear_cancel()
    server._reset_job_runtime()


def test_cancel_queued_job_removes_and_marks_cancelled(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    import tempfile
    from pathlib import Path

    from docking_pro.api import server

    server._reset_job_runtime()
    job_id = "queued_cancel"
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
        handle.write("project_name: t\n")
        temp_config = handle.name
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "queued",
        "submitted_api_key": "secret-key",
    }
    server._job_queue.put(
        (job_id, temp_config, server.PipelineRunOptions(), None),
        None,
    )

    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})
    response = client.post(f"/jobs/{job_id}/cancel")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "cancelled"
    assert body["cancelled"] is True
    assert body["was_queued"] is True
    assert server._jobs[job_id]["status"] == "cancelled"
    assert server._job_queue.cancel_queued(job_id) is None
    Path(temp_config).unlink(missing_ok=True)
    server._reset_job_runtime()


def test_cancel_dequeued_queued_job_sets_cancel_requested(monkeypatch) -> None:
    """When status is still queued but the item was already dequeued, fall through."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")

    from docking_pro.api import server
    from docking_pro.pipeline.cancel import clear_cancel

    clear_cancel()
    server._reset_job_runtime()
    job_id = "dequeued_race"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "queued",
        "submitted_api_key": "secret-key",
    }
    # Simulate worker already holding the job (not in queue).
    server._current_job_id = job_id

    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})
    with patch("docking_pro.api.server.request_job_cancel") as mock_cancel:
        response = client.post(f"/jobs/{job_id}/cancel")
        # Only this job's cancel scope, never the process-wide flag (02#4).
        mock_cancel.assert_called_once_with(job_id)
    assert response.status_code == 200
    body = response.json()
    assert body["cancelled"] is True
    assert body["cancel_requested"] is True
    assert server._jobs[job_id].get("cancel_requested") is True
    assert server._jobs[job_id]["status"] == "queued"
    clear_cancel()
    server._reset_job_runtime()


def test_execute_job_skips_pipeline_when_cancel_requested(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    import tempfile
    from pathlib import Path

    from docking_pro.api import server
    from docking_pro.pipeline.cancel import clear_cancel

    clear_cancel()
    server._reset_job_runtime()
    job_id = "preempt_cancel"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "queued",
        "cancel_requested": True,
        "submitted_api_key": "secret-key",
    }
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
        handle.write("project_name: t\n")
        temp_config = handle.name
    with patch("docking_pro.api.server.run_pipeline") as mock_run:
        server._execute_job(job_id, temp_config, server.PipelineRunOptions(), None)
        mock_run.assert_not_called()
    assert server._jobs[job_id]["status"] == "cancelled"
    Path(temp_config).unlink(missing_ok=True)
    clear_cancel()
    server._reset_job_runtime()


@patch("docking_pro.api.server._execute_job")
def test_api_recovery_no_duplicate_run(mock_execute, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_API_SYNC", raising=False)

    from docking_pro.api import server
    from docking_pro.api.job_store import upsert_job
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()
    server._reset_job_runtime()

    run_id = "run_recover_live"
    run_dir = rel("runs", run_id)
    run_dir.mkdir(parents=True)
    manifest = {
        "run_id": run_id,
        "status": "in_progress",
        "started_at": "2026-01-01T00:00:00+00:00",
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    job_id = "recover-live-job"
    job = {
        "job_id": job_id,
        "status": "running",
        "checkpoint_run_id": run_id,
        "run_id": run_id,
        "submitted_api_key": "secret-key",
        "request": {
            "ligands": {"a": "CCO"},
            "receptor_name": "T1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
        "created_at": "2026-01-01T00:00:00+00:00",
    }
    server._jobs[job_id] = job
    upsert_job(job_id, job)

    server.create_app(recover_jobs=True)
    assert mock_execute.call_count == 0
    recovered = server._jobs[job_id]
    assert recovered["status"] == "failed"
    assert "interrupted" in (recovered.get("error") or "").lower()


def test_get_job_screening_results_requires_pro_tier(monkeypatch, tmp_path) -> None:
    """Batch 14: a tier downgrade after job submission must not leave the
    screening-results endpoint reachable on Academic (only /jobs was gated)."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    server._reset_job_runtime()

    client = TestClient(server.create_app())

    job_id = "screen_academic"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "run_id": "run_x",
        "submitted_api_key": None,
    }
    response = client.get(f"/jobs/{job_id}/results/screening")
    assert response.status_code == 403


def test_job_access_is_bound_to_submitting_api_key(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    from docking_pro.api import server

    server._reset_job_runtime()
    job_id = "owner_bound_job"
    server._jobs[job_id] = {"job_id": job_id, "status": "completed", "submitted_api_key": "owner-key"}
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})

    response = client.get(f"/jobs/{job_id}")
    assert response.status_code == 404


def test_job_access_anonymous_owner_not_readable_by_other_key(monkeypatch) -> None:
    """H-07 regression: a job submitted with no X-API-Key (empty owner) must not
    be readable by a caller presenting a *different* key. Previously an empty
    owner bypassed the ownership check entirely, leaking anonymously submitted
    jobs to any keyed caller."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    # Keyless ownership checks need Streamlit Academic (no shared env key) while
    # still enabling REST_API for job routes.
    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    monkeypatch.delenv("DOCKING_PRO_API_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_API_REQUIRE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    from docking_pro.api import server
    from docking_pro.licensing.tier_manager import Feature, ProductTier

    class _FakeTierManager:
        tier = ProductTier.ACADEMIC

        def is_feature_enabled(self, feature) -> bool:
            return feature == Feature.REST_API

    monkeypatch.setattr(server, "get_tier_manager", lambda: _FakeTierManager())
    server._reset_job_runtime()
    job_id = "anon_job"
    server._jobs[job_id] = {"job_id": job_id, "status": "completed", "submitted_api_key": ""}

    other_client = TestClient(server.create_app(), headers={"X-API-Key": "someone-elses-key"})
    response = other_client.get(f"/jobs/{job_id}")
    assert response.status_code == 404

    anon_client = TestClient(server.create_app())
    response = anon_client.get(f"/jobs/{job_id}")
    assert response.status_code == 200


@patch("docking_pro.api.server._execute_job")
def test_key_a_cannot_read_job_submitted_by_key_b(mock_execute, monkeypatch) -> None:
    """P8-04 regression: end-to-end through the real POST /jobs submission flow.

    Caller "key-a" submits a job; caller "key-b" must not be able to fetch its
    status, results, screening results, or SSE events — each must 404 rather
    than leak existence/data (IDOR)."""
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    # Ownership hashing without a shared env key needs keyless Academic Streamlit mode.
    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    monkeypatch.delenv("DOCKING_PRO_API_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_API_REQUIRE_KEY", raising=False)
    from docking_pro.api import server
    from docking_pro.licensing.tier_manager import Feature, ProductTier

    class _FakeTierManager:
        tier = ProductTier.ACADEMIC

        def is_feature_enabled(self, feature) -> bool:
            return feature == Feature.REST_API

        def is_enterprise_accessible(self) -> bool:
            return False

    monkeypatch.setattr(server, "get_tier_manager", lambda: _FakeTierManager())
    # auth.py imports get_tier_manager itself; without this the real tier from
    # DOCKING_PRO_TIER (pro/enterprise in CI) makes the API demand a key -> 503.
    from docking_pro.api import auth as api_auth

    monkeypatch.setattr(api_auth, "get_tier_manager", lambda: _FakeTierManager())
    server._reset_job_runtime()

    client_a = TestClient(server.create_app(), headers={"X-API-Key": "key-a"})
    client_b = TestClient(server.create_app(), headers={"X-API-Key": "key-b"})

    submit = client_a.post(
        "/jobs",
        json={
            "ligands": {"a": "CCO"},
            "receptor_name": "T1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
    )
    assert submit.status_code == 200
    job_id = submit.json()["job_id"]

    # key-b must not be able to see key-a's job via any read endpoint.
    assert client_b.get(f"/jobs/{job_id}").status_code == 404
    assert client_b.get(f"/jobs/{job_id}/results").status_code == 404
    assert client_b.get(f"/jobs/{job_id}/results/screening").status_code == 404

    # key-a (the actual owner) can still see its own job.
    assert client_a.get(f"/jobs/{job_id}").status_code == 200


def test_post_jobs_rate_limit_per_identity(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    monkeypatch.setenv("DOCKING_PRO_API_RATE_LIMIT_POST_JOBS", "1")
    monkeypatch.setenv("DOCKING_PRO_API_RATE_LIMIT_WINDOW_SECONDS", "60")
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})
    payload = {
        "ligands": {"a": "CCO"},
        "receptor_name": "T1",
        "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
    }
    first = client.post("/jobs", json=payload)
    second = client.post("/jobs", json=payload)
    assert first.status_code == 200
    assert second.status_code == 429


def test_sse_rate_limit_per_identity(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    monkeypatch.setenv("DOCKING_PRO_API_RATE_LIMIT_SSE", "1")
    monkeypatch.setenv("DOCKING_PRO_API_RATE_LIMIT_WINDOW_SECONDS", "60")
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})
    job_id = "sse_limit_job"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "run_id": "run_sse",
        "pipeline_status": "completed",
        "submitted_api_key": "secret-key",
    }
    first = client.get(f"/jobs/{job_id}/events")
    second = client.get(f"/jobs/{job_id}/events")
    assert first.status_code == 200
    assert second.status_code == 429



def test_job_error_redacted_when_env_set(api_client, monkeypatch) -> None:
    """N-009: job GET must scrub SMILES/paths from error when redaction is on."""
    monkeypatch.setenv("DOCKING_PRO_API_REDACT_JOBS", "1")
    from docking_pro.api import server

    job_id = "error_redact"
    smiles = "CC(=O)Oc1ccccc1C(=O)O"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "failed",
        "run_id": "run_err",
        "submitted_api_key": "secret-key",
        "error": f"Docking failed for SMILES = {smiles} at /tmp/workspace/ligands/aspirin.pdbqt",
        "request": {"ligands": {"aspirin": smiles}, "receptor_name": "T1"},
    }
    response = api_client.get(f"/jobs/{job_id}")
    assert response.status_code == 200
    body = response.json()
    assert smiles not in body["error"]
    assert "/tmp/workspace" not in body["error"]
    assert "[redacted]" in body["error"] or "[REDACTED]" in body["error"]


def test_sse_error_redacted_when_env_set(monkeypatch) -> None:
    """N-009: SSE events must scrub error fields when API redaction is on."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    monkeypatch.setenv("DOCKING_PRO_API_REDACT_JOBS", "1")
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})
    job_id = "sse_error_redact"
    smiles = "CCO"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "failed",
        "run_id": "run_sse_err",
        "pipeline_status": "failed",
        "submitted_api_key": "secret-key",
        "error": f"Failed ligand SMILES = {smiles} path=/home/user/data/lig.sdf",
        "request": {"ligands": {"ethanol": smiles}},
    }
    response = client.get(f"/jobs/{job_id}/events")
    assert response.status_code == 200
    assert smiles not in response.text
    assert "/home/user" not in response.text


def test_post_jobs_dry_run_rate_limit(monkeypatch) -> None:
    """N-012: /jobs/dry-run must share the same rate-limit pattern as submit."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    monkeypatch.setenv("DOCKING_PRO_API_RATE_LIMIT_DRY_RUN", "1")
    monkeypatch.setenv("DOCKING_PRO_API_RATE_LIMIT_WINDOW_SECONDS", "60")
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})
    payload = {
        "ligands": {"a": "CCO"},
        "receptor_name": "T1",
        "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
    }
    first = client.post("/jobs/dry-run", json=payload)
    second = client.post("/jobs/dry-run", json=payload)
    assert first.status_code == 200
    assert second.status_code == 429


def test_job_read_endpoints_require_rest_api_feature(monkeypatch) -> None:
    """NEW-001: GET status/results/events must re-check Feature.REST_API."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_API_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_API_REQUIRE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    from docking_pro.api import server
    from docking_pro.licensing.tier_manager import Feature, ProductTier

    class _NoRestApi:
        tier = ProductTier.ACADEMIC

        def is_feature_enabled(self, feature) -> bool:
            return feature != Feature.REST_API

    monkeypatch.setattr(server, "get_tier_manager", lambda: _NoRestApi())
    server._reset_job_runtime()
    job_id = "no_rest_job"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "run_id": "run_x",
        "submitted_api_key": "",
    }
    client = TestClient(server.create_app())
    assert client.get(f"/jobs/{job_id}").status_code == 403
    assert client.get(f"/jobs/{job_id}/results").status_code == 403
    assert client.get(f"/jobs/{job_id}/events").status_code == 403
    assert client.get(f"/jobs/{job_id}/results/screening").status_code == 403


def test_get_job_results_404_when_only_station_summary_exists(api_client, tmp_path, monkeypatch) -> None:
    """NEW-002: run-scoped jobs must not fall back to station-wide summary."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()
    station_summary = rel("results", "docking_summary_report.txt")
    station_summary.parent.mkdir(parents=True, exist_ok=True)
    station_summary.write_text("STATION WIDE", encoding="utf-8")
    job_id = "wrong_summary"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "run_id": "run_missing_summary",
        "submitted_api_key": "secret-key",
    }
    response = api_client.get(f"/jobs/{job_id}/results")
    assert response.status_code == 404


def test_screening_results_pagination(api_client, tmp_path, monkeypatch) -> None:
    """NEW-006: limit/offset page screening rows."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()
    target_dir = rel("results", "docked_poses", "T1")
    target_dir.mkdir(parents=True, exist_ok=True)
    import pandas as pd

    df = pd.DataFrame(
        {
            "ligand_name": [f"lig{i}" for i in range(5)],
            "best_affinity": [-1.0 * i for i in range(5)],
            "run_id": ["run_page"] * 5,
        }
    )
    df.to_csv(target_dir / "T1_screening_results.csv", index=False)
    job_id = "page_job"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "run_id": "run_page",
        "submitted_api_key": "secret-key",
    }
    response = api_client.get(f"/jobs/{job_id}/results/screening?limit=2&offset=1")
    assert response.status_code == 200
    body = response.json()
    assert body["total_count"] == 5
    assert body["row_count"] == 2
    assert body["limit"] == 2
    assert body["offset"] == 1
    assert len(body["screening_results"]) == 2


# --- 13#2 / 13#6: the routes a stale browser session keeps polling ------------------
#
# Both findings record the SAME unproven step: 13#2 says "whether B's key can read A's
# job depends on the server's job ownership check (not verified)", and 13#6 says "actual
# data exposure depends on what B may read server-side". The answer is that the server
# does check, on every job route, and fails closed - but only three of those routes had a
# test pinning it (`/jobs/{id}`, `/jobs/{id}/results`, `/jobs/{id}/results/screening`, in
# test_key_a_cannot_read_job_submitted_by_key_b). Its docstring claims SSE events are
# covered too; its body never requests that route.
#
# The three below are the routes with the assert in code and no test behind it, and they
# are the ones that matter for these findings: a client whose key changed under it keeps
# polling `/jobs/active` to restore the Run page, holds a Cancel button wired to
# `/jobs/{id}/cancel`, and the job stream is `/jobs/{id}/events`.


def _academic_keyless_server(monkeypatch):
    """The keyless-Academic setup the ownership tests above use, as a helper.

    Ownership hashing without a shared env key needs keyless Academic Streamlit
    mode, otherwise the real tier from DOCKING_PRO_TIER (pro/enterprise in CI)
    makes the API demand a key and every route answers 503 instead.
    """
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    monkeypatch.delenv("DOCKING_PRO_API_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_API_REQUIRE_KEY", raising=False)
    from docking_pro.api import auth as api_auth
    from docking_pro.api import server
    from docking_pro.licensing.tier_manager import Feature, ProductTier

    class _FakeTierManager:
        tier = ProductTier.ACADEMIC

        def is_feature_enabled(self, feature) -> bool:
            return feature == Feature.REST_API

        def is_enterprise_accessible(self) -> bool:
            return False

    monkeypatch.setattr(server, "get_tier_manager", lambda: _FakeTierManager())
    monkeypatch.setattr(api_auth, "get_tier_manager", lambda: _FakeTierManager())
    server._reset_job_runtime()
    return server


def test_sse_events_of_another_users_job_are_not_readable(monkeypatch) -> None:
    """13#2: the job stream is the route a stale tracked job keeps pulling on.

    test_key_a_cannot_read_job_submitted_by_key_b says in its docstring that SSE
    events 404 for a foreign key, but never requests the route. This asserts it.

    The job is deliberately in a TERMINAL state. Without the ownership check the
    route returns a 200 StreamingResponse, and on a *running* job that stream
    loops for up to an hour, so the test client blocks and the test HANGS rather
    than failing - which was measured here, not assumed. A terminal job makes the
    stream close after one payload, so a dropped ownership check fails this test
    promptly instead of wedging the suite. It also says something worth knowing:
    losing that check would not merely leak status, it would hand a foreign
    caller a long-lived open stream.
    """
    server = _academic_keyless_server(monkeypatch)
    job_id = "sse_owner_job"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "submitted_api_key": "key-a",
    }

    other = TestClient(server.create_app(), headers={"X-API-Key": "key-b"})
    assert other.get(f"/jobs/{job_id}/events").status_code == 404


def test_cancelling_another_users_job_is_refused_before_its_state_is_considered(
    monkeypatch,
) -> None:
    """13#6: B must not be able to cancel A's job, and the refusal is ownership.

    The owner of a finished job gets 409 "already finished"; a foreign key gets
    404 on the same job. The two answers differing on the same terminal job is
    what shows the ownership check runs BEFORE the status check, rather than a
    foreign caller merely being stopped by the job's state.
    """
    server = _academic_keyless_server(monkeypatch)
    job_id = "cancel_owner_job"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "submitted_api_key": "key-a",
    }

    other = TestClient(server.create_app(), headers={"X-API-Key": "key-b"})
    assert other.post(f"/jobs/{job_id}/cancel").status_code == 404

    owner = TestClient(server.create_app(), headers={"X-API-Key": "key-a"})
    assert owner.post(f"/jobs/{job_id}/cancel").status_code == 409


def test_active_job_lookup_does_not_hand_a_station_peer_the_owners_job(monkeypatch) -> None:
    """13#2 / 13#6: /jobs/active is how the Run page restores after a reload.

    It answers per station rather than per job id, so it is the one job route a
    caller can reach without already knowing the job's id. A foreign key asking
    the same station must get no job at all, not the owner's.
    """
    server = _academic_keyless_server(monkeypatch)
    job_id = "active_owner_job"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "running",
        "station_id": "st-1",
        "created_at": "2026-12-23T00:00:00+00:00",
        "submitted_api_key": "key-a",
    }

    other = TestClient(server.create_app(), headers={"X-API-Key": "key-b"})
    response = other.get("/jobs/active?station_id=st-1")
    assert response.status_code == 200
    assert response.json()["job"] is None

    owner = TestClient(server.create_app(), headers={"X-API-Key": "key-a"})
    owner_response = owner.get("/jobs/active?station_id=st-1")
    assert owner_response.status_code == 200
    assert (owner_response.json()["job"] or {}).get("job_id") == job_id

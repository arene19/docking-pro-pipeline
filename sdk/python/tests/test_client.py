from __future__ import annotations

import pandas as pd
import pytest

import arene
from arene.job import JobStatus

from .conftest import BASE_URL

LIGANDS = {"aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"}
RECEPTOR_INFO = {"pdb_id": "6WV3", "chain": "A", "active": True}


def _dock_kwargs(**overrides):
    kwargs = dict(ligands=LIGANDS, receptor_name="VKORC1", receptor_info=RECEPTOR_INFO)
    kwargs.update(overrides)
    return kwargs


def test_health(client, mock_api):
    mock_api.get(f"{BASE_URL}/health", json={"status": "ok"})
    assert client.health() == {"status": "ok"}


def test_health_with_tier(client, mock_api):
    mock_api.get(f"{BASE_URL}/health", json={"status": "ok", "tier": "pro"})
    assert client.health()["tier"] == "pro"


def test_validate_ok(client, mock_api):
    mock_api.post(
        f"{BASE_URL}/jobs/dry-run",
        json={"ok": True, "messages": ["1 active ligand(s) detected."], "errors": []},
    )
    result = client.validate(**_dock_kwargs())
    assert result.ok is True
    assert bool(result) is True
    assert result.errors == []
    assert result.messages == ["1 active ligand(s) detected."]


def test_validate_failure_does_not_raise(client, mock_api):
    """A failing dry-run is a normal return value, not an exception."""
    mock_api.post(
        f"{BASE_URL}/jobs/dry-run",
        json={"ok": False, "messages": [], "errors": ["Receptor VKORC1: missing pdb_id."]},
    )
    result = client.validate(**_dock_kwargs())
    assert result.ok is False
    assert bool(result) is False
    assert result.errors == ["Receptor VKORC1: missing pdb_id."]


def test_dock_returns_job(client, mock_api):
    job_id = "11111111-1111-1111-1111-111111111111"
    mock_api.post(f"{BASE_URL}/jobs", json={"job_id": job_id, "status": "queued"})
    job = client.dock(**_dock_kwargs())
    assert isinstance(job, arene.Job)
    assert job.id == job_id
    assert job.status == JobStatus.QUEUED


def test_dock_sends_server_field_names_and_defaults(client, mock_api):
    job_id = "22222222-2222-2222-2222-222222222222"
    mock_api.post(f"{BASE_URL}/jobs", json={"job_id": job_id, "status": "queued"})
    client.dock(**_dock_kwargs())
    body = mock_api.last_request.json()
    assert body == {
        "ligands": LIGANDS,
        "receptor_name": "VKORC1",
        "receptor_info": RECEPTOR_INFO,
        "station_id": None,
        "workflow": None,
        "docking_params": None,
        "enable_plip": False,
        "enable_flexible": True,
        "force_reprotonation": False,
        "report_current_only": True,
        "project_name": "API docking job",
        "run_validation": True,
    }


def test_get_job(client, mock_api):
    job_id = "33333333-3333-3333-3333-333333333333"
    mock_api.get(
        f"{BASE_URL}/jobs/{job_id}",
        json={"job_id": job_id, "status": "running"},
    )
    job = client.get_job(job_id)
    assert job.status == JobStatus.RUNNING
    assert job.queue_position is None


def test_full_dock_wait_results_flow(client, mock_api):
    """Happy path: dock -> wait -> results -> screening_results()."""
    job_id = "44444444-4444-4444-4444-444444444444"
    mock_api.post(f"{BASE_URL}/jobs", json={"job_id": job_id, "status": "queued"})

    status_url = f"{BASE_URL}/jobs/{job_id}"
    mock_api.get(
        status_url,
        [
            {"json": {"job_id": job_id, "status": "queued", "queue_position": 1}},
            {"json": {"job_id": job_id, "status": "running"}},
            {"json": {"job_id": job_id, "status": "completed", "run_id": "run_x"}},
        ],
    )
    mock_api.get(
        f"{BASE_URL}/jobs/{job_id}/results",
        json={
            "job_id": job_id,
            "run_id": "run_x",
            "status": "completed",
            "pipeline_status": "completed",
            "summary_report": "1 ligand docked.",
        },
    )
    mock_api.get(
        f"{BASE_URL}/jobs/{job_id}/results/screening",
        json={
            "job_id": job_id,
            "run_id": "run_x",
            "status": "completed",
            "row_count": 1,
            "screening_results": [{"ligand_name": "aspirin", "best_affinity": -7.0, "run_id": "run_x"}],
        },
    )

    job = client.dock(**_dock_kwargs())
    job.wait(poll_interval=0)
    assert job.status == JobStatus.COMPLETED
    assert job.run_id == "run_x"

    results = job.results()
    assert results["summary_report"] == "1 ligand docked."

    df = job.screening_results()
    assert isinstance(df, pd.DataFrame)
    assert list(df.columns) == ["ligand_name", "best_affinity", "run_id"]
    assert df.iloc[0]["ligand_name"] == "aspirin"


def test_wait_raises_timeout_error(client, mock_api):
    job_id = "55555555-5555-5555-5555-555555555555"
    mock_api.get(f"{BASE_URL}/jobs/{job_id}", json={"job_id": job_id, "status": "running"})
    job = client.get_job(job_id)
    with pytest.raises(arene.AreneTimeoutError):
        job.wait(poll_interval=0, timeout=0)


@pytest.mark.parametrize(
    "status_code,exc_type",
    [
        (401, arene.AreneAuthError),
        (403, arene.ArenePermissionError),
        (404, arene.AreneNotFoundError),
        (409, arene.AreneConflictError),
        (429, arene.AreneRateLimitError),
        (500, arene.AreneServerError),
        (503, arene.AreneServerError),
        (400, arene.AreneValidationError),
    ],
)
def test_status_codes_raise_typed_exceptions(client, mock_api, status_code, exc_type):
    mock_api.get(f"{BASE_URL}/health", status_code=status_code, json={"detail": f"boom {status_code}"})
    with pytest.raises(exc_type) as excinfo:
        client.health()
    assert f"boom {status_code}" in str(excinfo.value)
    assert excinfo.value.status_code == status_code


def test_permission_error_surfaces_server_message_verbatim(client, mock_api):
    mock_api.post(
        f"{BASE_URL}/jobs",
        status_code=403,
        json={"detail": "REST API requires Pro tier"},
    )
    with pytest.raises(arene.ArenePermissionError) as excinfo:
        client.dock(**_dock_kwargs())
    assert str(excinfo.value) == "REST API requires Pro tier"


def test_validation_error_with_dict_detail_body(client, mock_api):
    """POST /jobs returns HTTPException(400, detail={ok, messages, errors})
    when default run_validation=True fails — detail is a dict, not a string."""
    mock_api.post(
        f"{BASE_URL}/jobs",
        status_code=400,
        json={"detail": {"ok": False, "messages": [], "errors": ["No ligands defined in configuration."]}},
    )
    with pytest.raises(arene.AreneValidationError) as excinfo:
        client.dock(**_dock_kwargs())
    assert "No ligands defined" in str(excinfo.value)
    assert excinfo.value.response_body["detail"]["ok"] is False


def test_rate_limit_error_without_retry_after(client, mock_api):
    mock_api.post(f"{BASE_URL}/jobs", status_code=429, json={"detail": "Rate limit exceeded"})
    with pytest.raises(arene.AreneRateLimitError) as excinfo:
        client.dock(**_dock_kwargs())
    assert excinfo.value.retry_after is None
    assert "Rate limit exceeded" in str(excinfo.value)


def test_rate_limit_error_with_retry_after_header(client, mock_api):
    mock_api.post(
        f"{BASE_URL}/jobs",
        status_code=429,
        json={"detail": "Rate limit exceeded"},
        headers={"Retry-After": "12"},
    )
    with pytest.raises(arene.AreneRateLimitError) as excinfo:
        client.dock(**_dock_kwargs())
    assert excinfo.value.retry_after == 12.0


def test_redacted_job_response_does_not_crash(client, mock_api):
    """DOCKING_PRO_API_REDACT_JOBS replaces ligand SMILES with '[redacted]'."""
    job_id = "66666666-6666-6666-6666-666666666666";
    mock_api.get(
        f"{BASE_URL}/jobs/{job_id}",
        json={
            "job_id": job_id,
            "status": "completed",
            "run_id": "run_r",
            "request": {
                "ligands": {"aspirin": "[redacted]"},
                "receptor_name": "VKORC1",
            },
        },
    )
    job = client.get_job(job_id)
    assert job.status == JobStatus.COMPLETED
    assert job.raw["request"]["ligands"]["aspirin"] == "[redacted]"


def test_context_manager_closes_session(mock_api, monkeypatch):
    closed = {"value": False}
    c = arene.Client(BASE_URL, api_key="secret-key")
    original_close = c._http.session.close

    def fake_close():
        closed["value"] = True
        original_close()

    monkeypatch.setattr(c._http.session, "close", fake_close)
    with c:
        pass
    assert closed["value"] is True

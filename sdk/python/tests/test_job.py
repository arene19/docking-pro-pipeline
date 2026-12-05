from __future__ import annotations

import pandas as pd
import pytest

import arene
from arene.job import Job, JobStatus

from .conftest import BASE_URL


def test_status_and_queue_position_read_from_cached_snapshot(client, mock_api):
    """Property access must NOT trigger a network call — only .refresh()/.wait() do."""
    job = Job(client, "job-1", data={"job_id": "job-1", "status": "queued", "queue_position": 3})
    assert job.status == JobStatus.QUEUED
    assert job.queue_position == 3
    assert mock_api.call_count == 0


def test_refresh_updates_snapshot(client, mock_api):
    mock_api.get(f"{BASE_URL}/jobs/job-2", json={"job_id": "job-2", "status": "running"})
    job = Job(client, "job-2", data={"job_id": "job-2", "status": "queued"})
    job.refresh()
    assert job.status == JobStatus.RUNNING
    assert mock_api.call_count == 1


def test_unknown_status_falls_back_gracefully(client):
    job = Job(client, "job-3", data={"job_id": "job-3", "status": "some_future_status"})
    assert job.status == JobStatus.UNKNOWN


def test_wait_polls_until_terminal(client, mock_api):
    mock_api.get(
        f"{BASE_URL}/jobs/job-4",
        [
            {"json": {"job_id": "job-4", "status": "queued"}},
            {"json": {"job_id": "job-4", "status": "running"}},
            {"json": {"job_id": "job-4", "status": "failed", "error": "missing PDB"}},
        ],
    )
    job = Job(client, "job-4", data={"job_id": "job-4", "status": "queued"})
    result = job.wait(poll_interval=0)
    assert result is job
    assert job.status == JobStatus.FAILED
    assert job.error == "missing PDB"
    assert mock_api.call_count == 3


def test_wait_stops_on_completed_with_errors(client, mock_api):
    mock_api.get(
        f"{BASE_URL}/jobs/job-5",
        json={"job_id": "job-5", "status": "completed_with_errors", "error": "Target X failed"},
    )
    job = Job(client, "job-5", data={"job_id": "job-5", "status": "running"})
    job.wait(poll_interval=0)
    assert job.status == JobStatus.COMPLETED_WITH_ERRORS


def test_results_conflict_while_running(client, mock_api):
    mock_api.get(
        f"{BASE_URL}/jobs/job-6/results",
        status_code=409,
        json={"detail": "Job status is running"},
    )
    job = Job(client, "job-6", data={"job_id": "job-6", "status": "running"})
    with pytest.raises(arene.AreneConflictError):
        job.results()


def test_screening_results_returns_dataframe_with_expected_columns(client, mock_api):
    mock_api.get(
        f"{BASE_URL}/jobs/job-7/results/screening",
        json={
            "job_id": "job-7",
            "run_id": "run_x",
            "status": "completed",
            "row_count": 2,
            "screening_results": [
                {"ligand_name": "aspirin", "best_affinity": -7.0, "target": "TargetA", "run_id": "run_x"},
                {"ligand_name": "ibuprofen", "best_affinity": -6.2, "target": "TargetA", "run_id": "run_x"},
            ],
        },
    )
    job = Job(client, "job-7", data={"job_id": "job-7", "status": "completed"})
    df = job.screening_results()
    assert isinstance(df, pd.DataFrame)
    assert list(df.columns) == ["ligand_name", "best_affinity", "target", "run_id"]
    assert len(df) == 2
    assert df.iloc[0]["ligand_name"] == "aspirin"


def test_screening_results_empty_returns_empty_dataframe(client, mock_api):
    mock_api.get(
        f"{BASE_URL}/jobs/job-8/results/screening",
        json={"job_id": "job-8", "run_id": None, "status": "completed", "row_count": 0, "screening_results": []},
    )
    job = Job(client, "job-8", data={"job_id": "job-8", "status": "completed"})
    df = job.screening_results()
    assert isinstance(df, pd.DataFrame)
    assert df.empty


def test_screening_results_passes_limit_offset(client, mock_api):
    mock_api.get(
        f"{BASE_URL}/jobs/job-page/results/screening?limit=2&offset=1",
        json={
            "job_id": "job-page",
            "run_id": "run_p",
            "status": "completed",
            "row_count": 2,
            "total_count": 5,
            "limit": 2,
            "offset": 1,
            "screening_results": [
                {"ligand_name": "b", "best_affinity": -6.0},
                {"ligand_name": "c", "best_affinity": -5.0},
            ],
        },
    )
    job = Job(client, "job-page", data={"job_id": "job-page", "status": "completed"})
    page = job.screening_results_page(limit=2, offset=1)
    assert page["total_count"] == 5
    assert page["row_count"] == 2
    df = job.screening_results(limit=2, offset=1)
    assert len(df) == 2
    assert list(df["ligand_name"]) == ["b", "c"]


def test_redacted_ligands_do_not_crash_results(client, mock_api):
    mock_api.get(
        f"{BASE_URL}/jobs/job-9/results",
        json={
            "job_id": "job-9",
            "run_id": "run_r",
            "status": "completed",
            "pipeline_status": "completed",
            "summary_report": "ok",
        },
    )
    job = Job(
        client,
        "job-9",
        data={
            "job_id": "job-9",
            "status": "completed",
            "request": {"ligands": {"aspirin": "[redacted]"}},
        },
    )
    results = job.results()
    assert results["summary_report"] == "ok"
    assert job.raw["request"]["ligands"]["aspirin"] == "[redacted]"


def test_repr_does_not_raise():
    from unittest.mock import MagicMock

    job = Job(MagicMock(), "job-10", data={"job_id": "job-10", "status": "queued"})
    assert "job-10" in repr(job)
    assert "queued" in repr(job)

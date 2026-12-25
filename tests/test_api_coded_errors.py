"""The job endpoints answer a failure with a code, a ref and a Report button.

Plan step 13 gave the API an error catalogue and two exception handlers, but
every endpoint still raised ``HTTPException(detail="a sentence")``. A sentence
is not a code: the React error view (``web/src/components/ErrorNotice.tsx``)
falls back to a plain red box, and the user has nothing to quote to support.
These tests pin the shape the UI reads — ``isCodedError`` in ``web/src/api.ts``
wants ``code``/``title``/``ref`` at the top level of the body, not inside
``detail`` — for the job lifecycle: submit, dry-run, status, cancel, results
and poses.
"""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import patch

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from docking_pro.errors import AreneError, all_codes  # noqa: E402

JOB_BODY = {
    "ligands": {"lig1": "CCO"},
    "receptor_name": "T1",
    "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
    "enable_plip": False,
}


def assert_coded(response, code: str) -> dict:
    """The body passes ``isCodedError`` and carries the code we expect."""
    body = response.json()
    assert body.get("code") == code, body
    assert re.fullmatch(r"E\d{4}", body["code"]), body
    assert isinstance(body.get("title"), str) and body["title"].strip(), body
    assert isinstance(body.get("hint"), str) and body["hint"].strip(), body
    # The ref alphabet drops the characters people mistype off a screen.
    assert re.fullmatch(r"[23456789A-HJKMNP-Z]{3}-[23456789A-HJKMNP-Z]{3}", body.get("ref", "")), body
    # The detail is for the log, never the wire: it can name a path on disk.
    assert "detail" not in body, body
    assert response.status_code == all_codes()[code]["status"]
    return body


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
    station_id = create_station("CodedErrorStation")
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})
    from docking_pro.pipeline.dry_run import DryRunResult

    # A submission runs its dry-run by default; these tests are about the
    # answers after that, so it always passes.
    with patch.object(server, "validate_pipeline_config", return_value=DryRunResult(messages=["ok"])):
        yield client, station_id, tmp_path
    server._reset_job_runtime()
    get_project_root.cache_clear()
    clear_paths_cache()


# ----------------------------------------------------------- a missing job


@pytest.mark.parametrize(
    "path",
    ["/jobs/nope", "/jobs/nope/results", "/jobs/nope/results/screening"],
)
def test_a_job_that_does_not_exist_is_coded(station_env, path) -> None:
    client, _station_id, _tmp = station_env
    assert_coded(client.get(path), "E3020")


def test_cancelling_a_job_that_does_not_exist_is_coded(station_env) -> None:
    client, _station_id, _tmp = station_env
    assert_coded(client.post("/jobs/nope/cancel"), "E3020")


def test_the_job_id_never_reaches_the_body(station_env) -> None:
    """The ref is how the user hands us the id, so the body stays generic."""
    client, _station_id, _tmp = station_env
    body = client.get("/jobs/secret-job-id").json()
    assert "secret-job-id" not in str(body)


# -------------------------------------------------------- an unknown station


def test_submitting_to_an_unknown_workspace_is_coded(station_env) -> None:
    client, _station_id, _tmp = station_env
    body = {**JOB_BODY, "station_id": "not-a-station"}
    assert_coded(client.post("/jobs", json=body), "E3023")
    assert_coded(client.post("/jobs/dry-run", json=body), "E3023")


def test_the_active_job_needs_a_workspace(station_env) -> None:
    client, _station_id, _tmp = station_env
    assert_coded(client.get("/jobs/active?station_id=%20"), "E3024")


# ------------------------------------------------- a job that is not finished


def _queued_job(client, station_id: str) -> str:
    from docking_pro.api import server

    with patch.object(server, "_execute_job"):
        job_id = client.post("/jobs", json={**JOB_BODY, "station_id": station_id}).json()["job_id"]
    server._set_job_fields(job_id, status="running")
    return job_id


def test_results_before_the_run_finishes_are_coded(station_env) -> None:
    client, station_id, _tmp = station_env
    job_id = _queued_job(client, station_id)
    body = assert_coded(client.get(f"/jobs/{job_id}/results"), "E4012")
    # The Run page shows the status it was in, so it travels in ``fields``.
    assert body["fields"] == {"job_status": "running"}


def test_poses_before_the_run_finishes_are_coded(station_env) -> None:
    client, station_id, _tmp = station_env
    job_id = _queued_job(client, station_id)
    assert_coded(client.get(f"/jobs/{job_id}/results/screening"), "E4012")


def test_a_finished_run_with_no_summary_on_disk_is_coded(station_env) -> None:
    client, station_id, _tmp = station_env
    from docking_pro.api import server

    job_id = _queued_job(client, station_id)
    server._set_job_fields(job_id, status="completed")
    assert_coded(client.get(f"/jobs/{job_id}/results"), "E4013")


# --------------------------------------------------------- the cancel race


@pytest.mark.parametrize("status", ["completed", "completed_with_errors", "failed", "cancelled"])
def test_cancelling_a_finished_job_carries_the_status_it_finished_in(station_env, status) -> None:
    """The Run page settles its badge from this, so the word has to survive.

    Before the catalogue it read the word back out of "Job already finished
    (cancelled)"; a coded body has no sentence to read, so the status is a
    field.
    """
    client, station_id, _tmp = station_env
    from docking_pro.api import server

    job_id = _queued_job(client, station_id)
    server._set_job_fields(job_id, status=status)
    body = assert_coded(client.post(f"/jobs/{job_id}/cancel"), "E3021")
    assert body["fields"] == {"job_status": status}


def test_cancelling_a_job_in_an_uncancellable_state_is_coded(station_env) -> None:
    client, station_id, _tmp = station_env
    from docking_pro.api import server

    job_id = _queued_job(client, station_id)
    server._set_job_fields(job_id, status="unknown_state")
    body = assert_coded(client.post(f"/jobs/{job_id}/cancel"), "E3022")
    assert body["fields"] == {"job_status": "unknown_state"}


# ------------------------------------------------------------- the tier gate


def test_the_tier_gate_reuses_the_licence_code(tmp_path, monkeypatch) -> None:
    """Academic with the Streamlit UI has no job routes; that is E5003."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_API_KEY", raising=False)
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app())
    try:
        assert_coded(client.get("/jobs/anything"), "E5003")
    finally:
        server._reset_job_runtime()


# ------------------------------------------- what the log keeps for the ref


def test_the_detail_and_the_fields_are_in_the_log_line() -> None:
    """A report quoting the ref has to find everything the user was shown."""
    err = AreneError(
        "E3021",
        detail="Cancel arrived after job job_7 finished as cancelled",
        fields={"job_status": "cancelled"},
        job_id="job_7",
    )
    message = err.log_message()
    assert err.ref in message
    assert "job_status=cancelled" in message
    assert "job_id=job_7" in message
    assert "detail" not in err.to_payload()
    assert err.to_payload()["fields"] == {"job_status": "cancelled"}

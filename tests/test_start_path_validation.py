"""Which start paths run ``validate_pipeline_config`` first (06#4, §3c).

§3c asked "does every UI/API start path run ``validate_pipeline_config``
first?". Traced on 2026-12-23 over every caller of ``run_pipeline`` and every
call site of ``validate_pipeline_config``. The answer is **no**, and exactly one
start path is responsible:

* Streamlit UI — ``ui/app.py:1400`` validates and blocks the run on failure;
  its only start call (``_start_pipeline_subprocess``, :1441) sits in the pass
  branch, and the subprocess it spawns is the CLI, which validates again.
* CLI ``main()`` — ``orchestrator.py:1573`` validates unconditionally unless
  ``--dry-run`` was asked for.
* Batch, API batch routes and the AWS Batch container — all funnel through
  ``_run_batch_queue_scoped``, which validates each chunk at
  ``queue_runner.py:337`` unconditionally.
* **REST API ``POST /jobs``** — validates only ``if payload.run_validation``
  (``server.py:1461``). The field defaults to true and both web clients pass it
  explicitly, but it is client-settable under two names, and
  ``_run_pipeline_locked`` validates only on its ``dry_run`` branch
  (``orchestrator.py:755``) and returns there. So for a caller that opts out,
  **nothing validates at all**.

What that is worth knowing for is bounded, and the tests say so: 06#4's own
symptom (an uploaded receptor has no ``pdb_id``) is handled on both routes now —
the dry run accepts ``custom_pdb_path`` (``dry_run.py:295``) and the orchestrator
raises a per-target ``ValueError`` *inside* the try (``orchestrator.py:1022``),
pinned by ``test_a_receptor_without_a_pdb_id_does_not_fail_the_other_targets``.
So opting out costs a failed target with a run warning, not a crashed run.

Note for anyone reading a plain-mode row for this file: it needs ``fcntl``, so
in plain mode every test here SKIPS rather than running.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

fastapi = pytest.importorskip("fastapi")

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("fcntl") is None,
    reason="api.server imports api/job_store.py, which needs POSIX fcntl",
)

# A receptor with neither a pdb_id nor an uploaded PDB: validation rejects it
# with "Receptor T1: needs a pdb_id or an uploaded PDB." (dry_run.py:296-300).
UNVALIDATABLE = {
    "ligands": {"lig_one": "CCO"},
    "receptor_name": "T1",
    "receptor_info": {"chain": "A", "active": True},
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "start-path-key")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")

    from fastapi.testclient import TestClient

    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    server._reset_job_runtime()
    yield TestClient(server.create_app(), headers={"X-API-Key": "start-path-key"})
    server._reset_job_runtime()
    get_project_root.cache_clear()
    clear_paths_cache()


def test_the_payload_really_is_one_validation_rejects(client) -> None:
    """Guard the other two tests: without this they could pass on a valid config."""
    from docking_pro.api import server
    from docking_pro.pipeline.dry_run import validate_pipeline_config

    payload = server.DockJobRequestModel.model_validate(dict(UNVALIDATABLE))
    result = validate_pipeline_config(server._build_runtime_config(payload), download_missing_pdb=False)

    assert not result.ok
    assert any("pdb_id" in err for err in result.errors), result.errors


def test_submit_validates_by_default_and_refuses_the_job(client) -> None:
    res = client.post("/jobs", json=dict(UNVALIDATABLE))

    assert res.status_code == 400, res.text
    assert "job_id" not in res.json()


@pytest.mark.parametrize("opt_out", ["run_validation", "validate"])
def test_a_client_can_opt_out_and_queue_an_unvalidated_run(client, opt_out) -> None:
    """06#4: the API start path validates only on request, under either name.

    ``_execute_job`` is patched out, so what this pins is that the route
    accepted and queued the job — the point at which nothing has validated.
    """
    from unittest.mock import patch

    with patch("docking_pro.api.server._execute_job") as execute:
        res = client.post("/jobs", json=dict(UNVALIDATABLE, **{opt_out: False}))

    assert res.status_code == 200, res.text
    assert res.json()["status"] == "queued"
    assert res.json()["job_id"]
    assert execute.call_count == 1

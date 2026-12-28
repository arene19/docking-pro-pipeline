"""Regression tests for the cloud/licensing review group (PR 22).

Findings covered: 10#5 (build marker read through an env-controlled root),
10#6 (re-polling a finished cloud job re-synced its results), 10#7 (license key
in plaintext AWS Batch overrides), 10#8 (e-signature digest over a discarded
PDF, built from a second audit load), 10#10 (colliding cloud job ids), 04#6
(resume kept the previous attempt's failed rows) and 04#7 (two concurrent
``batch/start`` calls both launched).
"""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import pytest

# ---------------------------------------------------------------- 10#5


def _fake_package(tmp_path: Path) -> Path:
    """An /app/src/docking_pro/licensing/license_manager.py layout."""
    pkg = tmp_path / "app" / "src" / "docking_pro" / "licensing"
    pkg.mkdir(parents=True)
    return pkg / "license_manager.py"


def test_build_marker_paths_are_fixed_and_not_env_controlled(monkeypatch, tmp_path) -> None:
    """10#5: none of the marker locations may come from DOCKING_PRO_ROOT."""
    from docking_pro.licensing import license_manager

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path / "customer_root"))
    paths = license_manager._build_mode_marker_paths()

    assert paths, "the build marker must have at least one fixed location"
    package_dir = Path(license_manager.__file__).resolve().parents[1]
    assert package_dir / "_build_mode" in paths
    for path in paths:
        assert (tmp_path / "customer_root") not in path.parents


def test_package_marker_is_honoured_with_root_pointed_elsewhere(monkeypatch, tmp_path) -> None:
    """10#5: the baked marker still decides when DOCKING_PRO_ROOT moves away.

    Before the fix the marker was read from ``get_project_root()``, so a
    customer who pointed ``DOCKING_PRO_ROOT`` at a directory of their own got
    ``is_production_deploy() is False`` and had an unlicensed
    ``DOCKING_PRO_TIER=enterprise`` honoured.
    """
    from docking_pro.licensing import license_manager
    from docking_pro.paths import clear_paths_cache, get_project_root

    module_path = _fake_package(tmp_path)
    (module_path.parents[1] / "_build_mode").write_text("customer\n", encoding="utf-8")
    monkeypatch.setattr(license_manager, "__file__", str(module_path))

    elsewhere = tmp_path / "customer_root"
    elsewhere.mkdir()
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(elsewhere))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    get_project_root.cache_clear()
    clear_paths_cache()
    try:
        assert license_manager._is_customer_build() is True
        assert license_manager.is_production_deploy() is True
    finally:
        get_project_root.cache_clear()
        clear_paths_cache()


def test_customer_root_cannot_fake_a_marker(monkeypatch, tmp_path) -> None:
    """10#5: a marker in a customer-chosen root is not the build marker.

    The mirror of the bypass: the env-controlled root must not be able to
    *assert* a build mode either, in or out.
    """
    from docking_pro.licensing import license_manager
    from docking_pro.paths import clear_paths_cache, get_project_root

    module_path = _fake_package(tmp_path)  # no marker baked in
    monkeypatch.setattr(license_manager, "__file__", str(module_path))

    elsewhere = tmp_path / "customer_root"
    elsewhere.mkdir()
    (elsewhere / ".docking_pro_build_mode").write_text("customer\n", encoding="utf-8")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(elsewhere))
    get_project_root.cache_clear()
    clear_paths_cache()
    try:
        assert license_manager._is_customer_build() is False
    finally:
        get_project_root.cache_clear()
        clear_paths_cache()


@pytest.mark.parametrize("dockerfile", ["Dockerfile", "Dockerfile.gpu"])
def test_dockerfiles_bake_the_package_marker(dockerfile: str) -> None:
    """10#5: the fixed location only works if the images write it."""
    text = Path(dockerfile).read_text(encoding="utf-8")
    assert "src/docking_pro/_build_mode" in text, (
        f"{dockerfile} must bake the build marker inside the package, "
        "not only at /app/.docking_pro_build_mode"
    )


# ---------------------------------------------------------------- 10#6


def test_polling_a_finished_job_does_not_poll_again(monkeypatch) -> None:
    """10#6: a terminal record is reported from itself, never re-polled.

    Polling runs ``sync_cloud_batch_results``, which copies that job's
    ``batch_results.csv`` and poses over the station's current results. For a
    job that already finished there is nothing to learn and everything to
    overwrite.
    """
    from docking_pro.cloud import job_submitter

    calls: list[str] = []
    monkeypatch.setattr(
        job_submitter, "poll_slurm_job", lambda *a, **k: calls.append("slurm") or {"status": "running"}
    )
    monkeypatch.setattr(
        job_submitter, "poll_aws_batch_job", lambda *a, **k: calls.append("aws") or {"status": "running"}
    )

    finished = {
        "job_id": "batch_1_1_slurm_abc",
        "status": "completed",
        "backend": "slurm",
        "slurm_id": "123",
        "results_path": "/results/batch_results.csv",
        "receptor_name": "T1",
    }
    status = job_submitter.poll_cloud_job(finished)
    assert calls == []
    assert status["status"] == "completed"
    assert status["results_path"] == "/results/batch_results.csv"


def test_live_job_is_still_polled(monkeypatch) -> None:
    """10#6 must not stop running jobs from being polled."""
    from docking_pro.cloud import job_submitter

    calls: list[str] = []
    monkeypatch.setattr(
        job_submitter, "poll_slurm_job", lambda *a, **k: calls.append("slurm") or {"status": "running"}
    )
    status = job_submitter.poll_cloud_job(
        {"job_id": "j", "status": "running", "backend": "slurm", "slurm_id": "123"}
    )
    assert calls == ["slurm"]
    assert status["status"] == "running"


# ---------------------------------------------------------------- 10#10


def test_two_submissions_in_the_same_second_get_different_workspaces(monkeypatch, tmp_path) -> None:
    """10#10: the id was time+count+backend, so it collided within a second."""
    from docking_pro.cloud import job_submitter

    monkeypatch.setenv("DOCKING_PRO_CLOUD_OUT", str(tmp_path / "cloud_batch"))
    monkeypatch.setattr(job_submitter.time, "time", lambda: 1_700_000_000.0)

    ligands = {"a": "CCO", "b": "CCN"}
    first_dir, first_id = job_submitter._batch_workspace({}, ligands, backend="aws")
    second_dir, second_id = job_submitter._batch_workspace({}, ligands, backend="aws")

    assert first_id != second_id
    assert first_dir != second_dir
    assert first_dir.is_dir() and second_dir.is_dir()


def test_workspace_never_reuses_an_existing_directory(monkeypatch, tmp_path) -> None:
    """10#10: sharing a directory meant sharing inputs and metadata."""
    from docking_pro.cloud import job_submitter

    monkeypatch.setenv("DOCKING_PRO_CLOUD_OUT", str(tmp_path / "cloud_batch"))
    monkeypatch.setattr(job_submitter.time, "time", lambda: 1_700_000_000.0)

    class _FixedUUID:
        hex = "deadbeefdeadbeef"

    monkeypatch.setattr(job_submitter.uuid, "uuid4", lambda: _FixedUUID())
    job_submitter._batch_workspace({}, {"a": "CCO"}, backend="slurm")
    with pytest.raises(RuntimeError):
        job_submitter._batch_workspace({}, {"a": "CCO"}, backend="slurm")


# ---------------------------------------------------------------- 10#7


def test_license_key_is_not_sent_to_aws_batch(monkeypatch) -> None:
    """10#7: containerOverrides are readable via batch:DescribeJobs."""
    from docking_pro.cloud import aws_batch

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "super-secret-key")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET_ARN", raising=False)
    monkeypatch.delenv("DOCKING_PRO_AWS_FORWARD_LICENSE_KEY", raising=False)

    overrides = aws_batch._tier_environment_overrides()
    names = {entry["name"] for entry in overrides}
    values = {entry["value"] for entry in overrides}

    assert "DOCKING_PRO_TIER" in names, "the tier must still reach the worker"
    assert "DOCKING_PRO_LICENSE_KEY" not in names
    assert "super-secret-key" not in values


def test_secret_reference_is_forwarded_instead(monkeypatch) -> None:
    """10#7: an ARN names a secret without being one."""
    from docking_pro.cloud import aws_batch

    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "super-secret-key")
    monkeypatch.setenv(
        "DOCKING_PRO_LICENSE_SECRET_ARN",
        "arn:aws:secretsmanager:us-east-1:1234:secret:docking-pro/license",
    )
    monkeypatch.delenv("DOCKING_PRO_AWS_FORWARD_LICENSE_KEY", raising=False)

    entries = {e["name"]: e["value"] for e in aws_batch._tier_environment_overrides()}
    assert entries["DOCKING_PRO_LICENSE_SECRET_ARN"].startswith("arn:aws:secretsmanager:")
    assert "DOCKING_PRO_LICENSE_KEY" not in entries


def test_plaintext_forwarding_stays_available_as_an_opt_in(monkeypatch) -> None:
    """10#7: an install that knowingly accepts the exposure can still do it."""
    from docking_pro.cloud import aws_batch

    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "super-secret-key")
    monkeypatch.setenv("DOCKING_PRO_AWS_FORWARD_LICENSE_KEY", "1")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET_ARN", raising=False)

    entries = {e["name"]: e["value"] for e in aws_batch._tier_environment_overrides()}
    assert entries["DOCKING_PRO_LICENSE_KEY"] == "super-secret-key"


# ---------------------------------------------------------------- 04#7


def test_registered_worker_holds_the_slot_before_its_thread_starts() -> None:
    """04#7: the check and the launch were not in one critical section.

    A worker that has been put in the registry but not started yet reported
    ``running is False``, so a second ``batch/start`` arriving in that window
    saw a free station.
    """
    from docking_pro.api.batch_routes import _BatchWorker

    worker = _BatchWorker(
        station_id="station-1",
        thread=threading.Thread(target=lambda: None, daemon=True),
    )
    assert worker.running is True
    worker.launched = True
    assert worker.running is False  # not started, and no longer holding the slot


def test_second_batch_start_is_rejected_while_a_worker_holds_the_slot(client) -> None:
    """04#7: the second caller must get 409, not a second queue."""
    from docking_pro.api import batch_routes

    created = client.post(
        "/stations", json={"name": "Race Station", "description": "t"}, headers=_HEADERS
    )
    station_id = created.json()["id"]

    worker = batch_routes._BatchWorker(
        station_id=station_id,
        thread=threading.Thread(target=lambda: None, daemon=True),
    )
    with batch_routes._workers_lock:
        batch_routes._batch_workers[station_id] = worker
    try:
        resp = client.post(
            f"/stations/{station_id}/batch/start",
            json={"receptor_name": "T1", "ligands": {"a": "CCO"}},
            headers=_HEADERS,
        )
        assert resp.status_code == 409, resp.text
    finally:
        with batch_routes._workers_lock:
            batch_routes._batch_workers.pop(station_id, None)


_HEADERS = {"X-API-Key": "test-workspace-key"}


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


# ---------------------------------------------------------------- 10#8


@pytest.fixture
def esign_run(tmp_path, monkeypatch):
    """An enterprise station with one verified audit trail to sign."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.compliance.audit_trail import write_audit_trail
    from docking_pro.db.workspace_db import init_team_db
    from docking_pro.paths import get_project_root

    get_project_root.cache_clear()
    init_team_db()
    monkeypatch.setattr(
        "docking_pro.compliance.audit_trail.rel", lambda *parts: tmp_path.joinpath(*parts)
    )
    monkeypatch.setattr(
        "docking_pro.compliance.pack.esign.rel", lambda *parts: tmp_path.joinpath(*parts)
    )
    run_dir = tmp_path / "runs" / "run_pr22_esign"
    run_dir.mkdir(parents=True)
    write_audit_trail(
        run_dir,
        {
            "project_name": "PR22 Esign",
            "ligands": {"warfarin": {"smiles": "CCO", "active": True}},
            "receptors": {"VKORC1": {"active": True}},
            "docking_params": {},
        },
        authenticated_user="session:manager@example.com",
    )
    return "run_pr22_esign"


def _manager() -> "object":
    from docking_pro.licensing.rbac import Role, UserIdentity

    return UserIdentity(email="manager@example.com", role=Role.MANAGER, display_name="Pat Manager")


def test_signed_digest_covers_reproducible_content(esign_run) -> None:
    """10#8: the digest was taken over a PDF that was then thrown away.

    Nobody held those bytes, and no two builds of the PDF are identical (its
    metadata carries a creation time), so the signature could not be checked
    against anything. It now covers the canonical text certificate, which
    anyone holding the run can rebuild from ``audit.jsonl``.
    """
    from docking_pro.compliance.audit_trail import export_audit_certificate_bytes
    from docking_pro.compliance.pack.esign import sign_audit_certificate

    pdf_bytes, record = sign_audit_certificate(esign_run, identity=_manager(), fmt="pdf")

    assert pdf_bytes.startswith(b"%PDF")
    canonical = export_audit_certificate_bytes(esign_run)
    assert record.artifact_sha256 == hashlib.sha256(canonical).hexdigest()


def test_signed_pdf_and_digest_come_from_one_audit_load(esign_run, monkeypatch) -> None:
    """10#8: the delivered PDF was rebuilt from a second load of audit.jsonl.

    Between the two loads the file could change, so the signed document could
    show data the signature did not cover.
    """
    from docking_pro.compliance import audit_trail
    from docking_pro.compliance.pack import esign as esign_mod

    loads: list[str] = []
    real = audit_trail.load_audit_trail_verified

    def counting(run_id, **kwargs):
        loads.append(str(run_id))
        return real(run_id, **kwargs)

    monkeypatch.setattr(esign_mod, "load_audit_trail_verified", counting)
    esign_mod.sign_audit_certificate(esign_run, identity=_manager(), fmt="pdf")
    assert len(loads) == 1, f"audit.jsonl was loaded {len(loads)} times for one signature"


def test_text_signature_still_embeds_the_hashed_body(esign_run) -> None:
    """10#8 must not change the text certificate's guarantee."""
    from docking_pro.compliance.audit_trail import export_audit_certificate_bytes
    from docking_pro.compliance.pack.esign import sign_audit_certificate

    signed, record = sign_audit_certificate(esign_run, identity=_manager(), fmt="text")
    canonical = export_audit_certificate_bytes(esign_run)
    assert canonical.decode("utf-8").rstrip() in signed.decode("utf-8")
    assert record.artifact_sha256 == hashlib.sha256(canonical).hexdigest()


# ---------------------------------------------------------------- 04#6


@pytest.fixture
def batch_station(tmp_path, monkeypatch):
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station
    from docking_pro.workspace.manager import create_station, delete_station

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("PR22Resume")
    set_active_station(station_id)
    yield tmp_path
    set_active_station(None)
    delete_station(station_id)


def test_resume_drops_the_previous_attempts_failed_rows(batch_station, monkeypatch) -> None:
    """04#6: a resumed run kept the old failed rows for ligands it retried.

    The CSV then held the ligand twice, and the leftover ``failed`` row made
    the all-succeeded check false — so the checkpoint was never cleared and a
    resume in which every ligand succeeded was reported as a failure.
    """
    from docking_pro.batch.queue_runner import (
        load_batch_checkpoint,
        run_batch_queue,
        save_batch_checkpoint,
    )
    from docking_pro.paths import rel
    from docking_pro.pipeline.dry_run import DryRunResult

    rel("config", "default.yaml").parent.mkdir(parents=True, exist_ok=True)
    rel("config", "default.yaml").write_text(
        "project_name: Batch\nworkflow:\n  pre_dock_filter_pains: false\n"
        "docking_params:\n  num_conformers: 1\nreceptors: {}\nligands: {}\n",
        encoding="utf-8",
    )
    def fake_pipeline(**kwargs):
        # 12#2: the retry has to produce a score, or "b" comes back unscored and
        # the checkpoint rightly survives -- this test is about a resume in
        # which every ligand really did finish.
        import pandas as pd

        csv = rel("results", "docked_poses", "T1", "T1_screening_results.csv")
        csv.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame([{"ligand_name": "b", "best_affinity": -6.1}]).to_csv(csv, index=False)
        return {}

    monkeypatch.setattr("docking_pro.batch.queue_runner.run_pipeline", fake_pipeline)
    monkeypatch.setattr(
        "docking_pro.batch.queue_runner.validate_pipeline_config",
        lambda *a, **k: DryRunResult(messages=["ok"]),
    )

    save_batch_checkpoint(
        {
            "receptor_name": "T1",
            "total": 2,
            "completed": 1,
            "completed_ids": ["a"],
            "remaining_ligands": {"b": "CCN"},
            "results": [
                {"ligand_id": "a", "smiles": "CCO", "status": "success"},
                {"ligand_id": "b", "smiles": "CCN", "status": "failed", "error": "chunk died"},
            ],
            "status": "paused",
        }
    )

    df = run_batch_queue(
        {"a": "CCO", "b": "CCN"},
        receptor_name="T1",
        receptor_info={"pdb_id": "6WV3", "chain": "A", "active": True},
        enable_plip=False,
        workflow={"pre_dock_filter_pains": False},
        resume=True,
    )

    assert len(df) == 2, f"one row per ligand, got {df.to_dict(orient='records')}"
    assert list(df["ligand_id"]) == ["a", "b"]
    assert "failed" not in set(df["status"]), "the stale failed row must not survive the retry"
    assert load_batch_checkpoint() is None, "a fully successful resume must clear the checkpoint"


def test_resume_keeps_rows_for_ligands_it_will_not_retry(batch_station, monkeypatch) -> None:
    """04#6 must not drop the work the checkpoint exists to preserve."""
    from docking_pro.batch.queue_runner import run_batch_queue, save_batch_checkpoint
    from docking_pro.paths import rel
    from docking_pro.pipeline.dry_run import DryRunResult

    rel("config", "default.yaml").parent.mkdir(parents=True, exist_ok=True)
    rel("config", "default.yaml").write_text(
        "project_name: Batch\nworkflow:\n  pre_dock_filter_pains: false\n"
        "docking_params:\n  num_conformers: 1\nreceptors: {}\nligands: {}\n",
        encoding="utf-8",
    )
    calls: list[dict] = []
    monkeypatch.setattr(
        "docking_pro.batch.queue_runner.run_pipeline", lambda **k: calls.append(k) or {}
    )
    monkeypatch.setattr(
        "docking_pro.batch.queue_runner.validate_pipeline_config",
        lambda *a, **k: DryRunResult(messages=["ok"]),
    )

    save_batch_checkpoint(
        {
            "receptor_name": "T1",
            "total": 2,
            "completed": 1,
            "completed_ids": ["a"],
            "remaining_ligands": {"b": "CCN"},
            "results": [{"ligand_id": "a", "smiles": "CCO", "status": "success"}],
        }
    )

    df = run_batch_queue(
        {"a": "CCO", "b": "CCN"},
        receptor_name="T1",
        receptor_info={"pdb_id": "6WV3", "chain": "A", "active": True},
        enable_plip=False,
        workflow={"pre_dock_filter_pains": False},
        resume=True,
    )
    assert len(calls) == 1, "only the unfinished ligand is re-docked"
    assert len(df) == 2
    assert df[df["ligand_id"] == "a"].iloc[0]["status"] == "success"

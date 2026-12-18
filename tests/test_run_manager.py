"""Tests for run folders and manifests."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from docking_pro.paths import rel, set_active_station
from docking_pro.workflow.run_manager import (
    archive_run_outputs,
    begin_run_tracking,
    build_run_manifest,
    create_run_folder,
    finalize_run_manifest,
    list_run_history,
    mark_run_cancelled,
    mark_run_failed,
    sweep_stale_in_progress_runs,
    update_receptor_prep_sidecar,
    write_run_manifest,
)
from docking_pro.workspace.manager import create_station, delete_station


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import get_project_root

    get_project_root.cache_clear()
    station_id = create_station("RunHistoryTest")
    set_active_station(station_id)
    yield station_id, tmp_path
    set_active_station(None)
    delete_station(station_id)


def test_create_run_folder_and_manifest(station):
    config = {"project_name": "Test", "ligands": {"a": {"smiles": "CCO"}}, "receptors": {}}
    run_dir = create_run_folder("Test", config)
    assert run_dir.is_dir()
    assert (run_dir / "config_snapshot.yaml").is_file()

    manifest = build_run_manifest(run_dir, config, {})
    manifest_path = write_run_manifest(run_dir, manifest)
    assert manifest_path.is_file()
    loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert loaded["project_name"] == "Test"
    assert loaded["config_hash"]
    env = loaded["environment"]
    assert "python" in env and "platform" in env
    # BETA-SCI-007: best-effort chemistry/docking tool versions
    assert isinstance(env.get("rdkit"), str) or "rdkit" not in env
    assert isinstance(env.get("obabel"), str) or "obabel" not in env

    summary = rel("results", "docking_summary_report.txt")
    summary.parent.mkdir(parents=True, exist_ok=True)
    summary.write_text("sample", encoding="utf-8")
    archived = archive_run_outputs(run_dir)
    assert archived
    assert list_run_history()


def test_snapshot_environment_versions_includes_known_tools():
    from docking_pro.workflow.run_manager import snapshot_environment_versions

    versions = snapshot_environment_versions()
    assert "python" in versions
    assert "platform" in versions
    # RDKit and Meeko are installed in the project venv; tolerate absence elsewhere.
    for key in ("rdkit", "meeko", "vina", "obabel", "gnina"):
        if key in versions:
            assert versions[key]


def test_finalize_run_manifest_sets_completed_at(station):
    config = {"project_name": "Test", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("Test", config)
    started = begin_run_tracking(run_dir, config)
    finalize_run_manifest(
        run_dir,
        config,
        {},
        status="failed",
        started_at=started,
        error="boom",
    )
    loaded = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert loaded["status"] == "failed"
    assert loaded.get("completed_at")


def test_finalize_run_manifest_omits_receptor_prep_when_absent(station):
    """Backward compat: old-style calls without receptor_prep must not add the key at all."""
    config = {"project_name": "Test", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("Test", config)
    started = begin_run_tracking(run_dir, config)
    finalize_run_manifest(run_dir, config, {}, status="completed", started_at=started)
    loaded = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert "receptor_prep" not in loaded


def test_finalize_run_manifest_persists_receptor_prep_per_target(station):
    config = {"project_name": "Test", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("Test", config)
    started = begin_run_tracking(run_dir, config)
    receptor_prep = {
        "HIV_Protease": {"tool": "openbabel", "heterogens_stripped": []},
        "VKORC1_Human": {"tool": "meeko", "heterogens_stripped": ["CRO", "OLC", "SWF"]},
    }
    finalize_run_manifest(
        run_dir,
        config,
        {},
        status="completed",
        started_at=started,
        receptor_prep=receptor_prep,
    )
    loaded = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert loaded["receptor_prep"] == receptor_prep


def test_update_receptor_prep_sidecar_merges_across_runs(station):
    """Sidecar must accumulate per-target entries across multiple runs, not overwrite wholesale."""
    assert update_receptor_prep_sidecar(None) is None
    assert update_receptor_prep_sidecar({}) is None

    path = update_receptor_prep_sidecar({"TargetA": {"tool": "meeko", "heterogens_stripped": []}})
    assert path is not None
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "TargetA": {"tool": "meeko", "heterogens_stripped": []}
    }

    update_receptor_prep_sidecar({"TargetB": {"tool": "openbabel", "heterogens_stripped": ["CRO"]}})
    merged = json.loads(path.read_text(encoding="utf-8"))
    assert merged["TargetA"]["tool"] == "meeko"
    assert merged["TargetB"]["tool"] == "openbabel"

    # A later run re-prepping TargetA overwrites just that entry.
    update_receptor_prep_sidecar({"TargetA": {"tool": "adfr", "heterogens_stripped": []}})
    merged = json.loads(path.read_text(encoding="utf-8"))
    assert merged["TargetA"]["tool"] == "adfr"
    assert merged["TargetB"]["tool"] == "openbabel"


def test_mark_run_failed_updates_in_progress_manifest(station):
    config = {"project_name": "Test", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("Test", config)
    begin_run_tracking(run_dir, config)

    mark_run_failed(run_dir, "boom")
    loaded = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert loaded["status"] == "failed"
    assert loaded["error"] == "boom"
    assert loaded.get("completed_at")


def test_mark_run_cancelled_updates_in_progress_manifest(station):
    config = {"project_name": "Test", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("Test", config)
    begin_run_tracking(run_dir, config)

    mark_run_cancelled(run_dir, "Cancelled by user")
    loaded = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert loaded["status"] == "cancelled"
    assert loaded["error"] == "Cancelled by user"
    assert loaded.get("completed_at")


def test_mark_run_failed_records_audit_event_when_enterprise(station, monkeypatch) -> None:
    from docking_pro.db.workspace_db import init_team_db, query_audit_events

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    init_team_db()
    config = {"project_name": "Audit Fail Test", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("Audit Fail Test", config)
    begin_run_tracking(run_dir, config)

    mark_run_failed(run_dir, "cancelled by user")

    events = [
        event
        for event in query_audit_events(event_type="run_failed")
        if run_dir.name in event["detail_json"]
    ]
    assert len(events) == 1


def test_mark_run_failed_recovers_corrupt_manifest(station, tmp_path):
    run_dir = tmp_path / "run_corrupt"
    run_dir.mkdir()
    (run_dir / "manifest.json").write_text("{not-json", encoding="utf-8")
    mark_run_failed(run_dir, "orphan recovery")
    loaded = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert loaded["status"] == "failed"
    assert loaded["error"] == "orphan recovery"


def test_list_run_history_marks_corrupt_manifest(station) -> None:
    config = {"project_name": "Test", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("Test", config)
    (run_dir / "manifest.json").write_text("{bad json", encoding="utf-8")
    history = list_run_history(limit=5)
    match = next(item for item in history if item.get("run_id") == run_dir.name)
    assert match.get("status") == "unknown"


def test_list_run_history_orphaned_false_for_live_lock(station, monkeypatch) -> None:
    """P3-017: in_progress run that owns the live lock is not orphaned."""
    from unittest.mock import patch

    config = {"project_name": "Live", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("Live", config)
    begin_run_tracking(run_dir, config)
    with (
        patch("docking_pro.pipeline.run_lock.is_lock_active", return_value=True),
        patch(
            "docking_pro.pipeline.run_lock.read_lock",
            return_value={"run_id": run_dir.name, "pid": 1},
        ),
    ):
        history = list_run_history(limit=5)
    match = next(item for item in history if item.get("run_id") == run_dir.name)
    assert match.get("status") == "in_progress"
    assert match.get("orphaned") is False
    mark_run_failed(run_dir, "test cleanup")


def test_list_run_history_orphaned_true_for_stale_in_progress(station, monkeypatch) -> None:
    """P3-017: in_progress without a matching live lock is orphaned."""
    from unittest.mock import patch

    config = {"project_name": "Stale", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("Stale", config)
    begin_run_tracking(run_dir, config)
    with (
        patch("docking_pro.pipeline.run_lock.is_lock_active", return_value=False),
        patch("docking_pro.pipeline.run_lock.read_lock", return_value=None),
    ):
        history = list_run_history(limit=5)
    match = next(item for item in history if item.get("run_id") == run_dir.name)
    assert match.get("status") == "in_progress"
    assert match.get("orphaned") is True
    mark_run_failed(run_dir, "stale test")


def test_sweep_stale_in_progress_runs_marks_old_manifest_failed(station) -> None:
    config = {"project_name": "Test", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("Test", config)
    started = begin_run_tracking(run_dir, config)
    manifest_path = run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    old_started = (
        datetime.fromisoformat(started.replace("Z", "+00:00")) - timedelta(hours=2)
    ).astimezone(timezone.utc)
    manifest["started_at"] = old_started.isoformat()
    # The run is stale because its process is gone; a run still executing in a
    # live process is spared by the owner check (11#12).
    manifest["owner_process"] = {"pid": 999_999, "boot_token": "x", "pid_start_time": None}
    write_run_manifest(run_dir, manifest)

    recovered = sweep_stale_in_progress_runs(stale_after_seconds=60)
    assert run_dir.name in recovered
    updated = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert updated["status"] == "failed"
    assert "startup sweep" in updated.get("error", "").lower()

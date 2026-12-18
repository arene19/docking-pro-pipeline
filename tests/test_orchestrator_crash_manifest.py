"""Tests for crash-safe run manifest finalization."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from docking_pro.db.workspace_db import list_team_runs
from docking_pro.paths import rel, set_active_station
from docking_pro.pipeline import orchestrator as orch
from docking_pro.workspace.manager import create_station, delete_station


@pytest.fixture
def crash_station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("CrashManifest")
    set_active_station(station_id)
    config_path = rel("config.yaml")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        "project_name: CrashManifest\n"
        "workflow:\n  physiological_protonation: false\n  pre_dock_filter_pains: false\n"
        "docking_params:\n  exhaustiveness: 8\n  num_modes: 9\n  num_conformers: 5\n"
        "receptors:\n  VKORC1_Human:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
        "ligands:\n  warfarin_S:\n    active: true\n"
        "    smiles: CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O\n",
        encoding="utf-8",
    )
    yield config_path
    set_active_station(None)
    delete_station(station_id)


def test_run_pipeline_writes_failed_manifest_on_fatal_error(crash_station) -> None:
    from docking_pro.paths import get_active_station

    station_id = get_active_station()
    with patch.object(orch, "prepare_ligand_library", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError, match="boom"):
            orch.run_pipeline(config_path=crash_station, enable_flexible=False)

    latest = rel("runs", "_latest_run_id").read_text(encoding="utf-8").strip()
    manifest_path = rel("runs", latest, "manifest.json")
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["status"] == "failed"
    assert "boom" in manifest.get("error", "")
    assert manifest.get("started_at")
    assert manifest.get("completed_at")
    rows = list_team_runs(station_id=station_id, limit=10)
    match = next(row for row in rows if row["run_id"] == latest)
    assert match["status"] == "failed"
    assert match["manifest_path"].endswith("manifest.json")


def test_begin_run_tracking_writes_in_progress(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.workflow.run_manager import begin_run_tracking, create_run_folder

    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("InProgress")
    set_active_station(station_id)
    try:
        config = {"project_name": "Test", "ligands": {}, "receptors": {}}
        run_dir = create_run_folder("Test", config)
        begin_run_tracking(run_dir, config)
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["status"] == "in_progress"
    finally:
        set_active_station(None)
        delete_station(station_id)


def test_orphan_in_progress_manifest_swept_after_abrupt_exit(tmp_path, monkeypatch) -> None:
    """P3-003: SIGKILL/OOM leaves in_progress with no finally — startup sweep repairs it."""
    from datetime import datetime, timedelta, timezone

    from docking_pro.workflow.run_manager import (
        begin_run_tracking,
        create_run_folder,
        write_run_manifest,
    )

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("KillSim")
    set_active_station(station_id)
    try:
        config = {"project_name": "KillSim", "ligands": {}, "receptors": {}}
        run_dir = create_run_folder("KillSim", config)
        begin_run_tracking(run_dir, config)

        manifest_path = run_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["started_at"] = (
            datetime.now(timezone.utc) - timedelta(hours=1)
        ).isoformat()
        # SIGKILL/OOM means the owning process is gone; that is what makes this
        # an orphan rather than a run still executing elsewhere (11#12).
        manifest["owner_process"] = {"pid": 999_999, "boot_token": "x", "pid_start_time": None}
        write_run_manifest(run_dir, manifest)

        recovered = orch._sweep_startup_stale_runs(stale_after_seconds=60)
        assert run_dir.name in recovered
        updated = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert updated["status"] == "failed"
        assert "startup sweep" in updated.get("error", "").lower()
    finally:
        set_active_station(None)
        delete_station(station_id)


def test_startup_sweeper_recovers_dead_lock_run(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.workflow.run_manager import begin_run_tracking, create_run_folder

    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("SweepRecover")
    set_active_station(station_id)
    try:
        config = {"project_name": "SweepRecover", "ligands": {}, "receptors": {}}
        run_dir = create_run_folder("SweepRecover", config)
        begin_run_tracking(run_dir, config)
        lock_path = rel("runs", ".active_pipeline.lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path.write_text(
            json.dumps({"pid": 999999, "run_id": run_dir.name, "station_id": station_id}),
            encoding="utf-8",
        )

        recovered = orch._sweep_startup_stale_runs(stale_after_seconds=10_000)
        assert run_dir.name in recovered
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["status"] == "failed"
        assert "dead process" in manifest.get("error", "")
    finally:
        set_active_station(None)
        delete_station(station_id)

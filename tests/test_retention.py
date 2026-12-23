"""Tests for Enterprise data-retention policy."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from docking_pro.compliance.audit_trail import write_audit_trail
from docking_pro.compliance.retention import (
    _PRESERVED_FILENAMES,
    apply_retention_policy,
    find_eligible_runs,
    preview_retention,
    purge_run_bulk_artifacts,
)
from docking_pro.paths import active_station_context, get_project_root
from docking_pro.workspace.manager import create_station


@pytest.fixture
def retention_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    station_id = create_station("RetentionTest")
    yield station_id, tmp_path


def _write_run(
    station_id: str,
    run_id: str,
    *,
    started_at: datetime,
    completed_at: datetime | None = None,
    status: str = "completed",
    with_audit: bool = True,
) -> Path:
    with active_station_context(station_id):
        from docking_pro.paths import rel

        run_dir = rel("runs", run_id)
        run_dir.mkdir(parents=True, exist_ok=True)
        config = {"project_name": "Test", "ligands": {"a": "CCO"}, "docking_params": {"random_seed": 1}}
        (run_dir / "config_snapshot.yaml").write_text("project_name: Test\n", encoding="utf-8")
        manifest = {
            "run_id": run_id,
            "project_name": "Test",
            "started_at": started_at.isoformat(),
            "completed_at": (completed_at or (started_at + timedelta(hours=1))).isoformat(),
            "status": status,
            "user": "chemist@example.com",
            "config_hash": "abc123",
        }
        (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        (run_dir / "batch_results.csv").write_text("ligand,score\na,-7.0\n", encoding="utf-8")
        poses = run_dir / "docked_poses"
        poses.mkdir()
        (poses / "pose1.pdbqt").write_text("ATOM\n", encoding="utf-8")
        (run_dir / "pipeline.log").write_text("log line\n", encoding="utf-8")
        if with_audit:
            write_audit_trail(run_dir, config, authenticated_user="chemist@example.com")
        return run_dir.resolve()


def test_find_eligible_runs_empty_when_no_runs(retention_workspace) -> None:
    station_id, _ = retention_workspace
    assert find_eligible_runs(30, station_id=station_id) == []


def test_find_eligible_runs_respects_threshold_boundary(retention_workspace) -> None:
    station_id, _ = retention_workspace
    now = datetime(2026, 7, 8, 12, 0, tzinfo=timezone.utc)

    old_run = "run_old"
    boundary_run = "run_boundary"
    recent_run = "run_recent"
    _write_run(station_id, old_run, started_at=now - timedelta(days=41), completed_at=now - timedelta(days=40))
    _write_run(station_id, boundary_run, started_at=now - timedelta(days=31), completed_at=now - timedelta(days=30))
    _write_run(station_id, recent_run, started_at=now - timedelta(days=11), completed_at=now - timedelta(days=10))

    eligible = find_eligible_runs(30, station_id=station_id, now=now)
    eligible_ids = {item.run_id for item in eligible}
    assert old_run in eligible_ids
    assert boundary_run in eligible_ids
    assert recent_run not in eligible_ids


def test_find_eligible_runs_skips_in_progress(retention_workspace) -> None:
    station_id, _ = retention_workspace
    now = datetime(2026, 7, 8, tzinfo=timezone.utc)
    _write_run(
        station_id,
        "run_in_progress",
        started_at=now - timedelta(days=60),
        status="in_progress",
    )
    assert find_eligible_runs(30, station_id=station_id, now=now) == []


def test_purge_preserves_audit_and_manifest_removes_bulk(retention_workspace) -> None:
    station_id, root = retention_workspace
    started = datetime(2026, 1, 1, tzinfo=timezone.utc)
    run_id = "run_purge_test"
    run_dir = _write_run(station_id, run_id, started_at=started)

    result = purge_run_bulk_artifacts(run_dir)

    assert (run_dir / "manifest.json").is_file()
    assert (run_dir / "config_snapshot.yaml").is_file()
    assert (run_dir / "audit.jsonl").is_file()
    assert not (run_dir / "batch_results.csv").exists()
    assert not (run_dir / "docked_poses").exists()
    assert not (run_dir / "pipeline.log").exists()
    assert result.bytes_freed > 0

    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["artifacts_purged"] is True
    assert manifest.get("purged_at")
    assert manifest["config_hash"] == "abc123"

    audit_lines = (run_dir / "audit.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert audit_lines
    envelope = json.loads(audit_lines[-1])
    assert envelope.get("record", {}).get("run_id") == run_id
    assert envelope.get("hmac")

    remaining = {path.name for path in run_dir.iterdir()}
    # This run was never e-signed, so esign.jsonl is preserved-if-present only.
    # audit.head.json rides along with audit.jsonl: without it the preserved log
    # can be truncated undetectably.
    assert remaining == {
        "manifest.json",
        "config_snapshot.yaml",
        "audit.jsonl",
        "audit.head.json",
    }
    assert remaining <= set(_PRESERVED_FILENAMES)


def test_preview_retention_all_runs_eligible(retention_workspace) -> None:
    station_id, _ = retention_workspace
    now = datetime(2026, 7, 8, tzinfo=timezone.utc)
    for idx in range(3):
        _write_run(station_id, f"run_{idx}", started_at=now - timedelta(days=90 + idx))

    preview = preview_retention(30, station_id=station_id, now=now)
    assert len(preview.candidates) == 3


def test_apply_retention_policy_dry_run_does_not_delete(retention_workspace) -> None:
    station_id, _ = retention_workspace
    now = datetime(2026, 7, 8, tzinfo=timezone.utc)
    run_id = "run_dry"
    run_dir = _write_run(station_id, run_id, started_at=now - timedelta(days=45))

    result = apply_retention_policy(30, station_id=station_id, now=now, dry_run=True)
    assert len(result.purged) == 0
    assert (run_dir / "batch_results.csv").is_file()


def test_apply_retention_policy_purges_confirmed_runs(retention_workspace) -> None:
    station_id, _ = retention_workspace
    now = datetime(2026, 7, 8, tzinfo=timezone.utc)
    run_id = "run_confirm"
    run_dir = _write_run(station_id, run_id, started_at=now - timedelta(days=45))

    result = apply_retention_policy(
        30,
        station_id=station_id,
        run_ids=frozenset({run_id}),
        now=now,
        dry_run=False,
    )
    assert len(result.purged) == 1
    assert not (run_dir / "batch_results.csv").exists()
    assert (run_dir / "audit.jsonl").is_file()

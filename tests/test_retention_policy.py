"""Tests for Compliance pack retention hardening (legal hold + event retention)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from docking_pro.compliance.audit_trail import write_audit_trail
from docking_pro.compliance.pack.retention_policy import (
    apply_audit_event_retention,
    clear_legal_hold,
    get_audit_event_retention_days,
    is_on_hold,
    legal_holds_path,
    list_holds,
    purge_old_audit_events,
    set_legal_hold,
)
from docking_pro.compliance.retention import apply_retention_policy, find_eligible_runs, preview_retention
from docking_pro.db.workspace_db import init_team_db, query_audit_events
from docking_pro.paths import active_station_context, get_project_root
from docking_pro.workspace.manager import create_station


@pytest.fixture
def enterprise_tier(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")


@pytest.fixture
def retention_policy_workspace(tmp_path, monkeypatch, enterprise_tier):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    init_team_db()
    station_id = create_station("HoldTest")
    yield station_id, tmp_path


def _write_run(
    station_id: str,
    run_id: str,
    *,
    started_at: datetime,
    completed_at: datetime | None = None,
    status: str = "completed",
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
        write_audit_trail(run_dir, config, authenticated_user="chemist@example.com")
        return run_dir.resolve()


def test_legal_hold_blocks_purge(retention_policy_workspace) -> None:
    station_id, _ = retention_policy_workspace
    now = datetime(2026, 7, 8, 12, 0, tzinfo=timezone.utc)
    run_id = "run_held"
    run_dir = _write_run(station_id, run_id, started_at=now - timedelta(days=45))

    set_legal_hold(station_id, run_id, reason="litigation hold", user_id="admin@example.com")
    assert is_on_hold(station_id, run_id)
    assert legal_holds_path().is_file()

    eligible = find_eligible_runs(30, station_id=station_id, now=now)
    assert eligible == []

    preview = preview_retention(30, station_id=station_id, now=now)
    assert preview.candidates == []

    result = apply_retention_policy(
        30,
        station_id=station_id,
        run_ids=frozenset({run_id}),
        now=now,
        dry_run=False,
    )
    assert result.purged == []
    assert run_id in result.skipped_legal_hold
    assert (run_dir / "batch_results.csv").is_file()
    assert (run_dir / "audit.jsonl").is_file()


def test_clear_legal_hold_allows_purge(retention_policy_workspace) -> None:
    station_id, _ = retention_policy_workspace
    now = datetime(2026, 7, 8, 12, 0, tzinfo=timezone.utc)
    run_id = "run_cleared"
    run_dir = _write_run(station_id, run_id, started_at=now - timedelta(days=45))

    set_legal_hold(station_id, run_id, reason="temporary", user_id="admin@example.com")
    assert clear_legal_hold(station_id, run_id, user_id="admin@example.com") is True
    assert not is_on_hold(station_id, run_id)
    assert list_holds(station_id=station_id) == []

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
    assert (run_dir / "manifest.json").is_file()
    assert (run_dir / "config_snapshot.yaml").is_file()


def test_station_wide_hold_blocks_all_runs(retention_policy_workspace) -> None:
    station_id, _ = retention_policy_workspace
    now = datetime(2026, 7, 8, tzinfo=timezone.utc)
    _write_run(station_id, "run_a", started_at=now - timedelta(days=60))
    _write_run(station_id, "run_b", started_at=now - timedelta(days=50))

    set_legal_hold(station_id, None, reason="station freeze", user_id="admin@example.com")
    assert is_on_hold(station_id, "run_a")
    assert is_on_hold(station_id, "run_b")
    assert find_eligible_runs(30, station_id=station_id, now=now) == []


def test_audit_event_retention_noop_when_env_unset(retention_policy_workspace, monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS", raising=False)
    assert get_audit_event_retention_days() is None

    from docking_pro.compliance.audit_events import record_audit_event

    record_audit_event("login_success", "alice@example.com", {})
    before = len(query_audit_events())

    result = apply_audit_event_retention(user="admin@example.com")
    assert result.events_deleted == 0
    assert result.skipped_reason
    assert "DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS" in (result.skipped_reason or "")
    assert len(query_audit_events()) == before


def test_purge_old_audit_events_exports_then_deletes(retention_policy_workspace) -> None:
    from docking_pro.compliance.audit_trail import _canonical_json, _sign_record
    from docking_pro.db.workspace_db import insert_audit_event

    now = datetime(2026, 7, 8, 12, 0, tzinfo=timezone.utc)
    old_ts = (now - timedelta(days=120)).isoformat()
    recent_ts = (now - timedelta(days=5)).isoformat()

    for event_type, ts in [("login_success", old_ts), ("run_completed", recent_ts)]:
        record = {
            "event_type": event_type,
            "user": "alice@example.com",
            "detail": {},
            "recorded_at": ts,
        }
        insert_audit_event(
            event_type=event_type,
            user="alice@example.com",
            detail_json=_canonical_json(record),
            created_at=ts,
            hmac=_sign_record(record),
        )

    result = purge_old_audit_events(90, user="admin@example.com", dry_run=False, now=now)
    assert result.events_matched == 1
    assert result.events_deleted == 1
    assert result.archive_path
    assert Path(result.archive_path).is_file()

    remaining = query_audit_events()
    types = {row["event_type"] for row in remaining}
    assert "run_completed" in types
    assert "login_success" not in types
    assert "audit_events_purged" in types


@pytest.mark.parametrize("tier", ["academic", "pro"])
def test_legal_hold_and_event_purge_feature_gated(tmp_path, monkeypatch, tier: str) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    init_team_db()

    with pytest.raises(PermissionError, match="COMPLIANCE_PACK"):
        set_legal_hold("station_x", "run_1", reason="x", user_id="admin@example.com")

    with pytest.raises(PermissionError, match="COMPLIANCE_PACK"):
        purge_old_audit_events(30, user="admin@example.com")

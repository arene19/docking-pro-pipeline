"""Review findings 10#1, 10#2, 10#3: the retention path must never lose compliance records.

- 10#1: purging audit events must archive every row it deletes (no 10,000 cap),
  and delete nothing that is not in the archive.
- 10#2: a run purge must keep the run's e-signature records (``esign.jsonl``).
- 10#3: a legal hold that cannot be read must block the purge (fail closed).
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from docking_pro.compliance.audit_events import verify_audit_event
from docking_pro.compliance.audit_trail import _canonical_json, _sign_record, write_audit_trail
from docking_pro.compliance.pack import retention_policy
from docking_pro.compliance.pack.retention_policy import (
    LegalHoldStoreError,
    is_on_hold,
    legal_holds_path,
    list_holds,
    purge_old_audit_events,
    set_legal_hold,
)
from docking_pro.compliance.retention import (
    LegalHoldCheckError,
    apply_retention_policy,
    find_eligible_runs,
    preview_retention,
)
from docking_pro.db.workspace_db import init_team_db, query_audit_events
from docking_pro.paths import active_station_context, get_project_root
from docking_pro.workspace.manager import create_station

NOW = datetime(2026, 7, 8, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    init_team_db()
    station_id = create_station("DataLoss")
    yield station_id
    get_project_root.cache_clear()


def _bulk_insert_events(count: int, created_at: str, *, event_type: str = "login_success") -> None:
    """Insert signed audit events in one transaction (fast enough for 10k+ rows)."""
    from docking_pro.db.workspace_db import _connect

    rows = []
    for index in range(count):
        record = {
            "event_type": event_type,
            "user": f"user{index}@example.com",
            "detail": {"n": index},
            "recorded_at": created_at,
        }
        rows.append((event_type, record["user"], _canonical_json(record), created_at, _sign_record(record)))
    with _connect() as conn:
        conn.executemany(
            "INSERT INTO audit_events (event_type, user, detail_json, created_at, hmac) VALUES (?, ?, ?, ?, ?)",
            rows,
        )


def _old_ts() -> str:
    return (NOW - timedelta(days=200)).isoformat()


def _recent_ts() -> str:
    return (NOW - timedelta(days=5)).isoformat()


def _event_types() -> set[str]:
    return {row["event_type"] for row in query_audit_events(limit=1_000_000)}


# --- 10#1: audit-event purge ------------------------------------------------------


def test_purge_archives_every_row_beyond_10000(workspace) -> None:
    """More than 10,000 old events: every deleted row must be in the archive."""
    total = 10_050
    _bulk_insert_events(total, _old_ts())
    _bulk_insert_events(3, _recent_ts(), event_type="run_completed")

    result = purge_old_audit_events(90, user="admin@example.com", now=NOW)

    assert result.events_matched == total
    assert result.events_deleted == total
    lines = Path(result.archive_path).read_text(encoding="utf-8").splitlines()
    assert len(lines) == total
    # The archive keeps each row's stored signature, so it can be re-verified.
    for line in (lines[0], lines[-1]):
        verify_audit_event(json.loads(line))
    assert {json.loads(line)["id"] for line in lines} == set(result.deleted_ids)

    remaining = query_audit_events(limit=1_000_000)
    assert {row["event_type"] for row in remaining} == {"run_completed", "audit_events_purged"}


def test_purge_deletes_nothing_when_archive_is_incomplete(workspace, monkeypatch) -> None:
    _bulk_insert_events(5, _old_ts())
    real_writer = retention_policy._write_audit_archive

    def _short_archive(rows, reference):
        return real_writer(rows[:3], reference)  # simulate a truncated write

    monkeypatch.setattr(retention_policy, "_write_audit_archive", _short_archive)
    with pytest.raises(RuntimeError, match="nothing was deleted"):
        purge_old_audit_events(90, user="admin@example.com", now=NOW)
    assert len(query_audit_events(limit=1_000_000)) == 5


def test_second_purge_in_same_second_keeps_first_archive(workspace) -> None:
    _bulk_insert_events(2, _old_ts())
    first = purge_old_audit_events(90, user="admin@example.com", now=NOW)
    _bulk_insert_events(1, _old_ts(), event_type="role_changed")
    second = purge_old_audit_events(90, user="admin@example.com", now=NOW)

    assert first.archive_path != second.archive_path
    assert len(Path(first.archive_path).read_text(encoding="utf-8").splitlines()) == 2
    assert "role_changed" in Path(second.archive_path).read_text(encoding="utf-8")


def test_purge_archives_tampered_rows_verbatim_and_counts_them(workspace) -> None:
    from docking_pro.db.workspace_db import _connect

    _bulk_insert_events(2, _old_ts())
    with _connect() as conn:
        conn.execute("UPDATE audit_events SET hmac = 'forged' WHERE id = (SELECT MIN(id) FROM audit_events)")

    result = purge_old_audit_events(90, user="admin@example.com", now=NOW)

    assert result.integrity_failures == 1
    archived = [json.loads(line) for line in Path(result.archive_path).read_text(encoding="utf-8").splitlines()]
    assert len(archived) == 2
    assert any(row["hmac"] == "forged" for row in archived)


def test_dry_run_deletes_and_archives_nothing(workspace) -> None:
    _bulk_insert_events(3, _old_ts())
    result = purge_old_audit_events(90, user="admin@example.com", dry_run=True, now=NOW)
    assert result.events_matched == 3
    assert result.archive_path is None
    assert len(query_audit_events(limit=1_000_000)) == 3


# --- helpers for run purges ---------------------------------------------------------


def _write_run(station_id: str, run_id: str, *, audit: bool = True) -> Path:
    with active_station_context(station_id):
        from docking_pro.paths import rel

        run_dir = rel("runs", run_id)
        run_dir.mkdir(parents=True, exist_ok=True)
        started = NOW - timedelta(days=45)
        manifest = {
            "run_id": run_id,
            "started_at": started.isoformat(),
            "completed_at": (started + timedelta(hours=1)).isoformat(),
            "status": "completed",
        }
        (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (run_dir / "config_snapshot.yaml").write_text("project_name: Test\n", encoding="utf-8")
        (run_dir / "batch_results.csv").write_text("ligand,score\na,-7.0\n", encoding="utf-8")
        if audit:
            write_audit_trail(
                run_dir,
                {"project_name": "Test", "ligands": {"a": "CCO"}},
                authenticated_user="chemist@example.com",
            )
        return run_dir.resolve()


# --- 10#2: e-signature records survive a purge -----------------------------------------


def test_run_purge_keeps_esign_records(workspace) -> None:
    from docking_pro.compliance.pack.esign import append_esign_sidecar, create_esign_record

    run_id = "run_signed"
    run_dir = _write_run(workspace, run_id)
    record = create_esign_record(
        signer_user_id="qa@example.com",
        signer_display_name="QA Reviewer",
        meaning="approved",
        artifact_sha256="a" * 64,
        artifact_kind="audit_certificate",
        run_id=run_id,
        station_id=workspace,
    )
    esign_path = append_esign_sidecar(run_dir, record)
    signed_bytes = esign_path.read_bytes()

    result = apply_retention_policy(30, station_id=workspace, now=NOW)

    assert [p.run_id for p in result.purged] == [run_id]
    assert not (run_dir / "batch_results.csv").exists()
    assert esign_path.is_file()
    assert esign_path.read_bytes() == signed_bytes


# --- 10#3: legal hold fails closed ---------------------------------------------------------


def test_missing_hold_file_means_no_holds(workspace) -> None:
    assert not legal_holds_path().exists()
    assert list_holds() == []
    _write_run(workspace, "run_free")
    assert [c.run_id for c in find_eligible_runs(30, station_id=workspace, now=NOW)] == ["run_free"]


@pytest.mark.parametrize(
    "corrupt",
    ['{"holds": [{"station_id": "x"', "not json", '{"updated_at": "2026-01-01"}', "[]"],
    ids=["half-written", "garbage", "no-holds-key", "wrong-shape"],
)
def test_corrupt_hold_file_blocks_purge(workspace, corrupt: str) -> None:
    run_dir = _write_run(workspace, "run_held")
    set_legal_hold(workspace, "run_held", reason="litigation", user_id="admin@example.com")
    legal_holds_path().write_text(corrupt, encoding="utf-8")

    with pytest.raises(LegalHoldStoreError):
        is_on_hold(workspace, "run_held")
    with pytest.raises(LegalHoldCheckError):
        preview_retention(30, station_id=workspace, now=NOW)
    with pytest.raises(LegalHoldCheckError):
        apply_retention_policy(30, station_id=workspace, now=NOW)
    assert (run_dir / "batch_results.csv").is_file()


def test_unreadable_hold_file_blocks_purge(workspace, monkeypatch) -> None:
    run_dir = _write_run(workspace, "run_held")
    set_legal_hold(workspace, "run_held", reason="litigation", user_id="admin@example.com")
    path = legal_holds_path()
    real_read_text = Path.read_text

    def _locked(self, *args, **kwargs):
        if self == path:
            raise PermissionError("file is locked by another process")
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _locked)
    with pytest.raises(LegalHoldCheckError):
        apply_retention_policy(30, station_id=workspace, now=NOW)
    assert (run_dir / "batch_results.csv").is_file()


def test_any_error_in_hold_check_blocks_purge(workspace, monkeypatch) -> None:
    run_dir = _write_run(workspace, "run_any")

    def _boom(*_args, **_kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(retention_policy, "is_on_hold", _boom)
    with pytest.raises(LegalHoldCheckError):
        apply_retention_policy(30, station_id=workspace, now=NOW)
    assert (run_dir / "batch_results.csv").is_file()


def test_setting_a_hold_never_overwrites_an_unreadable_store(workspace) -> None:
    set_legal_hold(workspace, "run_a", reason="first", user_id="admin@example.com")
    path = legal_holds_path()
    path.write_text('{"holds": [{"station_id": "' + workspace + '", "run_id": "run_a"', encoding="utf-8")
    before = path.read_bytes()

    with pytest.raises(LegalHoldStoreError):
        set_legal_hold(workspace, "run_b", reason="second", user_id="admin@example.com")
    with pytest.raises(LegalHoldStoreError):
        retention_policy.clear_legal_hold(workspace, "run_a", user_id="admin@example.com")
    assert path.read_bytes() == before


def test_station_wide_hold_covers_runs_with_unusual_ids(workspace) -> None:
    """A run folder whose name fails run-id validation is still under a station hold."""
    run_dir = _write_run(workspace, "run_2026.01.01", audit=False)
    set_legal_hold(workspace, None, reason="station hold", user_id="admin@example.com")

    assert is_on_hold(workspace, "run_2026.01.01")
    result = apply_retention_policy(30, station_id=workspace, now=NOW)
    assert result.purged == []
    assert (run_dir / "batch_results.csv").is_file()

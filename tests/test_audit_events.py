"""Tests for the centralized audit-event stream (Task 2)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from docking_pro.compliance.audit_events import (
    export_audit_events_bytes,
    is_audit_strict,
    list_verified_audit_events,
    record_audit_event,
    verify_audit_event,
)
from docking_pro.compliance.audit_trail import AuditIntegrityError
from docking_pro.db.workspace_db import init_team_db, query_audit_events


@pytest.fixture
def team_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import get_project_root

    get_project_root.cache_clear()
    init_team_db()
    yield tmp_path


def test_record_audit_event_appends_signed_row(team_db) -> None:
    record = record_audit_event("login_success", "alice@example.com", {"role": "chemist"})
    assert record["event_type"] == "login_success"
    assert record["user"] == "alice@example.com"

    rows = query_audit_events()
    assert len(rows) == 1
    assert rows[0]["event_type"] == "login_success"
    assert rows[0]["hmac"]
    verify_audit_event(rows[0])


def test_tampered_audit_event_row_is_rejected(team_db) -> None:
    record_audit_event("role_changed", "admin@example.com", {"target_user": "bob@example.com"})
    rows = query_audit_events()
    row = dict(rows[0])
    payload = json.loads(row["detail_json"])
    payload["detail"]["target_user"] = "evil@example.com"
    row["detail_json"] = json.dumps(payload)

    with pytest.raises(AuditIntegrityError):
        verify_audit_event(row)


def test_list_verified_audit_events_fail_closed_on_tamper(team_db) -> None:
    record_audit_event("station_deleted", "admin@example.com", {"station_id": "Alpha"})
    rows = query_audit_events()
    # Tamper the stored HMAC directly.
    from docking_pro.db.workspace_db import _connect

    with _connect() as conn:
        conn.execute("UPDATE audit_events SET hmac = ? WHERE id = ?", ("deadbeef", rows[0]["id"]))

    with pytest.raises(AuditIntegrityError):
        list_verified_audit_events()


def test_export_audit_events_bytes_filters_by_date_range(team_db) -> None:
    old_ts = (datetime.now(timezone.utc) - timedelta(days=120)).isoformat()
    recent_ts = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()

    from docking_pro.compliance.audit_trail import _canonical_json, _sign_record
    from docking_pro.db.workspace_db import insert_audit_event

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

    start = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    exported = export_audit_events_bytes(start=start, fmt="jsonl").decode("utf-8").strip().splitlines()
    assert len(exported) == 1
    assert "run_completed" in exported[0]
    assert "login_success" not in exported[0]


def test_export_audit_events_bytes_csv_format(team_db) -> None:
    record_audit_event("login_pending", "new@example.com", {"role": "pending"})
    csv_bytes = export_audit_events_bytes(fmt="csv")
    text = csv_bytes.decode("utf-8")
    assert "event_type" in text.splitlines()[0]
    assert "login_pending" in text
    assert "new@example.com" in text


def test_export_audit_events_bytes_jsonl_format(team_db) -> None:
    record_audit_event("station_access_granted", "admin@example.com", {"station_id": "Alpha"})
    lines = export_audit_events_bytes(fmt="jsonl").decode("utf-8").strip().splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["event_type"] == "station_access_granted"
    assert parsed["detail"]["station_id"] == "Alpha"


def test_csv_export_formula_safe(team_db) -> None:
    record_audit_event("@login_alert", "=cmd|'/c calc'!A0", {})
    csv_bytes = export_audit_events_bytes(fmt="csv")
    text = csv_bytes.decode("utf-8")
    lines = text.strip().splitlines()
    data_row = lines[1]
    assert "'@login_alert" in data_row
    assert ",'=cmd" in data_row


def test_production_requires_hmac_key(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.delenv("DOCKING_PRO_AUDIT_HMAC_KEY", raising=False)
    from docking_pro.compliance.audit_trail import _audit_hmac_key
    from docking_pro.licensing.license_manager import ProductionDeployError

    with pytest.raises(ProductionDeployError, match="DOCKING_PRO_AUDIT_HMAC_KEY"):
        _audit_hmac_key()


def test_summarize_audit_events_integrity_reports_partial_on_tamper(team_db) -> None:
    from docking_pro.compliance.audit_events import summarize_audit_events_integrity
    from docking_pro.db.workspace_db import _connect

    record_audit_event("login_success", "alice@example.com", {})
    record_audit_event("role_changed", "admin@example.com", {"target_user": "bob@example.com"})
    rows = query_audit_events()
    with _connect() as conn:
        conn.execute("UPDATE audit_events SET hmac = ? WHERE id = ?", ("deadbeef", rows[1]["id"]))

    verified, total, error = summarize_audit_events_integrity()
    assert total == 2
    assert verified == 1
    assert error is not None


def test_upsert_run_status_records_run_started_audit_event(team_db, monkeypatch) -> None:
    from docking_pro.db.workspace_db import query_audit_events
    from docking_pro.pipeline.orchestrator import _upsert_run_status

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    _upsert_run_status(
        run_id="run_test_001",
        project_name="Audit Orchestrator Test",
        status="in_progress",
        manifest_path="/tmp/manifest.json",
    )
    events = query_audit_events(event_type="run_started")
    assert len(events) == 1


def test_upsert_run_status_records_run_completed_audit_event(team_db, monkeypatch) -> None:
    from docking_pro.db.workspace_db import query_audit_events
    from docking_pro.pipeline.orchestrator import _upsert_run_status

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    _upsert_run_status(
        run_id="run_test_completed",
        project_name="Completed Run",
        status="completed",
        manifest_path="/tmp/manifest.json",
    )
    events = query_audit_events(event_type="run_completed")
    assert len(events) == 1
    assert "run_test_completed" in events[0]["detail_json"]


@pytest.mark.parametrize("tier", ["academic", "pro"])
def test_upsert_run_status_skips_audit_events_on_non_enterprise_tier(team_db, monkeypatch, tier: str) -> None:
    """Regression: Academic/Pro installs must not write central audit events on run status."""
    from docking_pro.db.workspace_db import query_audit_events
    from docking_pro.pipeline.orchestrator import _upsert_run_status

    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    _upsert_run_status(
        run_id="run_academic",
        project_name="No Audit",
        status="completed",
        manifest_path="/tmp/manifest.json",
    )
    assert query_audit_events() == []

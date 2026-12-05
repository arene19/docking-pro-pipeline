"""Retention hardening: legal hold + optional audit-event retention.

Builds on :mod:`docking_pro.compliance.retention` (the purge engine) without
rewriting it. Legal holds live in a JSON file so we avoid a ``_team.db``
schema migration. Audit-event retention is a **callable only** — customers
schedule it (cron/systemd/etc.); this package does not run a daemon.

Environment variables
---------------------
``DOCKING_PRO_RETENTION_DAYS``
    Existing bulk-artifact retention threshold (days). Read by
    :func:`docking_pro.compliance.retention.get_retention_days`. When set,
    Admin preview/apply purge runs older than this many days (audit
    tombstones preserved). Legal holds still block purge of held runs.

``DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS``
    Optional retention for the central ``audit_events`` SQLite stream.
    When unset or invalid, :func:`purge_old_audit_events` / 
    :func:`apply_audit_event_retention` are no-ops (or require an explicit
    ``days`` argument). When set to a positive integer, scheduled callers
    may purge events older than N days (export snapshot first).

Hold storage
------------
``<DOCKING_PRO_ROOT>/workspaces/_compliance/legal_holds.json``

Gated on ``Feature.COMPLIANCE_PACK`` for mutating helpers and event purge.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from docking_pro.compliance.audit_events import export_audit_events_bytes, record_audit_event
from docking_pro.compliance.audit_trail import _safe_run_id
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import get_project_root, validate_station_id

logger = get_logger(__name__)

_RETENTION_ENV = "DOCKING_PRO_RETENTION_DAYS"
_AUDIT_EVENT_RETENTION_ENV = "DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS"
_HOLDS_REL = ("workspaces", "_compliance", "legal_holds.json")
_ARCHIVE_REL = ("workspaces", "_compliance", "audit_events_archive")

_holds_lock = threading.Lock()


@dataclass(frozen=True)
class LegalHold:
    """One legal-hold entry (station-wide when ``run_id`` is ``None``)."""

    station_id: str
    run_id: str | None
    reason: str
    user_id: str
    held_at: str


@dataclass
class AuditEventPurgeResult:
    """Outcome of an audit-event retention purge (callable / scheduled)."""

    retention_days: int | None
    dry_run: bool
    cutoff_iso: str | None = None
    events_matched: int = 0
    events_deleted: int = 0
    archive_path: str | None = None
    skipped_reason: str | None = None
    deleted_ids: list[int] = field(default_factory=list)


def _require_compliance_pack(action: str) -> None:
    if not get_tier_manager().is_feature_enabled(Feature.COMPLIANCE_PACK):
        raise PermissionError(
            f"{action} requires Feature.COMPLIANCE_PACK "
            "(Enterprise Compliance & validation pack)."
        )


def legal_holds_path() -> Path:
    """Return the on-disk path of the legal-hold store."""
    return get_project_root().joinpath(*_HOLDS_REL)


def audit_events_archive_dir() -> Path:
    """Return the directory used for pre-delete audit-event export snapshots."""
    return get_project_root().joinpath(*_ARCHIVE_REL)


def get_audit_event_retention_days() -> int | None:
    """Return configured audit-event retention days, or ``None`` when disabled."""
    raw = os.environ.get(_AUDIT_EVENT_RETENTION_ENV, "").strip()
    if not raw:
        return None
    try:
        days = int(raw)
    except ValueError:
        return None
    return days if days > 0 else None


def _normalize_run_id(run_id: str | None) -> str | None:
    if run_id is None:
        return None
    return _safe_run_id(run_id)


def _hold_key(station_id: str, run_id: str | None) -> tuple[str, str | None]:
    return (station_id, run_id)


def _load_holds_unlocked(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not read legal holds file %s: %s", path, exc)
        return []
    holds = payload.get("holds") if isinstance(payload, dict) else None
    if not isinstance(holds, list):
        return []
    return [item for item in holds if isinstance(item, dict)]


def _write_holds_unlocked(path: Path, holds: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    payload = {"holds": holds, "updated_at": datetime.now(timezone.utc).isoformat()}
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def _row_to_hold(row: dict[str, Any]) -> LegalHold | None:
    station_id = str(row.get("station_id") or "").strip()
    if not station_id:
        return None
    raw_run = row.get("run_id")
    run_id = None if raw_run in (None, "") else str(raw_run)
    return LegalHold(
        station_id=station_id,
        run_id=run_id,
        reason=str(row.get("reason") or ""),
        user_id=str(row.get("user_id") or ""),
        held_at=str(row.get("held_at") or ""),
    )


def list_holds(*, station_id: str | None = None) -> list[LegalHold]:
    """Return active legal holds, optionally filtered by station."""
    path = legal_holds_path()
    with _holds_lock:
        rows = _load_holds_unlocked(path)
    holds: list[LegalHold] = []
    for row in rows:
        hold = _row_to_hold(row)
        if hold is None:
            continue
        if station_id is not None and hold.station_id != station_id:
            continue
        holds.append(hold)
    return holds


def is_on_hold(station_id: str, run_id: str) -> bool:
    """Return True when a station-wide or run-specific legal hold applies.

    Always consults the hold file (even if ``COMPLIANCE_PACK`` is off) so a
    previously placed hold continues to block purge.
    """
    try:
        sid = validate_station_id(station_id)
        rid = _safe_run_id(run_id)
    except ValueError:
        return False
    for hold in list_holds(station_id=sid):
        if hold.run_id is None or hold.run_id == rid:
            return True
    return False


def is_on_legal_hold(station_id: str, run_id: str) -> bool:
    """Alias for :func:`is_on_hold` (Chat 0 stub name)."""
    return is_on_hold(station_id, run_id)


def set_legal_hold(
    station_id: str,
    run_id: str | None,
    *,
    reason: str,
    user_id: str,
) -> LegalHold:
    """Place a legal hold on a station (all runs) or a specific run.

    Requires ``Feature.COMPLIANCE_PACK``. ``run_id=None`` holds the entire
    station. Replaces any existing hold with the same ``(station_id, run_id)``.
    """
    _require_compliance_pack("Legal hold")
    sid = validate_station_id(station_id)
    rid = _normalize_run_id(run_id)
    reason_text = (reason or "").strip()
    if not reason_text:
        raise ValueError("reason is required for legal hold")
    user = (user_id or "").strip()
    if not user:
        raise ValueError("user_id is required for legal hold")

    held_at = datetime.now(timezone.utc).isoformat()
    entry = {
        "station_id": sid,
        "run_id": rid,
        "reason": reason_text,
        "user_id": user,
        "held_at": held_at,
    }
    path = legal_holds_path()
    with _holds_lock:
        rows = _load_holds_unlocked(path)
        key = _hold_key(sid, rid)
        kept: list[dict[str, Any]] = []
        for row in rows:
            row_sid = str(row.get("station_id") or "")
            raw = row.get("run_id")
            row_rid = None if raw in (None, "") else str(raw)
            if _hold_key(row_sid, row_rid) == key:
                continue
            kept.append(row)
        kept.append(entry)
        _write_holds_unlocked(path, kept)

    hold = LegalHold(
        station_id=sid,
        run_id=rid,
        reason=reason_text,
        user_id=user,
        held_at=held_at,
    )
    try:
        record_audit_event(
            "legal_hold_set",
            user,
            {
                "station_id": sid,
                "run_id": rid,
                "reason": reason_text,
            },
        )
    except Exception as exc:  # noqa: BLE001 — best-effort audit
        logger.warning("Could not record legal_hold_set audit event: %s", exc)
    return hold


def clear_legal_hold(station_id: str, run_id: str | None, *, user_id: str) -> bool:
    """Clear a legal hold. Returns True if a matching hold was removed."""
    _require_compliance_pack("Clear legal hold")
    sid = validate_station_id(station_id)
    rid = _normalize_run_id(run_id)
    user = (user_id or "").strip() or "system"
    path = legal_holds_path()
    removed = False
    with _holds_lock:
        rows = _load_holds_unlocked(path)
        key = _hold_key(sid, rid)
        kept: list[dict[str, Any]] = []
        for row in rows:
            row_sid = str(row.get("station_id") or "")
            raw = row.get("run_id")
            row_rid = None if raw in (None, "") else str(raw)
            if _hold_key(row_sid, row_rid) == key:
                removed = True
                continue
            kept.append(row)
        if removed:
            _write_holds_unlocked(path, kept)

    if removed:
        try:
            record_audit_event(
                "legal_hold_cleared",
                user,
                {"station_id": sid, "run_id": rid},
            )
        except Exception as exc:  # noqa: BLE001 — best-effort audit
            logger.warning("Could not record legal_hold_cleared audit event: %s", exc)
    return removed


def purge_old_audit_events(
    days: int,
    *,
    user: str = "system",
    dry_run: bool = False,
    now: datetime | None = None,
) -> AuditEventPurgeResult:
    """Export-then-delete central audit events older than ``days``.

    Requires ``Feature.COMPLIANCE_PACK``. Does **not** read the env var itself —
    pass ``days`` explicitly, or use :func:`apply_audit_event_retention` which
    no-ops when ``DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS`` is unset.

    Before delete, writes a JSONL snapshot under
    ``workspaces/_compliance/audit_events_archive/``. Schedule this callable
    externally; the app does not auto-purge on a timer.
    """
    _require_compliance_pack("Audit-event retention purge")
    if days <= 0:
        return AuditEventPurgeResult(
            retention_days=days,
            dry_run=dry_run,
            skipped_reason="days must be positive",
        )

    reference = now or datetime.now(timezone.utc)
    cutoff = reference - timedelta(days=days)
    # Exclusive upper bound for "older than N days": created_at < cutoff
    # query_audit_events uses created_at <= end, so use cutoff - 1µs via
    # ISO string just under cutoff by using end = cutoff.isoformat() with
    # a strict delete of created_at < cutoff in SQL.
    cutoff_iso = cutoff.isoformat()

    from docking_pro.db.workspace_db import (
        delete_audit_events_before,
        query_audit_events_before,
    )

    rows = query_audit_events_before(cutoff_iso)
    matched = len(rows)
    if matched == 0:
        return AuditEventPurgeResult(
            retention_days=days,
            dry_run=dry_run,
            cutoff_iso=cutoff_iso,
            events_matched=0,
            events_deleted=0,
        )

    archive_path: str | None = None
    if not dry_run:
        archive_dir = audit_events_archive_dir()
        archive_dir.mkdir(parents=True, exist_ok=True)
        stamp = reference.strftime("%Y%m%dT%H%M%SZ")
        archive_file = archive_dir / f"audit_events_before_{stamp}.jsonl"
        # Prefer verified export when possible; fall back to raw row dump.
        try:
            # end exclusive-ish: export everything up to cutoff
            payload = export_audit_events_bytes(end=cutoff_iso, fmt="jsonl")
            # export uses <= end; filter to strictly older than cutoff
            lines = []
            for line in payload.decode("utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                recorded = str(record.get("recorded_at") or "")
                if recorded and recorded < cutoff_iso:
                    lines.append(line)
            archive_file.write_text(
                ("\n".join(lines) + ("\n" if lines else "")),
                encoding="utf-8",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Verified export failed (%s); writing raw audit_events snapshot",
                exc,
            )
            raw_lines = [json.dumps(dict(row), sort_keys=True) for row in rows]
            archive_file.write_text(
                ("\n".join(raw_lines) + ("\n" if raw_lines else "")),
                encoding="utf-8",
            )
        archive_path = str(archive_file)

        deleted = delete_audit_events_before(cutoff_iso)
        try:
            record_audit_event(
                "audit_events_purged",
                user,
                {
                    "retention_days": days,
                    "cutoff": cutoff_iso,
                    "events_deleted": deleted,
                    "archive_path": archive_path,
                },
            )
        except Exception as exc:  # noqa: BLE001 — best-effort audit
            logger.warning("Could not record audit_events_purged event: %s", exc)

        return AuditEventPurgeResult(
            retention_days=days,
            dry_run=False,
            cutoff_iso=cutoff_iso,
            events_matched=matched,
            events_deleted=deleted,
            archive_path=archive_path,
            deleted_ids=[int(row["id"]) for row in rows if "id" in row],
        )

    return AuditEventPurgeResult(
        retention_days=days,
        dry_run=True,
        cutoff_iso=cutoff_iso,
        events_matched=matched,
        events_deleted=0,
        deleted_ids=[int(row["id"]) for row in rows if "id" in row],
    )


def apply_audit_event_retention(
    *,
    user: str = "system",
    dry_run: bool = False,
    now: datetime | None = None,
) -> AuditEventPurgeResult:
    """Purge old audit events using ``DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS``.

    No-op (without error) when the env var is unset/invalid. Still requires
    ``Feature.COMPLIANCE_PACK`` when a purge would run.
    """
    days = get_audit_event_retention_days()
    if days is None:
        return AuditEventPurgeResult(
            retention_days=None,
            dry_run=dry_run,
            skipped_reason=f"{_AUDIT_EVENT_RETENTION_ENV} unset or invalid",
        )
    return purge_old_audit_events(days, user=user, dry_run=dry_run, now=now)


# Re-export for discoverability next to the new env var docs.
__all__ = [
    "AuditEventPurgeResult",
    "LegalHold",
    "apply_audit_event_retention",
    "audit_events_archive_dir",
    "clear_legal_hold",
    "get_audit_event_retention_days",
    "is_on_hold",
    "is_on_legal_hold",
    "legal_holds_path",
    "list_holds",
    "purge_old_audit_events",
    "set_legal_hold",
    "_AUDIT_EVENT_RETENTION_ENV",
    "_RETENTION_ENV",
]

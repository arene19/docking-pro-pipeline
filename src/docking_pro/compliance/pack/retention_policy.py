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

from docking_pro.compliance.audit_events import (
    record_audit_event_best_effort,
    refuse_if_audit_unsigned_under_strict,
    verify_audit_event,
)
from docking_pro.compliance.audit_trail import AuditIntegrityError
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


class LegalHoldStoreError(RuntimeError):
    """The legal-hold store exists but cannot be read, so no hold can be ruled out.

    Raised instead of treating the store as empty: a purge must not run, and a
    hold must not be written, while existing holds are unknown (fail closed).
    """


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
    # Rows whose HMAC no longer verifies. They are archived verbatim (with
    # their stored signature, so the archive still shows the mismatch).
    integrity_failures: int = 0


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
    """Return the stored hold rows; ``[]`` only when no hold file exists.

    Raises :class:`LegalHoldStoreError` when the file exists but is unreadable
    (locked, permission denied), half-written or malformed. Treating that as
    "no holds" would let retention purge held runs, and would let the next
    set/clear overwrite the file and drop every existing hold.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise LegalHoldStoreError(f"Legal-hold store {path} could not be read: {exc}") from exc
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LegalHoldStoreError(f"Legal-hold store {path} is not valid JSON: {exc}") from exc
    holds = payload.get("holds") if isinstance(payload, dict) else None
    if not isinstance(holds, list):
        raise LegalHoldStoreError(f"Legal-hold store {path} has no 'holds' list")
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
    previously placed hold continues to block purge. Raises
    :class:`LegalHoldStoreError` when the hold file cannot be read.
    """
    try:
        sid = validate_station_id(station_id)
    except ValueError:
        return False  # holds are only ever stored under a valid station id
    try:
        rid: str | None = _safe_run_id(run_id)
    except ValueError:
        rid = None  # no run-specific hold can match, but a station-wide one still does
    for hold in list_holds(station_id=sid):
        if hold.run_id is None or (rid is not None and hold.run_id == rid):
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
    # Strict + no audit key: refuse before anything changes. Left to the audit call
    # below, the change would already be on disk when the 503 arrives.
    refuse_if_audit_unsigned_under_strict()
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
    record_audit_event_best_effort(
        "legal_hold_set",
        user,
        {
            "station_id": sid,
            "run_id": rid,
            "reason": reason_text,
        },
        context=f"legal hold on {sid}/{rid}",
        logger=logger,
    )
    return hold


def clear_legal_hold(station_id: str, run_id: str | None, *, user_id: str) -> bool:
    """Clear a legal hold. Returns True if a matching hold was removed."""
    _require_compliance_pack("Clear legal hold")
    # Strict + no audit key: refuse before anything changes. Left to the audit call
    # below, the change would already be on disk when the 503 arrives.
    refuse_if_audit_unsigned_under_strict()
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
        record_audit_event_best_effort(
            "legal_hold_cleared",
            user,
            {"station_id": sid, "run_id": rid},
            context=f"legal hold on {sid}/{rid}",
            logger=logger,
        )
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

    Before delete, writes every matching row verbatim (signature included) to
    a JSONL archive under ``workspaces/_compliance/audit_events_archive/``,
    re-reads it, and deletes only the row ids found in it. If the archive does
    not hold every matched row, nothing is deleted. Schedule this callable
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
    # "Older than N days" is strictly created_at < cutoff.
    cutoff_iso = cutoff.isoformat()

    from docking_pro.db.workspace_db import (
        delete_audit_events_by_ids,
        query_audit_events_before,
    )

    # Every matching row, unpaged: the archive must hold exactly what is deleted.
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

    row_ids = [int(row["id"]) for row in rows]
    integrity_failures = 0
    # Without the audit key verification itself refuses (ProductionDeployError, not an
    # integrity failure), so on a customer deploy with no key this purge never reaches the
    # archive or the delete, strict or not.
    for row in rows:
        try:
            verify_audit_event(row)
        except AuditIntegrityError:
            integrity_failures += 1
    if integrity_failures:
        logger.warning(
            "%d of %d audit events before %s fail HMAC verification; archiving them verbatim",
            integrity_failures,
            matched,
            cutoff_iso,
        )

    if not dry_run:
        archive_file = _write_audit_archive(rows, reference)
        archive_path = str(archive_file)
        archived_ids = _archived_row_ids(archive_file)
        if archived_ids != row_ids:
            raise RuntimeError(
                f"Audit-event archive {archive_file} holds {len(archived_ids)} rows, "
                f"expected {matched}; nothing was deleted."
            )

        # Delete only the rows that are in the archive.
        deleted = delete_audit_events_by_ids(archived_ids)
        # This is the audit of an audit deletion. Swallowing its failure leaves
        # rows gone with nothing saying who removed them or when, which is the
        # one case DOCKING_PRO_AUDIT_STRICT most obviously exists for.
        record_audit_event_best_effort(
            "audit_events_purged",
            user,
            {
                "retention_days": days,
                "cutoff": cutoff_iso,
                "events_deleted": deleted,
                "archive_path": archive_path,
                "integrity_failures": integrity_failures,
            },
            context=f"{deleted} audit event(s) deleted",
            logger=logger,
        )

        return AuditEventPurgeResult(
            retention_days=days,
            dry_run=False,
            cutoff_iso=cutoff_iso,
            events_matched=matched,
            events_deleted=deleted,
            archive_path=archive_path,
            deleted_ids=archived_ids,
            integrity_failures=integrity_failures,
        )

    return AuditEventPurgeResult(
        retention_days=days,
        dry_run=True,
        cutoff_iso=cutoff_iso,
        events_matched=matched,
        events_deleted=0,
        deleted_ids=row_ids,
        integrity_failures=integrity_failures,
    )


def _write_audit_archive(rows: list[dict[str, Any]], reference: datetime) -> Path:
    """Write ``rows`` verbatim (signature included) to a new archive file.

    One JSON object per line, holding the stored columns (``id``,
    ``detail_json``, ``hmac``, ...), so each line can be re-verified with
    :func:`docking_pro.compliance.audit_events.verify_audit_event` after the
    database rows are gone. Created exclusively, so a second purge in the same
    second gets a new name instead of overwriting an earlier archive. A crash
    mid-write leaves a partial file but deletes nothing: the caller re-reads
    the archive and deletes only the rows it finds there.
    """
    archive_dir = audit_events_archive_dir()
    archive_dir.mkdir(parents=True, exist_ok=True)
    stamp = reference.strftime("%Y%m%dT%H%M%SZ")
    payload = "".join(json.dumps(dict(row), sort_keys=True) + "\n" for row in rows)
    suffix = 0
    while True:
        name = f"audit_events_before_{stamp}" + (f"_{suffix}" if suffix else "") + ".jsonl"
        target = archive_dir / name
        try:
            handle = open(target, "x", encoding="utf-8")
        except FileExistsError:
            suffix += 1
            continue
        with handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        return target


def _archived_row_ids(archive_file: Path) -> list[int]:
    """Re-read an archive and return the row ids it holds, in order."""
    ids: list[int] = []
    with open(archive_file, encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                ids.append(int(json.loads(line)["id"]))
    return ids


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
    "LegalHoldStoreError",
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

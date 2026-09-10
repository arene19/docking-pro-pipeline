"""Centralized, cross-run audit **event** stream — signed, append-only, queryable.

Distinct from :mod:`docking_pro.compliance.audit_trail`'s per-run
``audit.jsonl`` (config/SMILES/receptor hash fingerprints for GLP-style run
reproducibility, one file per run directory — left untouched by this
module). This module answers a different question: "what happened,
chronologically, across *every* run/user/station on this install" — run
starts/completions/failures, logins, role changes, and station-access
grants/revocations/deletions — so an Admin can export a single stream for
their security team's SIEM ingestion pipeline.

Storage choice: a SQLite table (``audit_events`` in the existing
``_team.db``, see :mod:`docking_pro.db.workspace_db`), **not** a second
JSONL file. Weighed both; a table won out for three reasons:

1. Date-range export ("all events in the last 90 days") is a single indexed
   ``WHERE created_at BETWEEN ? AND ?`` here. A JSONL stream would need its
   own rotation/directory convention that doesn't exist yet for *cross-run*
   events — unlike the per-run ``audit.jsonl``, which naturally gets one
   file per run directory for free, these events (logins, role changes)
   have no run directory to live in at all.
2. ``_team.db`` already owns the ``users``/``runs``/``station_access``
   tables this stream cross-references (``granted_by`` emails, ``run_id``s,
   ``station_id``s) — one store, one lifecycle, no second file to keep in
   sync or back up separately.
3. Tamper evidence doesn't require a file: each row's HMAC covers its own
   canonical-JSON payload, reusing ``_sign_record``/``_audit_hmac_key`` from
   ``audit_trail.py`` verbatim (no new crypto, per the product spec).

The trade-off is that a SQLite table is less directly grep-able by hand than
a JSONL file — mitigated by the explicit :func:`export_audit_events_bytes`
below, which is the intended way to get this data out for external tooling.
"""

from __future__ import annotations

import csv
import hmac
import io
import json
import os
from datetime import datetime, timezone
from typing import Any

from docking_pro.compliance.audit_trail import (
    AuditIntegrityError,
    _canonical_json,
    _sign_record,
)
from docking_pro.db.workspace_db import insert_audit_event, query_audit_events


def is_audit_strict() -> bool:
    """True when audit write failures must propagate (``DOCKING_PRO_AUDIT_STRICT=1``)."""
    return os.environ.get("DOCKING_PRO_AUDIT_STRICT", "").strip().lower() in {"1", "true", "yes"}


def record_audit_event(event_type: str, user: str, detail: dict[str, Any]) -> dict[str, Any]:
    """Append a signed event to the central audit-event stream.

    Best-effort by design at call sites (wrap in try/except and log rather
    than let a bookkeeping failure break the action being audited) — but
    this function itself does not swallow errors, so callers can decide.
    """
    record = {
        "event_type": event_type,
        "user": user,
        "detail": detail or {},
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    signature = _sign_record(record)
    insert_audit_event(
        event_type=event_type,
        user=user,
        detail_json=_canonical_json(record),
        created_at=record["recorded_at"],
        hmac=signature,
    )
    return record


def verify_audit_event(row: dict[str, Any]) -> dict[str, Any]:
    """Re-verify a stored ``audit_events`` row's HMAC, returning the decoded
    record on success. Raises :class:`AuditIntegrityError` (reused from
    ``audit_trail.py``, not reinvented) if the row's ``detail_json`` has
    been altered since it was signed."""
    try:
        record = json.loads(row["detail_json"])
    except (json.JSONDecodeError, TypeError, KeyError) as exc:
        raise AuditIntegrityError(f"Audit event {row.get('id')} has unparseable payload") from exc
    signature = row.get("hmac") or ""
    expected = _sign_record(record)
    if not hmac.compare_digest(expected, str(signature)):
        raise AuditIntegrityError(f"Audit event {row.get('id')} failed integrity verification")
    return record


def list_verified_audit_events(
    *,
    start: str | None = None,
    end: str | None = None,
    event_type: str | None = None,
    limit: int = 10_000,
) -> list[dict[str, Any]]:
    """Query + verify every matching row, fail-closed: a single tampered row
    raises rather than being silently dropped from the results, matching
    the existing audit trail's fail-closed philosophy."""
    rows = query_audit_events(start=start, end=end, event_type=event_type, limit=limit)
    return [verify_audit_event(row) for row in rows]


def summarize_audit_events_integrity(
    *,
    start: str | None = None,
    end: str | None = None,
    event_type: str | None = None,
    limit: int = 10_000,
) -> tuple[int, int, AuditIntegrityError | None]:
    """Return ``(verified_count, total_count, first_integrity_error)`` for a range."""
    rows = query_audit_events(start=start, end=end, event_type=event_type, limit=limit)
    verified = 0
    for row in rows:
        try:
            verify_audit_event(row)
        except AuditIntegrityError as exc:
            return verified, len(rows), exc
        verified += 1
    return verified, len(rows), None


def export_audit_events_bytes(
    *,
    start: str | None = None,
    end: str | None = None,
    event_type: str | None = None,
    fmt: str = "jsonl",
) -> bytes:
    """Build a single downloadable export of the central audit-event stream
    for a date range, for handing to a SIEM ingestion pipeline. Callers
    (UI) are responsible for gating this behind ``Permission.VIEW_AUDIT_TRAIL``
    before invoking it — this function itself has no permission awareness,
    matching the existing ``export_audit_certificate_bytes`` pattern.
    """
    records = list_verified_audit_events(start=start, end=end, event_type=event_type)
    if fmt == "csv":
        return _records_to_csv_bytes(records)
    return _records_to_jsonl_bytes(records)


def _records_to_jsonl_bytes(records: list[dict[str, Any]]) -> bytes:
    lines = [_canonical_json(record) for record in records]
    return ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")


def _csv_safe_cell(value: str) -> str:
    """Prefix spreadsheet formula triggers so CSV exports cannot execute in Excel."""
    if value and value[0] in "=+-@":
        return f"'{value}"
    return value


def _records_to_csv_bytes(records: list[dict[str, Any]]) -> bytes:
    buffer = io.StringIO()
    fieldnames = ["recorded_at", "event_type", "user", "detail"]
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()
    for record in records:
        writer.writerow(
            {
                "recorded_at": _csv_safe_cell(str(record.get("recorded_at", ""))),
                "event_type": _csv_safe_cell(str(record.get("event_type", ""))),
                "user": _csv_safe_cell(str(record.get("user", ""))),
                "detail": _csv_safe_cell(_canonical_json(record.get("detail") or {})),
            }
        )
    return buffer.getvalue().encode("utf-8")

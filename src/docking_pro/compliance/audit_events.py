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
import logging
import os
from datetime import datetime, timezone
from typing import Any

from docking_pro.compliance.audit_trail import (
    AuditIntegrityError,
    _canonical_json,
    _sign_record,
    audit_key_unset_error,
    audit_signing_key_missing,
)
from docking_pro.db.workspace_db import insert_audit_event, query_audit_events
from docking_pro.logging_config import get_logger

_LOGGER = get_logger(__name__)


def is_audit_strict() -> bool:
    """True when audit write failures must propagate (``DOCKING_PRO_AUDIT_STRICT=1``)."""
    return os.environ.get("DOCKING_PRO_AUDIT_STRICT", "").strip().lower() in {"1", "true", "yes"}


def refuse_if_audit_unsigned_under_strict() -> None:
    """Refuse up front when strict auditing has no key to sign with.

    An Enterprise customer install starts without ``DOCKING_PRO_AUDIT_HMAC_KEY``
    and says so on screen (``shared.deploy_notices``). Under
    ``DOCKING_PRO_AUDIT_STRICT=1`` an action that must be audited is then
    refused, with a message naming the variable -- and *before* it starts, so a
    docking run does not compute for an hour and fail at the last step on the
    per-run audit record. Without strict the audit trail is off, the same notice
    says so, and nothing else stops.
    """
    if is_audit_strict() and audit_signing_key_missing():
        raise audit_key_unset_error()


def resolve_audit_event_user_source(user: str) -> str:
    """Classify how ``user`` was obtained, in the SAME two-value vocabulary as
    ``audit_trail.py::_resolve_audit_user``: ``"authenticated"`` or
    ``"env_fallback"``. Deliberately not a third value for "local" — that
    module labels the ``DOCKING_PRO_USER``/``"local"`` fallback as
    ``env_fallback`` too, and two stores must not grow two vocabularies for
    one fact.

    Conservative by construction: anything this cannot positively tie to a
    verified identity is reported as ``env_fallback``. Under-claiming makes a
    verified actor look unverified, which is misleading but safe; the reverse
    would stamp a spoofable env-var name as authenticated, which is the error
    this whole finding is about. Call sites that hold a verified identity of
    their own should pass ``user_source`` explicitly rather than rely on this.
    """
    from docking_pro.identity import authenticated_user_from_env

    authenticated = authenticated_user_from_env()
    if authenticated and user.strip() == authenticated.strip():
        return "authenticated"
    return "env_fallback"


def record_audit_event(
    event_type: str,
    user: str,
    detail: dict[str, Any],
    *,
    user_source: str | None = None,
) -> dict[str, Any]:
    """Append a signed event to the central audit-event stream.

    Best-effort by design at call sites (wrap in try/except and log rather
    than let a bookkeeping failure break the action being audited) — but
    this function itself does not swallow errors, so callers can decide.

    ``user_source`` records WHETHER ``user`` was verified, stored beside it as
    a sibling field exactly as ``audit_trail.py`` does in the per-run
    ``audit.jsonl``. Without it a name taken from the user-editable, unauthen-
    ticated ``DOCKING_PRO_USER`` hint is indistinguishable from an
    SSO-authenticated one once stored. Keyword-only and optional so that every
    existing call site keeps working unchanged; omitted, it is derived
    conservatively by :func:`resolve_audit_event_user_source`.

    It is covered by the row's HMAC: ``_sign_record`` signs the whole record,
    so provenance is exactly as tamper-evident as the ``user`` field it
    qualifies. Existing rows are unaffected — ``verify_audit_event`` re-signs
    each row's own stored payload, which simply has no such key.
    """
    record = {
        "event_type": event_type,
        "user": user,
        "user_source": user_source or resolve_audit_event_user_source(user),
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


def record_audit_event_best_effort(
    event_type: str,
    user: str,
    detail: dict[str, Any],
    *,
    user_source: str | None = None,
    context: str = "",
    logger: logging.Logger | None = None,
    may_raise: bool = True,
) -> dict[str, Any] | None:
    """Record an audit event without letting a bookkeeping failure break the
    action being audited -- unless ``DOCKING_PRO_AUDIT_STRICT=1``, in which case
    the failure propagates, which is what that variable means.

    Returns the record, or ``None`` when the write failed and strict mode is off.

    Every call site that wants best-effort behaviour goes through here. Before
    this existed each one wrote its own ``try``/``except Exception`` + log, and
    only two of twelve -- ``shared/sso.py`` and ``ui/components/user_management.py``
    -- remembered to consult :func:`is_audit_strict` first. The other ten
    swallowed the failure in strict mode too, so a customer's QA could set the
    variable and still be told an action was recorded when its record was lost.
    ``ui/components/admin_tab.py`` was the worst of them: ``except Exception:
    pass``, no log line, and the next statement told the user "Purged bulk
    artifacts from N run(s) ... Audit envelopes and manifests were preserved."

    ``record_audit_event`` itself deliberately does not swallow, so the decision
    has always belonged to the caller. The point of this helper is that the
    decision is now made once, in the module that documents the variable, rather
    than re-made correctly or incorrectly at each site.

    ``context`` is appended to the log line so a swallowed failure can still be
    traced to the action it was recording.

    ``may_raise=False`` keeps the log-and-continue behaviour even under strict,
    for the one situation where propagating would destroy a record rather than
    protect one: a call made from inside an ``except`` block that is in the
    middle of recording the failure it is handling. Raising there replaces the
    original exception with the audit error and skips the statements after it.
    Measured on the orchestrator's own terminal-failure handler, with both
    branches exercised:

        audit write succeeds            -> caller sees ValueError("vina segfaulted"),
                                           outcome {'status': 'failed', 'error': ...}
        audit write raises under strict -> caller sees AuditDown, original only as
                                           __context__, outcome {} -- the run
                                           reports no status at all

    So this is not a quiet re-opening of the hole this helper closed: it is for
    a caller that can say why propagation costs more than it buys, and the
    reason belongs at that call site. Everything else leaves it alone and gets
    the strict behaviour. The log line says which mode it took, so a suppressed
    strict failure is still traceable.
    """
    try:
        return record_audit_event(
            event_type, user, detail, user_source=user_source
        )
    except Exception as exc:  # noqa: BLE001 — the swallow is the whole point
        strict = is_audit_strict()
        if strict and may_raise:
            raise
        log = logger or _LOGGER
        suffix = f" ({context})" if context else ""
        if strict:
            log.warning(
                "Could not record audit event %s for %s%s: %s. "
                "DOCKING_PRO_AUDIT_STRICT is set, but this call site passes "
                "may_raise=False because propagating here would destroy the "
                "record it is in the middle of writing.",
                event_type,
                user,
                suffix,
                exc,
            )
        else:
            log.warning(
                "Could not record audit event %s for %s%s: %s",
                event_type,
                user,
                suffix,
                exc,
            )
        return None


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
    fieldnames = ["recorded_at", "event_type", "user", "user_source", "detail"]
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()
    for record in records:
        writer.writerow(
            {
                "recorded_at": _csv_safe_cell(str(record.get("recorded_at", ""))),
                "event_type": _csv_safe_cell(str(record.get("event_type", ""))),
                "user": _csv_safe_cell(str(record.get("user", ""))),
                "user_source": _csv_safe_cell(str(record.get("user_source", ""))),
                "detail": _csv_safe_cell(_canonical_json(record.get("detail") or {})),
            }
        )
    return buffer.getvalue().encode("utf-8")

"""GLP-style audit trail for Enterprise deployments."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from docking_pro import __version__
from docking_pro.licensing.license_manager import ProductionDeployError, is_production_deploy
from docking_pro.licensing.tier_manager import get_tier_manager
from docking_pro.paths import get_active_station, get_project_root, rel, station_root

_AUDIT_JSONL = "audit.jsonl"
_AUDIT_HEAD = "audit.head.json"
_SAFE_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_\-]+$")
_DEV_AUDIT_HMAC_KEY = b"docking-pro-dev-audit-key"
_REQUIRE_ANCHOR_ENV = "DOCKING_PRO_REQUIRE_AUDIT_ANCHOR"

logger = logging.getLogger(__name__)


def _app_version() -> str:
    version_file = get_project_root() / "VERSION"
    if version_file.is_file():
        text = version_file.read_text(encoding="utf-8").strip()
        if text:
            return text
    return __version__


class AuditIntegrityError(Exception):
    """Raised when an audit record fails HMAC verification."""


AUDIT_HMAC_KEY_ENV = "DOCKING_PRO_AUDIT_HMAC_KEY"


def audit_signing_key_missing() -> bool:
    """True when this is a customer deploy and no audit signing key is set.

    That is the one state in which nothing may be signed: a customer install
    never falls back to the built-in development key, because a record signed
    with a key that ships in the source proves nothing to an auditor. The
    install still *starts* in this state (``enforce_production_deploy`` no
    longer refuses it); it is the audit writers that refuse, through
    :func:`_audit_hmac_key`.
    """
    return is_production_deploy() and not os.environ.get(AUDIT_HMAC_KEY_ENV, "").strip()


def audit_key_unset_error() -> ProductionDeployError:
    """The one refusal every audit writer gives when the key is missing."""
    return ProductionDeployError(
        f"{AUDIT_HMAC_KEY_ENV} must be set for production deployments. Generate a "
        f"unique key with `openssl rand -hex 32`, add {AUDIT_HMAC_KEY_ENV} to the "
        "install folder's .env, then restart.",
        fix_hint=(
            "Generate a unique key with `openssl rand -hex 32`, add "
            "DOCKING_PRO_AUDIT_HMAC_KEY to .env, then restart."
        ),
    )


def _audit_hmac_key() -> bytes:
    raw = os.environ.get(AUDIT_HMAC_KEY_ENV, "").strip()
    if raw:
        return raw.encode("utf-8")
    if audit_signing_key_missing():
        raise audit_key_unset_error()
    return _DEV_AUDIT_HMAC_KEY


def _canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def _sign_record(record: dict[str, Any]) -> str:
    return hmac.new(_audit_hmac_key(), _canonical_json(record).encode("utf-8"), hashlib.sha256).hexdigest()


def _verify_record(record: dict[str, Any], signature: str) -> None:
    expected = _sign_record(record)
    if not hmac.compare_digest(expected, signature or ""):
        raise AuditIntegrityError("Audit record failed integrity verification")


def validate_run_id(run_id: str) -> str:
    """Validate a run id is safe and confined to the active runs directory."""
    candidate = (run_id or "").strip()
    if not candidate:
        raise ValueError("run_id is required")
    if any(token in candidate for token in ("..", "/", "\\", "\0")):
        raise ValueError(f"Invalid run_id: {run_id!r}")
    if not _SAFE_RUN_ID_RE.match(candidate):
        raise ValueError(f"Invalid run_id: {run_id!r}")

    runs_root = rel("runs").resolve()
    resolved = (rel("runs", candidate)).resolve()
    try:
        resolved.relative_to(runs_root)
    except ValueError as exc:
        raise ValueError(f"run_id escapes runs directory: {run_id!r}") from exc
    return candidate


def sanitize_run_id(run_id: str) -> str:
    """Validate run_id charset without requiring an on-disk runs tree.

    Use this for API path parameters before ``rel("runs", …)``. Rejects ``..``,
    path separators, and characters outside the safe run-id alphabet.
    """
    candidate = (run_id or "").strip()
    if not candidate:
        raise ValueError("run_id is required")
    if any(token in candidate for token in ("..", "/", "\\", "\0")):
        raise ValueError(f"Invalid run_id: {run_id!r}")
    if not _SAFE_RUN_ID_RE.match(candidate):
        raise ValueError(f"Invalid run_id: {run_id!r}")
    return candidate


def _safe_run_id(run_id: str) -> str:
    """Internal alias of ``sanitize_run_id``."""
    return sanitize_run_id(run_id)


def _audit_jsonl_path(run_id: str, *, station_id: str | None = None) -> Path:
    """Resolve audit.jsonl for a run, preferring an explicit station when given.

    When ``station_id`` is set, look under that station's ``runs/`` tree even if
    the active station differs (P11-007 station-safe load). Otherwise use
    ``rel()`` (active station or project-root fallback) via ``validate_run_id``.
    """
    if station_id:
        from docking_pro.paths import validate_station_id

        safe_id = _safe_run_id(run_id)
        safe_station = validate_station_id(station_id)
        return station_root(safe_station) / "runs" / safe_id / _AUDIT_JSONL
    safe_id = validate_run_id(run_id)
    return rel("runs", safe_id) / _AUDIT_JSONL


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _resolve_audit_user(authenticated_user: str | None) -> tuple[str, str]:
    """Resolve the audit record's ``user`` field and how it was obtained.

    ``authenticated_user`` should be populated by the caller from a verified
    session/API identity (e.g. the caller's validated API key or an
    authenticated UI session user). When present, it always wins. The
    ``DOCKING_PRO_USER`` env var is only ever used as a fallback for
    unauthenticated/dev contexts (e.g. bare CLI runs with no auth layer) and
    is never authoritative — it is spoofable by anyone with process-env
    access, so callers must not treat it as an identity binding.
    """
    candidate = (authenticated_user or "").strip()
    if candidate:
        return candidate, "authenticated"
    return os.environ.get("DOCKING_PRO_USER", "local"), "env_fallback"


def build_audit_record(
    run_dir: Path,
    config: dict[str, Any],
    *,
    receptor_paths: list[Path] | None = None,
    authenticated_user: str | None = None,
) -> dict[str, Any]:
    snapshot = run_dir / "config_snapshot.yaml"
    config_hash = _sha256_file(snapshot) if snapshot.is_file() else _sha256_text(
        yaml.safe_dump(config, sort_keys=True, default_flow_style=False)
    )
    smiles_payload = {
        name: entry.get("smiles") if isinstance(entry, dict) else entry
        for name, entry in (config.get("ligands") or {}).items()
    }
    user, user_source = _resolve_audit_user(authenticated_user)
    station_id = get_active_station() or config.get("station_id")
    record = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tier": get_tier_manager().tier.value,
        "user": user,
        "user_source": user_source,
        "run_id": run_dir.name,
        "station_id": station_id,
        "app_version": _app_version(),
        "hashes": {
            "config_sha256": config_hash,
            "smiles_sha256": _sha256_text(yaml.safe_dump(smiles_payload, sort_keys=True)),
            "docking_params_sha256": _sha256_text(
                yaml.safe_dump(config.get("docking_params", {}), sort_keys=True)
            ),
        },
        "inputs": {
            "project_name": config.get("project_name"),
            "active_ligands": list(smiles_payload.keys()),
            "active_receptors": [
                name for name, info in (config.get("receptors") or {}).items() if info.get("active", True)
            ],
        },
        "receptor_files": {},
    }
    for path in receptor_paths or []:
        if path.is_file():
            record["receptor_files"][path.name] = _sha256_file(path)
    return record


def _audit_head_path(log_path: Path) -> Path:
    """The signed head pointer that sits next to ``audit.jsonl``."""
    return log_path.with_name(_AUDIT_HEAD)


def _log_lines(path: Path) -> list[str]:
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _chain_tail(path: Path) -> tuple[int, str | None]:
    """``(line count, last line's HMAC)`` for an existing log; ``(0, None)`` when absent.

    Refuses to report a tail it cannot chain onto: appending to a log whose
    last line is unreadable would start a second, disconnected chain, and a
    log in that state already fails verification on every read.
    """
    if not path.is_file():
        return 0, None
    lines = _log_lines(path)
    if not lines:
        return 0, None
    try:
        envelope = json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        raise AuditIntegrityError(
            "Audit log tail is not valid JSON; refusing to append to an unverifiable log"
        ) from exc
    signature = str(envelope.get("hmac") or "") if isinstance(envelope, dict) else ""
    if not signature:
        raise AuditIntegrityError(
            "Audit log tail carries no signature; refusing to append to an unverifiable log"
        )
    return len(lines), signature


def _write_audit_head(log_path: Path, *, run_id: str, count: int, last_hmac: str) -> None:
    """Replace the head pointer so the log's length and tail are signed too.

    The chain inside the log binds each line to its predecessor, which catches
    reordering and deletion from the middle. It cannot catch deletion from the
    *end*, because nothing left in a truncated file points forward. This
    pointer is that forward reference, and it is signed with the same HMAC
    key, so it cannot be rewritten to match a shortened log without the key.
    """
    record = {"run_id": run_id, "count": count, "last_hmac": last_hmac}
    envelope = {"record": record, "hmac": _sign_record(record)}
    head = _audit_head_path(log_path)
    tmp = head.with_name(head.name + ".tmp")
    tmp.write_text(_canonical_json(envelope) + "\n", encoding="utf-8")
    os.replace(tmp, head)


def write_audit_trail(
    run_dir: Path,
    config: dict[str, Any],
    *,
    receptor_paths: list[Path] | None = None,
    authenticated_user: str | None = None,
) -> Path:
    """Append one signed record to the run's log, chained onto the current tail.

    Not safe against two processes appending to the same run's log at the same
    time: both would claim the same sequence number. One run directory is
    written by one run, so that race is not reachable through the pipeline.
    """
    out = run_dir / _AUDIT_JSONL
    previous_count, previous_hmac = _chain_tail(out)
    record = build_audit_record(
        run_dir,
        config,
        receptor_paths=receptor_paths,
        authenticated_user=authenticated_user,
    )
    record["chain"] = {"seq": previous_count + 1, "prev_hmac": previous_hmac}
    signature = _sign_record(record)
    envelope = {"record": record, "hmac": signature}
    with open(out, "a", encoding="utf-8") as handle:
        handle.write(_canonical_json(envelope) + "\n")
    run_id = str(record.get("run_id") or run_dir.name)
    _write_audit_head(
        out,
        run_id=run_id,
        count=previous_count + 1,
        last_hmac=signature,
    )
    _record_audit_anchor(
        out,
        run_id=run_id,
        station_id=str(record.get("station_id") or get_active_station() or "").strip(),
        count=previous_count + 1,
        last_hmac=signature,
        updated_at=str(record.get("generated_at") or datetime.now(timezone.utc).isoformat()),
    )
    return out


def requires_audit_anchor() -> bool:
    """True when a run with no anchor row must be refused rather than reported.

    Off by default, and deliberately so: a run folder restored from a backup,
    imported from another install, or written before this feature existed has
    no anchor row through no fault of its own, and refusing those would lock an
    operator out of a legitimately recovered run. A site that would rather fail
    closed sets ``DOCKING_PRO_REQUIRE_AUDIT_ANCHOR=1``.

    This is a separate switch from ``DOCKING_PRO_AUDIT_STRICT``, which governs
    whether audit *write* failures propagate. Overloading that flag would
    silently change read behaviour for every install that already sets it.
    """
    return os.environ.get(_REQUIRE_ANCHOR_ENV, "").strip().lower() in {"1", "true", "yes"}


def _is_in_run_tree(path: Path) -> bool:
    """True for a log inside this install's own run folders.

    Keeps temporary and exported copies out of the anchor store: a copy under
    ``%TEMP%`` carries the same ``run_id``, and anchoring it would make the
    real run's log look wrong afterwards.
    """
    try:
        parts = path.resolve().relative_to(get_project_root().resolve()).parts
    except (ValueError, OSError):
        return False
    return (len(parts) == 3 and parts[0] == "runs") or (
        len(parts) == 5 and parts[0] == "workspaces" and parts[2] == "runs"
    )


def _anchor_station(log_path: Path, fallback: str) -> str:
    """The station the log was FIRST written under.

    A station imported under a new id keeps the old id in the records already
    written, so keying the anchor on the first record's station keeps one run
    to one row instead of splitting it in two at import time.
    """
    try:
        first = json.loads(_log_lines(log_path)[0])
        recorded = str((first.get("record") or {}).get("station_id") or "").strip()
    except (OSError, IndexError, json.JSONDecodeError, AttributeError):
        recorded = ""
    return recorded or fallback


def _anchor_fields(*, station_id: str, run_id: str, line_count: int, head_hmac: str) -> dict[str, Any]:
    return {
        "station_id": station_id,
        "run_id": run_id,
        "line_count": line_count,
        "head_hmac": head_hmac,
    }


def _load_audit_anchor(station_id: str, run_id: str) -> dict[str, Any] | None:
    """The verified anchor row, or ``None`` when this install has none for the run."""
    from docking_pro.db.workspace_db import get_audit_trail_head

    row = get_audit_trail_head(station_id=station_id, run_id=run_id)
    if row is None:
        return None
    fields = _anchor_fields(
        station_id=station_id,
        run_id=run_id,
        line_count=int(row["line_count"]),
        head_hmac=str(row["head_hmac"]),
    )
    try:
        _verify_record(fields, str(row["signature"]))
    except AuditIntegrityError as exc:
        raise AuditIntegrityError("Audit trail anchor failed integrity verification") from exc
    return fields


def _anchor_is_reached(signatures: list[str], anchor: dict[str, Any]) -> bool:
    count = int(anchor["line_count"])
    return len(signatures) >= count and signatures[count - 1] == anchor["head_hmac"]


def _record_audit_anchor(log_path: Path, *, run_id: str, station_id: str, count: int, last_hmac: str, updated_at: str) -> None:
    """Mirror the head pointer into ``_team.db``, outside the run folder.

    The on-disk pointer catches truncation of the log, but it lives beside the
    log: delete the run folder and both go together, leaving nothing that says
    the run was ever written. This row is that memory.

    Never raises. A run must not fail because the team database is absent,
    locked or read-only -- the anchor is a safeguard, not a prerequisite.
    """
    if not _is_in_run_tree(log_path):
        return
    try:
        from docking_pro.db.workspace_db import upsert_audit_trail_head

        station = _anchor_station(log_path, station_id)
        existing = _load_audit_anchor(station, run_id)
        if existing is not None and int(existing["line_count"]) > count:
            # Advancing now would move the anchor down onto a shortened log and
            # make the truncation verify clean ever after.
            logger.error(
                "Audit log %s holds %d lines but its anchor records %d; leaving the anchor alone",
                log_path,
                count,
                existing["line_count"],
            )
            return
        fields = _anchor_fields(
            station_id=station, run_id=run_id, line_count=count, head_hmac=last_hmac
        )
        upsert_audit_trail_head(
            **fields, signature=_sign_record(fields), updated_at=updated_at
        )
    except Exception:  # noqa: BLE001 - bookkeeping must never fail the run
        logger.warning("Could not record the audit trail anchor for %s", log_path, exc_info=True)


def _check_audit_anchor(log_path: Path, *, signatures: list[str], run_id: str, station_id: str) -> None:
    """Check the log against its anchor row. No anchor, no verdict by default."""
    if not _is_in_run_tree(log_path):
        return
    try:
        anchor = _load_audit_anchor(_anchor_station(log_path, station_id), run_id)
    except AuditIntegrityError:
        raise
    except Exception as exc:  # noqa: BLE001 - an unreadable anchor store fails closed
        raise AuditIntegrityError("The audit trail anchor could not be read") from exc
    if anchor is None:
        if requires_audit_anchor():
            raise AuditIntegrityError(
                f"No audit trail anchor for run {run_id!r} and {_REQUIRE_ANCHOR_ENV} is set"
            )
        return
    if not _anchor_is_reached(signatures, anchor):
        raise AuditIntegrityError(
            f"Audit log holds {len(signatures)} lines but its anchor records "
            f"{anchor['line_count']}: lines were removed from the end, or this is an older copy"
        )


def audit_runs_missing_their_log(*, station_id: str | None = None) -> list[dict[str, Any]]:
    """Runs this install recorded writing, whose ``audit.jsonl`` is now gone.

    Deleting a run folder removes the log and its head pointer together, so
    nothing inside the folder can report the loss. These rows can, which is the
    whole reason the anchor sits outside it.
    """
    from docking_pro.db.workspace_db import list_audit_trail_heads

    missing: list[dict[str, Any]] = []
    for row in list_audit_trail_heads(station_id=station_id):
        try:
            path = _audit_jsonl_path(str(row["run_id"]), station_id=str(row["station_id"]))
        except ValueError:
            missing.append(dict(row))
            continue
        if not path.is_file():
            missing.append(dict(row))
    return missing


def _check_record_binding(record: dict[str, Any], *, run_id: str, station_id: str | None) -> None:
    """Refuse a correctly signed record that was written for another run (10#9).

    A station differs legitimately when it was imported under a new id: its
    records keep the old one. So a station mismatch is refused only while the
    recorded station still exists on this install.
    """
    if str(record.get("run_id") or "") != run_id:
        raise AuditIntegrityError("Audit record was written for a different run")
    recorded = str(record.get("station_id") or "").strip()
    if not recorded or not station_id or recorded == station_id:
        return
    from docking_pro.workspace.manager import station_exists

    if station_exists(recorded):
        raise AuditIntegrityError("Audit record was written for a different station")


def _read_audit_head(log_path: Path) -> dict[str, Any] | None:
    """The verified head-pointer record, or None when no pointer is on disk."""
    head = _audit_head_path(log_path)
    if not head.is_file():
        return None
    try:
        envelope = json.loads(head.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AuditIntegrityError("Audit head pointer is not valid JSON") from exc
    record = envelope.get("record") if isinstance(envelope, dict) else None
    if not isinstance(record, dict):
        raise AuditIntegrityError("Audit head pointer is missing its record payload")
    try:
        _verify_record(record, str(envelope.get("hmac") or ""))
    except AuditIntegrityError as exc:
        raise AuditIntegrityError("Audit head pointer failed integrity verification") from exc
    return record


def _check_audit_head(log_path: Path, *, signatures: list[str], chained: bool, run_id: str) -> None:
    """Check the log against its head pointer, which is what catches truncation."""
    head = _read_audit_head(log_path)
    if head is None:
        if chained:
            raise AuditIntegrityError(
                "Audit head pointer is missing for a chained log: lines were removed from the end"
            )
        return
    recorded_run = str(head.get("run_id") or "")
    if recorded_run and run_id and recorded_run != run_id:
        raise AuditIntegrityError("Audit head pointer was written for a different run")
    count = head.get("count")
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        raise AuditIntegrityError("Audit head pointer records no line count")
    if len(signatures) < count:
        raise AuditIntegrityError(
            f"Audit log holds {len(signatures)} lines but its head pointer records "
            f"{count}: lines were removed from the end"
        )
    if signatures[count - 1] != str(head.get("last_hmac") or ""):
        raise AuditIntegrityError("Audit log line {0} does not match its head pointer".format(count))


def _load_signed_envelope(
    path: Path, *, run_id: str | None = None, station_id: str | None = None
) -> dict[str, Any]:
    """Verify every line of the log, and the log as a whole, returning the latest record.

    Each line's own HMAC covers only that line, so three edits used to pass:
    removing lines from the end, removing one from the middle, and swapping
    two. Records written since this check landed carry a ``chain`` block
    (``seq`` plus the previous line's HMAC), and the run directory carries a
    signed head pointer naming the log's length and its last signature.
    Together those bind order, count and tail.

    Records written before the chain existed have no ``chain`` block and no
    head pointer; such a prefix is accepted so that logs written by earlier
    versions keep loading. An unchained line *after* a chained one is refused,
    and once a log has any chained line its head pointer is required, so the
    only way back to a passing unchained log is to delete every chained line
    and the pointer with them -- which leaves a visibly stale newest record.

    With ``run_id``, every record must also belong to that run and station.
    """
    lines = _log_lines(path)
    if not lines:
        raise AuditIntegrityError("Audit log is empty")
    signatures: list[str] = []
    chained = False
    previous_hmac: str | None = None
    for number, line in enumerate(lines, start=1):
        try:
            envelope = json.loads(line)
        except json.JSONDecodeError as exc:
            raise AuditIntegrityError(f"Audit log line {number} is not valid JSON") from exc
        record = envelope.get("record") if isinstance(envelope, dict) else None
        if not isinstance(record, dict):
            raise AuditIntegrityError("Audit log entry missing record payload")
        signature = str(envelope.get("hmac") or "")
        _verify_record(record, signature)
        if run_id is not None:
            _check_record_binding(record, run_id=run_id, station_id=station_id)
        chain = record.get("chain")
        if isinstance(chain, dict):
            chained = True
            if chain.get("seq") != number:
                raise AuditIntegrityError(
                    f"Audit log line {number} is out of sequence (records position "
                    f"{chain.get('seq')!r})"
                )
            if (chain.get("prev_hmac") or None) != previous_hmac:
                raise AuditIntegrityError(
                    f"Audit log line {number} does not chain onto the line before it"
                )
        elif chained:
            raise AuditIntegrityError(
                f"Audit log line {number} is unchained but follows a chained line"
            )
        previous_hmac = signature
        signatures.append(signature)
    resolved_run_id = str(record.get("run_id") or "")
    _check_audit_head(
        path,
        signatures=signatures,
        chained=chained,
        run_id=resolved_run_id,
    )
    _check_audit_anchor(
        path,
        signatures=signatures,
        run_id=resolved_run_id or path.parent.name,
        station_id=str(record.get("station_id") or "").strip(),
    )
    return record


def _load_bound_record(path: Path, station_id: str | None) -> dict[str, Any]:
    """Load ``<runs>/<run_id>/audit.jsonl`` for the station it was requested from."""
    return _load_signed_envelope(
        path,
        run_id=path.parent.name,
        station_id=(station_id or get_active_station() or "").strip() or None,
    )


def load_audit_trail(run_id: str, *, station_id: str | None = None) -> dict[str, Any] | None:
    try:
        path = _audit_jsonl_path(run_id, station_id=station_id)
    except ValueError:
        return None
    if not path.is_file():
        return None
    try:
        return _load_bound_record(path, station_id)
    except (AuditIntegrityError, KeyError):
        return None


def load_audit_trail_verified(run_id: str, *, station_id: str | None = None) -> dict[str, Any]:
    """Load the latest audit record, raising on invalid ids or tampered logs."""
    path = _audit_jsonl_path(run_id, station_id=station_id)
    if not path.is_file():
        raise FileNotFoundError(f"No audit log for run {run_id!r}")
    return _load_bound_record(path, station_id)


def record_station_created_event(
    station_id: str,
    *,
    authenticated_user: str | None = None,
) -> dict[str, Any]:
    """Optional lightweight station_created audit event (no WORM/hash-chain)."""
    user, user_source = _resolve_audit_user(authenticated_user)
    return {
        "event_type": "station_created",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "station_id": station_id,
        "user": user,
        "user_source": user_source,
        "app_version": _app_version(),
        "tier": get_tier_manager().tier.value,
    }


def audit_certificate_text_from_record(record: dict[str, Any]) -> bytes:
    """Render the canonical text certificate from an already-loaded audit record.

    Deterministic: the same record always gives the same bytes, so a digest over
    it can be reproduced from ``audit.jsonl`` by anyone holding the run. The PDF
    certificate is not byte-stable (its PDF metadata carries a creation time),
    which is why the e-signature digest covers this text (10#8).
    """
    user_source = record.get("user_source", "env_fallback")
    user_suffix = " (unauthenticated - env fallback)" if user_source == "env_fallback" else ""
    lines = [
        "Arene Docking Audit Certificate",
        f"Run ID: {record.get('run_id')}",
        f"Station: {record.get('station_id') or 'n/a'}",
        f"App version: {record.get('app_version') or 'n/a'}",
        f"Generated: {record.get('generated_at')}",
        f"User: {record.get('user')}{user_suffix}",
        f"Tier: {record.get('tier')}",
        "",
        "Hashes:",
    ]
    for key, value in (record.get("hashes") or {}).items():
        lines.append(f"  {key}: {value}")
    return "\n".join(lines).encode("utf-8")


def export_audit_certificate_bytes(run_id: str, *, station_id: str | None = None) -> bytes:
    try:
        record = load_audit_trail_verified(run_id, station_id=station_id)
    except (FileNotFoundError, AuditIntegrityError, ValueError) as exc:
        return f"Audit certificate unavailable: {exc}".encode("utf-8")
    return audit_certificate_text_from_record(record)


def audit_certificate_unavailable_reason(
    run_id: str, *, station_id: str | None = None
) -> str | None:
    """Why no certificate can be built for ``run_id`` (None when one can)."""
    try:
        load_audit_trail_verified(run_id, station_id=station_id)
    except (FileNotFoundError, AuditIntegrityError, ValueError) as exc:
        return str(exc) or exc.__class__.__name__
    return None


def export_audit_certificate_pdf_bytes(run_id: str, *, station_id: str | None = None) -> bytes:
    """Build a PDF audit certificate with HMAC-verified integrity checks."""
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos

    try:
        record = load_audit_trail_verified(run_id, station_id=station_id)
    except (FileNotFoundError, AuditIntegrityError, ValueError):
        return b""

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 12, "Arene Docking Audit Certificate", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)

    pdf.set_font("Helvetica", "", 11)
    for label, key in [
        ("Run ID", "run_id"),
        ("Station", "station_id"),
        ("App version", "app_version"),
        ("Generated (UTC)", "generated_at"),
        ("User", "user"),
        ("Tier", "tier"),
        ("Project", "project_name"),
    ]:
        if key == "project_name":
            value = (record.get("inputs") or {}).get("project_name", "n/a")
        else:
            value = record.get(key, "n/a")
        if key == "user" and record.get("user_source", "env_fallback") == "env_fallback":
            value = f"{value} (unauthenticated - env fallback)"
        pdf.cell(0, 7, f"{label}: {value}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Integrity hashes (SHA-256)", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Courier", "", 8)
    for key, value in (record.get("hashes") or {}).items():
        pdf.multi_cell(pdf.epw, 5, f"{key}: {value}")

    inputs = record.get("inputs") or {}
    ligands = inputs.get("active_ligands") or []
    receptors = inputs.get("active_receptors") or []
    if ligands or receptors:
        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, "Run scope", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font("Helvetica", "", 10)
        if ligands:
            pdf.multi_cell(pdf.epw, 5, f"Active ligands ({len(ligands)}): {', '.join(map(str, ligands[:20]))}")
            if len(ligands) > 20:
                pdf.cell(0, 5, f"... and {len(ligands) - 20} more", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        if receptors:
            pdf.multi_cell(pdf.epw, 5, f"Active receptors: {', '.join(map(str, receptors))}")

    receptor_files = record.get("receptor_files") or {}
    if receptor_files:
        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, "Receptor file hashes", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font("Courier", "", 8)
        for name, digest in receptor_files.items():
            pdf.multi_cell(pdf.epw, 5, f"{name}: {digest}")

    pdf.ln(6)
    pdf.set_font("Helvetica", "I", 9)
    pdf.multi_cell(
        pdf.epw,
        5,
        "This certificate documents HMAC-verified input fingerprints captured at run time for "
        "GLP-style traceability. Verify hashes against archived config snapshots and receptor "
        "files before accepting results.",
    )
    # fpdf2 returns bytearray; Streamlit download_button requires bytes.
    return bytes(pdf.output())

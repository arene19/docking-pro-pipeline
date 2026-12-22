"""GLP-style audit trail for Enterprise deployments."""

from __future__ import annotations

import hashlib
import hmac
import json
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
_SAFE_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_\-]+$")
_DEV_AUDIT_HMAC_KEY = b"docking-pro-dev-audit-key"


def _app_version() -> str:
    version_file = get_project_root() / "VERSION"
    if version_file.is_file():
        text = version_file.read_text(encoding="utf-8").strip()
        if text:
            return text
    return __version__


class AuditIntegrityError(Exception):
    """Raised when an audit record fails HMAC verification."""


def _audit_hmac_key() -> bytes:
    raw = os.environ.get("DOCKING_PRO_AUDIT_HMAC_KEY", "").strip()
    if raw:
        return raw.encode("utf-8")
    if is_production_deploy():
        raise ProductionDeployError(
            "DOCKING_PRO_AUDIT_HMAC_KEY must be set for production deployments.",
            fix_hint=(
                "Generate a unique key with `openssl rand -hex 32`, add "
                "DOCKING_PRO_AUDIT_HMAC_KEY to .env, then restart."
            ),
        )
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


def write_audit_trail(
    run_dir: Path,
    config: dict[str, Any],
    *,
    receptor_paths: list[Path] | None = None,
    authenticated_user: str | None = None,
) -> Path:
    record = build_audit_record(
        run_dir,
        config,
        receptor_paths=receptor_paths,
        authenticated_user=authenticated_user,
    )
    envelope = {"record": record, "hmac": _sign_record(record)}
    out = run_dir / _AUDIT_JSONL
    with open(out, "a", encoding="utf-8") as handle:
        handle.write(_canonical_json(envelope) + "\n")
    return out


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


def _load_signed_envelope(
    path: Path, *, run_id: str | None = None, station_id: str | None = None
) -> dict[str, Any]:
    """Verify every line of the log and return the latest record.

    With ``run_id``, every record must also belong to that run and station.
    Lines removed from the end of the log are not detected.
    """
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        raise AuditIntegrityError("Audit log is empty")
    for number, line in enumerate(lines, start=1):
        try:
            envelope = json.loads(line)
        except json.JSONDecodeError as exc:
            raise AuditIntegrityError(f"Audit log line {number} is not valid JSON") from exc
        record = envelope.get("record") if isinstance(envelope, dict) else None
        if not isinstance(record, dict):
            raise AuditIntegrityError("Audit log entry missing record payload")
        _verify_record(record, str(envelope.get("hmac") or ""))
        if run_id is not None:
            _check_record_binding(record, run_id=run_id, station_id=station_id)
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

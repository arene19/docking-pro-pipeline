"""Electronic signatures on compliance exports (audit certificates).

Binds **identity + meaning + timestamp** to an artifact SHA-256 digest using
the same HMAC key path as the per-run audit trail
(``DOCKING_PRO_AUDIT_HMAC_KEY`` / ``audit_trail._sign_record``). Signature
records are append-only JSONL sidecars (``esign.jsonl``) next to ``audit.jsonl``.

**Re-authentication:** signing always requires an authenticated SSO
``UserIdentity`` (Admin or Manager via ``Permission.VIEW_AUDIT_TRAIL``).
When ``DOCKING_PRO_ESIGN_REAUTH_SECRET`` is set, callers must also supply a
matching ``password_or_reauth_token`` (install-level signing PIN; compared
constant-time). In production/customer deploys the secret is **required**
(fail closed). Dev/non-production without the secret still allows SSO-only
signing and records ``reauth_method="sso_identity"``.

This is intentionally a shared install PIN, not a per-user password database.
Does not claim 21 CFR Part 11 compliance.

Gated on ``Feature.COMPLIANCE_PACK`` (and ``Feature.AUDIT_TRAIL`` for
certificate load).
"""

from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from docking_pro.compliance.audit_events import record_audit_event
from docking_pro.compliance.audit_trail import (
    AuditIntegrityError,
    _canonical_json,
    _safe_run_id,
    _sign_record,
    audit_certificate_text_from_record,
    load_audit_trail_verified,
    validate_run_id,
)
from docking_pro.licensing.license_manager import is_production_deploy
from docking_pro.licensing.rbac import Permission, UserIdentity
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.paths import active_station_context, rel, station_root, validate_station_id

_ESIGN_JSONL = "esign.jsonl"
ESIGN_REAUTH_SECRET_ENV = "DOCKING_PRO_ESIGN_REAUTH_SECRET"

ESIGN_STATEMENT = (
    "I confirm that I have reviewed this export artifact. This electronic "
    "signature binds my authenticated identity, the indicated meaning, and "
    "the UTC timestamp to the artifact SHA-256 digest via HMAC."
)


class SignatureMeaning(str, Enum):
    """Fixed meanings for compliance-export electronic signatures."""

    REVIEWED = "reviewed"
    APPROVED = "approved"
    RELEASED_FOR_ARCHIVE = "released_for_archive"


@dataclass(frozen=True)
class EsignRecord:
    """HMAC-bound electronic signature record for a compliance artifact."""

    signer_user_id: str
    signer_display_name: str
    meaning: str
    signed_at: str
    artifact_sha256: str
    artifact_kind: str
    run_id: str
    station_id: str | None
    statement: str
    hmac: str
    reauth_method: str = "sso_identity"


class EsignError(Exception):
    """Raised when an electronic signature cannot be created or verified."""


def compute_artifact_sha256(data: bytes) -> str:
    """Return the hex SHA-256 digest of artifact bytes."""
    return hashlib.sha256(data).hexdigest()


def _require_esign_features() -> None:
    manager = get_tier_manager()
    if not manager.is_feature_enabled(Feature.COMPLIANCE_PACK):
        raise PermissionError(
            "Electronic signatures require Feature.COMPLIANCE_PACK "
            "(Enterprise Compliance & validation pack)."
        )
    if not manager.is_feature_enabled(Feature.AUDIT_TRAIL):
        raise PermissionError(
            "Electronic signatures require Feature.AUDIT_TRAIL "
            "(Enterprise audit trail) to load certificates."
        )


def _require_signer(identity: UserIdentity | None) -> UserIdentity:
    if identity is None:
        raise PermissionError(
            "Electronic signatures require an authenticated SSO identity."
        )
    if not identity.has_permission(Permission.VIEW_AUDIT_TRAIL):
        raise PermissionError(
            "Electronic signatures require the 'view_audit_trail' permission "
            f"(Admin or Manager; current role: {identity.role.value})."
        )
    return identity


def esign_reauth_secret_configured() -> bool:
    """True when ``DOCKING_PRO_ESIGN_REAUTH_SECRET`` is non-empty."""
    return bool(os.environ.get(ESIGN_REAUTH_SECRET_ENV, "").strip())


def esign_reauth_required() -> bool:
    """True when a signing PIN must be supplied (secret set, or production)."""
    if esign_reauth_secret_configured():
        return True
    return is_production_deploy()


def verify_esign_reauth(password_or_reauth_token: str | None) -> str:
    """Validate install-level e-sign PIN; return ``reauth_method`` label.

    - Secret configured → token required; constant-time compare.
    - Production without secret → ``PermissionError`` (fail closed).
    - Non-production without secret → SSO-only (``sso_identity``).
    """
    secret = os.environ.get(ESIGN_REAUTH_SECRET_ENV, "").strip()
    token = (password_or_reauth_token or "").strip()

    if not secret:
        if is_production_deploy():
            raise PermissionError(
                f"{ESIGN_REAUTH_SECRET_ENV} must be set for electronic signatures "
                "in production deployments. "
                "Generate a PIN with `openssl rand -hex 16`, add it to `.env`, restart."
            )
        return "sso_identity"

    if not token:
        raise PermissionError(
            "E-sign re-authentication PIN is required "
            f"(set via Admin or pass password_or_reauth_token; matches {ESIGN_REAUTH_SECRET_ENV})."
        )
    if not hmac.compare_digest(token.encode("utf-8"), secret.encode("utf-8")):
        raise PermissionError("E-sign re-authentication failed (invalid PIN).")
    return "esign_reauth_secret"


def _normalize_meaning(meaning: SignatureMeaning | str) -> str:
    if isinstance(meaning, SignatureMeaning):
        return meaning.value
    try:
        return SignatureMeaning(str(meaning).strip().lower()).value
    except ValueError as exc:
        allowed = ", ".join(m.value for m in SignatureMeaning)
        raise ValueError(f"Invalid signature meaning {meaning!r}; expected one of: {allowed}") from exc


def _payload_for_hmac(record: EsignRecord | dict[str, Any]) -> dict[str, Any]:
    if isinstance(record, EsignRecord):
        payload = asdict(record)
    else:
        payload = dict(record)
    payload.pop("hmac", None)
    return payload


def create_esign_record(
    *,
    signer_user_id: str,
    signer_display_name: str,
    meaning: SignatureMeaning | str,
    artifact_sha256: str,
    artifact_kind: str,
    run_id: str,
    station_id: str | None = None,
    statement: str = ESIGN_STATEMENT,
    signed_at: str | None = None,
    reauth_method: str = "sso_identity",
) -> EsignRecord:
    """Build an HMAC-bound :class:`EsignRecord` (does not write to disk)."""
    _require_esign_features()
    meaning_value = _normalize_meaning(meaning)
    digest = (artifact_sha256 or "").strip().lower()
    if not digest or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("artifact_sha256 must be a 64-char hex SHA-256 digest")
    payload = {
        "signer_user_id": (signer_user_id or "").strip(),
        "signer_display_name": (signer_display_name or "").strip() or (signer_user_id or "").strip(),
        "meaning": meaning_value,
        "signed_at": signed_at or datetime.now(timezone.utc).isoformat(),
        "artifact_sha256": digest,
        "artifact_kind": (artifact_kind or "").strip(),
        "run_id": _safe_run_id(run_id),
        "station_id": validate_station_id(station_id) if station_id else None,
        "statement": statement or ESIGN_STATEMENT,
        "reauth_method": reauth_method,
    }
    if not payload["signer_user_id"]:
        raise ValueError("signer_user_id is required")
    if not payload["artifact_kind"]:
        raise ValueError("artifact_kind is required")
    signature = _sign_record(payload)
    return EsignRecord(hmac=signature, **payload)


def verify_esign_record(record: EsignRecord | dict[str, Any]) -> bool:
    """Verify an e-sign record's HMAC. Returns True or raises :class:`AuditIntegrityError`."""
    if isinstance(record, EsignRecord):
        signature = record.hmac
        payload = _payload_for_hmac(record)
    else:
        if not isinstance(record, dict):
            raise AuditIntegrityError("E-sign record must be a dict or EsignRecord")
        signature = str(record.get("hmac") or "")
        payload = _payload_for_hmac(record)
    expected = _sign_record(payload)
    if not hmac.compare_digest(expected, signature):
        raise AuditIntegrityError("E-sign record failed integrity verification")
    return True


def resolve_run_dir(run_id: str, *, station_id: str | None = None) -> Path:
    """Resolve the run directory that holds ``audit.jsonl`` / ``esign.jsonl``."""
    if station_id:
        safe_station = validate_station_id(station_id)
        safe_run = _safe_run_id(run_id)
        return station_root(safe_station) / "runs" / safe_run
    return rel("runs", validate_run_id(run_id))


def append_esign_sidecar(run_dir: Path, record: EsignRecord | dict[str, Any]) -> Path:
    """Append an HMAC envelope to ``esign.jsonl`` under ``run_dir`` (append-only)."""
    _require_esign_features()
    verify_esign_record(record)
    if isinstance(record, EsignRecord):
        payload = _payload_for_hmac(record)
        signature = record.hmac
    else:
        payload = _payload_for_hmac(record)
        signature = str(record.get("hmac") or "")
    envelope = {"record": payload, "hmac": signature}
    out = Path(run_dir) / _ESIGN_JSONL
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "a", encoding="utf-8") as handle:
        handle.write(_canonical_json(envelope) + "\n")
    return out


def _esign_block_lines(record: EsignRecord) -> list[str]:
    return [
        "Electronic signature",
        f"Signer: {record.signer_display_name} <{record.signer_user_id}>",
        f"Meaning: {record.meaning}",
        f"Signed at (UTC): {record.signed_at}",
        f"Artifact SHA-256: {record.artifact_sha256}",
        f"Artifact kind: {record.artifact_kind}",
        f"Re-auth method: {record.reauth_method}",
        f"Statement: {record.statement}",
        f"Signature HMAC: {record.hmac}",
    ]


def _embed_esign_text(certificate_text: str, record: EsignRecord) -> bytes:
    block = "\n".join(["", "---", *_esign_block_lines(record), ""])
    return (certificate_text.rstrip() + "\n" + block).encode("utf-8")


def _embed_esign_pdf(record: EsignRecord, *, audit: dict[str, Any] | None = None) -> bytes:
    """Rebuild a certificate PDF with an Electronic signature section.

    ``audit`` is the verified audit record the signature was computed from. It
    is passed in so the delivered PDF and the signed digest come from a single
    load of ``audit.jsonl`` (10#8): loading it a second time here left a window
    in which the signed document could show different data from what was
    hashed. ``record.artifact_sha256`` is the digest of the canonical text
    certificate for this run, which the PDF states and which anyone holding the
    run can reproduce.
    """
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos

    run_id = record.run_id
    station_id = record.station_id
    if audit is None:
        if station_id:
            with active_station_context(station_id):
                audit = load_audit_trail_verified(run_id, station_id=station_id)
        else:
            audit = load_audit_trail_verified(run_id)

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
            value = (audit.get("inputs") or {}).get("project_name", "n/a")
        else:
            value = audit.get(key, "n/a")
        if key == "user" and audit.get("user_source", "env_fallback") == "env_fallback":
            value = f"{value} (unauthenticated - env fallback)"
        pdf.cell(0, 7, f"{label}: {value}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Integrity hashes (SHA-256)", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Courier", "", 8)
    for key, value in (audit.get("hashes") or {}).items():
        pdf.multi_cell(pdf.epw, 5, f"{key}: {value}")

    pdf.ln(6)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Electronic signature", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 10)
    for line in _esign_block_lines(record)[1:]:  # skip repeated heading
        pdf.multi_cell(pdf.epw, 5, line)

    pdf.ln(4)
    pdf.set_font("Helvetica", "I", 9)
    pdf.multi_cell(
        pdf.epw,
        5,
        "This certificate documents HMAC-verified input fingerprints and an "
        "application-level electronic signature. The signature's Artifact SHA-256 "
        "covers the canonical text certificate for this run, which is reproducible "
        "from the run's audit.jsonl; this PDF reports the same record. Verify hashes "
        "against archived config snapshots before accepting results.",
    )
    return bytes(pdf.output())


def sign_audit_certificate(
    run_id: str,
    *,
    station_id: str | None = None,
    identity: UserIdentity | None = None,
    meaning: SignatureMeaning | str = SignatureMeaning.REVIEWED,
    password_or_reauth_token: str | None = None,
    fmt: str = "pdf",
) -> tuple[bytes, EsignRecord]:
    """Sign a verified audit certificate; append ``esign.jsonl`` and audit event.

    Returns ``(signed_certificate_bytes, esign_record)``. Prefer ``fmt="pdf"``;
    ``fmt="text"`` embeds the same block in the text certificate.

    Requires authenticated SSO identity. When
    ``DOCKING_PRO_ESIGN_REAUTH_SECRET`` is set (or production deploy), also
    requires ``password_or_reauth_token`` matching that secret.
    """
    _require_esign_features()
    signer = _require_signer(identity)
    reauth_method = verify_esign_reauth(password_or_reauth_token)
    safe_station = validate_station_id(station_id) if station_id else None
    meaning_value = _normalize_meaning(meaning)
    fmt_norm = (fmt or "pdf").strip().lower()
    if fmt_norm not in {"pdf", "text"}:
        raise ValueError("fmt must be 'pdf' or 'text'")

    # 10#8: load the audit record once and build everything from it — the hashed
    # content, the delivered document, and (for PDFs) the check that a
    # certificate can be produced at all. Two loads meant the signed PDF could
    # show different data from what the signature covered.
    try:
        if safe_station:
            with active_station_context(safe_station):
                audit = load_audit_trail_verified(run_id, station_id=safe_station)
        else:
            audit = load_audit_trail_verified(run_id)
    except (FileNotFoundError, AuditIntegrityError, ValueError) as exc:
        raise EsignError(f"Audit certificate unavailable for run {run_id!r}: {exc}") from exc

    canonical = audit_certificate_text_from_record(audit)
    if not canonical:
        raise EsignError(f"Audit certificate unavailable for run {run_id!r}")
    unsigned = canonical

    artifact_kind = "audit_certificate_pdf" if fmt_norm == "pdf" else "audit_certificate_text"
    # The digest covers the canonical text in both formats: for "text" it is the
    # body the signature block is appended to, and for "pdf" it is the body the
    # PDF renders and names. A PDF's own bytes are not reproducible (fpdf2
    # stamps a creation time), so hashing the PDF bound the signature to bytes
    # nobody could check — and, as written, to a PDF that was then thrown away.
    digest = compute_artifact_sha256(canonical)
    display = (signer.display_name or "").strip() or signer.email
    record = create_esign_record(
        signer_user_id=signer.email,
        signer_display_name=display,
        meaning=meaning_value,
        artifact_sha256=digest,
        artifact_kind=artifact_kind,
        run_id=run_id,
        station_id=safe_station,
        reauth_method=reauth_method,
    )

    if fmt_norm == "pdf":
        signed_bytes = _embed_esign_pdf(record, audit=audit)
    else:
        signed_bytes = _embed_esign_text(unsigned.decode("utf-8"), record)

    run_dir = resolve_run_dir(run_id, station_id=safe_station)
    append_esign_sidecar(run_dir, record)

    record_audit_event(
        "esign_applied",
        signer.email,
        {
            "run_id": record.run_id,
            "station_id": record.station_id,
            "meaning": record.meaning,
            "artifact_sha256": record.artifact_sha256,
            "artifact_kind": record.artifact_kind,
        },
    )

    return signed_bytes, record


# Backward-compatible names from the Chat 0 stub.
def sign_export(*args: Any, **kwargs: Any) -> tuple[bytes, EsignRecord]:
    """Alias for :func:`sign_audit_certificate`."""
    return sign_audit_certificate(*args, **kwargs)


def verify_export_signature(record: EsignRecord | dict[str, Any], **_kwargs: Any) -> bool:
    """Alias for :func:`verify_esign_record`."""
    return verify_esign_record(record)

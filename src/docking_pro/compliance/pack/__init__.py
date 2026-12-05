"""Enterprise Compliance & validation pack (feature-gated).

Gate new pack capabilities with ``Feature.COMPLIANCE_PACK``. Existing
HMAC audit trail, audit events, and retention purge remain under
``Feature.AUDIT_TRAIL`` and are not reimplemented here.

Preferred::

    from docking_pro.compliance.pack import (
        sign_audit_certificate,
        set_legal_hold,
        run_iq_checks,
        build_evidence_bundle,
    )
"""

from __future__ import annotations

from docking_pro.compliance.pack.esign import (
    ESIGN_REAUTH_SECRET_ENV,
    ESIGN_STATEMENT,
    EsignError,
    EsignRecord,
    SignatureMeaning,
    append_esign_sidecar,
    compute_artifact_sha256,
    create_esign_record,
    esign_reauth_required,
    esign_reauth_secret_configured,
    resolve_run_dir,
    sign_audit_certificate,
    sign_export,
    verify_esign_reauth,
    verify_esign_record,
    verify_export_signature,
)
from docking_pro.compliance.pack.evidence import build_evidence_bundle
from docking_pro.compliance.pack.iqoq import (
    IqCheck,
    OqCheck,
    iqoq_report_dir,
    render_iqoq_markdown,
    run_iq_checks,
    run_oq_checks,
    write_iqoq_report,
)
from docking_pro.compliance.pack.retention_policy import (
    AuditEventPurgeResult,
    LegalHold,
    apply_audit_event_retention,
    clear_legal_hold,
    get_audit_event_retention_days,
    is_on_hold,
    is_on_legal_hold,
    legal_holds_path,
    list_holds,
    purge_old_audit_events,
    set_legal_hold,
)

__all__ = [
    "AuditEventPurgeResult",
    "ESIGN_REAUTH_SECRET_ENV",
    "ESIGN_STATEMENT",
    "EsignError",
    "EsignRecord",
    "IqCheck",
    "LegalHold",
    "OqCheck",
    "SignatureMeaning",
    "append_esign_sidecar",
    "apply_audit_event_retention",
    "build_evidence_bundle",
    "clear_legal_hold",
    "compute_artifact_sha256",
    "create_esign_record",
    "esign_reauth_required",
    "esign_reauth_secret_configured",
    "get_audit_event_retention_days",
    "iqoq_report_dir",
    "is_on_hold",
    "is_on_legal_hold",
    "legal_holds_path",
    "list_holds",
    "purge_old_audit_events",
    "render_iqoq_markdown",
    "resolve_run_dir",
    "run_iq_checks",
    "run_oq_checks",
    "set_legal_hold",
    "sign_audit_certificate",
    "sign_export",
    "verify_esign_reauth",
    "verify_esign_record",
    "verify_export_signature",
    "write_iqoq_report",
]

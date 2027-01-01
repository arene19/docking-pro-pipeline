"""Enterprise Admin routes for the React UI (Prompt 4).

Users / SSO, ELN connectors, audit export / e-sign, retention, identity metering.
Mounted onto the workspace router.
"""

from __future__ import annotations

import dataclasses
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from docking_pro.api.auth import ApiCaller, api_rbac_active, assert_station_access, visible_station_ids
from docking_pro.licensing.rbac import Permission, Role, UserIdentity, has_permission, sees_all_stations
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger

logger = get_logger(__name__)


def _as_dict(obj: Any) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {k: _as_dict(v) for k, v in dataclasses.asdict(obj).items()}
    if hasattr(obj, "__dict__") and not isinstance(obj, type):
        return {k: _as_dict(v) for k, v in vars(obj).items() if not k.startswith("_")}
    if isinstance(obj, (list, tuple)):
        return [_as_dict(v) for v in obj]
    return obj


def _caller_email(caller: ApiCaller | None) -> str:
    if caller is None:
        return "api"
    return getattr(caller, "email", None) or "api"


def _require_feature(feature: Feature, label: str) -> None:
    if not get_tier_manager().is_feature_enabled(feature):
        raise HTTPException(status_code=403, detail=f"{label} requires Enterprise tier")


def _openable_dry_run_station(caller: ApiCaller | None, station_id: str | None) -> str | None:
    """Station id safe to stamp on a synthetic ELN dry-run, or None.

    A stale or inaccessible id must not be written onto the demo rows.
    """
    raw = (station_id or "").strip()
    if not raw:
        return None
    from docking_pro.api.auth import assert_station_access
    from docking_pro.workspace.manager import station_exists, validate_station_id

    try:
        safe = validate_station_id(raw)
    except ValueError:
        return None
    if not station_exists(safe):
        return None
    try:
        assert_station_access(caller, safe)
    except HTTPException:
        return None
    return safe


def _checked_station(caller: ApiCaller | None, station_id: str | None) -> str | None:
    """Validated station id the caller may open, or None when none was given.

    400 on a malformed id; 403 (via :func:`assert_station_access`, i.e.
    ``rbac.can_access_station``) when the caller has no grant for it.
    """
    raw = (station_id or "").strip()
    if not raw:
        return None
    from docking_pro.paths import validate_station_id

    try:
        safe = validate_station_id(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    assert_station_access(caller, safe)
    return safe


def _checked_station_or_full_access(caller: ApiCaller | None, station_id: str | None) -> str | None:
    """Like :func:`_checked_station`, but a station-restricted caller must name one.

    Without ``station_id`` these routes read the install's default runs folder,
    which belongs to no granted station, so only roles that see every station
    may omit it (01#3).
    """
    station = _checked_station(caller, station_id)
    if station is None and _station_scope(caller) is not None:
        raise HTTPException(status_code=400, detail="station_id is required")
    return station


def _station_scope(caller: ApiCaller | None) -> frozenset[str] | None:
    """Stations an unscoped listing may show this caller.

    ``None`` means no filtering (RBAC off, or a role that sees every station);
    otherwise the set of station ids the caller is granted.
    """
    if caller is None or not getattr(caller, "rbac_enforced", False):
        return None
    if sees_all_stations(caller.role):
        return None
    return frozenset(visible_station_ids(caller, sorted(caller.granted_station_ids)))


def _require_permission(caller: ApiCaller | None, permission: Permission, label: str) -> None:
    if caller is None or not getattr(caller, "rbac_enforced", False):
        # When RBAC is inactive (shared key / no SSO), treat as full admin for Enterprise panels.
        return
    if not has_permission(caller.role, permission):
        raise HTTPException(status_code=403, detail=f"{label} requires {permission.value} permission")


def _permissions_map(caller: ApiCaller | None) -> dict[str, bool]:
    rbac = bool(caller and getattr(caller, "rbac_enforced", False))
    role = getattr(caller, "role", None) if caller else None

    def _ok(perm: Permission) -> bool:
        if not rbac:
            return True
        return role is not None and has_permission(role, perm)

    return {
        "view_audit_trail": _ok(Permission.VIEW_AUDIT_TRAIL),
        "manage_users": _ok(Permission.MANAGE_USERS),
        "delete_stations": _ok(Permission.DELETE_STATIONS),
        "manage_cloud_batch": _ok(Permission.MANAGE_CLOUD_BATCH),
        "manage_aws": _ok(Permission.MANAGE_AWS_CREDENTIALS),
        "export_data": _ok(Permission.EXPORT_DATA),
        "run_jobs": _ok(Permission.RUN_JOBS),
    }


def _esign_reauth_mode() -> str:
    """How e-sign re-authentication works here: ``pin`` (blank PIN rejected),
    ``sso`` (no PIN needed) or ``unconfigured`` (signing refused until the secret is set)."""
    import os

    from docking_pro.compliance.pack.esign import ESIGN_REAUTH_SECRET_ENV
    from docking_pro.licensing.license_manager import is_production_deploy

    if os.environ.get(ESIGN_REAUTH_SECRET_ENV, "").strip():
        return "pin"
    try:
        if is_production_deploy():
            return "unconfigured"
    except Exception:
        logger.exception("Could not determine production deploy mode")
    return "sso"


class RolePatchBody(BaseModel):
    role: str


class StationGrantsBody(BaseModel):
    station_ids: list[str] = Field(default_factory=list)


class ApiKeyMintBody(BaseModel):
    label: str = "react-admin"
    # 01#6: stored as the key's expires_at and enforced on every lookup.
    # None mints a key that never expires (what the web UI asks for).
    expires_days: int | None = Field(default=None, ge=1, le=3650)


class RetentionPreviewBody(BaseModel):
    retention_days: int = Field(ge=1, le=3650)
    station_id: str | None = None


class RetentionApplyBody(BaseModel):
    retention_days: int = Field(ge=1, le=3650)
    station_id: str | None = None
    run_ids: list[str] = Field(default_factory=list)


class LegalHoldBody(BaseModel):
    station_id: str
    run_id: str | None = None
    reason: str = ""


class EsignBody(BaseModel):
    run_id: str
    station_id: str | None = None
    meaning: str = "reviewed"
    password_or_reauth_token: str | None = None
    fmt: str = "pdf"


class AuditPrepareBody(BaseModel):
    start: str
    end: str
    fmt: str = "jsonl"


def register_admin_routes(router: APIRouter, *, auth_fn) -> None:
    """Attach Prompt-4 Enterprise Admin endpoints to ``router``."""

    @router.get("/admin/capabilities")
    def admin_capabilities(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        tm = get_tier_manager()
        from docking_pro.shared.sso import sso_active

        return {
            "tier": tm.tier.value if hasattr(tm.tier, "value") else str(tm.tier),
            "sso_enabled": bool(sso_active()),
            "rbac_active": api_rbac_active() or bool(caller and getattr(caller, "rbac_enforced", False)),
            "caller": {
                "email": getattr(caller, "email", None) if caller else None,
                "role": (
                    caller.role.value
                    if caller and getattr(caller, "role", None) and hasattr(caller.role, "value")
                    else (str(caller.role) if caller and getattr(caller, "role", None) else None)
                ),
            },
            "permissions": _permissions_map(caller),
            "esign_reauth": _esign_reauth_mode(),
            "features": {
                "audit_trail": tm.is_feature_enabled(Feature.AUDIT_TRAIL),
                "team_workspace": tm.is_feature_enabled(Feature.TEAM_WORKSPACE),
                "compliance_pack": tm.is_feature_enabled(Feature.COMPLIANCE_PACK),
                "eln_connectors": tm.is_feature_enabled(Feature.ELN_CONNECTORS),
                "identity_metering": tm.is_feature_enabled(Feature.IDENTITY_METERING),
                "cloud_batch": tm.is_feature_enabled(Feature.CLOUD_BATCH),
                "run_history": tm.is_feature_enabled(Feature.RUN_HISTORY),
            },
        }

    # ── Team runs / audit certificates ───────────────────────────────────────

    @router.get("/admin/team-runs")
    def team_runs(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        station_id: str | None = None,
        limit: int = 50,
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.AUDIT_TRAIL, "Team workspace audit")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "View team runs")
        from docking_pro.db.workspace_db import list_team_runs, query_team_runs_unscoped

        station = _checked_station(caller, station_id)
        scope = _station_scope(caller)
        try:
            if station:
                runs = list_team_runs(station_id=station, limit=limit)
            elif scope is None:
                runs = query_team_runs_unscoped(limit=limit)
            else:
                # Filter before applying the limit so granted rows are not crowded out.
                runs = [
                    row
                    for row in query_team_runs_unscoped()
                    if row.get("station_id") in scope
                ][: max(limit, 0)]
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"runs": runs}

    @router.get("/admin/runs/history")
    def run_history(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        station_id: str | None = None,
        limit: int = 30,
    ):
        caller = auth_fn(x_api_key)
        _require_permission(caller, Permission.VIEW_REPORTS, "View run history")
        from docking_pro.paths import active_station_context, clear_paths_cache, rel
        from docking_pro.workflow.run_manager import list_run_history

        # Unscoped history reads the install's default runs folder, which
        # belongs to no granted station: only roles that see everything get it.
        station = _checked_station_or_full_access(caller, station_id)
        def _missing_logs() -> list[dict[str, Any]]:
            # Runs this install recorded writing whose audit log has gone (their
            # folder was deleted). Enterprise only (the audit trail is), and never
            # allowed to break the history page (#54).
            try:
                if not get_tier_manager().is_feature_enabled(Feature.AUDIT_TRAIL):
                    return []
                from docking_pro.compliance.audit_trail import audit_runs_missing_their_log

                return [
                    {"run_id": str(r.get("run_id", "")), "station_id": str(r.get("station_id", ""))}
                    for r in audit_runs_missing_their_log(station_id=station)
                ]
            except Exception:  # noqa: BLE001
                return []

        if station:
            with active_station_context(station):
                clear_paths_cache()
                history = list_run_history(limit=limit)
                runs_dir_found = rel("runs").is_dir()
                missing = _missing_logs()
        else:
            history = list_run_history(limit=limit)
            runs_dir_found = rel("runs").is_dir()
            missing = _missing_logs()
        return {
            "history": history,
            "runs_dir_found": runs_dir_found,
            "runs_missing_audit_log": missing,
        }

    @router.get("/admin/audit/runs/{run_id}")
    def audit_trail_view(
        run_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        station_id: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.AUDIT_TRAIL, "Audit trail")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "View audit trail")
        from docking_pro.compliance.audit_trail import load_audit_trail
        from docking_pro.paths import active_station_context, clear_paths_cache

        station = _checked_station_or_full_access(caller, station_id)
        ctx = active_station_context(station) if station else None
        try:
            if ctx:
                with ctx:
                    clear_paths_cache()
                    trail = load_audit_trail(run_id, station_id=station)
            else:
                trail = load_audit_trail(run_id, station_id=station)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not trail:
            raise HTTPException(status_code=404, detail="Audit trail not found")
        return {"trail": trail}

    def _certificate_response(
        caller: ApiCaller | None, run_id: str, station_id: str | None, fmt: str
    ) -> Response:
        from docking_pro.compliance.audit_trail import (
            audit_certificate_unavailable_reason,
            export_audit_certificate_bytes,
            export_audit_certificate_pdf_bytes,
        )

        station = _checked_station_or_full_access(caller, station_id)
        reason = audit_certificate_unavailable_reason(run_id, station_id=station)
        if reason is not None:
            # Never send an empty PDF or a "certificate unavailable" text file as a download.
            raise HTTPException(status_code=404, detail=f"Audit certificate unavailable: {reason}")
        try:
            if fmt == "pdf":
                data = export_audit_certificate_pdf_bytes(run_id, station_id=station)
            else:
                data = export_audit_certificate_bytes(run_id, station_id=station)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not data:
            raise HTTPException(
                status_code=404, detail="Audit certificate unavailable: the certificate is empty."
            )
        media = "application/pdf" if fmt == "pdf" else "text/plain"
        return Response(
            content=data,
            media_type=media,
            headers={"Content-Disposition": f'attachment; filename="audit_{run_id}.{fmt}"'},
        )

    @router.get("/admin/audit/runs/{run_id}/certificate.pdf")
    def audit_certificate_pdf(
        run_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        station_id: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.AUDIT_TRAIL, "Audit certificate")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "Download audit certificate")
        return _certificate_response(caller, run_id, station_id, "pdf")

    @router.get("/admin/audit/runs/{run_id}/certificate.txt")
    def audit_certificate_txt(
        run_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        station_id: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.AUDIT_TRAIL, "Audit certificate")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "Download audit certificate")
        return _certificate_response(caller, run_id, station_id, "txt")

    @router.post("/admin/audit/events/prepare")
    def audit_events_prepare(
        body: AuditPrepareBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.AUDIT_TRAIL, "Audit event export")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "Export audit events")
        from docking_pro.compliance.audit_events import summarize_audit_events_integrity

        verified, total, integrity_error = summarize_audit_events_integrity(
            start=body.start, end=body.end
        )
        return {
            "verified": verified,
            "total": total,
            "integrity_error": str(integrity_error) if integrity_error else None,
            # An empty log has nothing that fails to verify: "ok" says the chain holds, and
            # "empty" says there was nothing in the range (tier test 6.07: a fresh upgrade
            # with no events used to read as not-ok, i.e. as a failure).
            "ok": integrity_error is None,
            "empty": total == 0,
            "fmt": body.fmt,
            "start": body.start,
            "end": body.end,
        }

    @router.get("/admin/audit/events/export")
    def audit_events_export(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        start: str = Query(...),
        end: str = Query(...),
        fmt: str = Query("jsonl"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.AUDIT_TRAIL, "Audit event export")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "Export audit events")
        from docking_pro.compliance.audit_events import export_audit_events_bytes
        from docking_pro.compliance.audit_trail import AuditIntegrityError

        try:
            data = export_audit_events_bytes(start=start, end=end, fmt=fmt)
        except AuditIntegrityError as exc:
            raise HTTPException(status_code=409, detail=f"Audit integrity failure: {exc}") from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        extension = "jsonl" if fmt == "jsonl" else "csv"
        mime = "application/x-ndjson" if fmt == "jsonl" else "text/csv"
        return Response(
            content=data,
            media_type=mime,
            headers={
                "Content-Disposition": f'attachment; filename="audit_events_{start[:10]}_{end[:10]}.{extension}"'
            },
        )

    @router.post("/admin/audit/esign")
    def audit_esign(
        body: EsignBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.COMPLIANCE_PACK, "E-sign")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "E-sign audit certificate")
        from docking_pro.compliance.pack.esign import sign_audit_certificate

        station = _checked_station_or_full_access(caller, body.station_id)
        email = _caller_email(caller)
        role = getattr(caller, "role", Role.ADMIN) if caller else Role.ADMIN
        if not isinstance(role, Role):
            try:
                role = Role(str(role).lower())
            except ValueError:
                role = Role.ADMIN
        identity = UserIdentity(email=email, role=role, display_name=email)
        try:
            data, record = sign_audit_certificate(
                body.run_id,
                identity=identity,
                meaning=body.meaning,
                password_or_reauth_token=body.password_or_reauth_token,
                station_id=station,
                fmt=body.fmt,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "record": _as_dict(record),
            "bytes_b64": __import__("base64").b64encode(data).decode("ascii"),
            "fmt": body.fmt,
        }

    # ── Retention ────────────────────────────────────────────────────────────

    @router.get("/admin/retention/config")
    def retention_config(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.AUDIT_TRAIL, "Data retention")
        from docking_pro.compliance.retention import get_retention_days

        days = get_retention_days()
        return {"retention_days": days, "default_days": days if days is not None else 90}

    @router.post("/admin/retention/preview")
    def retention_preview(
        body: RetentionPreviewBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.AUDIT_TRAIL, "Data retention")
        _require_permission(caller, Permission.DELETE_STATIONS, "Preview retention")
        from docking_pro.compliance.retention import preview_retention

        preview = preview_retention(body.retention_days, station_id=body.station_id)
        candidates = [
            {
                "station_id": c.station_id,
                "run_id": c.run_id,
                "age_days": c.age_days,
                "status": c.status,
                "user": c.user or "",
                "project_name": c.project_name or "",
                "purgeable_bytes": c.purgeable_bytes,
            }
            for c in preview.candidates
        ]
        return {
            "retention_days": preview.retention_days,
            "candidates": candidates,
            "total_purgeable_bytes": preview.total_purgeable_bytes,
        }

    @router.post("/admin/retention/apply")
    def retention_apply(
        body: RetentionApplyBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.AUDIT_TRAIL, "Data retention")
        _require_permission(caller, Permission.DELETE_STATIONS, "Apply retention")
        from docking_pro.compliance.audit_events import (
            record_audit_event_best_effort,
            refuse_if_audit_unsigned_under_strict,
        )
        from docking_pro.compliance.retention import apply_retention_policy

        # Strict + no audit key: refuse before anything is deleted, not after, when
        # only the audit of a purge that already happened can fail.
        refuse_if_audit_unsigned_under_strict()
        result = apply_retention_policy(
            body.retention_days,
            station_id=body.station_id,
            run_ids=frozenset(body.run_ids) if body.run_ids else None,
            dry_run=False,
        )
        # The purge has already deleted the lab's run artifacts by the time this
        # runs; under DOCKING_PRO_AUDIT_STRICT the failure to record it must reach
        # the caller rather than be answered with a 200 and a purge list.
        record_audit_event_best_effort(
            "retention_purge_applied",
            _caller_email(caller),
            {
                "retention_days": result.retention_days,
                "runs_purged": len(result.purged),
                "bytes_freed": result.total_bytes_freed,
                "station_scope": body.station_id or "all",
            },
            context="retention purge",
            logger=logger,
        )
        return {
            "retention_days": result.retention_days,
            "purged": [
                {"station_id": p.station_id, "run_id": p.run_id, "bytes_freed": p.bytes_freed}
                for p in result.purged
            ],
            "total_bytes_freed": result.total_bytes_freed,
            "skipped_run_ids": list(result.skipped_run_ids),
            "skipped_legal_hold": list(result.skipped_legal_hold),
        }

    # ── Compliance pack: legal holds / IQOQ ──────────────────────────────────

    @router.get("/admin/compliance/legal-holds")
    def list_legal_holds(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        station_id: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.COMPLIANCE_PACK, "Legal holds")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "View legal holds")
        from docking_pro.compliance.pack.retention_policy import list_holds

        station = _checked_station(caller, station_id)
        holds = list_holds(station_id=station)
        scope = _station_scope(caller)
        if station is None and scope is not None:
            holds = [h for h in holds if h.station_id in scope]
        return {"holds": [_as_dict(h) for h in holds]}

    @router.post("/admin/compliance/legal-holds")
    def create_legal_hold(
        body: LegalHoldBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.COMPLIANCE_PACK, "Legal holds")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "Set legal hold")
        from docking_pro.compliance.pack.retention_policy import set_legal_hold

        station = _checked_station(caller, body.station_id)
        if station is None:
            raise HTTPException(status_code=400, detail="station_id is required")
        hold = set_legal_hold(
            station,
            body.run_id,
            reason=body.reason or "legal hold",
            user_id=_caller_email(caller),
        )
        return {"hold": _as_dict(hold)}

    @router.delete("/admin/compliance/legal-holds")
    def delete_legal_hold(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        station_id: str = Query(...),
        run_id: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.COMPLIANCE_PACK, "Legal holds")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "Clear legal hold")
        from docking_pro.compliance.pack.retention_policy import clear_legal_hold

        station = _checked_station(caller, station_id)
        if station is None:
            raise HTTPException(status_code=400, detail="station_id is required")
        cleared = clear_legal_hold(station, run_id, user_id=_caller_email(caller))
        return {"cleared": bool(cleared)}

    @router.post("/admin/compliance/iq")
    def run_iq(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.COMPLIANCE_PACK, "IQ checks")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "Run IQ checks")
        from docking_pro.compliance.pack.iqoq import run_iq_checks

        checks = run_iq_checks()
        return {"checks": [_as_dict(c) for c in checks]}

    @router.post("/admin/compliance/oq")
    def run_oq(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.COMPLIANCE_PACK, "OQ checks")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "Run OQ checks")
        from docking_pro.compliance.pack.iqoq import run_oq_checks

        checks = run_oq_checks()
        return {"checks": [_as_dict(c) for c in checks]}

    @router.get("/admin/compliance/evidence.zip")
    def evidence_zip(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.COMPLIANCE_PACK, "Evidence bundle")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "Download evidence bundle")
        from docking_pro.compliance.pack.evidence import build_evidence_bundle

        try:
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "compliance_evidence.zip"
                path = build_evidence_bundle(out)
                data = path.read_bytes()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return Response(
            content=data,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="compliance_evidence.zip"'},
        )

    # ── Usage / cloud queue ──────────────────────────────────────────────────

    @router.get("/admin/usage/dashboard")
    def usage_dashboard(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        start: str | None = None,
        end: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.CLOUD_BATCH, "Usage dashboard")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "View usage dashboard")
        from docking_pro.cloud.usage_stats import build_usage_dashboard

        return build_usage_dashboard(start=start, end=end, station_ids=_station_scope(caller))

    @router.post("/admin/cloud/refresh")
    def refresh_cloud(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.CLOUD_BATCH, "Cloud queue refresh")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "Refresh cloud jobs")
        from docking_pro.cloud.job_submitter import refresh_all_cloud_jobs

        count = refresh_all_cloud_jobs()
        return {"refreshed": count}

    # ── Identity & metering ──────────────────────────────────────────────────

    @router.get("/admin/identity/saml-readiness")
    def saml_readiness(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.IDENTITY_METERING, "SAML readiness")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "View identity status")
        from docking_pro.identity_gov.saml_bridge import assess_saml_bridge_readiness

        status = assess_saml_bridge_readiness()
        payload = _as_dict(status)
        # ``ready`` is a property, so dataclass serialization drops it.
        payload["ready"] = bool(status.ready)
        return payload

    @router.get("/admin/identity/scim")
    def scim_status(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.IDENTITY_METERING, "SCIM status")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "View SCIM status")
        from docking_pro.identity_gov.scim import scim_base_path, scim_enabled

        return {
            "enabled": scim_enabled(),
            "base_path": scim_base_path(),
            "note": "SCIM token is never returned via this endpoint.",
        }

    @router.get("/admin/identity/metering")
    def identity_metering(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.IDENTITY_METERING, "Identity metering")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "View metering")
        from docking_pro.identity_gov.metering import metering_summary

        return metering_summary()

    # ── ELN connectors ───────────────────────────────────────────────────────

    @router.get("/admin/eln/connectors")
    def eln_connectors(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.ELN_CONNECTORS, "ELN connectors")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "View ELN connectors")
        from docking_pro.integrations.eln.config import list_connector_statuses

        statuses = list_connector_statuses()
        return {"connectors": [_as_dict(s) for s in statuses]}

    @router.post("/admin/eln/connectors/{key}/test")
    def eln_test(
        key: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.ELN_CONNECTORS, "ELN connectors")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "Test ELN connector")
        from docking_pro.integrations.eln.config import probe_connector_connection

        result = probe_connector_connection(key)
        return _as_dict(result)

    @router.get("/admin/eln/benchling/dry-run/preview")
    def eln_dry_run_preview(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        station_id: str | None = None,
        run_id: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.ELN_CONNECTORS, "ELN dry-run")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "ELN dry-run")
        from docking_pro.integrations.eln.payload import build_eln_dry_run_payload

        open_station = _openable_dry_run_station(caller, station_id)
        try:
            payload = build_eln_dry_run_payload(station_id=open_station)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _as_dict(payload)

    @router.post("/admin/eln/benchling/dry-run/push")
    def eln_dry_run_push(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        station_id: str | None = None,
        confirm: bool = False,
    ):
        """Live Benchling sample push (writes assay-result rows). Requires confirm=true."""
        caller = auth_fn(x_api_key)
        _require_feature(Feature.ELN_CONNECTORS, "ELN dry-run push")
        _require_permission(caller, Permission.VIEW_AUDIT_TRAIL, "ELN dry-run push")
        if not confirm:
            raise HTTPException(
                status_code=400,
                detail="Pass confirm=true — this creates assay result rows in your Benchling tenant.",
            )
        from docking_pro.integrations.eln.config import list_connector_statuses
        from docking_pro.integrations.eln.dispatch import get_registered_connectors
        from docking_pro.integrations.eln.payload import build_eln_dry_run_payload

        bench = next((row for row in list_connector_statuses() if row.key == "benchling"), None)
        if bench is None or not bench.enabled or not bench.configured:
            raise HTTPException(
                status_code=400,
                detail="Benchling must be enabled and configured before a live dry-run push.",
            )
        connector = get_registered_connectors().get("benchling")
        if connector is None:
            raise HTTPException(status_code=500, detail="Benchling connector is not registered.")
        open_station = _openable_dry_run_station(caller, station_id)
        try:
            sample = build_eln_dry_run_payload(station_id=open_station)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        result = connector.push_hits(sample)
        return {
            "ok": bool(result.ok),
            "external_id": getattr(result, "external_id", None),
            "error": getattr(result, "error", None),
        }

    # ── User management / SSO ────────────────────────────────────────────────

    @router.get("/admin/users")
    def admin_users(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        role: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.TEAM_WORKSPACE, "User management")
        _require_permission(caller, Permission.MANAGE_USERS, "List users")
        from docking_pro.db.workspace_db import list_users
        from docking_pro.shared.sso import sso_active

        if not sso_active() and api_rbac_active() is False:
            # Allow listing on Enterprise without SSO for visibility; mutations still gated.
            pass
        users = list_users(role=role)
        return {"users": users, "sso_enabled": bool(sso_active())}

    @router.patch("/admin/users/{email}/role")
    def patch_user_role(
        email: str,
        body: RolePatchBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.TEAM_WORKSPACE, "User management")
        _require_permission(caller, Permission.MANAGE_USERS, "Change user role")
        from docking_pro.db.workspace_db import set_user_role

        try:
            # None is a clean role change (no credential revoke). A missing
            # email raises ValueError; seat limits raise PermissionError.
            result = set_user_role(email, body.role)
        except ValueError as exc:
            detail = str(exc)
            if detail.startswith("No user found"):
                raise HTTPException(status_code=404, detail="User not found") from exc
            raise HTTPException(status_code=400, detail=detail) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "result": result}

    @router.get("/admin/users/{email}/stations")
    def user_stations(
        email: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.TEAM_WORKSPACE, "Station access")
        _require_permission(caller, Permission.MANAGE_USERS, "View station grants")
        from docking_pro.db.workspace_db import list_granted_station_ids

        return {"station_ids": sorted(list_granted_station_ids(email))}

    @router.put("/admin/users/{email}/stations")
    def put_user_stations(
        email: str,
        body: StationGrantsBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.TEAM_WORKSPACE, "Station access")
        _require_permission(caller, Permission.MANAGE_USERS, "Edit station grants")
        from docking_pro.db.workspace_db import (
            grant_station_access,
            list_granted_station_ids,
            revoke_station_access,
        )

        current = set(list_granted_station_ids(email))
        desired = set(body.station_ids)
        granter = _caller_email(caller)
        for sid in desired - current:
            grant_station_access(email, sid, granted_by=granter)
        for sid in current - desired:
            revoke_station_access(email, sid)
        return {"station_ids": sorted(list_granted_station_ids(email))}

    @router.get("/admin/users/{email}/api-keys")
    def list_api_keys(
        email: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.TEAM_WORKSPACE, "API keys")
        _require_permission(caller, Permission.MANAGE_USERS, "List API keys")
        from docking_pro.db.workspace_db import list_user_api_keys

        return {"keys": list_user_api_keys(email)}

    @router.post("/admin/users/{email}/api-keys")
    def mint_api_key(
        email: str,
        body: ApiKeyMintBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.TEAM_WORKSPACE, "API keys")
        _require_permission(caller, Permission.MANAGE_USERS, "Mint API key")
        from docking_pro.db.workspace_db import mint_user_api_key

        try:
            plaintext = mint_user_api_key(
                email,
                label=body.label,
                created_by=_caller_email(caller),
                expires_days=body.expires_days,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "api_key": plaintext,
            "label": body.label,
            "email": email,
            "expires_days": body.expires_days,
        }

    @router.delete("/admin/api-keys/{key_hash}")
    def revoke_api_key(
        key_hash: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_feature(Feature.TEAM_WORKSPACE, "API keys")
        _require_permission(caller, Permission.MANAGE_USERS, "Revoke API key")
        from docking_pro.db.workspace_db import revoke_user_api_key

        ok = revoke_user_api_key(key_hash)
        if not ok:
            raise HTTPException(status_code=404, detail="API key not found")
        return {"ok": True}

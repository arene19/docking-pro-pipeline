"""Station-scoped Benchling handoff from Results (chemist-facing).

Distinct from Admin dry-run (synthetic sample) and from automatic post-run
``maybe_push_eln_hits``. These routes push a **real completed run** after an
explicit confirm click.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException

from docking_pro.api.auth import ApiCaller, assert_station_access
from docking_pro.compliance.audit_trail import sanitize_run_id
from docking_pro.licensing.rbac import Permission, has_permission
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import active_station_context, clear_paths_cache, rel
from docking_pro.workspace.manager import station_exists, validate_station_id

logger = get_logger(__name__)

_SUCCESS_STATUSES = frozenset(
    {"completed", "success", "succeeded", "completed_with_errors"}
)
_PREVIEW_SAMPLE_LIMIT = 5


def _require_eln_feature() -> None:
    if not get_tier_manager().is_feature_enabled(Feature.ELN_CONNECTORS):
        raise HTTPException(
            status_code=403,
            detail="Push to Benchling requires Enterprise (ELN connectors).",
        )


def _require_export_permission(caller: ApiCaller | None) -> None:
    """Same gate as Results CSV / export actions that leave the station."""
    if caller is None or not getattr(caller, "rbac_enforced", False):
        return
    if not has_permission(caller.role, Permission.EXPORT_DATA):
        raise HTTPException(
            status_code=403,
            detail="Push to Benchling requires the export_data permission.",
        )


def _station_guard(station_id: str, caller: ApiCaller | None) -> str:
    try:
        station_id = validate_station_id(station_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    assert_station_access(caller, station_id)
    if not station_exists(station_id):
        raise HTTPException(status_code=404, detail="Station not found")
    return station_id


def _safe_run_id(run_id: str) -> str:
    try:
        return sanitize_run_id(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _load_run_manifest(run_id: str) -> tuple[Path, dict[str, Any]]:
    safe = _safe_run_id(run_id)
    manifest_path = rel("runs", safe, "manifest.json")
    if not manifest_path.is_file():
        raise HTTPException(status_code=404, detail=f"Run not found: {safe}")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail="Could not read run manifest") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=500, detail="Invalid run manifest")
    return manifest_path, data


def _benchling_status_row() -> dict[str, Any]:
    from docking_pro.integrations.eln.config import list_connector_statuses

    for row in list_connector_statuses():
        if row.key == "benchling":
            return {
                "key": row.key,
                "enabled": bool(row.enabled),
                "configured": bool(row.configured),
                "registered": bool(row.registered),
            }
    return {
        "key": "benchling",
        "enabled": False,
        "configured": False,
        "registered": False,
    }


def _caller_user_id(caller: ApiCaller | None) -> str | None:
    if caller is None:
        return None
    return getattr(caller, "email", None) or None


def _build_payload(
    station_id: str,
    run_id: str,
    *,
    manifest_path: Path,
    manifest: dict[str, Any],
    caller: ApiCaller | None,
):
    from docking_pro.integrations.eln.payload import HitExportPayload

    return HitExportPayload.from_run_artifacts(
        station_id=station_id,
        run_id=run_id,
        project_name=str(manifest.get("project_name") or "") or None,
        user_id=_caller_user_id(caller),
        manifest_path=manifest_path,
        manifest=manifest,
    )


def _preview_ligands(payload) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for lig in payload.ligands[:_PREVIEW_SAMPLE_LIMIT]:
        snippet = lig.interactions_summary or ""
        if len(snippet) > 160:
            snippet = snippet[:157] + "…"
        rows.append(
            {
                "ligand_name": lig.ligand_name,
                "best_affinity": lig.best_affinity,
                "target": lig.target,
                "interactions_summary": snippet or None,
            }
        )
    return rows


def _readiness_and_payload(
    station_id: str,
    run_id: str,
    *,
    caller: ApiCaller | None,
) -> dict[str, Any]:
    safe = _safe_run_id(run_id)
    with active_station_context(station_id):
        clear_paths_cache()
        manifest_path, manifest = _load_run_manifest(safe)
        status = str(manifest.get("status") or "").strip().lower()
        connector = _benchling_status_row()
        warnings: list[str] = [
            "Pushing again may create duplicate Benchling rows.",
            "This creates docking hit assay result rows — not a full Benchling notebook entry.",
        ]

        disabled_reason: str | None = None
        if status not in _SUCCESS_STATUSES:
            disabled_reason = (
                f"Run status is {status or 'unknown'}; push requires a completed run."
            )
        elif not connector["enabled"]:
            disabled_reason = (
                "Benchling is not enabled. Ask an Admin to set DOCKING_PRO_ELN_ENABLED=benchling."
            )
        elif not connector["configured"]:
            disabled_reason = (
                "Benchling is not configured (base URL, API key, and assay schema id required)."
            )

        payload = _build_payload(
            station_id,
            safe,
            manifest_path=manifest_path,
            manifest=manifest,
            caller=caller,
        )
        if not payload.ligands and disabled_reason is None:
            warnings.append(
                "No screening hit rows found for this run — push would send run metadata only."
            )
        if not any(lig.interactions_summary for lig in payload.ligands):
            warnings.append(
                "Interaction summaries are empty for these hits "
                "(often missing when PLIP was not run or not merged into the screening CSV)."
            )

        last_push = None
        eln_meta = manifest.get("eln_push")
        if isinstance(eln_meta, dict):
            last_push = eln_meta.get("benchling")

        from docking_pro.integrations.eln.payload import ELN_MAX_LIGANDS_ENV

        max_raw = os.environ.get(ELN_MAX_LIGANDS_ENV, "").strip()
        try:
            max_ligands = max(int(max_raw), 0) if max_raw else 100
        except ValueError:
            max_ligands = 100

        return {
            "station_id": station_id,
            "run_id": safe,
            "run_status": status or None,
            "ready": disabled_reason is None,
            "disabled_reason": disabled_reason,
            "connector": connector,
            "project_name": payload.project_name,
            "ligand_count": len(payload.ligands),
            "max_ligands": max_ligands,
            "max_ligands_env": ELN_MAX_LIGANDS_ENV,
            "sample_ligands": _preview_ligands(payload),
            "warnings": warnings,
            "last_push": last_push if isinstance(last_push, dict) else None,
            "docs": "docs/ELN_CONNECTORS.md",
        }


def _record_push_on_manifest(
    manifest_path: Path,
    manifest: dict[str, Any],
    *,
    ok: bool,
    external_id: str | None,
    error: str | None,
    ligand_count: int,
) -> None:
    """Best-effort last-push stamp (does not dedupe Benchling rows)."""
    from docking_pro.integrations.eln.dispatch import public_eln_error

    try:
        eln_push = manifest.get("eln_push")
        if not isinstance(eln_push, dict):
            eln_push = {}
        eln_push["benchling"] = {
            "at": datetime.now(timezone.utc).isoformat(),
            "ok": ok,
            "external_id": external_id,
            "error": public_eln_error(error),
            "ligand_count": ligand_count,
        }
        manifest["eln_push"] = eln_push
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        logger.warning("Could not record Benchling push on manifest: %s", exc)


def register_eln_station_routes(router: APIRouter, *, auth_fn) -> None:
    """Attach chemist Results → Benchling preview/push endpoints."""

    @router.get("/stations/{station_id}/runs/{run_id}/eln/benchling/preview")
    def benchling_run_preview(
        station_id: str,
        run_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _require_eln_feature()
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        return _readiness_and_payload(station_id, run_id, caller=caller)

    @router.post("/stations/{station_id}/runs/{run_id}/eln/benchling/push")
    def benchling_run_push(
        station_id: str,
        run_id: str,
        confirm: bool = False,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        """Push real run hits to Benchling Assay Results. Requires confirm=true."""
        caller = auth_fn(x_api_key)
        _require_eln_feature()
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        if not confirm:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Pass confirm=true — this creates assay result rows in your "
                    "Benchling tenant for this docking run."
                ),
            )

        safe = _safe_run_id(run_id)
        with active_station_context(station_id):
            clear_paths_cache()
            preview = _readiness_and_payload(station_id, safe, caller=caller)
            if not preview["ready"]:
                raise HTTPException(
                    status_code=400,
                    detail=preview["disabled_reason"] or "Benchling push is not ready.",
                )

            from docking_pro.integrations.eln.dispatch import (
                _maybe_audit_eln_push,
                get_registered_connectors,
            )

            connector = get_registered_connectors().get("benchling")
            if connector is None:
                raise HTTPException(
                    status_code=500, detail="Benchling connector is not registered."
                )

            manifest_path, manifest = _load_run_manifest(safe)
            payload = _build_payload(
                station_id,
                safe,
                manifest_path=manifest_path,
                manifest=manifest,
                caller=caller,
            )
            result = connector.push_hits(payload)
            from docking_pro.integrations.eln.dispatch import public_eln_error

            public_error = public_eln_error(getattr(result, "error", None))
            ligand_count = len(payload.ligands)
            # Stamp BEFORE auditing: under DOCKING_PRO_AUDIT_STRICT=1 the audit call
            # below raises when the audit store is down (-> HTTP 500, kept on purpose),
            # but Benchling has already taken the rows, so the manifest must record the
            # push and its external id regardless.
            _record_push_on_manifest(
                manifest_path,
                manifest,
                ok=bool(result.ok),
                external_id=getattr(result, "external_id", None),
                error=public_error,
                ligand_count=ligand_count,
            )
            _maybe_audit_eln_push(
                "benchling",
                safe,
                station_id,
                result,
                user_id=_caller_user_id(caller),
                # caller is an authenticated ApiCaller and _caller_user_id returns its
                # email, so when it is not None the actor is a verified identity.
                user_source="authenticated",
            )
            return {
                "ok": bool(result.ok),
                "external_id": getattr(result, "external_id", None),
                "error": public_error,
                "run_id": safe,
                "station_id": station_id,
                "ligand_count": ligand_count,
            }

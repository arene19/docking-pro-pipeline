"""Workspace REST routes for the React UI (stations, config, libraries, results).

Mounted from ``create_app`` when ``Feature.REST_API`` is available (Pro+).
Auth follows the same per-endpoint API-key pattern as job routes.
"""

from __future__ import annotations

import csv
import io
import json
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from docking_pro.api.auth import (
    api_rbac_active,
    assert_api_caller_can_run,
    assert_station_access,
    assert_station_id_required,
    verify_and_resolve_api_caller,
    visible_station_ids,
)
from docking_pro.licensing.license_manager import log_license_status
from docking_pro.shared.deploy_notices import deploy_notices
from docking_pro.licensing.rbac import Permission, has_permission
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import UnsafePathError, active_station_context, clear_paths_cache, rel
from docking_pro.ui_mode import resolve_ui_mode
from docking_pro.workspace.manager import (
    StationBusyError,
    create_station,
    delete_station,
    list_stations,
    load_station_config,
    load_station_meta,
    save_station_config,
    station_delete_blockers,
    station_exists,
    validate_station_id,
)

logger = get_logger(__name__)


# Folders under ``workspaces/`` that the product itself creates. They are not projects and have
# no ``station.yaml``, so the Projects list used to show one as "Cannot open: folder has no
# station.yaml (incomplete station)" the first time IQ/OQ or a legal hold ran (tier test 8.16).
# They stay in ``on_disk`` and ``taken_ids`` -- a new project still cannot reuse the name.
_SYSTEM_FOLDERS = frozenset({"_compliance"})


def _product_version() -> str:
    """Read VERSION from project root (parity with Streamlit sidebar caption)."""
    try:
        from docking_pro.paths import get_project_root

        path = get_project_root() / "VERSION"
        if path.is_file():
            text = path.read_text(encoding="utf-8").strip()
            if text:
                return text
    except Exception:
        pass
    image = (os.environ.get("DOCKING_PRO_IMAGE") or "").strip()
    if ":" in image:
        return image.rsplit(":", 1)[-1] or "unknown"
    return "unknown"


def _load_master(station_id: str):
    from docking_pro.pipeline.config_utils import MasterConfigLoadError, load_master_config

    try:
        return load_master_config(station_id)
    except MasterConfigLoadError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Could not load station config: {exc}",
        ) from exc


def _save_master(master: dict[str, Any], station_id: str) -> None:
    from docking_pro.pipeline.config_utils import MasterConfigSaveBlockedError, save_master_config

    try:
        save_master_config(master, station_id=station_id)
    except MasterConfigSaveBlockedError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Could not load station config: {exc}",
        ) from exc
    except UnsafePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _check_ensemble_members(receptors: dict[str, Any]) -> None:
    """Reject receptor entries whose ``ensemble_members`` leave this station's ensembles."""
    from docking_pro.workflow.ensemble_io import ensemble_member_path

    for name, entry in (receptors or {}).items():
        if not isinstance(entry, dict):
            continue
        for member in entry.get("ensemble_members") or []:
            try:
                ensemble_member_path(member)
            except UnsafePathError as exc:
                raise HTTPException(status_code=400, detail=f"Receptor {name!r}: {exc}") from exc


class CreateStationBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""


class MasterPatchBody(BaseModel):
    """Partial update for master config libraries / docking params."""

    receptors: dict[str, Any] | None = None
    ligands: dict[str, Any] | None = None
    docking_params: dict[str, Any] | None = None
    workflow: dict[str, Any] | None = None
    project_name: str | None = None


class OnboardingResolveBody(BaseModel):
    """Must stay module-level — nested models are treated as query params by FastAPI."""

    mode: str = Field(description="demo or empty")


class FirstRunActionBody(BaseModel):
    """Must stay module-level — nested models are treated as query params by FastAPI."""

    action: str = Field(description="complete, skip, or reset")


class StationTransferBody(BaseModel):
    """Selective copy of proteins/ligands from another station into the destination."""

    source_station_id: str = Field(min_length=1, max_length=120)
    proteins: list[str] = Field(default_factory=list)
    ligands: list[str] = Field(default_factory=list)
    overwrite: bool = False


def _require_workspace_api() -> None:
    """Pro REST API, or React UI mode (Academic dual-run needs these routes)."""
    if get_tier_manager().is_feature_enabled(Feature.REST_API):
        return
    if resolve_ui_mode() == "react":
        return
    raise HTTPException(
        status_code=403,
        detail="Workspace API requires Pro tier or DOCKING_PRO_UI=react",
    )


def _auth(x_api_key: str | None):
    caller = verify_and_resolve_api_caller(x_api_key)
    assert_api_caller_can_run(caller)
    _require_workspace_api()
    return caller


def _client_is_local(client_host: str) -> bool:
    """True only when the TCP peer is this machine's loopback interface.

    Loopback and Starlette ``testclient`` are local. A Docker bridge / VM peer is
    not: on a customer deploy every browser reaching the published port shows up
    with that address, so treating it as local would hand the shared key to all
    of them.
    """
    host = (client_host or "").strip().lower().strip("[]")
    if host.startswith("::ffff:"):
        host = host[len("::ffff:"):]
    return host in {"127.0.0.1", "::1", "localhost", "testclient"}


def create_workspace_router() -> APIRouter:
    router = APIRouter(tags=["workspace"])

    @router.get("/ui/mode")
    def ui_mode() -> dict[str, str]:
        """Public: which UI front-end is active (streamlit|react)."""
        return {"ui": resolve_ui_mode()}

    @router.get("/ui/client-config")
    def client_config(request: Request) -> dict[str, Any]:
        """Public bootstrap for the React SPA (tier + whether an API key is needed).

        When ``DOCKING_PRO_UI=react`` and the caller is loopback, include the
        env ``DOCKING_PRO_API_KEY`` so local desktop does not require pasting
        the key by hand. Never exposed for non-local clients.

        When Enterprise SSO is active, ``local_api_key`` is omitted (shared key
        is rejected) and ``sso_enabled`` / ``sso_providers`` drive the login UI.
        """
        from docking_pro.api.auth import _api_key_required, _env_api_key
        from docking_pro.shared.sso import sso_active

        manager = get_tier_manager()
        client_host = (request.client.host if request.client else "") or ""
        is_local = _client_is_local(client_host)
        sso_on = sso_active(manager)
        providers: list[str] = []
        # Only advertise SSO providers when Enterprise SSO is actually active.
        # Leftover DOCKING_PRO_SSO_* env on Academic/Pro must not show login buttons
        # that then 403 on /desktop/auth.
        if sso_on:
            plural = (os.environ.get("DOCKING_PRO_SSO_PROVIDERS") or "").strip()
            if plural:
                providers = [p.strip().lower() for p in plural.split(",") if p.strip()]
            else:
                singular = (os.environ.get("DOCKING_PRO_SSO_PROVIDER") or "").strip().lower()
                if singular:
                    providers = [singular]
        payload: dict[str, Any] = {
            "ui": resolve_ui_mode(),
            "tier": manager.tier.value,
            "version": _product_version(),
            "api_key_required": _api_key_required(),
            "sso_enabled": sso_on,
            "sso_providers": providers,
            "rbac_active": api_rbac_active(),
            # Plain-language license state (no secrets) so the UI can explain an
            # Academic fallback instead of silently showing it.
            "license": log_license_status(),
            # Config problems that used to stop the boot: the install comes up and
            # the banner says what is off and how to fix it (shared.deploy_notices).
            "deploy_notices": deploy_notices(),
        }
        # Never hand out the shared env key when Enterprise SSO/RBAC is on.
        # Locality uses the loopback TCP peer only (not Host) — NEW-015.
        if resolve_ui_mode() == "react" and is_local and not sso_on:
            env_key = _env_api_key()
            if env_key:
                payload["local_api_key"] = env_key
        return payload

    @router.post("/ui/desktop-exchange")
    def desktop_exchange(body: dict[str, Any]) -> dict[str, Any]:
        """Exchange a one-use ``desktop_auth_code`` for a React SPA API key.

        Desktop Tauri completes OIDC (Google/Okta/Azure AD), then either
        navigates to ``/app/?desktop_auth_code=…`` or calls ``desktop_sso_login``.
        This endpoint consumes that code with the same identity rules as
        Streamlit and mints a labeled per-user API key the SPA stores locally.
        """
        from fastapi import HTTPException

        from docking_pro.db.workspace_db import mint_user_api_key, revoke_user_api_keys_with_label
        from docking_pro.licensing.rbac import Role
        from docking_pro.shared.sso import resolve_identity_from_desktop_auth_code, sso_active

        if not sso_active():
            raise HTTPException(status_code=403, detail="Enterprise SSO is not enabled on this server")

        code = str(body.get("desktop_auth_code", "") or "").strip()
        if not code:
            raise HTTPException(status_code=400, detail="Request must include 'desktop_auth_code'")

        try:
            identity = resolve_identity_from_desktop_auth_code(code)
        except ValueError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

        if identity.role == Role.PENDING:
            return {
                "email": identity.email,
                "role": identity.role.value,
                "pending": True,
            }

        source = str(body.get("source") or body.get("client") or "desktop").strip().lower()
        label = "browser-spa" if source in {"browser", "spa", "web"} else "desktop-webview"
        revoke_user_api_keys_with_label(identity.email, label)
        api_key = mint_user_api_key(
            identity.email,
            label=label,
            created_by=identity.email,
        )
        return {
            "email": identity.email,
            "role": identity.role.value,
            "display_name": identity.display_name,
            "pending": False,
            "api_key": api_key,
            "source": "browser" if label == "browser-spa" else "desktop",
        }

    @router.get("/stations")
    def stations_list(x_api_key: str | None = Header(default=None, alias="X-API-Key")):
        """Stations this caller may open, plus why the list may be empty.

        ``stations`` keeps its old meaning (openable stations). The extra
        fields let the UI label an empty list: ``on_disk`` (every station
        folder, granted or not), ``hidden_count`` (folders this login was
        not granted), ``unreadable`` / ``incomplete`` (visible folders that
        cannot be opened, with the reason), ``taken_ids`` (visible folder
        names a new station cannot reuse) and ``can_create``.
        """
        caller = _auth(x_api_key)
        everything = list_stations()
        allowed = set(visible_station_ids(caller, [s["id"] for s in everything]))
        visible = [s for s in everything if s["id"] in allowed]
        stations = [s for s in visible if s.get("status") == "ok"]
        unreadable = [
            {"id": s["id"], "error": s.get("error", "")}
            for s in visible
            if s.get("status") == "unreadable"
        ]
        incomplete = [
            {"id": s["id"]}
            for s in visible
            if s.get("status") == "incomplete" and s["id"] not in _SYSTEM_FOLDERS
        ]
        rbac = caller is not None and getattr(caller, "rbac_enforced", False)
        can_create = (not rbac) or has_permission(caller.role, Permission.MANAGE_USERS)
        return {
            "stations": stations,
            "unreadable": unreadable,
            "incomplete": incomplete,
            "on_disk": len(everything),
            "hidden_count": len(everything) - len(visible),
            "taken_ids": sorted(s["id"] for s in visible),
            "can_create": can_create,
            "role": caller.role.value if rbac else None,
        }

    @router.post("/stations", status_code=201)
    def stations_create(
        body: CreateStationBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = _auth(x_api_key)
        # Admin-only under RBAC (MANAGE_USERS); Managers lack a station-manage perm.
        if caller is not None and getattr(caller, "rbac_enforced", False):
            if not has_permission(caller.role, Permission.MANAGE_USERS):
                raise HTTPException(
                    status_code=403,
                    detail="Creating stations requires manage_users permission",
                )
        try:
            station_id = create_station(body.name.strip(), body.description.strip())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            from docking_pro.shared.onboarding import mark_onboarding_wizard_pending

            mark_onboarding_wizard_pending(station_id)
        except Exception:
            logger.exception("Failed to mark onboarding pending for %s", station_id)
        meta = load_station_meta(station_id)
        if caller is not None:
            try:
                from docking_pro.db.workspace_db import grant_station_access

                grant_station_access(caller.email, station_id, granted_by=caller.email)
            except Exception:
                logger.exception("Failed to auto-grant station %s to %s", station_id, caller.email)
        return {"id": station_id, "meta": meta}

    @router.get("/stations/{station_id}")
    def stations_get(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not station_exists(station_id):
            raise HTTPException(status_code=404, detail="Station not found")
        assert_station_access(caller, station_id)
        return {
            "id": station_id,
            "meta": load_station_meta(station_id),
            "delete_blockers": station_delete_blockers(station_id),
        }

    @router.delete("/stations/{station_id}")
    def stations_delete(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not station_exists(station_id):
            raise HTTPException(status_code=404, detail="Station not found")
        assert_station_access(caller, station_id)
        # Mirror Streamlit: DELETE_STATIONS is Admin-only when RBAC is active.
        if api_rbac_active() or (caller is not None and getattr(caller, "rbac_enforced", False)):
            if caller is None or not has_permission(caller.role, Permission.DELETE_STATIONS):
                raise HTTPException(
                    status_code=403,
                    detail="Deleting stations requires delete_stations permission",
                )
        try:
            delete_station(station_id)
        except StationBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"deleted": station_id}

    @router.get("/stations/{station_id}/transfer/inventory")
    def station_transfer_inventory(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        """List proteins and ligands available to copy from this station."""
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not station_exists(station_id):
            raise HTTPException(status_code=404, detail="Station not found")
        assert_station_access(caller, station_id)
        from docking_pro.workspace.transfer import station_transfer_inventory

        with active_station_context(station_id):
            clear_paths_cache()
            try:
                return station_transfer_inventory(station_id)
            except FileNotFoundError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/stations/{station_id}/transfer")
    def station_transfer(
        station_id: str,
        body: StationTransferBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        """Copy selected proteins/ligands from ``source_station_id`` into this station."""
        caller = _auth(x_api_key)
        try:
            dest_id = validate_station_id(station_id)
            source_id = validate_station_id(body.source_station_id.strip())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not station_exists(dest_id):
            raise HTTPException(status_code=404, detail="Destination station not found")
        if not station_exists(source_id):
            raise HTTPException(status_code=404, detail="Source station not found")
        assert_station_access(caller, dest_id)
        assert_station_access(caller, source_id)
        from docking_pro.workspace.transfer import transfer_station_assets

        with active_station_context(dest_id):
            clear_paths_cache()
            report = transfer_station_assets(
                source_id,
                dest_id,
                proteins=body.proteins,
                ligands=body.ligands,
                overwrite=bool(body.overwrite),
            )
        if report.errors and not (
            report.copied_proteins
            or report.copied_ligands
            or report.overwritten_proteins
            or report.overwritten_ligands
            or report.skipped_proteins
            or report.skipped_ligands
        ):
            raise HTTPException(status_code=400, detail="; ".join(report.errors))
        return {
            "source_station_id": source_id,
            "dest_station_id": dest_id,
            **report.to_dict(),
        }

    @router.get("/stations/{station_id}/config")
    def station_config_get(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        assert_station_id_required(caller, station_id)
        assert_station_access(caller, station_id)
        if not station_exists(station_id):
            raise HTTPException(status_code=404, detail="Station not found")
        with active_station_context(station_id):
            clear_paths_cache()
            master = _load_master(station_id)
            run_cfg = load_station_config(station_id)
        return {"station_id": station_id, "master": master, "config": run_cfg}

    @router.put("/stations/{station_id}/config")
    def station_config_put(
        station_id: str,
        body: MasterPatchBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        assert_station_id_required(caller, station_id)
        assert_station_access(caller, station_id)
        if not station_exists(station_id):
            raise HTTPException(status_code=404, detail="Station not found")
        with active_station_context(station_id):
            clear_paths_cache()
            master = dict(_load_master(station_id))
            if body.project_name is not None:
                master["project_name"] = body.project_name
            if body.receptors is not None:
                _check_ensemble_members(body.receptors)
                master["receptors"] = body.receptors
            if body.ligands is not None:
                master["ligands"] = body.ligands
            if body.docking_params is not None:
                master["docking_params"] = {
                    **(master.get("docking_params") or {}),
                    **body.docking_params,
                }
            if body.workflow is not None:
                master["workflow"] = {**(master.get("workflow") or {}), **body.workflow}
            _save_master(master, station_id)
            # Keep station config.yaml docking_params in sync when provided.
            if body.docking_params is not None or body.workflow is not None:
                run_cfg = dict(load_station_config(station_id))
                if body.docking_params is not None:
                    run_cfg["docking_params"] = {
                        **(run_cfg.get("docking_params") or {}),
                        **body.docking_params,
                    }
                if body.workflow is not None:
                    run_cfg["workflow"] = {**(run_cfg.get("workflow") or {}), **body.workflow}
                save_station_config(station_id, run_cfg)
            master = _load_master(station_id)
        return {"station_id": station_id, "master": master}

    @router.get("/stations/{station_id}/results/screening")
    def station_screening(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        limit: int = 500,
        offset: int = 0,
    ):
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        assert_station_access(caller, station_id)
        if not station_exists(station_id):
            raise HTTPException(status_code=404, detail="Station not found")
        rows = _collect_station_screening_rows(station_id)
        total = len(rows)
        page = rows[max(0, offset) : max(0, offset) + max(1, min(limit, 2000))]
        return {"station_id": station_id, "total": total, "offset": offset, "limit": limit, "rows": page}

    def _collect_station_screening_rows(station_id: str) -> list[dict[str, Any]]:
        """Every screening row in a station, in target-directory order.

        Shared by the paged endpoint and the CSV export (05#4). The export used
        to go through the paged handler, which caps a page at 2,000 rows, so a
        large station's download was silently cut short.

        The CSVs are the lab's own and stay whole on disk (#140), so what a tier
        may read is decided here, on the way out: without ``Feature.GNINA`` the
        CNN columns are dropped, by the same ``"cnn" in key`` rule the job
        route's ``_redact_screening_rows`` applies to ``/jobs/{id}/results``.
        """
        withhold_cnn = not get_tier_manager().is_feature_enabled(Feature.GNINA)
        rows: list[dict[str, Any]] = []
        with active_station_context(station_id):
            clear_paths_cache()
            poses = rel("results", "docked_poses")
            if poses.is_dir():
                for csv_path in sorted(poses.glob("*/*_screening_results.csv")):
                    try:
                        with csv_path.open(newline="", encoding="utf-8") as fh:
                            reader = csv.DictReader(fh)
                            for row in reader:
                                item = dict(row)
                                if withhold_cnn:
                                    item = {
                                        key: value
                                        for key, value in item.items()
                                        if "cnn" not in str(key).lower()
                                    }
                                item["target"] = csv_path.parent.name
                                rows.append(item)
                    except OSError:
                        continue
        return rows

    @router.get("/stations/{station_id}/exports/screening.csv")
    def station_export_csv(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        assert_station_access(caller, station_id)
        # 05#4: this used to call the paged handler with limit=10000, which
        # clamps the page to min(limit, 2000). A station with more than 2,000
        # screening rows — 1,000 ligands across three targets, say — exported a
        # CSV that simply stopped, and because rows arrive in target-directory
        # order, whole later targets were missing from it with nothing in the
        # response to say so. Read every row instead.
        rows = _collect_station_screening_rows(station_id)
        buf = io.StringIO()
        if rows:
            # Fieldnames from the union of every row's keys, in first-seen
            # order: taking them from rows[0] with the default
            # extrasaction="raise" turned two targets with different columns
            # into a 500 on a download the user had already asked for.
            fieldnames: list[str] = []
            seen: set[str] = set()
            for row in rows:
                for key in row:
                    if key not in seen:
                        seen.add(key)
                        fieldnames.append(key)
            writer = csv.DictWriter(buf, fieldnames=fieldnames, restval="")
            writer.writeheader()
            writer.writerows(rows)
        else:
            buf.write("ligand_name,target\n")
        headers = {"Content-Disposition": f'attachment; filename="{station_id}_screening.csv"'}
        if not rows:
            headers["X-Arene-Export-Empty"] = "1"
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers=headers,
        )

    @router.get("/stations/{station_id}/runs")
    def station_runs(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        assert_station_access(caller, station_id)
        runs: list[dict[str, Any]] = []
        with active_station_context(station_id):
            clear_paths_cache()
            runs_root = rel("runs")
            if runs_root.is_dir():
                for folder in sorted(runs_root.iterdir(), reverse=True):
                    manifest = folder / "manifest.json"
                    if not manifest.is_file():
                        continue
                    try:
                        data = json.loads(manifest.read_text(encoding="utf-8"))
                    except (json.JSONDecodeError, OSError):
                        continue
                    finished_at = data.get("completed_at") or data.get("finished_at")
                    runs.append(
                        {
                            "run_id": data.get("run_id", folder.name),
                            "status": data.get("status"),
                            "started_at": data.get("started_at"),
                            "finished_at": finished_at,
                            "completed_at": finished_at,
                            "error": data.get("error"),
                        }
                    )
        return {"station_id": station_id, "runs": runs}

    @router.get("/stations/{station_id}/runs/{run_id}/manifest")
    def station_run_manifest(
        station_id: str,
        run_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        assert_station_access(caller, station_id)
        from docking_pro.compliance.audit_trail import sanitize_run_id

        try:
            safe_run = sanitize_run_id(run_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        with active_station_context(station_id):
            clear_paths_cache()
            manifest = rel("runs", safe_run, "manifest.json")
            if not manifest.is_file():
                raise HTTPException(status_code=404, detail="Manifest not found")
            return json.loads(manifest.read_text(encoding="utf-8"))

    @router.get("/stations/{station_id}/runs/{run_id}/notes")
    def station_run_notes(
        station_id: str,
        run_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        """Run warnings, caveats, and receptor-prep badges for the finished run.

        Used by the React Run/Results pages so flex→rigid fallback and prep
        quality are visible without digging into the raw manifest.
        """
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        assert_station_access(caller, station_id)
        from docking_pro.compliance.audit_trail import sanitize_run_id

        try:
            safe_run = sanitize_run_id(run_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        with active_station_context(station_id):
            clear_paths_cache()
            manifest_path = rel("runs", safe_run, "manifest.json")
            if not manifest_path.is_file():
                raise HTTPException(status_code=404, detail="Run not found")
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise HTTPException(status_code=500, detail="Could not read manifest") from exc

            from docking_pro.api.results_export_routes import _receptor_prep_rows
            from docking_pro.export.report_export import build_run_caveats, run_caveats_lines

            caveats = build_run_caveats(safe_run)
            master = _load_master(station_id)
            prep_rows = _receptor_prep_rows(
                manifest.get("receptor_prep") if isinstance(manifest.get("receptor_prep"), dict) else None,
                master.get("receptors") or {},
            )

            env_fallback = False
            if get_tier_manager().is_enterprise_accessible():
                try:
                    from docking_pro.compliance.audit_trail import load_audit_trail

                    audit = load_audit_trail(safe_run)
                    if audit and audit.get("user_source") == "env_fallback":
                        env_fallback = True
                except Exception:
                    logger.debug("Audit trail unavailable for run notes %s", safe_run, exc_info=True)

            return {
                "run_id": safe_run,
                "status": caveats.get("status") or manifest.get("status"),
                "error": caveats.get("error") or manifest.get("error"),
                "warnings": list(caveats.get("warnings") or []),
                "caveat_lines": run_caveats_lines(caveats),
                "post_dock_hbond_skips": list(caveats.get("post_dock_hbond_skips") or []),
                "receptor_prep": prep_rows,
                "env_fallback": env_fallback,
            }

    @router.get("/stations/{station_id}/exports/summary.txt")
    def station_summary_txt(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        assert_station_access(caller, station_id)
        with active_station_context(station_id):
            clear_paths_cache()
            path = rel("results", "docking_summary_report.txt")
            if not path.is_file():
                return PlainTextResponse(
                    "No summary report yet.\n",
                    media_type="text/plain",
                    headers={"X-Arene-Export-Empty": "1"},
                )
            return FileResponse(path, media_type="text/plain", filename=f"{station_id}_summary.txt")

    @router.get("/stations/{station_id}/run/preflight")
    def station_run_preflight(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        tautomer_enum: bool | None = None,
        n_cpu: int | None = None,
        cloud_backend: str = "local",
    ):
        """Pre-run polish: duplicates, complexity, dry-run marker, lock, receptor prep, GNINA GPU."""
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        assert_station_access(caller, station_id)
        if not station_exists(station_id):
            raise HTTPException(status_code=404, detail="Station not found")

        from docking_pro.pipeline.config_utils import read_dry_run_passed
        from docking_pro.pipeline.gnina_engine import is_gnina_available, is_gnina_gpu_mode
        from docking_pro.pipeline.run_lock import (
            clear_stale_lock,
            format_pipeline_lock_holder,
            is_lock_active,
            read_lock,
        )
        from docking_pro.shared.receptor_prep import load_receptor_prep_sidecar
        from docking_pro.workflow.complexity_estimate import estimate_run_complexity
        from docking_pro.workflow.duplicate_ligands import find_duplicate_smiles
        from docking_pro.api.results_export_routes import _receptor_prep_rows

        with active_station_context(station_id):
            clear_paths_cache()
            # Drop locks left by crashed workers so the Run tab banner clears.
            clear_stale_lock()
            master = _load_master(station_id)
            ligands = master.get("ligands") or {}
            duplicates = [
                {"canonical": canon, "example": example, "names": names}
                for canon, example, names in find_duplicate_smiles(ligands)
            ]
            estimate = estimate_run_complexity(
                master,
                tautomer_enum=tautomer_enum,
            )
            dry_passed = read_dry_run_passed(station_id)
            lock_active = is_lock_active()
            lock = read_lock() if lock_active else None
            lock_message = format_pipeline_lock_holder(lock) if lock_active else None
            prep_rows = _receptor_prep_rows(
                load_receptor_prep_sidecar(),
                receptors_config=master.get("receptors") or {},
            )
            has_summary = rel("results", "docking_summary_report.txt").is_file() or rel(
                "results", "summary_report.txt"
            ).is_file()
            has_export = rel("results", "docking_pro_export.csv").is_file() or rel(
                "results", "docking_pro_report.pdf"
            ).is_file()

        tier = get_tier_manager().tier.value
        total = estimate.total_tasks
        warnings: list[str] = []
        if tier == "academic" and total > 100:
            warnings.append(
                "High local compute load detected. We recommend applying pre-dock optimization "
                "filters for local execution."
            )
        if tier == "pro" and total > 500:
            cpu_note = f" Current allocation: {n_cpu} core(s)." if n_cpu else ""
            warnings.append(
                "Large screening workload detected. Verify your CPU core allocations before starting."
                + cpu_note
            )
        if tier == "enterprise" and total > 500:
            warnings.append(
                "Large screening workload detected for local container execution. "
                "Consider offloading this campaign to cloud batch."
            )

        meta = load_station_meta(station_id)
        from docking_pro.shared.onboarding import (
            FIRST_PAID_HOUR_COMPLETED_AT,
            FIRST_PAID_HOUR_SKIPPED_AT,
        )

        return {
            "station_id": station_id,
            "duplicates": duplicates,
            "complexity": {
                "active_ligands": estimate.active_ligands,
                "active_targets": estimate.active_targets,
                "protonation_multiplier": estimate.protonation_multiplier,
                "tautomer_multiplier": estimate.tautomer_multiplier,
                "receptor_conformations": estimate.receptor_conformations,
                "total_tasks": estimate.total_tasks,
                "per_target_frames": estimate.per_target_frames,
                "scoring_engine_multiplier": estimate.scoring_engine_multiplier,
                "scoring_engines": list(estimate.scoring_engines),
                "eta_seconds_low": estimate.eta_seconds_low,
                "eta_seconds_high": estimate.eta_seconds_high,
                "eta_caption": estimate.eta_caption,
            },
            "complexity_warnings": warnings,
            "dry_run_passed": dry_passed,
            "pipeline_lock": {
                "active": lock_active,
                "message": lock_message,
                "holder": lock,
            },
            "receptor_prep": prep_rows,
            "gnina_gpu": is_gnina_gpu_mode(),
            "gnina_available": is_gnina_available(),
            "onboarding": {
                "has_ligands": bool(ligands),
                "has_active_ligands": estimate.active_ligands > 0,
                "has_targets": bool(master.get("receptors")),
                "has_active_targets": estimate.active_targets > 0,
                "dry_run_ok": dry_passed,
                "has_summary": has_summary,
                "has_export": has_export,
                "wizard_pending": bool(meta.get("onboarding_wizard_pending")),
                "first_paid_hour_completed": bool(meta.get(FIRST_PAID_HOUR_COMPLETED_AT)),
                "first_paid_hour_skipped": bool(meta.get(FIRST_PAID_HOUR_SKIPPED_AT))
                and not bool(meta.get(FIRST_PAID_HOUR_COMPLETED_AT)),
            },
            "cloud_backend": cloud_backend,
        }

    def _first_run_status_payload(station_id: str) -> dict[str, Any]:
        from docking_pro.shared.onboarding import build_first_run_status

        with active_station_context(station_id):
            clear_paths_cache()
            master = _load_master(station_id)
            has_results = rel("results", "docking_summary_report.txt").is_file() or rel(
                "results", "summary_report.txt"
            ).is_file() or rel("results", "docking_pro_export.csv").is_file()
        return build_first_run_status(station_id, master=master, has_results=has_results)

    @router.get("/stations/{station_id}/first-run/status")
    def station_first_run_status(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        """Pro guided first-run: completion flags + suggested step (no docking science)."""
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        assert_station_access(caller, station_id)
        if not station_exists(station_id):
            raise HTTPException(status_code=404, detail="Station not found")
        return _first_run_status_payload(station_id)

    @router.post("/stations/{station_id}/first-run/status")
    def station_first_run_action(
        station_id: str,
        body: FirstRunActionBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        """Mark guided first-run complete / skipped, or reset for Replay."""
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        assert_station_access(caller, station_id)
        if not station_exists(station_id):
            raise HTTPException(status_code=404, detail="Station not found")
        action = (body.action or "").strip().lower()
        from docking_pro.shared.onboarding import (
            mark_first_paid_hour_completed,
            mark_first_paid_hour_skipped,
            reset_first_paid_hour,
        )

        if action == "complete":
            mark_first_paid_hour_completed(station_id)
        elif action == "skip":
            mark_first_paid_hour_skipped(station_id)
        elif action == "reset":
            reset_first_paid_hour(station_id)
        else:
            raise HTTPException(status_code=400, detail="action must be complete, skip, or reset")
        status = _first_run_status_payload(station_id)
        status["ok"] = True
        status["action"] = action
        return status

    @router.post("/stations/{station_id}/onboarding/resolve")
    def station_onboarding_resolve(
        station_id: str,
        body: OnboardingResolveBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        assert_station_access(caller, station_id)
        if not station_exists(station_id):
            raise HTTPException(status_code=404, detail="Station not found")
        mode = (body.mode or "").strip().lower()
        from docking_pro.shared.onboarding import mark_onboarding_wizard_resolved

        if mode == "demo":
            from docking_pro.workspace.demo_loader import (
                DemoStationNeeded,
                resolve_demo_target,
                station_has_user_content,
            )

            # 05#3: this used to load the demo straight into the station named
            # in the path, replacing config_master.yaml wholesale and copying
            # the sample pack over results/. Replaying the guide on a populated
            # station therefore destroyed every receptor, ligand, binding box,
            # docking parameter and report it held, with no confirmation and no
            # backup. The demo now goes to a station of its own whenever the
            # named one holds work.
            needs_new_station = station_has_user_content(station_id)
            allow_create = True
            if needs_new_station and caller is not None and getattr(caller, "rbac_enforced", False):
                # Creating a station is Admin-only (see POST /stations), so a
                # caller without that permission is told instead of having
                # their station overwritten.
                allow_create = has_permission(caller.role, Permission.MANAGE_USERS)
            def _caller_can_use(candidate: str) -> bool:
                """Reuse must never hand this caller a station they cannot open."""
                if caller is None or not getattr(caller, "rbac_enforced", False):
                    return True
                from docking_pro.api.auth import visible_station_ids

                return candidate in set(visible_station_ids(caller, [candidate]))

            try:
                with active_station_context(station_id):
                    clear_paths_cache()
                    target_id, created = resolve_demo_target(
                        station_id,
                        include_sample_results=True,
                        allow_create=allow_create,
                        can_use=_caller_can_use,
                    )
            except DemoStationNeeded as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            clear_paths_cache()
            if created and caller is not None:
                try:
                    from docking_pro.db.workspace_db import grant_station_access

                    grant_station_access(caller.email, target_id, granted_by=caller.email)
                except Exception:
                    logger.exception(
                        "Failed to auto-grant demo station %s to %s", target_id, caller.email
                    )
            if target_id != station_id:
                mark_onboarding_wizard_resolved(target_id)
            mark_onboarding_wizard_resolved(station_id)
            master = _load_master(target_id)
            return {
                "ok": True,
                "mode": "demo",
                "station_id": target_id,
                "created_station": created,
                "master": master,
            }
        if mode == "empty":
            mark_onboarding_wizard_resolved(station_id)
            return {"ok": True, "mode": "empty"}
        raise HTTPException(status_code=400, detail="mode must be 'demo' or 'empty'")

    @router.get("/stations/{station_id}/logs/live")
    def station_live_log(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        offset: int | None = None,
        max_chars: int = 12000,
    ):
        """Tail station docking_pro.log (Streamlit live log parity)."""
        caller = _auth(x_api_key)
        try:
            station_id = validate_station_id(station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        assert_station_access(caller, station_id)
        if not station_exists(station_id):
            raise HTTPException(status_code=404, detail="Station not found")
        from docking_pro.shared.diagnostics import redact_log_text
        from docking_pro.shared.live_log import read_live_log_snippet

        with active_station_context(station_id):
            clear_paths_cache()
            log_path = rel("logs", "docking_pro.log")
            size = log_path.stat().st_size if log_path.is_file() else 0
            text = read_live_log_snippet(
                log_path,
                start_offset=offset,
                max_chars=max(1000, min(int(max_chars), 200_000)),
            )
            return {
                "station_id": station_id,
                "path": "logs/docking_pro.log",
                "size": size,
                "offset": offset,
                "next_offset": size,
                "text": redact_log_text(text or ""),
            }

    @router.get("/ui/diagnostics")
    def ui_diagnostics(x_api_key: str | None = Header(default=None, alias="X-API-Key")):
        """Diagnostics bundle for beta support (Chemist+ when SSO RBAC is on).

        Chemists need this for the support playbook ("Download diagnostics").
        The bundle is already redacted; full audit-trail exports remain Manager+.
        """
        from docking_pro.shared.diagnostics import build_diagnostics_bundle

        caller = _auth(x_api_key)
        if api_rbac_active():
            allowed = caller is not None and has_permission(
                caller.role, Permission.VIEW_REPORTS
            )
            if not allowed:
                raise HTTPException(
                    status_code=403,
                    detail="Diagnostics download requires Chemist+ (view reports).",
                )

        manager = get_tier_manager()
        version = _product_version()
        last_run: dict[str, Any] | None = None
        if manager.is_feature_enabled(Feature.RUN_HISTORY):
            try:
                from docking_pro.workflow.run_manager import list_run_history

                history = list_run_history(limit=1)
                if history:
                    latest = history[0]
                    manifest_path = Path(str(latest.get("path", ""))) / "manifest.json"
                    last_run = {
                        "run_id": latest.get("run_id"),
                        "status": latest.get("status"),
                        "manifest_path": manifest_path if manifest_path.is_file() else None,
                    }
            except Exception:
                pass
        text = build_diagnostics_bundle(
            tier_display=manager.display_name(),
            user_label=(caller.email if caller else None) or "anonymous",
            version=version,
            ui_mode=resolve_ui_mode(),
            last_run=last_run,
            log_path=rel("logs", "docking_pro.log"),
        )
        return PlainTextResponse(
            text,
            media_type="text/plain",
            headers={"Content-Disposition": 'attachment; filename="docking_pro_diagnostics.txt"'},
        )

    @router.get("/ui/tier-comparison")
    def ui_tier_comparison():
        """Public Academic/Pro/Enterprise feature comparison rows."""
        from docking_pro.shared.upgrade import TIER_COMPARISON_ROWS, UPGRADE_CONTACT_URL

        rows = [
            {"feature": name, "academic": aca, "pro": pro, "enterprise": ent}
            for name, aca, pro, ent, _feat in TIER_COMPARISON_ROWS
        ]
        return {
            "rows": rows,
            "upgrade_url": UPGRADE_CONTACT_URL,
            "tier": get_tier_manager().tier.value,
        }

    from docking_pro.api.setup_ligands_routes import register_setup_ligands_routes
    from docking_pro.api.results_export_routes import register_results_export_routes
    from docking_pro.api.batch_routes import register_batch_routes
    from docking_pro.api.admin_routes import register_admin_routes
    from docking_pro.api.eln_station_routes import register_eln_station_routes

    from docking_pro.api.backup_routes import register_backup_routes

    register_setup_ligands_routes(router, auth_fn=_auth)
    register_results_export_routes(router, auth_fn=_auth)
    register_batch_routes(router, auth_fn=_auth)
    register_admin_routes(router, auth_fn=_auth)
    register_eln_station_routes(router, auth_fn=_auth)
    register_backup_routes(router, auth_fn=_auth)
    from docking_pro.api.product_routes import register_product_routes
    from docking_pro.api.report_routes import register_report_routes

    register_product_routes(router, auth_fn=_auth)
    register_report_routes(router, auth_fn=_auth)

    return router


def mount_workspace_routes(app: Any) -> None:
    """Include workspace router on the FastAPI app."""
    app.include_router(create_workspace_router())

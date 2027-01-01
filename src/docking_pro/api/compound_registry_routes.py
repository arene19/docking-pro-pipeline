"""Compound registry REST routes (cross-run compound view + triage decisions).

Tier split
----------
``GET /stations/{id}/compounds`` and everything that reads or writes the
cross-run view require ``Feature.COMPOUND_REGISTRY`` (Pro+).
``POST /stations/{id}/compounds/seen-before`` does **not**: it only tells a
chemist that a ligand they are about to dock has been docked here before, and
charging for that would mean selling a tier that re-docks its own work. It
reads the registry the station already has and never writes to it.

Keeping the registry current
----------------------------
Nothing records a run into the registry when it finishes; the registry is filled by
:func:`docking_pro.registry.backfill.backfill_station`. A lab that never found the
"Index existing runs" button therefore saw "0 compound(s)" after a month of work, and
"already docked here" said no (tier test 2.23). Where the registry is a paid feature
(Pro+), the list and the seen-before check now bring it up to date first
(:func:`refresh_registry`): the backfill is idempotent and skips a run whose results have
not changed, and a short throttle keeps a burst of calls (a search box, a paste box) from
walking every run folder each time. Academic gets that catch-up too, because it is promised
the same answer: what stays Pro is the cross-run list, the exports and the triage log, not the
registry file the check reads.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from docking_pro.api.auth import (
    ApiCaller,
    api_rbac_active,
    assert_api_caller_can_run,
    assert_station_access,
    verify_and_resolve_api_caller,
)
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import active_station_context, clear_paths_cache
from docking_pro.registry import backfill as backfill_module
from docking_pro.registry import export as registry_export
from docking_pro.registry.eln_shortlist import build_shortlist_payload
from docking_pro.registry.identity import REGISTRY_IDENTITY_CAVEAT
from docking_pro.registry.store import (
    DECISION_STATES,
    RegistryError,
    add_decisions,
    compound_detail,
    registry_exists,
    search_compounds,
    seen_before,
    seen_before_batch,
)
from docking_pro.ui_mode import resolve_ui_mode
from docking_pro.workspace.manager import station_exists, validate_station_id

logger = get_logger(__name__)

_MAX_BULK_COMPOUNDS = 2000
_MAX_SEEN_BEFORE_LIGANDS = 500

# At most one catch-up pass per station in this many seconds.
_REFRESH_MIN_INTERVAL_S = 5.0
_refresh_lock = threading.Lock()
_last_refresh: dict[str, float] = {}


def refresh_registry(station_id: str, *, force: bool = False) -> None:
    """Index runs finished since the last look. Never raises: a stale answer beats a 500.

    Call inside ``active_station_context(station_id)``. ``force`` skips the throttle.
    """
    now = time.monotonic()
    with _refresh_lock:
        last = _last_refresh.get(station_id)
        if not force and last is not None and now - last < _REFRESH_MIN_INTERVAL_S:
            return
        _last_refresh[station_id] = now
    try:
        backfill_module.backfill_station(station_id)
    except Exception:  # noqa: BLE001 - the caller's own answer must still go out
        logger.warning("Compound registry catch-up failed for %s", station_id, exc_info=True)


def _require_workspace_api() -> None:
    """Same gate as the workspace router: Pro REST API, or React UI mode."""
    if get_tier_manager().is_feature_enabled(Feature.REST_API):
        return
    if resolve_ui_mode() == "react":
        return
    raise HTTPException(
        status_code=403,
        detail="Workspace API requires Pro tier or DOCKING_PRO_UI=react",
    )


def _auth(x_api_key: str | None) -> ApiCaller | None:
    caller = verify_and_resolve_api_caller(x_api_key)
    assert_api_caller_can_run(caller)
    _require_workspace_api()
    return caller


def _require_registry_feature() -> None:
    if get_tier_manager().is_feature_enabled(Feature.COMPOUND_REGISTRY):
        return
    raise HTTPException(
        status_code=403,
        detail=(
            "The cross-run compound registry requires Arene Docking Pro. The "
            "'already docked here' check at ligand upload stays available on "
            "every tier."
        ),
    )


def _station(caller: ApiCaller | None, station_id: str) -> str:
    try:
        resolved = validate_station_id(station_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    assert_station_access(caller, resolved)
    if not station_exists(resolved):
        raise HTTPException(status_code=404, detail=f"Project {resolved!r} not found")
    return resolved


def _actor(caller: ApiCaller | None) -> str:
    # A resolved per-user caller is the author whatever the tier says today
    # (``rbac_enforced`` survives a downgrade or lapse, #140/#160); falling
    # through would record the host's run user for a chemist's decision.
    if (
        caller is not None
        and (api_rbac_active() or getattr(caller, "rbac_enforced", False))
        and caller.email
    ):
        return caller.email
    from docking_pro.identity import resolve_run_user

    return resolve_run_user()


class SeenBeforeRequest(BaseModel):
    ligands: dict[str, str] = Field(
        default_factory=dict, description="ligand name -> SMILES, as pasted"
    )
    smiles: str | None = Field(default=None, description="A single SMILES to check")


class DecisionRequest(BaseModel):
    inchikeys: list[str] = Field(default_factory=list)
    state: str
    reason: str | None = None
    run_id: str | None = None
    decided_by: str | None = Field(
        default=None,
        description="Ignored when the API is authenticated: the caller's identity wins.",
    )


class ShortlistPushRequest(BaseModel):
    inchikeys: list[str] | None = None
    states: list[str] = Field(default_factory=lambda: ["shortlisted"])


def create_compound_registry_router() -> APIRouter:
    router = APIRouter(tags=["compounds"])

    @router.get("/compounds/meta")
    def registry_meta(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        """What this install's registry can do — read by the React page."""
        _auth(x_api_key)
        manager = get_tier_manager()
        return {
            "decision_states": list(DECISION_STATES),
            "identity_caveat": REGISTRY_IDENTITY_CAVEAT,
            "cross_run_view_enabled": manager.is_feature_enabled(Feature.COMPOUND_REGISTRY),
            "seen_before_enabled": True,
            "eln_push_enabled": manager.is_feature_enabled(Feature.ELN_CONNECTORS),
            "tier": manager.tier.value,
        }

    @router.get("/stations/{station_id}/compounds")
    def list_compounds(
        station_id: str,
        q: str = "",
        limit: int = 100,
        offset: int = 0,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        caller = _auth(x_api_key)
        resolved = _station(caller, station_id)
        _require_registry_feature()
        with active_station_context(resolved):
            clear_paths_cache()
            refresh_registry(resolved)
            if not registry_exists(resolved):
                return {
                    "station_id": resolved,
                    "query": q,
                    "matched_as": "all",
                    "total": 0,
                    "limit": limit,
                    "offset": offset,
                    "compounds": [],
                    "registry_present": False,
                }
            payload = search_compounds(resolved, q, limit=limit, offset=offset)
        payload["registry_present"] = True
        return payload

    @router.get("/stations/{station_id}/compounds/{inchikey}")
    def compound(
        station_id: str,
        inchikey: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        caller = _auth(x_api_key)
        resolved = _station(caller, station_id)
        _require_registry_feature()
        with active_station_context(resolved):
            clear_paths_cache()
            detail = compound_detail(resolved, inchikey) if registry_exists(resolved) else None
            if detail is None:
                raise HTTPException(status_code=404, detail="Compound not in this project")
            if get_tier_manager().is_feature_enabled(Feature.TEAM_WORKSPACE):
                try:
                    from docking_pro.db.workspace_db import team_compound_stations

                    detail["other_projects"] = [
                        row
                        for row in team_compound_stations(detail["inchikey"])
                        if row.get("station_id") != resolved
                    ]
                except Exception:
                    logger.debug("Team compound index unavailable", exc_info=True)
        detail["identity_caveat"] = REGISTRY_IDENTITY_CAVEAT
        return detail

    @router.post("/stations/{station_id}/compounds/seen-before")
    def compounds_seen_before(
        station_id: str,
        body: SeenBeforeRequest,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        """Every tier: has this ligand been docked in this project before?"""
        caller = _auth(x_api_key)
        resolved = _station(caller, station_id)
        ligands = dict(body.ligands or {})
        if body.smiles:
            ligands.setdefault("ligand_1", body.smiles)
        if not ligands:
            raise HTTPException(status_code=400, detail="No ligands to check")
        if len(ligands) > _MAX_SEEN_BEFORE_LIGANDS:
            raise HTTPException(
                status_code=413,
                detail=f"Check at most {_MAX_SEEN_BEFORE_LIGANDS} ligands at a time",
            )
        with active_station_context(resolved):
            clear_paths_cache()
            # Every tier is promised this answer, so every tier gets the catch-up
            # that makes it true. The registry FILE is not the paid feature -- the
            # cross-run list, the exports and the triage log are, and they still
            # refuse below Pro. Gating the catch-up here was why a pure Academic
            # install answered known:false for a compound it had just docked
            # (tier test 6.04, tier-fix review 2026-12-31): nothing else ever
            # writes the registry, so on Academic there was nothing to read.
            refresh_registry(resolved)
            if len(ligands) == 1 and body.smiles and not body.ligands:
                answer = seen_before(resolved, body.smiles)
                return {"station_id": resolved, "checked": [answer], "known_count": int(answer["known"])}
            return seen_before_batch(resolved, ligands)

    @router.post("/stations/{station_id}/compounds/decisions")
    def record_decisions(
        station_id: str,
        body: DecisionRequest,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        """Append one triage decision to one or many compounds (bulk shortlist)."""
        caller = _auth(x_api_key)
        resolved = _station(caller, station_id)
        _require_registry_feature()
        keys = [key for key in (body.inchikeys or []) if str(key).strip()]
        if not keys:
            raise HTTPException(status_code=400, detail="No compounds selected")
        if len(keys) > _MAX_BULK_COMPOUNDS:
            raise HTTPException(
                status_code=413,
                detail=f"At most {_MAX_BULK_COMPOUNDS} compounds in one decision",
            )
        # The author is the authenticated caller, never a field in the body:
        # an append-only log whose author can be spoofed is not an audit trail.
        author = _actor(caller)
        with active_station_context(resolved):
            clear_paths_cache()
            try:
                written = add_decisions(
                    resolved,
                    keys,
                    state=body.state,
                    reason=body.reason,
                    decided_by=author,
                    run_id=body.run_id,
                    source="bulk" if len(keys) > 1 else "ui",
                )
            except RegistryError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"station_id": resolved, "recorded": len(written), "decisions": written}

    @router.get("/stations/{station_id}/compounds/{inchikey}/decisions")
    def compound_decisions(
        station_id: str,
        inchikey: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        caller = _auth(x_api_key)
        resolved = _station(caller, station_id)
        _require_registry_feature()
        from docking_pro.registry.store import decision_history

        with active_station_context(resolved):
            clear_paths_cache()
            history = decision_history(resolved, inchikey) if registry_exists(resolved) else []
        return {"station_id": resolved, "inchikey": inchikey.strip().upper(), "history": history}

    @router.post("/stations/{station_id}/compounds/backfill")
    def run_backfill(
        station_id: str,
        force: bool = False,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        """Index the runs this project already has. Idempotent; safe to re-run."""
        caller = _auth(x_api_key)
        resolved = _station(caller, station_id)
        _require_registry_feature()
        with active_station_context(resolved):
            clear_paths_cache()
            report = backfill_module.backfill_station(resolved, force=force)
        return report.to_dict()

    @router.get("/stations/{station_id}/compounds/export/{fmt}")
    def export_registry(
        station_id: str,
        fmt: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> Response:
        caller = _auth(x_api_key)
        resolved = _station(caller, station_id)
        _require_registry_feature()
        kind = (fmt or "").strip().lower()
        if kind not in {"csv", "xlsx"}:
            raise HTTPException(status_code=400, detail="Format must be csv or xlsx")
        with active_station_context(resolved):
            clear_paths_cache()
            basename = registry_export.registry_export_basename(resolved)
            if kind == "csv":
                body = registry_export.registry_csv_bytes(resolved)
                media = "text/csv"
            else:
                body = registry_export.registry_excel_bytes(resolved)
                media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return Response(
            content=body,
            media_type=media,
            headers={"Content-Disposition": f'attachment; filename="{basename}.{kind}"'},
        )

    @router.post("/stations/{station_id}/compounds/shortlist/eln-payload")
    def shortlist_eln_payload(
        station_id: str,
        body: ShortlistPushRequest,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        """The ELN payload for a shortlist, in the per-run hit-export shape.

        Returns the payload rather than pushing it: the push itself goes through
        the existing ELN dispatch routes, which own connector credentials and
        the dry-run flow.
        """
        caller = _auth(x_api_key)
        resolved = _station(caller, station_id)
        _require_registry_feature()
        if not get_tier_manager().is_feature_enabled(Feature.ELN_CONNECTORS):
            raise HTTPException(
                status_code=403,
                detail="ELN connectors require Arene Docking Enterprise",
            )
        with active_station_context(resolved):
            clear_paths_cache()
            payload = build_shortlist_payload(
                resolved,
                inchikeys=body.inchikeys,
                states=body.states or ["shortlisted"],
                user_id=_actor(caller),
            )
        return payload.to_dict()

    return router


def mount_compound_registry_routes(app: Any) -> None:
    """Include the compound-registry router on the FastAPI app."""
    app.include_router(create_compound_registry_router())

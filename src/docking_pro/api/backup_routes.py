"""Station-scoped all-project backup (P2-003).

Unfiltered install-wide zips require Admin, or EXPORT_DATA plus an explicit
grant for every project. Other callers get the same station list as GET /stations.
"""

from __future__ import annotations

import json
import zipfile
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse

from docking_pro.logging_config import get_logger
from docking_pro.paths import get_project_root

logger = get_logger(__name__)

_SECRET_NAMES = {".env", "credentials.json", ".env.customer", ".env.local"}


def _exclude_from_project_backup(path: Path) -> bool:
    name = path.name.lower()
    if name in _SECRET_NAMES or name.endswith(".key") or name.endswith(".pem"):
        return True
    return False


def _backup_candidates() -> list[Path]:
    root = get_project_root()
    return [root / "backups", root / "data" / "backups"]


def backup_dir() -> Path:
    last_error: OSError | None = None
    for cand in _backup_candidates():
        try:
            cand.mkdir(parents=True, exist_ok=True)
            probe = cand / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return cand
        except OSError as exc:
            last_error = exc
    raise HTTPException(
        status_code=500,
        detail=f"Cannot write a backup folder ({last_error}).",
    )


def last_backup_status() -> dict[str, Any]:
    latest: Path | None = None
    for folder in _backup_candidates():
        if not folder.is_dir():
            continue
        for path in folder.glob("arene-projects-*.zip"):
            if latest is None or path.stat().st_mtime > latest.stat().st_mtime:
                latest = path
    if latest is None:
        return {"exists": False, "path": None, "filename": None, "created_at": None}
    stamp = datetime.fromtimestamp(latest.stat().st_mtime, tz=timezone.utc).replace(microsecond=0)
    return {
        "exists": True,
        "path": str(latest),
        "filename": latest.name,
        "created_at": stamp.isoformat(),
    }


def _station_record_id(station: Any) -> str | None:
    if not isinstance(station, dict):
        return None
    station_id = station.get("id")
    return str(station_id) if station_id else None


def _explicit_granted_station_ids(caller: Any) -> frozenset[str]:
    email = getattr(caller, "email", None)
    if email:
        from docking_pro.db.workspace_db import list_granted_station_ids

        return frozenset(list_granted_station_ids(email))
    return frozenset(getattr(caller, "granted_station_ids", None) or ())


def filter_stations_for_caller(stations: list[Any], caller: Any) -> list[Any]:
    """Same visibility rule as GET /stations (Admin/Manager see all)."""
    if caller is None:
        return list(stations)
    from docking_pro.licensing.rbac import Role

    if getattr(caller, "role", None) in {Role.ADMIN, Role.MANAGER}:
        return list(stations)
    granted = set(_explicit_granted_station_ids(caller))
    return [station for station in stations if _station_record_id(station) in granted]


def caller_may_backup_all_projects(caller: Any, station_ids: Iterable[str]) -> bool:
    """Unfiltered all-project zip: Admin, or EXPORT_DATA plus every station granted."""
    if caller is None or not getattr(caller, "rbac_enforced", False):
        return True
    from docking_pro.licensing.rbac import Permission, Role, has_permission

    role = getattr(caller, "role", None)
    if role == Role.ADMIN:
        return True
    if role is None or not has_permission(role, Permission.EXPORT_DATA):
        return False
    ids = {str(station_id) for station_id in station_ids if station_id}
    if not ids:
        return True
    return _explicit_granted_station_ids(caller).issuperset(ids)


def backup_station_scope(caller: Any, stations: list[Any]) -> set[str] | None:
    """``None`` keeps the install-wide zip. Otherwise only those station ids."""
    all_ids = [sid for sid in (_station_record_id(s) for s in stations) if sid]
    if caller_may_backup_all_projects(caller, all_ids):
        return None
    visible_ids = {
        sid for sid in (_station_record_id(s) for s in filter_stations_for_caller(stations, caller)) if sid
    }
    return visible_ids & set(_explicit_granted_station_ids(caller))


def create_projects_backup(station_ids: Iterable[str] | None = None) -> Path:
    from docking_pro.paths import active_station_context, clear_paths_cache
    from docking_pro.pipeline.run_lock import is_lock_active
    from docking_pro.workspace.manager import list_stations

    allowed = {str(sid) for sid in station_ids} if station_ids is not None else None
    for station in list_stations():
        station_id = _station_record_id(station)
        if not station_id:
            continue
        if allowed is not None and station_id not in allowed:
            continue
        with active_station_context(str(station_id)):
            clear_paths_cache()
            if is_lock_active():
                raise HTTPException(
                    status_code=409,
                    detail=f"Project {station_id} is running. Wait for docking to finish before backing up.",
                )
    root = get_project_root()
    dest_dir = backup_dir()
    stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
    dest = dest_dir / f"arene-projects-{stamp}.zip"
    sources = [("workspaces", root / "workspaces"), ("runs", root / "runs"), ("results", root / "results")]
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for prefix, folder in sources:
            if not folder.is_dir():
                continue
            for path in folder.rglob("*"):
                if not path.is_file():
                    continue
                relative = path.relative_to(folder)
                if allowed is not None and (not relative.parts or relative.parts[0] not in allowed):
                    continue
                if "__pycache__" in path.parts or path.suffix == ".pyc" or _exclude_from_project_backup(path):
                    continue
                zf.write(path, arcname=f"{prefix}/{relative.as_posix()}")
    sidecar = dest_dir / "last_backup.json"
    sidecar.write_text(
        json.dumps(
            {
                "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                "filename": dest.name,
                "bytes": dest.stat().st_size,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return dest


HELP_PAYLOAD: dict[str, Any] = {
    "title": "Help & limitations",
    "intro": (
        "Arene Docking ranks poses inside one project. Scores are useful for "
        "triage, not measured binding affinities."
    ),
    "score_guide": [
        {
            "title": "What the number means",
            "text": (
                "Vina and GNINA scores are approximate ranking values in kcal/mol "
                "(more negative is stronger in the model). They are not Kd or IC50."
            ),
        },
        {
            "title": "Compare only like with like",
            "text": (
                "Use Comparable setup so rankings share the same engine, protein, "
                "grid, and preparation. Do not compare Vina with GNINA, or two proteins, "
                "as if the numbers were on one scale."
            ),
        },
        {
            "title": "Confirm the pocket before trusting ranks",
            "text": (
                "On Setup, run Validate this target (redock the native ligand). "
                "Pass is under 2.0 Å, marginal is 2.0–3.0 Å, fail is over 3.0 Å. "
                "A fail or stale result means review the box and protein prep first."
            ),
        },
        {
            "title": "What the structure preview shows",
            "text": (
                "The 2D picture is the SMILES that will be prepared for docking. "
                "Later protonation or tautomer enumeration may add extra states "
                "that are also docked."
            ),
        },
    ],
    "limitations": [
        "Strong / Medium / Weak bands are heuristic, not assay classes.",
        "PLIP contacts are predicted from the docked pose.",
        "ADMET flags are early filters, not clinical risk scores.",
        "Flexible-residue failure is fail-closed unless you authorize rigid fallback; that ranking is not a true flexible run.",
    ],
    "where_to_click": [
        {"label": "New docking", "text": "Guided first project: protein → site → compounds → run."},
        {"label": "Projects", "text": "Switch or create a project workspace."},
        {"label": "Run", "text": "Start docking or a dry-run with production settings."},
        {"label": "Results", "text": "Ranked poses, figures, and validation status."},
        {"label": "Download & reports", "text": "CSV, Excel, PDF, methods text, and project ZIP."},
        {"label": "Ligands", "text": "Add SMILES, import CSV/SDF, and preview the 2D structure."},
    ],
    "support": (
        "For a broken window, use Download diagnostics and email "
        "beta-support@arenedocking.com. Do not send .env values."
    ),
}


def register_backup_routes(router: APIRouter, *, auth_fn) -> None:
    @router.get("/ui/help")
    def ui_help() -> dict[str, Any]:
        return dict(HELP_PAYLOAD)

    @router.get("/ui/backup-status")
    def ui_backup_status(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        auth_fn(x_api_key)
        return last_backup_status()

    @router.post("/ui/backup-projects")
    def ui_backup_projects(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        from docking_pro.workspace.manager import list_stations

        dest = create_projects_backup(backup_station_scope(caller, list_stations()))
        return FileResponse(
            dest,
            media_type="application/zip",
            filename=dest.name,
            headers={"X-Arene-Backup-Created-At": last_backup_status().get("created_at") or ""},
        )

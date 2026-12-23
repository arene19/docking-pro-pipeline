"""Station-scoped all-project backup (P2-003).

Unfiltered install-wide zips require Admin, or EXPORT_DATA plus an explicit
grant for every project. Other callers get the same station list as GET /stations.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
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

# 02#5: two backups in the same second used to compute the same filename and
# write the same zip with no lock, so the download was truncated, and if an
# install-wide write finished last a station-scoped caller was served the
# install-wide zip. Each backup now gets a unique name and they are serialised.
_BACKUP_WRITE_LOCK = threading.Lock()

# 02#6 said every backup stays on disk forever. How many to keep: 0, the
# default, keeps every one.
#
# Setting this is not only a policy choice about this app's own backups. The
# hand-run backup-projects.bat / .sh write the same arene-projects-*.zip name
# into the same backups/ folder, and _prune_old_backups cannot tell the two
# apart — so on a host-rooted install a non-zero value deletes zips the user
# made with the double-click tool as well.
#
# Pruning is opt-in: PR #7 (compliance data loss) introduces a retention model
# that is time-based, gated on the compliance pack, and aware of legal holds,
# and it lands before this. A count-based sweep here cannot see any of that, so
# an install configured to keep material for N days — or to hold specific runs
# indefinitely — could still have its backups deleted by this. An admin who
# wants the disk bounded today sets DOCKING_PRO_BACKUP_RETENTION explicitly.
_DEFAULT_BACKUP_RETENTION = 0
_RETENTION_ENV = "DOCKING_PRO_BACKUP_RETENTION"
_PARTIAL_SUFFIX = ".partial"


def _backup_retention() -> int:
    raw = os.environ.get(_RETENTION_ENV, str(_DEFAULT_BACKUP_RETENTION)).strip()
    try:
        value = int(raw)
    except ValueError:
        return _DEFAULT_BACKUP_RETENTION
    return max(0, value)


def _prune_old_backups(dest_dir: Path, keep: Path) -> None:
    """Delete all but the newest ``_backup_retention()`` zips in ``dest_dir``.

    ``keep`` is never deleted, whatever the retention setting.

    It cannot be said that only this package's own backups are considered, and
    an earlier version of this docstring claimed exactly that. The hand-run
    ``backup-projects.bat`` (line 14) and ``backup-projects.sh`` (line 8) write
    ``backups/arene-projects-<stamp>.zip`` — independently, the same name in the
    same folder this sweeps. Nothing in the name distinguishes them, so on a
    host-rooted install a non-zero retention deletes zips this application never
    wrote. That is why the default is 0; see ``_DEFAULT_BACKUP_RETENTION``.
    """
    retention = _backup_retention()
    if retention < 1:
        return
    # A single unreadable entry must not cancel the sweep (see the same note in
    # export_paths._prune_export_copies): a briefly locked file would otherwise
    # make this silently do nothing.
    dated: list[tuple[float, Path]] = []
    try:
        candidates = list(dest_dir.glob("arene-projects-*.zip"))
    except OSError:
        return
    for path in candidates:
        try:
            if not path.is_file():
                continue
            dated.append((path.stat().st_mtime, path))
        except OSError:
            continue
    # ``keep`` is held out of the list rather than skipped inside the slice: on
    # a timestamp tie it could otherwise fall into the delete slice itself and
    # the skip would leave everything in place (see the same note in
    # export_paths._prune_export_copies).
    zips = [
        path
        for _, path in sorted(dated, key=lambda item: item[0], reverse=True)
        if path != keep
    ]
    for path in zips[max(retention - 1, 0):]:
        try:
            path.unlink()
            logger.info("Pruned old project backup %s (retention %s)", path.name, retention)
        except OSError as exc:
            logger.warning("Could not prune old backup %s: %s", path, exc)


def _sidecar_for(dest_dir: Path) -> dict[str, Any]:
    try:
        return json.loads((dest_dir / "last_backup.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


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
    """Describe the newest **complete** backup, and what it covers.

    02#6: a zip left behind by a failed write was reported as the latest good
    backup, so an admin believed a valid backup existed. Partial writes now live
    under ``*.zip.partial`` and are skipped here. The sidecar's scope is also
    reported, because a station-scoped backup is not an install backup and used
    to be presented as one.

    The backup folder is shared with the hand-run ``backup-projects`` scripts,
    which write the same file name, so the newest zip here is not necessarily
    one this application wrote. That is why the scope is reported only when the
    sidecar names this very file (``describes_latest``): a backup the launcher
    wrote is still a real backup and is reported as the newest one, but no scope
    from a different backup is ever attached to it.
    """
    # Two backups written in the same filesystem timestamp tick tie on mtime, and
    # a strict `>` then keeps whichever `glob` happened to yield first - so the
    # scope reported for "the latest backup" was whatever directory order decided.
    # The names carry a random suffix (02#5), so order is not creation order and
    # the result was not even reproducible. It rarely shows on a filesystem with
    # sub-second mtimes; on one-second granularity (ext3, FAT, several container
    # volume drivers) it shows readily, which is why this surfaced as a flaky test
    # rather than as a bug report.
    #
    # Ordering by `st_mtime_ns` first narrows the tie, and the sidecar breaks what
    # is left: `create_projects_backup` writes `last_backup.json` naming its own
    # file, inside the write lock, as its last act, so among equally-new zips the
    # one the sidecar names is this application's most recent completed backup.
    # The filename is the final key purely so that a tie with no sidecar match
    # still resolves the same way every time.
    candidates: list[tuple[int, bool, str, Path, Path]] = []
    for folder in _backup_candidates():
        if not folder.is_dir():
            continue
        sidecar_name = str(_sidecar_for(folder).get("filename") or "")
        for path in folder.glob("arene-projects-*.zip"):
            if path.name.endswith(_PARTIAL_SUFFIX) or not path.is_file():
                continue
            try:
                mtime_ns = path.stat().st_mtime_ns
            except OSError:
                # A zip that vanished between glob and stat is not a candidate;
                # one unreadable entry must not sink the whole status call.
                continue
            candidates.append((mtime_ns, path.name == sidecar_name, path.name, path, folder))
    latest: Path | None = None
    latest_dir: Path | None = None
    latest_mtime_ns = 0
    if candidates:
        latest_mtime_ns, _, _, latest, latest_dir = max(candidates)
    if latest is None:
        return {
            "exists": False,
            "path": None,
            "filename": None,
            "created_at": None,
            "scope": None,
            "stations": [],
        }
    # The mtime captured above, not a second stat: the two can differ.
    stamp = datetime.fromtimestamp(latest_mtime_ns / 1_000_000_000, tz=timezone.utc).replace(
        microsecond=0
    )
    sidecar = _sidecar_for(latest_dir) if latest_dir is not None else {}
    describes_latest = str(sidecar.get("filename") or "") == latest.name
    return {
        "exists": True,
        "path": str(latest),
        "filename": latest.name,
        "created_at": stamp.isoformat(),
        "scope": (sidecar.get("scope") if describes_latest else None),
        "stations": (list(sidecar.get("stations") or []) if describes_latest else []),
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
    """Stations this caller may see, by the same rule as GET /stations.

    Delegates to :func:`docking_pro.licensing.rbac.filter_accessible_stations`:
    Admins see every station; Managers, Chemists and Pending users see only
    their explicit ``station_access`` grants (read fresh from the database).
    Without RBAC enforcement every station is visible.
    """
    if caller is None or not getattr(caller, "rbac_enforced", False):
        return list(stations)
    from docking_pro.licensing.rbac import filter_accessible_stations

    role = getattr(caller, "role", None)
    if role is None:
        return []
    ids = [_station_record_id(station) for station in stations]
    allowed = set(
        filter_accessible_stations(role, [sid for sid in ids if sid], _explicit_granted_station_ids(caller))
    )
    return [station for station, sid in zip(stations, ids) if sid in allowed]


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
    # 02#5: a per-second stamp collides on a double-click or on two callers with
    # different scopes; the unique suffix makes each caller's file its own.
    dest = dest_dir / f"arene-projects-{stamp}-{uuid.uuid4().hex[:8]}.zip"
    staging = dest.with_name(dest.name + _PARTIAL_SUFFIX)
    sources = [("workspaces", root / "workspaces"), ("runs", root / "runs"), ("results", root / "results")]
    with _BACKUP_WRITE_LOCK:
        try:
            with zipfile.ZipFile(staging, "w", compression=zipfile.ZIP_DEFLATED) as zf:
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
            # 02#6: the archive only becomes a backup once it is complete. A
            # failed write leaves nothing that status can mistake for one.
            os.replace(staging, dest)
        except BaseException:
            try:
                staging.unlink(missing_ok=True)
            except OSError:
                pass
            raise

        sidecar = dest_dir / "last_backup.json"
        sidecar.write_text(
            json.dumps(
                {
                    "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                    "filename": dest.name,
                    "bytes": dest.stat().st_size,
                    "scope": "all" if allowed is None else "stations",
                    "stations": sorted(allowed) if allowed is not None else [],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        _prune_old_backups(dest_dir, keep=dest)
    return dest


def register_backup_routes(router: APIRouter, *, auth_fn) -> None:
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

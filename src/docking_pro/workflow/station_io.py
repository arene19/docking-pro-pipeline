"""Export and import Docking Station workspaces as zip archives."""

from __future__ import annotations

import io
import os
import re
import shutil
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import yaml

from docking_pro.db.workspace_db import list_granted_station_ids
from docking_pro.licensing.rbac import Permission, Role, can_access_station, has_permission
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import station_root
from docking_pro.workspace.manager import STATION_DIRS, sanitize_station_id, save_station_meta, workspaces_dir

logger = get_logger(__name__)

STATION_EXPORT_FILES = ("station.yaml", "config.yaml", "config_master.yaml")
_API_KEY_LINE_RE = re.compile(r"(adp_[A-Za-z0-9_-]{20,}|X-API-Key\s*[:=])", re.IGNORECASE)
_IMPORT_TMP_DIR = ".import_tmp"
_STATION_ZIP_MAX_MB_ENV = "DOCKING_PRO_STATION_ZIP_MAX_MB"
_DEFAULT_STATION_ZIP_MAX_MB = 500


def station_zip_max_bytes() -> int:
    """Maximum allowed station zip upload size (default 500 MB)."""
    raw = os.environ.get(_STATION_ZIP_MAX_MB_ENV, str(_DEFAULT_STATION_ZIP_MAX_MB)).strip()
    try:
        megabytes = int(raw)
    except ValueError:
        megabytes = _DEFAULT_STATION_ZIP_MAX_MB
    if megabytes < 1:
        megabytes = _DEFAULT_STATION_ZIP_MAX_MB
    return megabytes * 1024 * 1024


def station_zip_max_mb() -> int:
    """Configured station zip upload cap in megabytes (for UI copy)."""
    return station_zip_max_bytes() // (1024 * 1024)


def _safe_extract_path(root: Path, member_name: str) -> Path:
    """Resolve a zip member path and reject zip-slip entries."""
    name = member_name.strip().replace("\\", "/")
    if not name or name.startswith("/"):
        raise ValueError(f"Unsafe zip entry path: {member_name!r}")
    if Path(name).drive:
        raise ValueError(f"Unsafe zip entry path: {member_name!r}")
    parts = Path(name).parts
    if ".." in parts:
        raise ValueError(f"Unsafe zip entry path: {member_name!r}")

    root_resolved = root.resolve()
    target = (root / name).resolve()
    if not target.is_relative_to(root_resolved):
        raise ValueError(f"Zip entry escapes station root: {member_name!r}")
    return target


def _unique_station_suffix() -> str:
    return uuid.uuid4().hex[:8]


def _resolve_import_station_id(station_name: str | None, archive_names: list[str]) -> str:
    station_id = sanitize_station_id(station_name or Path(archive_names[0]).parts[0])
    if station_root(station_id).exists():
        station_id = sanitize_station_id(f"{station_id}_{_unique_station_suffix()}")
    return station_id


def _check_partial_import_state() -> None:
    """Reject imports when a prior attempt left temp or incomplete station data."""
    ws = workspaces_dir()
    import_tmp = ws / _IMPORT_TMP_DIR
    if import_tmp.is_dir() and any(import_tmp.iterdir()):
        raise ValueError(
            "A previous station import did not complete. "
            f"Remove incomplete data under workspaces/{_IMPORT_TMP_DIR}/ and retry."
        )
    for path in ws.iterdir():
        if not path.is_dir() or path.name.startswith("."):
            continue
        if path.name == "_team.db":
            continue
        if not (path / "station.yaml").is_file():
            raise ValueError(
                f"Incomplete station folder '{path.name}' detected (missing station.yaml). "
                "Remove it or finish the import before importing another station."
            )


def _check_export_permission(
    station_id: str,
    *,
    caller_email: str | None,
    caller_role: Role | None,
) -> None:
    """Enforce per-station RBAC for export when Enterprise SSO identity is supplied."""
    if caller_email is None or caller_role is None:
        return
    granted = list_granted_station_ids(caller_email)
    # Same rule as GET /stations (api.auth.visible_station_ids).
    if not can_access_station(caller_role, station_id, granted):
        raise PermissionError(f"You don't have access to station '{station_id}'.")
    if not has_permission(caller_role, Permission.EXPORT_DATA):
        raise PermissionError("Station zip export requires the 'export_data' permission.")


def _check_import_permission(
    *,
    caller_email: str | None,
    caller_role: Role | None,
) -> None:
    """Station zip import is Admin-only when Enterprise SSO identity is supplied."""
    if caller_email is None or caller_role is None:
        return
    if not has_permission(caller_role, Permission.MANAGE_USERS):
        raise PermissionError(
            "Station zip import requires the Admin role (manage_users permission)."
        )


def _should_export_file(path: Path, root: Path) -> bool:
    rel = path.relative_to(root).as_posix()
    if rel == "_team.db" or rel.endswith("/_team.db"):
        return False
    if rel.startswith("logs/") and rel.endswith(".log"):
        return False
    return True


def _read_export_payload(path: Path) -> bytes:
    if path.suffix == ".log" and "logs" in path.parts:
        text = path.read_text(encoding="utf-8", errors="replace")
        sanitized_lines = [
            line for line in text.splitlines() if not _API_KEY_LINE_RE.search(line)
        ]
        return ("\n".join(sanitized_lines) + ("\n" if sanitized_lines else "")).encode("utf-8")
    return path.read_bytes()


def _needs_sanitizing(path: Path) -> bool:
    """True when the file is rewritten on the way into the archive, not copied."""
    return path.suffix == ".log" and "logs" in path.parts


def export_station_zip_to_path(
    station_id: str,
    dest: Path | str,
    *,
    caller_email: str | None = None,
    caller_role: Role | None = None,
) -> Path:
    """Write a station workspace to ``dest`` as a zip, one file at a time.

    11#15: the in-memory version read every file whole into an ``io.BytesIO``
    archive and then copied the archive again with ``buffer.read()``, so peak
    RSS was roughly two to three times the station's size. A real campaign's
    station (docked poses, ``vina_maps``, figures) is easily several GB, and
    this runs in the same process as the docking jobs — an OOM kill there takes
    in-flight runs with it. Writing to disk and streaming the file back keeps
    memory flat; only the sanitized log files are held in memory, and only one
    at a time.
    """
    if not get_tier_manager().is_feature_enabled(Feature.REST_API):
        raise PermissionError("Station zip export requires Pro or Enterprise.")
    _check_export_permission(station_id, caller_email=caller_email, caller_role=caller_role)
    root = station_root(station_id)
    if not root.exists():
        raise FileNotFoundError(f"Station not found: {station_id}")

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "station_manifest.yaml",
            yaml.safe_dump(
                {
                    "station_id": station_id,
                    "exported_at": datetime.now(timezone.utc).isoformat(),
                },
                sort_keys=False,
            ),
        )
        for path in root.rglob("*"):
            if not path.is_file() or not _should_export_file(path, root):
                continue
            arcname = str(path.relative_to(root))
            if _needs_sanitizing(path):
                archive.writestr(arcname, _read_export_payload(path))
            else:
                archive.write(path, arcname=arcname)
    return dest


def export_station_zip(
    station_id: str,
    *,
    caller_email: str | None = None,
    caller_role: Role | None = None,
) -> bytes:
    """Package a station workspace into a zip archive, as bytes.

    Kept for callers that need the bytes themselves (the Streamlit download
    button). It builds the archive on disk first, so it no longer holds two
    copies at once; prefer :func:`export_station_zip_to_path` where the archive
    can be streamed instead (11#15).
    """
    with tempfile.TemporaryDirectory(prefix="station_export_") as tmp_dir:
        dest = Path(tmp_dir) / f"{station_id}.zip"
        export_station_zip_to_path(
            station_id, dest, caller_email=caller_email, caller_role=caller_role
        )
        return dest.read_bytes()


def _validate_imported_station(temp_root: Path) -> None:
    if not (temp_root / "station.yaml").is_file():
        raise ValueError("Imported zip is missing station.yaml — cannot create a valid station.")


def import_station_zip(
    upload_bytes: bytes,
    station_name: str | None = None,
    *,
    caller_email: str | None = None,
    caller_role: Role | None = None,
) -> str:
    """Restore a station workspace from a zip produced by export_station_zip."""
    if not get_tier_manager().is_feature_enabled(Feature.REST_API):
        raise PermissionError("Station zip import requires Pro or Enterprise.")
    _check_import_permission(caller_email=caller_email, caller_role=caller_role)

    _check_partial_import_state()

    with zipfile.ZipFile(io.BytesIO(upload_bytes)) as archive:
        names = [name for name in archive.namelist() if name and not name.endswith("/")]
        if not names:
            raise ValueError("Zip archive is empty.")

        station_id = _resolve_import_station_id(station_name, names)
        final_root = station_root(station_id)
        if final_root.exists():
            raise ValueError(f"Station folder already exists: {station_id}")

        import_tmp_parent = workspaces_dir() / _IMPORT_TMP_DIR
        import_tmp_parent.mkdir(parents=True, exist_ok=True)
        temp_root = import_tmp_parent / uuid.uuid4().hex
        temp_root.mkdir(parents=True, exist_ok=True)

        try:
            for subdir in STATION_DIRS:
                (temp_root / subdir).mkdir(parents=True, exist_ok=True)

            for member in archive.infolist():
                if member.is_dir():
                    continue
                target = _safe_extract_path(temp_root, member.filename)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, open(target, "wb") as handle:
                    shutil.copyfileobj(source, handle)

            _validate_imported_station(temp_root)
            temp_root.rename(final_root)
        except Exception:
            shutil.rmtree(temp_root, ignore_errors=True)
            raise

    meta = {}
    meta_path = final_root / "station.yaml"
    if meta_path.exists():
        with open(meta_path, encoding="utf-8") as handle:
            meta = yaml.safe_load(handle) or {}
    if station_name:
        meta["name"] = station_name
    save_station_meta(station_id, meta)
    logger.info("Imported station %s", station_id)
    return station_id


def create_empty_station(name: str, description: str = "") -> str:
    """Thin wrapper for tests and UI."""
    from docking_pro.workspace.manager import create_station

    return create_station(name, description)

"""Import and manage ensemble receptor PDB conformers."""

from __future__ import annotations

import io
import os
import shutil
import uuid
import zipfile
from pathlib import Path

from docking_pro.logging_config import get_logger
from docking_pro.paths import UnsafePathError, ensure_within, get_workspace_root, is_within, rel
from docking_pro.workspace.manager import sanitize_station_id

logger = get_logger(__name__)

PDB_EXTENSIONS = {".pdb", ".ent"}
MIN_ENSEMBLE_MEMBERS = 2
MAX_ENSEMBLE_MEMBERS = 20


def ensemble_dir(target_name: str) -> Path:
    """Return the storage directory for a target's ensemble frames."""
    safe_target = sanitize_station_id(target_name)
    return rel("proteins", "ensemble", safe_target)


def _is_pdb_member(name: str) -> bool:
    return Path(name).suffix.lower() in PDB_EXTENSIONS


def _extract_members_into(upload_bytes: bytes, staging: Path) -> list[Path]:
    """Read the archive, check the member count, write the frames into ``staging``.

    Raises before anything outside ``staging`` is touched, which is the point of
    11#10: a bad upload must not cost the user the ensemble they already have.
    """
    extracted: list[Path] = []
    with zipfile.ZipFile(io.BytesIO(upload_bytes)) as archive:
        members = [info for info in archive.infolist() if not info.is_dir() and _is_pdb_member(info.filename)]
        if len(members) < MIN_ENSEMBLE_MEMBERS:
            raise ValueError(
                f"Ensemble ZIP must contain at least {MIN_ENSEMBLE_MEMBERS} PDB files "
                f"(found {len(members)})."
            )
        if len(members) > MAX_ENSEMBLE_MEMBERS:
            raise ValueError(
                f"Ensemble ZIP supports at most {MAX_ENSEMBLE_MEMBERS} PDB files "
                f"(found {len(members)})."
            )

        for index, member in enumerate(sorted(members, key=lambda item: item.filename.lower()), start=1):
            source_name = Path(member.filename).name
            stem = Path(source_name).stem
            safe_stem = sanitize_station_id(stem) or f"frame_{index:03d}"
            target_path = staging / f"{safe_stem}{Path(source_name).suffix.lower()}"
            with archive.open(member) as source, open(target_path, "wb") as handle:
                shutil.copyfileobj(source, handle)
            extracted.append(target_path)

    return extracted


def extract_ensemble_zip(upload_bytes: bytes, target_name: str) -> list[str]:
    """Extract PDB conformers from a ZIP archive into the station workspace.

    The existing ensemble for ``target_name`` is left untouched unless the whole
    archive validates and extracts (11#10).
    """
    if not upload_bytes:
        raise ValueError("Empty ZIP upload.")

    from docking_pro.api.upload_limits import ensemble_zip_max_bytes

    max_bytes = ensemble_zip_max_bytes()
    if len(upload_bytes) > max_bytes:
        raise ValueError(
            f"Ensemble ZIP is too large ({len(upload_bytes) // (1024 * 1024)} MB). "
            f"Limit is {max_bytes // (1024 * 1024)} MB."
        )

    dest = ensemble_dir(target_name)

    # 11#10: extract into a staging directory and swap it in only once the
    # archive has been read and counted. The old order deleted the existing
    # frames first, so a corrupt ZIP, or one holding 1 or 25 PDBs, left the
    # target with no ensemble at all while the config still listed its members —
    # the next run then died in resolve_ensemble_member_path with
    # FileNotFoundError instead of running on the frames the user still had.
    staging = dest.with_name(f".{dest.name}.incoming-{uuid.uuid4().hex[:8]}")
    if staging.exists():  # pragma: no cover - a collision needs a repeated uuid4
        shutil.rmtree(staging)
    staging.mkdir(parents=True, exist_ok=True)

    extracted: list[Path] = []
    try:
        extracted = _extract_members_into(upload_bytes, staging)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    # Everything validated and written: now replace the old ensemble. The
    # previous frames are moved aside rather than deleted, so a failure midway
    # leaves them recoverable instead of leaving the target with nothing.
    retired = dest.with_name(f".{dest.name}.replaced-{uuid.uuid4().hex[:8]}")
    if dest.exists():
        os.replace(dest, retired)
    try:
        os.replace(staging, dest)
    except OSError:
        if retired.exists():
            os.replace(retired, dest)
        shutil.rmtree(staging, ignore_errors=True)
        raise
    shutil.rmtree(retired, ignore_errors=True)
    extracted = [dest / path.name for path in extracted]

    workspace = get_workspace_root()
    relative_paths = []
    for path in sorted(extracted):
        if workspace is not None:
            relative_paths.append(str(path.relative_to(workspace)))
        else:
            relative_paths.append(str(path))

    logger.info("Extracted %d ensemble members for %s", len(relative_paths), target_name)
    return relative_paths


def ensemble_member_path(member: str | Path) -> Path:
    """Map a configured ensemble member to its path, confined to this station's ensembles.

    Members are stored as written by :func:`extract_ensemble_zip`: relative to
    the station workspace (``proteins/ensemble/<target>/<frame>.pdb``) or, with
    no station selected, absolute under the project's ``proteins/ensemble``.
    Anything that lands outside ``proteins/ensemble`` of the active station
    (an absolute path into another station, ``..`` segments, a drive, or a
    symlink pointing out) raises :class:`UnsafePathError`; it does not have
    to exist.
    """
    root = rel("proteins", "ensemble")
    raw = str(member).strip()
    if not raw:
        raise UnsafePathError("Ensemble member path is empty")
    path = Path(raw)
    if path.is_absolute() or path.drive or path.anchor:
        candidate = path
    else:
        candidate = rel(raw)
    ensure_within(candidate, root, what="Ensemble member")
    if candidate.exists() and not is_within(candidate.resolve(), root.resolve()):
        raise UnsafePathError(f"Ensemble member escapes {root} through a link: {member}")
    return candidate


def resolve_ensemble_member_path(member: str | Path) -> Path:
    """Resolve a configured ensemble member path to an absolute file inside the station."""
    candidate = ensemble_member_path(member)
    if candidate.is_file():
        return candidate.resolve()
    raise FileNotFoundError(f"Ensemble member not found: {member}")


def list_configured_ensemble_members(target_info: dict) -> list[Path]:
    """Return resolved paths for configured ensemble members."""
    raw_members = target_info.get("ensemble_members") or []
    if not raw_members:
        return []
    return [resolve_ensemble_member_path(item) for item in raw_members]


def member_frame_label(member_path: Path) -> str:
    """Stable short label for cache keys and output folders."""
    return sanitize_station_id(member_path.stem) or member_path.stem

"""Station-scoped cache and archive helpers for docking workflow artifacts."""

from __future__ import annotations

import glob
import shutil
import time
from pathlib import Path

import pandas as pd

from docking_pro.logging_config import get_logger
from docking_pro.paths import UnsafePathError, get_project_root, get_workspace_root, rel, validate_path_component

logger = get_logger(__name__)

def archive_root() -> Path:
    """The active station's archive directory, resolved when asked (11#7).

    This was a module-level ``ARCHIVE_ROOT = rel("results", "archive")``, and
    ``rel()`` resolves against whatever station is active *at the time it runs*.
    The constant was therefore fixed at import: the API imports this module
    through ``results_policy`` before any station is selected, and the UI imports
    it at module load, so it pointed at the project root for the rest of the
    process. A ``fresh_start`` inside station B then collected station B's CSVs,
    because ``find_archivable_results`` calls ``rel()`` live, and moved them to
    the project-root archive — or into station A's, if the first import happened
    inside ``active_station_context(A)``. The files left the station and
    reappeared under a root its own history view does not read.

    Resolving it per call is the whole fix. The old constant is gone rather than
    kept as an alias: anything still reading it would read the wrong path, and
    nothing outside this module ever did.
    """
    return rel("results", "archive")


def _workspace_root() -> Path:
    return get_workspace_root() or get_project_root()


def find_archivable_results() -> list[str]:
    """Return accumulating result artifacts that a fresh-start would archive."""
    candidates = sorted(glob.glob(str(rel("results", "docked_poses", "*", "*_screening_results.csv"))))
    candidates.extend(
        [
            str(rel("results", "interaction_profile.csv")),
            str(rel("results", "admet_profile.csv")),
            str(rel("results", "docking_summary_report.txt")),
            str(rel("results", "summary_report.txt")),
            str(rel("results", "docking_results.csv")),
            str(rel("docking_results.csv")),
        ]
    )
    seen: set[str] = set()
    existing: list[str] = []
    for path in candidates:
        if path not in seen and Path(path).is_file():
            seen.add(path)
            existing.append(path)
    return existing


def archive_previous_results() -> tuple[str, Path, list[dict]]:
    """Move accumulating result artifacts into a timestamped archive folder."""
    archive_name = f"run_{time.strftime('%Y%m%d_%H%M%S')}"
    archive_dir = archive_root() / archive_name
    manifest: list[dict] = []

    for src in find_archivable_results():
        src_path = Path(src)
        try:
            relative = src_path.relative_to(_workspace_root())
        except ValueError:
            relative = Path(src_path.name)
        dest = archive_dir / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        size_kb = round(src_path.stat().st_size / 1024.0, 1)
        shutil.move(str(src_path), str(dest))
        manifest.append({"file": src, "archived_to": str(dest), "size_kb": size_kb})
        logger.info("Archived %s -> %s", src, dest)

    return archive_name, archive_dir, manifest


def find_ligand_cache_files(ligand_name: str) -> list[dict]:
    """Locate on-disk prep files, docked poses, and CSV rows for one ligand.

    A name that is not a safe file-name component (separators, ``..``, a
    drive) finds nothing: it is never joined into a path or a glob.
    """
    ligand_name = str(ligand_name).strip()
    if not ligand_name:
        return []
    try:
        validate_path_component(ligand_name, kind="ligand name")
    except UnsafePathError as exc:
        logger.warning("Ligand cache lookup refused: %s", exc)
        return []

    entries: list[dict] = []
    seen_paths: set[str] = set()

    def _add(category: str, path: Path, action: str = "delete_file") -> None:
        path_str = str(path)
        if path_str in seen_paths or not path.is_file():
            return
        seen_paths.add(path_str)
        entries.append(
            {
                "category": category,
                "path": path_str,
                "action": action,
                "size_kb": round(path.stat().st_size / 1024.0, 1),
            }
        )

    for label, path in [
        ("Input PDBQT", rel("pdbqt_ligands", f"{ligand_name}.pdbqt")),
        ("Conformer SDF", rel("results", "ligands", f"{ligand_name}.sdf")),
        ("Ligand cache meta", rel("results", "ligands", ".cache", f"{ligand_name}.meta")),
        ("Mirror PDBQT", rel("results", "pdbqt_ligands", f"{ligand_name}.pdbqt")),
        ("Covalent cache meta", rel("pdbqt_ligands", f"{ligand_name}_covalent.meta")),
        ("Legacy SDF", rel("ligands", f"{ligand_name}.sdf")),
        ("Legacy SDF", rel("ligands", "sdf", f"{ligand_name}.sdf")),
    ]:
        _add(label, path)

    pose_pattern = rel("results", "docked_poses", "*", f"{glob.escape(ligand_name)}_*_docked.pdbqt")
    for pose_path in sorted(glob.glob(str(pose_pattern))):
        target = Path(pose_path).parent.name
        if Path(pose_path).name != f"{ligand_name}_{target}_docked.pdbqt":
            continue  # the glob is a prefix match: "foo_*" also finds foo_bar's poses
        _add(f"Docked pose ({target})", Path(pose_path))

    for csv_path in sorted(glob.glob(str(rel("results", "docked_poses", "*", "*_screening_results.csv")))):
        try:
            df = pd.read_csv(csv_path)
        except Exception:
            continue
        if "ligand_name" not in df.columns:
            continue
        if ligand_name not in set(df["ligand_name"].astype(str)):
            continue
        target = Path(csv_path).parent.name
        entries.append(
            {
                "category": f"Screening row ({target})",
                "path": csv_path,
                "action": "remove_csv_row",
                "size_kb": None,
            }
        )

    return entries


def clear_ligand_cache(
    ligand_name: str,
    *,
    clear_input: bool = True,
    clear_docked: bool = True,
    clear_csv_rows: bool = True,
) -> tuple[list[dict], list[str]]:
    """Delete selected cache artifacts for a ligand.

    An unsafe ligand name deletes nothing and is reported in ``errors``.
    """
    ligand_name = str(ligand_name).strip()
    manifest: list[dict] = []
    errors: list[str] = []
    try:
        validate_path_component(ligand_name, kind="ligand name")
    except UnsafePathError as exc:
        return manifest, [str(exc)]

    for entry in find_ligand_cache_files(ligand_name):
        action = entry["action"]
        path = entry["path"]

        if action == "delete_file":
            if entry["category"].startswith("Docked pose"):
                if not clear_docked:
                    continue
            elif not clear_input:
                continue
            try:
                Path(path).unlink()
                manifest.append(entry)
            except OSError as exc:
                errors.append(f"{path}: {exc}")

        elif action == "remove_csv_row":
            if not clear_csv_rows:
                continue
            try:
                df = pd.read_csv(path)
                if ligand_name not in set(df["ligand_name"].astype(str)):
                    continue
                shutil.copy2(path, path + ".bak")
                df = df[df["ligand_name"].astype(str) != ligand_name]
                df.to_csv(path, index=False)
                manifest.append(entry)
            except Exception as exc:
                errors.append(f"{path}: {exc}")

    return manifest, errors


def _ligand_meta_dirs() -> list[Path]:
    return [
        rel("results", "ligands", ".cache"),
        rel("pdbqt_ligands"),
        rel("results", "pdbqt_ligands"),
    ]


def _ligand_name_from_meta(path: Path) -> str:
    name = path.name
    if name.endswith("_covalent.meta"):
        return name[: -len("_covalent.meta")]
    if name.endswith(".prep.meta"):
        return name[: -len(".prep.meta")]
    return path.stem


def _iter_ligand_meta_files() -> list[Path]:
    found: list[Path] = []
    for root in _ligand_meta_dirs():
        if not root.is_dir():
            continue
        found.extend(sorted(path for path in root.glob("*.meta") if path.is_file()))
    return found


def sweep_ligand_meta_files(
    *,
    library_names: set[str],
    clear_names: set[str],
) -> tuple[list[dict], list[str], list[str]]:
    """Remove orphan ligand ``.meta`` files and any ``.meta`` left for ligands just cleared.

    A ``.meta`` file is orphan when its ligand is not in the current library. Cache clear
    used to report an empty cache while those files stayed on disk.

    Returns ``(manifest, errors, leftover_paths)``. ``leftover_paths`` are matching
    ``.meta`` files that are still present after the attempt.
    """
    library = {str(name).strip() for name in library_names if str(name).strip()}
    targets = {str(name).strip() for name in clear_names if str(name).strip()}
    manifest: list[dict] = []
    errors: list[str] = []

    for path in _iter_ligand_meta_files():
        ligand = _ligand_name_from_meta(path)
        orphan = ligand not in library
        targeted = ligand in targets
        if not orphan and not targeted:
            continue
        try:
            path.unlink()
            manifest.append(
                {
                    "category": "Orphan ligand cache meta" if orphan else "Ligand cache meta",
                    "path": str(path),
                    "action": "delete_file",
                    "size_kb": None,
                    "ligand": ligand,
                }
            )
        except OSError as exc:
            errors.append(f"{path}: {exc}")

    leftover = [
        str(path)
        for path in _iter_ligand_meta_files()
        if (ligand := _ligand_name_from_meta(path)) not in library or ligand in targets
    ]
    return manifest, errors, leftover

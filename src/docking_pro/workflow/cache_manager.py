"""Station-scoped cache and archive helpers for docking workflow artifacts."""

from __future__ import annotations

import glob
import shutil
import time
from pathlib import Path

import pandas as pd

from docking_pro.logging_config import get_logger
from docking_pro.paths import get_project_root, get_workspace_root, rel

logger = get_logger(__name__)

ARCHIVE_ROOT = rel("results", "archive")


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
    archive_dir = ARCHIVE_ROOT / archive_name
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
    """Locate on-disk prep files, docked poses, and CSV rows for one ligand."""
    ligand_name = str(ligand_name).strip()
    if not ligand_name:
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

    for pose_path in sorted(glob.glob(str(rel("results", "docked_poses", "*", f"{ligand_name}_*_docked.pdbqt")))):
        target = Path(pose_path).parent.name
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
    """Delete selected cache artifacts for a ligand."""
    ligand_name = str(ligand_name).strip()
    manifest: list[dict] = []
    errors: list[str] = []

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

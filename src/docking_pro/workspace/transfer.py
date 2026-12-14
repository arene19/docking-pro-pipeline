"""Selective copy of proteins and ligands between Docking Stations.

Stations remain isolated under ``workspaces/<id>/``. This module performs an
explicit one-shot copy of chosen receptor/ligand library entries (and related
PDB / ligand structure files). Runs, results, PDBQT caches, and redock sidecars
are not transferred — destination prep regenerates them.
"""

from __future__ import annotations

import copy
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from docking_pro.logging_config import get_logger
from docking_pro.paths import contained_join, is_safe_path_component, is_within, station_root
from docking_pro.pipeline.config_utils import get_smiles, load_master_config, save_master_config
from docking_pro.workspace.manager import station_exists

logger = get_logger(__name__)

_PATHISH_LIGAND_KEYS = (
    "path",
    "file",
    "sdf_path",
    "mol_path",
    "pdb_path",
    "structure_path",
    "ligand_path",
)


@dataclass
class TransferReport:
    """Outcome of a selective station → station copy."""

    copied_proteins: list[str] = field(default_factory=list)
    copied_ligands: list[str] = field(default_factory=list)
    skipped_proteins: list[str] = field(default_factory=list)
    skipped_ligands: list[str] = field(default_factory=list)
    overwritten_proteins: list[str] = field(default_factory=list)
    overwritten_ligands: list[str] = field(default_factory=list)
    omitted_proteins: list[str] = field(default_factory=list)
    binding_sites_not_copied: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    files_copied: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "copied_proteins": list(self.copied_proteins),
            "copied_ligands": list(self.copied_ligands),
            "skipped_proteins": list(self.skipped_proteins),
            "skipped_ligands": list(self.skipped_ligands),
            "overwritten_proteins": list(self.overwritten_proteins),
            "overwritten_ligands": list(self.overwritten_ligands),
            "omitted_proteins": list(self.omitted_proteins),
            "binding_sites_not_copied": list(self.binding_sites_not_copied),
            "errors": list(self.errors),
            "files_copied": list(self.files_copied),
        }


def station_transfer_inventory(station_id: str) -> dict[str, Any]:
    """List protein and ligand names available to copy from a station."""
    if not station_exists(station_id):
        raise FileNotFoundError(f"Station not found: {station_id}")
    master = load_master_config(station_id)
    proteins: list[dict[str, str]] = []
    for name, entry in (master.get("receptors") or {}).items():
        if not isinstance(entry, dict):
            entry = {}
        pdb_id = str(entry.get("pdb_id") or "").strip().upper()
        label = f"{name} ({pdb_id})" if pdb_id else name
        proteins.append({"name": name, "label": label, "pdb_id": pdb_id})
    ligands: list[dict[str, str]] = []
    for name, entry in (master.get("ligands") or {}).items():
        smi = get_smiles(entry) or ""
        preview = smi if len(smi) <= 40 else smi[:37] + "..."
        label = f"{name} — {preview}" if preview else name
        ligands.append({"name": name, "label": label})
    proteins.sort(key=lambda row: row["name"].lower())
    ligands.sort(key=lambda row: row["name"].lower())
    return {
        "station_id": station_id,
        "proteins": proteins,
        "ligands": ligands,
    }


def _has_binding_site(entry: dict[str, Any]) -> bool:
    """True when the receptor stores a docking box or a selected pocket."""
    center = entry.get("force_center")
    size = entry.get("force_size")
    if (
        isinstance(center, (list, tuple))
        and isinstance(size, (list, tuple))
        and len(center) >= 3
        and len(size) >= 3
    ):
        return True
    return entry.get("selected_pocket") is not None


def _source_inside(path: Path, root: Path) -> bool:
    """True when ``path`` (links followed) lies inside the source station ``root``."""
    try:
        return is_within(path.resolve(), root.resolve())
    except OSError:
        return False


def _safe_copy_file(src: Path, dest: Path, report: TransferReport) -> bool:
    if not src.is_file():
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    report.files_copied.append(str(dest))
    return True


def _copy_receptor_files(
    name: str,
    entry: dict[str, Any],
    src_root: Path,
    dest_root: Path,
    report: TransferReport,
) -> tuple[dict[str, Any], bool]:
    """Copy PDB assets for one receptor.

    Returns the rewritten entry and whether a structure file was actually copied.
    """
    out = copy.deepcopy(entry)
    copied_structure = False
    # Pocket detections are station-local UI state — drop them.
    for key in ("detected_pockets", "selected_pocket", "pocket_method"):
        out.pop(key, None)
    # Ensemble frame paths are station-local; clear members (user can re-upload).
    if out.get("ensemble_members"):
        out["ensemble_members"] = []
        out["ensemble_enabled"] = False

    pdb_id = str(out.get("pdb_id") or "").strip().upper()
    if pdb_id and not is_safe_path_component(pdb_id):
        report.errors.append(f"Protein '{name}': invalid pdb_id {pdb_id!r}; raw PDB not copied.")
        pdb_id = ""
    if pdb_id:
        raw_src = src_root / "proteins" / "raw" / f"{pdb_id}.pdb"
        raw_dest = dest_root / "proteins" / "raw" / f"{pdb_id}.pdb"
        if _safe_copy_file(raw_src, raw_dest, report):
            copied_structure = True
        elif not raw_src.is_file():
            # Also try lowercase stem if present (rare).
            alt = src_root / "proteins" / "raw" / f"{pdb_id.lower()}.pdb"
            if _safe_copy_file(alt, dest_root / "proteins" / "raw" / f"{pdb_id}.pdb", report):
                copied_structure = True

    custom_src: Path | None = None
    custom_cfg = out.get("custom_pdb_path")
    if custom_cfg:
        # Only files inside the source station may be copied: an absolute
        # path, ``..`` or a link could otherwise pull another station's (or any
        # readable) file into the destination (05#1).
        candidate = Path(str(custom_cfg))
        if not (candidate.is_absolute() or candidate.anchor):
            candidate = src_root / candidate
        if candidate.is_file():
            if _source_inside(candidate, src_root):
                custom_src = candidate
            else:
                report.errors.append(
                    f"Protein '{name}': custom_pdb_path is outside the source station; not copied."
                )
    canonical_custom = src_root / "proteins" / "custom" / f"{name}.pdb"
    if custom_src is None and canonical_custom.is_file():
        custom_src = canonical_custom

    if custom_src is not None:
        dest_custom = contained_join(dest_root / "proteins" / "custom", f"{name}.pdb")
        if _safe_copy_file(custom_src, dest_custom, report):
            out["custom_pdb_path"] = str(dest_custom)
            copied_structure = True
    else:
        out.pop("custom_pdb_path", None)

    return out, copied_structure


def _copy_ligand_files(
    name: str,
    entry: Any,
    src_root: Path,
    dest_root: Path,
    report: TransferReport,
) -> Any:
    """Deep-copy a ligand entry and any file-backed assets under ligands/."""
    if not isinstance(entry, dict):
        return copy.deepcopy(entry)
    out = copy.deepcopy(entry)
    ligands_src = src_root / "ligands"
    ligands_dest = dest_root / "ligands"

    def _resolve_src(raw: str) -> Path | None:
        path = Path(raw)
        if not (path.is_absolute() or path.anchor):
            path = src_root / path
        if path.is_file():
            if _source_inside(path, src_root):
                return path
            report.errors.append(f"Ligand '{name}': {raw} is outside the source station; not copied.")
            return None
        under = ligands_src / path.name
        if under.is_file():
            return under
        return None

    for key in _PATHISH_LIGAND_KEYS:
        raw = out.get(key)
        if not raw or not isinstance(raw, str):
            continue
        src_path = _resolve_src(raw)
        if src_path is None:
            continue
        dest = contained_join(ligands_dest, src_path.name)
        if _safe_copy_file(src_path, dest, report):
            out[key] = str(dest)

    for ext in (".sdf", ".mol", ".pdb", ".mol2"):
        stem_src = ligands_src / f"{name}{ext}"
        if stem_src.is_file():
            _safe_copy_file(stem_src, ligands_dest / f"{name}{ext}", report)
    return out


def transfer_station_assets(
    source_station_id: str,
    dest_station_id: str,
    *,
    proteins: list[str] | None = None,
    ligands: list[str] | None = None,
    overwrite: bool = False,
) -> TransferReport:
    """Copy selected proteins and/or ligands from source into destination.

    Existing destination names are skipped unless ``overwrite`` is True.
    """
    report = TransferReport()
    if source_station_id == dest_station_id:
        report.errors.append("Source and destination stations must be different.")
        return report
    if not station_exists(source_station_id):
        report.errors.append(f"Source station not found: {source_station_id}")
        return report
    if not station_exists(dest_station_id):
        report.errors.append(f"Destination station not found: {dest_station_id}")
        return report

    protein_names = [str(n).strip() for n in (proteins or []) if str(n).strip()]
    ligand_names = [str(n).strip() for n in (ligands or []) if str(n).strip()]
    if not protein_names and not ligand_names:
        report.errors.append("Select at least one protein or ligand to copy.")
        return report

    src_root = station_root(source_station_id)
    dest_root = station_root(dest_station_id)
    src_master = load_master_config(source_station_id)
    dest_master = load_master_config(dest_station_id)

    src_receptors = dict(src_master.get("receptors") or {})
    dest_receptors = dict(dest_master.get("receptors") or {})
    src_ligands = dict(src_master.get("ligands") or {})
    dest_ligands = dict(dest_master.get("ligands") or {})

    for name in protein_names:
        if not is_safe_path_component(name):
            report.errors.append(f"Invalid protein name {name!r}: not a safe file name.")
            continue
        if name not in src_receptors:
            report.errors.append(f"Protein '{name}' not found in source station.")
            continue
        exists = name in dest_receptors
        if exists and not overwrite:
            report.skipped_proteins.append(name)
            continue
        entry = src_receptors[name]
        if not isinstance(entry, dict):
            report.errors.append(f"Protein '{name}' has an invalid config entry.")
            continue
        had_site = _has_binding_site(entry)
        try:
            copied_entry, copied_file = _copy_receptor_files(name, entry, src_root, dest_root, report)
        except OSError as exc:
            report.errors.append(f"Failed to copy protein '{name}': {exc}")
            continue
        if not copied_file:
            # Config-only copy used to list the protein as copied while _safe_copy_file
            # skipped the missing PDB. Leave the destination unchanged.
            report.omitted_proteins.append(name)
            if had_site:
                report.binding_sites_not_copied.append(name)
            continue
        dest_receptors[name] = copied_entry
        if had_site and not _has_binding_site(copied_entry):
            report.binding_sites_not_copied.append(name)
        if exists:
            report.overwritten_proteins.append(name)
        else:
            report.copied_proteins.append(name)

    for name in ligand_names:
        if not is_safe_path_component(name):
            report.errors.append(f"Invalid ligand name {name!r}: not a safe file name.")
            continue
        if name not in src_ligands:
            report.errors.append(f"Ligand '{name}' not found in source station.")
            continue
        exists = name in dest_ligands
        if exists and not overwrite:
            report.skipped_ligands.append(name)
            continue
        try:
            dest_ligands[name] = _copy_ligand_files(name, src_ligands[name], src_root, dest_root, report)
        except OSError as exc:
            report.errors.append(f"Failed to copy ligand '{name}': {exc}")
            continue
        if exists:
            report.overwritten_ligands.append(name)
        else:
            report.copied_ligands.append(name)

    dest_master["receptors"] = dest_receptors
    dest_master["ligands"] = dest_ligands
    # Ensure ligand/protein dirs exist even if only config was copied.
    for sub in ("proteins/raw", "proteins/custom", "ligands"):
        (dest_root / sub).mkdir(parents=True, exist_ok=True)

    if (
        report.copied_proteins
        or report.copied_ligands
        or report.overwritten_proteins
        or report.overwritten_ligands
    ):
        save_master_config(dest_master, station_id=dest_station_id)
        # Keep config.yaml in sync (active-only view).
        from docking_pro.pipeline.config_utils import save_library_config

        save_library_config(dest_master, station_id=dest_station_id)
        logger.info(
            "Transferred assets %s → %s: proteins=%s ligands=%s",
            source_station_id,
            dest_station_id,
            report.copied_proteins + report.overwritten_proteins,
            report.copied_ligands + report.overwritten_ligands,
        )

    return report

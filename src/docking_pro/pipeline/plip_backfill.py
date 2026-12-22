"""Backfill PLIP interaction profiles for docked poses missing from interaction_profile.csv."""

from __future__ import annotations

import glob
from pathlib import Path

import pandas as pd

from docking_pro.licensing.tier_manager import get_limits
from docking_pro.logging_config import get_logger
from docking_pro.paths import rel
from docking_pro.pipeline.analysis import generate_interaction_heatmap, match_plip_rows, run_plip_analysis

logger = get_logger(__name__)


def _load_screening_pairs() -> list[tuple[str, str, str, str]]:
    """Return (target, ligand_id, docked_pdbqt, receptor_pdb) for successful docks."""
    pairs: list[tuple[str, str, str, str]] = []
    pattern = rel("results", "docked_poses", "*", "*_screening_results.csv")
    for csv_path in glob.glob(str(pattern)):
        target_name = Path(csv_path).parent.name
        try:
            df = pd.read_csv(csv_path)
        except Exception:
            continue
        if df.empty or "ligand_name" not in df.columns:
            continue
        for _, row in df.iterrows():
            if not bool(row.get("success", True)):
                continue
            ligand_id = str(row.get("ligand_name", "")).strip()
            docked = str(row.get("docked_pdbqt", "")).strip()
            if not ligand_id or not docked or not Path(docked).is_file():
                continue
            receptor_pdb = str(row.get("receptor_pdb", "")).strip()
            if not receptor_pdb or not Path(receptor_pdb).is_file():
                receptor_pdb = _default_receptor_pdb(target_name)
            if receptor_pdb:
                pairs.append((target_name, ligand_id, docked, receptor_pdb))
    return pairs


def _default_receptor_pdb(target_name: str) -> str:
    """Return this target's protonated receptor, or "" when there isn't one.

    08#3: a loose substring match, and then "the alphabetically first receptor
    in the workspace", profiled the pose against a different protein and wrote
    the result under this target's name with ``PLIP_Status=ok``. Only a file
    named for this target counts, and a miss skips the job instead.
    """
    protonated = rel("proteins", "protonated")
    if not protonated.is_dir():
        return ""
    wanted = target_name.replace("_", "").lower()
    for path in sorted(protonated.glob("*.pdb")):
        stem = path.stem.replace("_", "").lower()
        # Receptor prep appends chain/member suffixes, so allow a prefix of the
        # target's own name but never another target's file.
        if stem == wanted or stem.startswith(wanted):
            return str(path)
    logger.warning(
        "No protonated receptor found for target %s — skipping PLIP backfill for it", target_name
    )
    return ""


def find_missing_plip_jobs() -> list[dict[str, str]]:
    """List docked ligands that have no matching row in interaction_profile.csv."""
    plip_path = rel("results", "interaction_profile.csv")
    plip_df = pd.read_csv(plip_path) if plip_path.is_file() else pd.DataFrame()

    missing: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for target_name, ligand_id, docked, receptor_pdb in _load_screening_pairs():
        key = (target_name, ligand_id)
        if key in seen:
            continue
        seen.add(key)
        if not plip_df.empty and "Ligand" in plip_df.columns:
            match = match_plip_rows(plip_df, ligand_id, target_name)
            if not match.empty and match.iloc[-1].get("PLIP_Status") == "ok":
                continue
        missing.append(
            {
                "target_name": target_name,
                "ligand_id": ligand_id,
                "docked_pdbqt": docked,
                "receptor_pdb": receptor_pdb,
            }
        )
    return missing


def backfill_missing_plip(*, regenerate_heatmap: bool = True) -> list[str]:
    """Run PLIP for docked poses missing from interaction_profile.csv."""
    jobs = find_missing_plip_jobs()
    if not jobs:
        return []

    analyzed: list[str] = []
    for job in jobs:
        result = run_plip_analysis(
            job["receptor_pdb"],
            job["docked_pdbqt"],
            target_display_name=job["target_name"],
            ligand_display_name=job["ligand_id"],
            max_poses=get_limits().plip_max_poses,
        )
        if result and result.get("PLIP_Status") == "ok":
            analyzed.append(job["ligand_id"])
            logger.info("PLIP backfill completed for %s on %s", job["ligand_id"], job["target_name"])
        else:
            logger.warning(
                "PLIP backfill failed for %s on %s",
                job["ligand_id"],
                job["target_name"],
            )

    if regenerate_heatmap and analyzed:
        plip_csv = rel("results", "interaction_profile.csv")
        if plip_csv.is_file():
            generate_interaction_heatmap(plip_csv, include_ligands=None)

    return analyzed

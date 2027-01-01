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


def _load_screening_pairs() -> list[tuple[str, str, str, str, str]]:
    """Return (target, ligand_id, docked_pdbqt, receptor_pdb, run_id) for successful docks.

    11#9: the run id comes from the pose's own screening row
    (``docking_engine`` writes it at ``df_new["run_id"] = run_id``), so a
    backfilled profile row is attributed to the run that produced the pose
    rather than left unattributed. An older screening CSV with no ``run_id``
    column yields ``""`` and behaves as before.
    """
    pairs: list[tuple[str, str, str, str, str]] = []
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
                pose_run_id = str(row.get("run_id", "") or "").strip()
                if pose_run_id.lower() == "nan":
                    pose_run_id = ""
                pairs.append((target_name, ligand_id, docked, receptor_pdb, pose_run_id))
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
    # Not .strip(): the stem side is not stripped either, and stripping only one
    # side made a padded target name stop matching its own file.
    wanted = target_name.lower()
    for path in sorted(protonated.glob("*.pdb")):
        stem = path.stem.lower()
        # Receptor prep appends chain/member suffixes after an underscore
        # (receptor_basename builds f"{target}_{chains}_protonated"), so the
        # underscore is what marks the end of the target's own name. Stripping
        # underscores before comparing destroyed that boundary: target "T1"
        # matched "T10_A_protonated" and was profiled against another protein,
        # and because "0" sorts before "_" it won even when T1's own receptor
        # was on disk. Require the separator, or an exact stem.
        if stem == wanted or stem.startswith(f"{wanted}_"):
            return str(path)
    logger.warning(
        "No protonated receptor found for target %s — skipping PLIP backfill for it", target_name
    )
    return ""


def find_missing_plip_jobs() -> list[dict[str, str]]:
    """List docked ligands that have no matching row in interaction_profile.csv.

    11#9: "has a row" is not enough — the row must describe the run that
    produced the pose. Both CSVs hold at most one row per
    (receptor, ligand): the profile writer drops the pair's older row and
    ``drop_old_rows_sharing_parent`` does the same for screening results. So an
    ``ok`` row left by an earlier run suppressed the backfill for a pose this
    run never profiled, and the post-dock filter then had nothing of its own to
    read. When both run ids are known and differ, the pose counts as missing so
    the row is rewritten for this run.
    """
    plip_path = rel("results", "interaction_profile.csv")
    plip_df = pd.read_csv(plip_path) if plip_path.is_file() else pd.DataFrame()

    missing: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for target_name, ligand_id, docked, receptor_pdb, pose_run_id in _load_screening_pairs():
        key = (target_name, ligand_id)
        if key in seen:
            continue
        seen.add(key)
        if not plip_df.empty and "Ligand" in plip_df.columns:
            match = match_plip_rows(plip_df, ligand_id, target_name)
            if pose_run_id and not match.empty:
                if "run_id" in match.columns:
                    match = match[match["run_id"].astype(str) == str(pose_run_id)]
                else:
                    match = match.iloc[0:0]
            if not match.empty and match.iloc[-1].get("PLIP_Status") == "ok":
                continue
        missing.append(
            {
                "target_name": target_name,
                "ligand_id": ligand_id,
                "docked_pdbqt": docked,
                "receptor_pdb": receptor_pdb,
                "run_id": pose_run_id,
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
            # 11#9: stamp the run that produced the pose. An unattributed row
            # leaves the profile with no run_id column at all, and the
            # post-dock H-bond filter cannot tell such a row from this run's.
            run_id=job.get("run_id") or None,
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

"""Results accumulation policy: additive, replace_run, or fresh."""

from __future__ import annotations

import glob
import shutil
from pathlib import Path
from typing import Any

import pandas as pd

from docking_pro.logging_config import get_logger
from docking_pro.paths import rel
from docking_pro.workflow.cache_manager import archive_previous_results

logger = get_logger(__name__)

RESULTS_POLICIES = ("additive", "replace_run", "fresh")
DEFAULT_RESULTS_POLICY = "additive"


def get_results_policy(config: dict[str, Any]) -> str:
    """Return validated results policy from config."""
    policy = str((config.get("workflow") or {}).get("results_policy", DEFAULT_RESULTS_POLICY)).strip().lower()
    if policy not in RESULTS_POLICIES:
        return DEFAULT_RESULTS_POLICY
    return policy


def apply_results_policy_before_run(
    policy: str,
    ligand_names: list[str],
    target_names: list[str],
) -> str | None:
    """
    Apply pre-run results policy. Returns archive folder name when fresh, else None.
    """
    if policy == "fresh":
        archive_name, archive_dir, manifest = archive_previous_results()
        logger.info("Fresh run policy: archived %s file(s) to %s", len(manifest), archive_dir)
        return archive_name

    if policy == "replace_run":
        _clear_run_scoped_artifacts(ligand_names, target_names)
        logger.info(
            "Replace-run policy: cleared artifacts for %s ligand(s) on %s target(s)",
            len(ligand_names),
            len(target_names),
        )
    return None


def parent_ids_for_ligands(ligand_names: list[str] | set[str]) -> set[str]:
    """Return parent ligand IDs for the given names (tautomer/protomer/stereo-aware)."""
    from docking_pro.export.ligand_provenance import resolve_parent_ligand_id

    return {resolve_parent_ligand_id(name) for name in ligand_names if str(name).strip()}


def drop_old_rows_sharing_parent(
    df_old: pd.DataFrame,
    new_ligand_names: list[str] | set[str] | pd.Series,
    *,
    name_col: str = "ligand_name",
) -> pd.DataFrame:
    """Drop old rows whose parent ID is among the parents of ``new_ligand_names``."""
    from docking_pro.export.ligand_provenance import resolve_parent_ligand_id

    if df_old.empty or name_col not in df_old.columns:
        return df_old
    parents = parent_ids_for_ligands(set(str(n) for n in new_ligand_names))
    if not parents:
        return df_old
    old_parents = df_old[name_col].astype(str).map(resolve_parent_ligand_id)
    return df_old[~old_parents.isin(parents)]


def _is_cleared_pose(
    pose_path: Path, target_name: str, ligand_names: set[str], parent_ids: set[str]
) -> bool:
    """True when ``pose_path`` is the pose of a ligand being cleared (or its enumerant).

    The pose globs below are prefix matches: ``foo_*_docked.pdbqt`` also finds
    ``foo_bar``'s pose, an unrelated ligand that must not be deleted.
    """
    from docking_pro.export.ligand_provenance import resolve_parent_ligand_id

    suffix = f"_{target_name}_docked.pdbqt"
    name = pose_path.name
    if not name.endswith(suffix):
        return False
    ligand = name[: -len(suffix)]
    return ligand in ligand_names or resolve_parent_ligand_id(ligand) in parent_ids


def _clear_run_scoped_artifacts(ligand_names: list[str], target_names: list[str]) -> None:
    """Remove flat results rows and pose files for the current run scope."""
    from docking_pro.export.ligand_provenance import resolve_parent_ligand_id

    ligand_set = set(ligand_names)
    parent_set = parent_ids_for_ligands(ligand_set)
    target_set = set(target_names)

    for target_name in target_set:
        csv_path = rel("results", "docked_poses", target_name, f"{target_name}_screening_results.csv")
        pose_ligand_names = set(ligand_set)
        if csv_path.is_file():
            try:
                df = pd.read_csv(csv_path)
                if not df.empty and "ligand_name" in df.columns:
                    names = df["ligand_name"].astype(str)
                    # Clear siblings sharing a parent (e.g. lig_taut_1 when re-docking lig).
                    clear_mask = names.map(resolve_parent_ligand_id).isin(parent_set)
                    pose_ligand_names |= set(names[clear_mask].tolist())
                    df = df[~clear_mask]
                    if df.empty:
                        csv_path.unlink(missing_ok=True)
                    else:
                        df.to_csv(csv_path, index=False)
            except Exception as exc:
                logger.warning("Could not trim screening CSV %s: %s", csv_path, exc)

        for ligand_name in pose_ligand_names:
            # Names are globbed then unlinked: escape them so '*' / '[' in a
            # name cannot widen the match to other ligands' or targets' poses.
            esc_target = glob.escape(target_name)
            esc_ligand = glob.escape(ligand_name)
            for pattern in (
                rel("results", "docked_poses", esc_target, f"{esc_ligand}_{esc_target}_docked.pdbqt"),
                rel("results", "docked_poses", esc_target, f"{esc_ligand}_*_docked.pdbqt"),
            ):
                for pose_path in glob.glob(str(pattern)):
                    if not _is_cleared_pose(Path(pose_path), target_name, pose_ligand_names, parent_set):
                        continue
                    try:
                        Path(pose_path).unlink(missing_ok=True)
                    except OSError:
                        pass

    plip_path = rel("results", "interaction_profile.csv")
    if plip_path.is_file():
        try:
            plip = pd.read_csv(plip_path)
            if not plip.empty and "Ligand" in plip.columns:
                ligand_parents = plip["Ligand"].astype(str).map(resolve_parent_ligand_id)
                mask = ligand_parents.isin(parent_set)
                if "Receptor" in plip.columns:
                    mask &= plip["Receptor"].astype(str).isin(target_set)
                plip = plip[~mask]
                if plip.empty:
                    plip_path.unlink(missing_ok=True)
                else:
                    plip.to_csv(plip_path, index=False)
        except Exception as exc:
            logger.warning("Could not trim PLIP CSV: %s", exc)

    admet_path = rel("results", "admet_profile.csv")
    if admet_path.is_file():
        try:
            admet = pd.read_csv(admet_path)
            if not admet.empty and "Name" in admet.columns:
                name_parents = admet["Name"].astype(str).map(resolve_parent_ligand_id)
                admet = admet[~name_parents.isin(parent_set)]
                if admet.empty:
                    admet_path.unlink(missing_ok=True)
                else:
                    admet.to_csv(admet_path, index=False)
        except Exception as exc:
            logger.warning("Could not trim ADMET CSV: %s", exc)


def merge_mode_for_policy(policy: str) -> str:
    """Map policy to CSV merge behavior during the run."""
    if policy == "additive":
        return "additive"
    return "replace"


def additive_param_fingerprint_warning(
    df_old: pd.DataFrame,
    *,
    current_fingerprint: str | None,
    target_name: str,
) -> str | None:
    """Return a warning string when additive mode mixes differing run parameter fingerprints."""
    if not current_fingerprint:
        return None
    if "param_fingerprint" not in df_old.columns:
        return (
            f"Additive merge for {target_name}: current run has param fingerprint "
            f"{current_fingerprint} but existing results lack a param_fingerprint column"
        )
    previous = {
        str(value)
        for value in df_old["param_fingerprint"].dropna().astype(str).unique().tolist()
        if str(value).strip()
    }
    if previous and previous != {current_fingerprint}:
        return (
            f"Additive merge for {target_name} mixes parameter fingerprints "
            f"{sorted(previous)} with current {current_fingerprint}"
        )
    return None

"""Covalent tethered docking via AutoDock Vina flexres protocol."""

from __future__ import annotations

import re
import shutil
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd
from vina import Vina

from docking_pro.logging_config import get_logger
from docking_pro.paths import rel
from docking_pro.pipeline.covalent_prep import parse_covalent_residue_token
from docking_pro.pipeline.docking_engine import (
    DEFAULT_DOCK_TIMEOUT_S,
    DockingResult,
    add_run_warning,
    filter_poses_by_energy_range,
    resolve_cpu_count,
)
from docking_pro.workflow.results_policy import (
    additive_param_fingerprint_warning,
    drop_old_rows_sharing_parent,
)

logger = get_logger(__name__)

# Meeko's tethered covalent PDBQT output represents the ligand+reactive-residue
# unit as a Vina flexible-residue block delimited by BEGIN_RES/END_RES markers,
# e.g. "BEGIN_RES CYS A 797". A plain (non-covalent) ligand PDBQT never has
# these markers, so their presence is a cheap, reliable signal that the file
# actually encodes a tethered conjugate rather than an arbitrary/stale PDBQT
# mistakenly passed in as `conjugate_pdbqt`.
_BEGIN_RES_RE = re.compile(r"^BEGIN_RES\s+(\S+)\s+(\S+)\s+(-?\d+)", re.MULTILINE)


def verify_covalent_tether(
    conjugate_pdbqt: str | Path, covalent_residue: str = ""
) -> tuple[bool, str]:
    """Sanity-check that ``conjugate_pdbqt`` actually encodes a covalent tether.

    This is a lightweight, format-level check (not a chemistry re-derivation):
    it confirms the file has Vina flexible-residue BEGIN_RES/END_RES markers
    and, if a ``covalent_residue`` token (``chain:resnum``) is supplied, that
    the tethered residue identity encoded in the file matches it. It does
    *not* re-verify bond geometry or warhead chemistry — that already happens
    at prep time in ``covalent_prep.prepare_covalent_ligand_for_target``. Its
    purpose is to catch a stale/mis-supplied/plain-ligand PDBQT being docked
    and unconditionally labeled ``docking_mode="covalent"`` (P1-008).

    Returns ``(ok, reason)``; ``reason`` is empty when ``ok`` is ``True``.
    """
    path = Path(conjugate_pdbqt)
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError as exc:
        return False, f"could not read conjugate PDBQT {path.name}: {exc}"

    match = _BEGIN_RES_RE.search(text)
    if not match:
        return False, (
            f"{path.name} has no BEGIN_RES/END_RES flexible-residue markers — it does "
            "not look like a Meeko-tethered covalent conjugate PDBQT."
        )

    if covalent_residue:
        try:
            expected_chain, expected_resnum = parse_covalent_residue_token(covalent_residue)
        except ValueError:
            return True, ""
        chain_in_file = match.group(2)
        try:
            resnum_in_file = int(match.group(3))
        except ValueError:
            resnum_in_file = None
        if chain_in_file != expected_chain or resnum_in_file != expected_resnum:
            return False, (
                f"{path.name} tether residue {chain_in_file}:{match.group(3)} does not "
                f"match the requested covalent_residue {covalent_residue!r}."
            )

    return True, ""


def run_covalent_vina_docking(
    receptor_pdbqt: str,
    conjugate_pdbqt: str,
    output_pdbqt: str,
    box_params: dict,
    *,
    ligand_name: str,
    target_name: str,
    exhaustiveness: int = 32,
    seed: int = 42,
    num_modes: int = 20,
    min_rmsd: float = 1.0,
    energy_range: float = 3.0,
    n_cpu: int | None = None,
    warhead: str = "",
    covalent_residue: str = "",
) -> DockingResult:
    """Dock a Meeko-prepared covalent conjugate as the sole flexible layer."""
    logger.info("Covalent docking %s -> %s (%s)", ligand_name, target_name, covalent_residue)
    start_time = time.time()
    result = DockingResult(
        ligand_name=ligand_name,
        target_name=target_name,
        best_affinity=float("inf"),
        docked_pdbqt=output_pdbqt,
        scoring_engine="vina_covalent",
    )

    try:
        tether_ok, tether_reason = verify_covalent_tether(conjugate_pdbqt, covalent_residue)
        if not tether_ok:
            message = (
                f"{ligand_name} on {target_name}: covalent sanity check failed — "
                f"{tether_reason} Refusing to dock and label results as covalent."
            )
            logger.error(message)
            add_run_warning(message)
            result.error = message
            result.success = False
            result.runtime_seconds = time.time() - start_time
            return result

        allocated_cpus = resolve_cpu_count(n_cpu)
        vina = Vina(sf_name="vina", cpu=allocated_cpus, seed=seed, verbosity=0)
        vina.set_receptor(
            rigid_pdbqt_filename=receptor_pdbqt,
            flex_pdbqt_filename=conjugate_pdbqt,
        )
        vina.compute_vina_maps(
            center=[float(x) for x in box_params["center"]],
            box_size=[float(x) for x in box_params["size"]],
            force_even_voxels=True,
        )
        vina.dock(exhaustiveness=exhaustiveness, n_poses=num_modes, min_rmsd=min_rmsd)
        energies = vina.energies(n_poses=num_modes)

        affinities = [float(entry[0]) for entry in energies]
        filtered = filter_poses_by_energy_range(affinities, energy_range)
        n_write = len(filtered) if filtered else num_modes

        Path(output_pdbqt).parent.mkdir(parents=True, exist_ok=True)
        vina.write_poses(output_pdbqt, n_poses=n_write, overwrite=True)

        result.all_affinities = filtered or affinities
        result.best_affinity = result.all_affinities[0] if result.all_affinities else float("inf")
        result.success = bool(affinities)
    except Exception as exc:
        result.error = str(exc)
        result.success = False
        logger.error("Covalent docking failed for %s: %s", ligand_name, exc)

    result.runtime_seconds = time.time() - start_time
    return result


def virtual_screening_covalent(
    conjugate_paths: dict[str, Path],
    receptor_pdbqt: str,
    target_name: str,
    box_params: dict,
    *,
    output_dir: str | Path | None = None,
    exhaustiveness: int = 32,
    num_modes: int = 20,
    min_rmsd: float = 1.0,
    energy_range: float = 3.0,
    n_cpu: int | None = None,
    seed: int = 42,
    merge_mode: str = "additive",
    run_id: str | None = None,
    run_timestamp: str | None = None,
    progress_callback=None,
    ligand_meta: dict[str, dict] | None = None,
    covalent_residue: str = "",
    param_fingerprint: str | None = None,
) -> pd.DataFrame:
    """Dock pre-prepared covalent conjugates against a rigid receptor."""
    out_dir = Path(output_dir) if output_dir else rel("results", "docked_poses", target_name)
    out_dir.mkdir(parents=True, exist_ok=True)
    ligand_meta = ligand_meta or {}

    results: list[dict] = []
    items = list(conjugate_paths.items())
    total = len(items)

    for index, (ligand_name, conjugate_path) in enumerate(items, start=1):
        meta = ligand_meta.get(ligand_name, {})
        output_pdbqt = out_dir / f"{ligand_name}_{target_name}_covalent.pdbqt"
        dock_result = run_covalent_vina_docking(
            receptor_pdbqt=receptor_pdbqt,
            conjugate_pdbqt=str(conjugate_path),
            output_pdbqt=str(output_pdbqt),
            box_params=box_params,
            ligand_name=ligand_name,
            target_name=target_name,
            exhaustiveness=exhaustiveness,
            num_modes=num_modes,
            min_rmsd=min_rmsd,
            energy_range=energy_range,
            n_cpu=n_cpu,
            seed=seed,
            warhead=str(meta.get("warhead", "")),
            covalent_residue=covalent_residue,
        )
        row = asdict(dock_result)
        dock_runtime = float(row.get("runtime_seconds") or 0.0)
        # P1-008: only label a result "covalent" when the tether was verified
        # (see verify_covalent_tether / dock_result.success) *and* Vina actually
        # ran (positive runtime) — a docking that failed the sanity check or
        # raised an exception must not be silently trusted as covalent.
        row["docking_mode"] = "covalent" if (dock_result.success and dock_runtime > 0.0) else "unknown"
        if row["docking_mode"] != "covalent":
            warning = (
                f"{ligand_name} on {target_name} did not complete a verified covalent "
                f"docking run (success={dock_result.success}, runtime={dock_runtime}); "
                "marking docking_mode as unknown"
            )
            logger.warning(warning)
            add_run_warning(warning)
        row["warhead"] = meta.get("warhead", "")
        row["covalent_residue"] = covalent_residue
        row["scoring_engine"] = "vina_covalent"
        if param_fingerprint:
            row["param_fingerprint"] = param_fingerprint
        results.append(row)
        if progress_callback:
            progress_callback(index, total, ligand_name, "success" if dock_result.success else "failed")

    df_new = pd.DataFrame(results).sort_values("best_affinity") if results else pd.DataFrame()
    if run_id and not df_new.empty:
        df_new["run_id"] = run_id
    if run_timestamp and not df_new.empty:
        df_new["run_timestamp"] = run_timestamp

    csv_path = out_dir / f"{target_name}_screening_results.csv"
    if csv_path.exists() and merge_mode == "additive" and not df_new.empty:
        df_old = None
        try:
            df_old = pd.read_csv(csv_path)
        except (pd.errors.EmptyDataError, pd.errors.ParserError, OSError) as exc:
            logger.warning("Could not read %s (%s); preserving as .corrupt", csv_path, exc)
            try:
                shutil.move(str(csv_path), str(csv_path) + ".corrupt")
            except OSError:
                pass

        if df_old is not None and "ligand_name" in df_old.columns:
            warning = additive_param_fingerprint_warning(
                df_old,
                current_fingerprint=param_fingerprint,
                target_name=target_name,
            )
            if warning:
                logger.warning(warning)
                add_run_warning(warning)

            try:
                shutil.copy2(csv_path, str(csv_path) + ".bak")
            except OSError:
                pass
            df_old = drop_old_rows_sharing_parent(df_old, df_new["ligand_name"])
            df_new = pd.concat([df_old, df_new], ignore_index=True)
            if "best_affinity" in df_new.columns:
                df_new = df_new.sort_values("best_affinity")
    if not df_new.empty:
        df_new.to_csv(csv_path, index=False)
    return df_new

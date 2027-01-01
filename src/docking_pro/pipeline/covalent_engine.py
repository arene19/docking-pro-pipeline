"""Covalent tethered docking via AutoDock Vina flexres protocol.

THE PROTOCOL IN THIS MODULE DOES NOT REACH A POSE. ``_dock_covalent_conjugate_impl``
gives Vina the Meeko conjugate as the only flexible layer and no ligand, and
vina==1.2.7 refuses every entry point that could produce a number in that state:
``dock()``, ``optimize()``, ``score()`` and ``randomize()`` all raise "Ligand(s)
was(ere) not initialized", and ``energies()`` returns ``[]``, so the row comes back
``success=False, best_affinity=inf``. Meeko documents this tethered protocol for
AutoDock-GPU with an empty ligand file, which is not an engine this image carries.
Measurements, the other two defects in this path, and the four candidate protocols
are in ``docs/reviews/COVALENT-VINA-PROTOCOL-2027-01-01.md``; which one to adopt is
the owner's decision, so nothing here has been changed to guess at it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd

try:  # pragma: no cover - exercised by whether the import succeeds
    from vina import Vina
except ImportError:  # pragma: no cover
    # vina is a native optional dependency. docking_engine.py, this module's
    # sibling, imports it inside the four functions that use it and inside a
    # try, so the pipeline imports fine without it; this module alone imported
    # it at the top, which made the whole covalent engine — and every test that
    # imports it — unloadable wherever the package is absent.
    #
    # That is not hypothetical: it made the audit's full-suite baseline differ
    # between two checkouts of the same commit. With vina importable the module
    # collects and names its failures individually; without it the suite reports
    # one collection error instead, and the two runs cannot be compared.
    #
    # Kept as a module attribute rather than imported inside the function so
    # that `patch("...covalent_engine.Vina")` keeps working.
    Vina = None  # type: ignore[assignment]

from docking_pro.logging_config import get_logger
from docking_pro.paths import rel
from docking_pro.pipeline.covalent_prep import parse_covalent_residue_token
from docking_pro.pipeline.docking_engine import (
    DEFAULT_DOCK_TIMEOUT_S,
    WORKER_PAYLOAD_PREAMBLE,
    DockingResult,
    _run_python_worker,
    add_run_warning,
    filter_poses_by_energy_range,
    resolve_cpu_count,
)
from docking_pro.workflow.results_policy import (
    additive_param_fingerprint_warning,
    drop_old_rows_sharing_parent,
)

logger = get_logger(__name__)

#: Why a covalent run cannot start at all in this build. Raised by the
#: orchestrator and reported by the dry run, in the same places and the same
#: shape as the two refusals below.
#:
#: Meeko's tethered prep is sound -- it writes a real conjugate whose ROOT is the
#: reactive residue's own CA -- but the protocol needs an engine that will search
#: a flexible residue with no ligand, and vina==1.2.7 refuses every entry point
#: in that state (dock, optimize, score, randomize). AutoDock-GPU, the engine
#: Meeko documents for it, is not in this image. Refusing here is the owner's
#: decision of 2027-01-01: a run that cannot form the bond must not hand a lab a
#: number, and the alternative protocols each change what that number means.
#: docs/reviews/COVALENT-VINA-PROTOCOL-2027-01-01.md has the measurements.
COVALENT_UNAVAILABLE_MESSAGE = (
    "Covalent docking is not available in this build. Its tethered protocol needs a "
    "docking engine that can search a flexible residue with no ligand (AutoDock-GPU), "
    "and this edition ships AutoDock Vina, which refuses that search, so a covalent "
    "run cannot reach a pose. Standard (non-covalent) docking still runs, but it does "
    "not model the covalent bond."
)

def covalent_unavailable_reason(docking_mode: object) -> str:
    """Why this run cannot go ahead as a covalent run, or "" if it is not one.

    One place decides, so the dry run, the orchestrator and both UIs cannot drift
    apart about whether covalent docking runs at all. Matches the orchestrator's
    own normalisation of ``docking_mode``: lower-cased and stripped, so a config
    carrying ``"Covalent "`` is refused rather than quietly run as standard.
    """
    if str(docking_mode or "").strip().lower() != "covalent":
        return ""
    return COVALENT_UNAVAILABLE_MESSAGE


#: Why a Vinardo run cannot be a covalent run. Raised by the orchestrator and
#: reported by the dry run, mirroring GNINA's covalent rejection.
VINARDO_COVALENT_MESSAGE = (
    "Vinardo scoring is not supported for covalent docking — its weights were "
    "fitted on non-covalent complexes. Use Vina for covalent runs."
)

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
        # Compare the chain as written on both sides. The chain is no longer
        # upper-cased on the way to Meeko (07#13), so a mismatch here is a real
        # mismatch rather than the case fold; strip only, since Meeko writes a
        # blank chain as spaces.
        chain_in_file = str(match.group(2) or "").strip()
        expected_chain = str(expected_chain or "").strip()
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
    dock_timeout_s: int | None = None,
) -> DockingResult:
    """Dock a Meeko-prepared covalent conjugate as the sole flexible layer.

    The tether check runs here, so its run warning reaches this run. The Vina
    search itself runs in an isolated worker subprocess, like standard Vina,
    so it can be cancelled and is stopped after ``dock_timeout_s`` seconds
    (07#7). Inside a worker (``_DOCKING_PRO_VINA_WORKER=1``) it runs in-process.
    """
    logger.info("Covalent docking %s -> %s (%s)", ligand_name, target_name, covalent_residue)
    start_time = time.time()
    result = DockingResult(
        ligand_name=ligand_name,
        target_name=target_name,
        best_affinity=float("inf"),
        docked_pdbqt=output_pdbqt,
        scoring_engine="vina_covalent",
    )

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

    payload = {
        "receptor_pdbqt": receptor_pdbqt,
        "conjugate_pdbqt": conjugate_pdbqt,
        "output_pdbqt": output_pdbqt,
        "box_params": box_params,
        "ligand_name": ligand_name,
        "target_name": target_name,
        "exhaustiveness": exhaustiveness,
        "seed": seed,
        "num_modes": num_modes,
        "min_rmsd": min_rmsd,
        "energy_range": energy_range,
        "n_cpu": n_cpu,
    }
    if os.environ.get("_DOCKING_PRO_VINA_WORKER") == "1":
        return _dock_covalent_conjugate_impl(**payload)

    timeout = max(120, int(dock_timeout_s or DEFAULT_DOCK_TIMEOUT_S))
    try:
        proc = _run_python_worker(_COVALENT_WORKER_CODE, json.dumps(payload), timeout)
    except subprocess.TimeoutExpired:
        message = f"Covalent docking timed out after {timeout}s"
        logger.error("%s for %s on %s", message, ligand_name, target_name)
        result.error = message
        result.success = False
        result.runtime_seconds = time.time() - start_time
        return result

    lines = [line for line in (proc.stdout or "").splitlines() if line.strip()]
    if proc.returncode != 0 or not lines:
        detail = (proc.stderr or "").strip() or (proc.stdout or "").strip()
        logger.error(
            "Covalent docking subprocess failed for %s (rc=%s): %s",
            ligand_name,
            proc.returncode,
            detail,
        )
        result.error = detail or "Covalent docking subprocess returned no result"
        result.success = False
        result.runtime_seconds = time.time() - start_time
        return result
    try:
        return DockingResult(**json.loads(lines[-1]))
    except (json.JSONDecodeError, TypeError) as exc:
        logger.error("Invalid covalent docking payload for %s: %s", ligand_name, exc)
        result.error = f"Invalid covalent docking payload: {exc}"
        result.success = False
        result.runtime_seconds = time.time() - start_time
        return result


_COVALENT_WORKER_CODE = (
    WORKER_PAYLOAD_PREAMBLE
    + """
from dataclasses import asdict
from docking_pro.pipeline.covalent_engine import _dock_covalent_conjugate_impl
print(json.dumps(asdict(_dock_covalent_conjugate_impl(**payload))))
"""
)


def _dock_covalent_conjugate_impl(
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
) -> DockingResult:
    """Run the Vina flexres search for one verified conjugate, in this process.

    No ligand is set, which is what the module docstring warns about: real Vina
    refuses the search and this returns ``success=False`` with the refusal as
    ``error``. Kept as it is until the protocol is decided.
    """
    start_time = time.time()
    result = DockingResult(
        ligand_name=ligand_name,
        target_name=target_name,
        best_affinity=float("inf"),
        docked_pdbqt=output_pdbqt,
        scoring_engine="vina_covalent",
    )
    try:
        if Vina is None:
            raise RuntimeError(
                "Covalent docking needs the vina Python package, which is not "
                "installed in this environment."
            )
        allocated_cpus = resolve_cpu_count(n_cpu)
        # Deliberately pinned to Vina. Vinardo's re-fitted weights were derived
        # and validated on non-covalent complexes, and this path scores a
        # receptor-ligand conjugate (the warhead-tethered side chain docks as a
        # flexible receptor part), which is already a different quantity from a
        # non-covalent score. There is no benchmark here for covalent+Vinardo,
        # so the run is refused upstream (VINARDO_COVALENT_MESSAGE) rather than
        # scored with a function nobody has checked on this problem.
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
    dock_timeout: int = DEFAULT_DOCK_TIMEOUT_S,
) -> pd.DataFrame:
    """Dock pre-prepared covalent conjugates against a rigid receptor.

    Checks for a cancel request before each ligand, and stops any one ligand
    after ``dock_timeout`` seconds.
    """
    from docking_pro.pipeline.cancel import check_cancelled

    out_dir = Path(output_dir) if output_dir else rel("results", "docked_poses", target_name)
    out_dir.mkdir(parents=True, exist_ok=True)
    ligand_meta = ligand_meta or {}

    results: list[dict] = []
    items = list(conjugate_paths.items())
    total = len(items)

    for index, (ligand_name, conjugate_path) in enumerate(items, start=1):
        check_cancelled()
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
            dock_timeout_s=dock_timeout,
        )
        row = asdict(dock_result)
        dock_runtime = float(row.get("runtime_seconds") or 0.0)
        # The pose row records the covalent flexres protocol that this function
        # ran, including when the tether check or Vina call failed. success and
        # error still say the pose is not a verified covalent result (P1-008).
        row["docking_mode"] = "covalent"
        row["docking_mode_used"] = "FLEX"
        if not (dock_result.success and dock_runtime > 0.0):
            warning = (
                f"{ligand_name} on {target_name} did not complete a verified covalent "
                f"docking run (success={dock_result.success}, runtime={dock_runtime}). "
                "The pose row still records docking_mode covalent."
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

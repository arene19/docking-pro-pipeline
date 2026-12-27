"""AutoDock Vina docking engine."""

from __future__ import annotations

import gc
import glob
import hashlib
import json
import multiprocessing
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import pandas as pd

from docking_pro.logging_config import get_logger
from docking_pro.paths import rel
from docking_pro.pipeline.pipeline_utils import (
    clean_subprocess_env,
    python_worker_env,
    resolve_cpu_count,
    resolve_screening_concurrency,
    run_external_command,
)
from docking_pro.workflow.cache_fingerprint import file_content_fingerprint
from docking_pro.workflow.results_policy import (
    additive_param_fingerprint_warning,
    drop_old_rows_sharing_parent,
)

logger = get_logger(__name__)

DEFAULT_DOCK_TIMEOUT_S = 900

#: Scoring functions this module can run through the ``vina`` Python API.
#:
#: Both are shipped by the pinned ``vina==1.2.7`` wheel and need no extra
#: binary. ``ad4`` instantiates too but AutoDock4 scoring wants precomputed
#: affinity maps rather than the on-the-fly ``compute_vina_maps`` path used
#: here, so it is deliberately absent.
VINA_SCORING_FUNCTIONS: tuple[str, ...] = ("vina", "vinardo")

DEFAULT_SCORING_FUNCTION = "vina"


def resolve_sf_name(scoring_engine: str | None) -> str:
    """Map a run's ``scoring_engine`` to the ``vina`` API's ``sf_name``.

    Unknown names raise rather than falling back to ``vina``: silently scoring a
    run with a function the user did not ask for is exactly the failure this
    plumbing exists to prevent. ``gnina`` and ``covalent`` runs are dispatched
    to their own engines before reaching any call site here, so they are not
    accepted either.
    """
    engine = str(scoring_engine or DEFAULT_SCORING_FUNCTION).lower().strip()
    if not engine:
        return DEFAULT_SCORING_FUNCTION
    if engine not in VINA_SCORING_FUNCTIONS:
        raise ValueError(
            f"Unsupported scoring function {scoring_engine!r} for the Vina engine; "
            f"expected one of {', '.join(VINA_SCORING_FUNCTIONS)}"
        )
    return engine


#: Preamble every worker spawned through :func:`_run_python_worker` starts with.
#:
#: ``sys.argv[1]`` is the *path* to the payload, never the payload itself.
#: Linux caps a single argv entry at ``MAX_ARG_STRLEN`` (128 KiB) however
#: large the total ``ARG_MAX`` is, and a screening batch's payload carries one
#: job per ligand: at roughly 270 bytes a ligand that ceiling landed near 480
#: ligands, where the spawn died with ``[Errno 7] Argument list too long``
#: after receptor prep and every ligand prep had already been paid for. A path
#: is a few dozen bytes whatever the batch size.
#:
#: Workers share this text so a new one cannot quietly reintroduce the limit by
#: reading ``sys.argv[1]`` as JSON.
WORKER_PAYLOAD_PREAMBLE = """
import json, os, sys
os.environ["_DOCKING_PRO_VINA_WORKER"] = "1"
with open(sys.argv[1], "r", encoding="utf-8") as _payload_file:
    payload = json.load(_payload_file)
"""


def _run_python_worker(worker_code: str, payload_json: str, timeout: int) -> subprocess.CompletedProcess[str]:
    """Run an isolated Python worker subprocess with cooperative cancellation.

    The worker's stdout and stderr are drained while it runs (07#1): a batch
    worker prints one JSON blob for every ligand at the end, which can exceed
    the pipe buffer and would otherwise block the worker until the deadline.

    The payload travels in a temp file whose path is ``argv[1]``, because it
    does not fit in an argv entry past a few hundred ligands — see
    :data:`WORKER_PAYLOAD_PREAMBLE`.

    The parent removes that file, not the worker: a worker that is cancelled,
    killed on timeout or killed outright never reaches its own cleanup, while
    this ``finally`` runs on every one of those paths. Unlinking it while a
    timed-out worker still runs is safe on POSIX — the worker read it at
    startup and its open handle keeps the inode alive.
    """
    from docking_pro.pipeline.cancel import run_cancellable_subprocess

    handle, payload_path = tempfile.mkstemp(prefix="docking_pro_worker_", suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as payload_file:
            payload_file.write(payload_json)
        cmd = [sys.executable, "-c", worker_code, payload_path]
        return run_cancellable_subprocess(cmd, timeout=max(120, int(timeout)), env=python_worker_env())
    finally:
        try:
            os.unlink(payload_path)
        except OSError as exc:  # pragma: no cover - a held handle on Windows
            logger.debug("Could not remove worker payload %s: %s", payload_path, exc)


SCREENING_COLUMNS = [
    "ligand_name",
    "target_name",
    "best_affinity",
    "all_affinities",
    "docked_pdbqt",
    "success",
    "error",
    "runtime_seconds",
    "scoring_engine",
    "docking_mode",
    "docking_mode_used",
]


def empty_screening_dataframe() -> pd.DataFrame:
    """Return an empty screening DataFrame with the canonical column schema."""
    return pd.DataFrame(columns=SCREENING_COLUMNS)


def filter_poses_by_energy_range(affinities: list[float], energy_range: float) -> list[float]:
    """Keep Vina poses within energy_range kcal/mol of the best score."""
    if not affinities or energy_range <= 0:
        return affinities
    best = min(affinities)
    return [score for score in affinities if score <= best + energy_range]


def filter_pose_indices_by_energy_range(affinities: list[float], energy_range: float) -> list[int]:
    """Return zero-based pose indices within energy_range kcal/mol of the best score."""
    if not affinities:
        return []
    if energy_range <= 0:
        return list(range(len(affinities)))
    best = min(affinities)
    indices = [index for index, score in enumerate(affinities) if score <= best + energy_range]
    return indices if indices else [0]


def write_and_trim_vina_poses(
    vina,
    output_pdbqt: str | Path,
    affinities: list[float],
    energy_range: float,
    num_modes: int,
) -> list[float]:
    """Write every Vina model, then keep only poses inside the energy window.

    ``vina.write_poses(..., n_poses=N)`` writes the first N models, not the
    models whose scores survived. Write the full list, then trim by index.
    """
    keep = filter_pose_indices_by_energy_range(affinities, energy_range)
    Path(output_pdbqt).parent.mkdir(parents=True, exist_ok=True)
    n_write = len(affinities) if affinities else num_modes
    vina.write_poses(str(output_pdbqt), n_poses=n_write, overwrite=True)
    if keep and Path(output_pdbqt).is_file():
        trim_pdbqt_models(output_pdbqt, keep)
    return [affinities[i] for i in keep]


def trim_pdbqt_models(pdbqt_path: str | Path, keep_indices: list[int]) -> None:
    """Rewrite a multi-MODEL PDBQT file, keeping only the listed model indices."""
    path = Path(pdbqt_path)
    if not path.is_file() or not keep_indices:
        return
    keep_set = set(keep_indices)
    models: list[list[str]] = []
    current: list[str] = []
    in_model = False
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("MODEL"):
                in_model = True
                current = [line]
                continue
            if line.startswith("ENDMDL"):
                if in_model:
                    current.append(line)
                    models.append(current)
                in_model = False
                current = []
                continue
            if in_model:
                current.append(line)
    if not models:
        return
    selected = [models[i] for i in sorted(keep_set) if 0 <= i < len(models)]
    if not selected:
        selected = [models[0]]
    with open(path, "w", encoding="utf-8") as handle:
        for new_index, model_lines in enumerate(selected, start=1):
            for line in model_lines:
                if line.startswith("MODEL"):
                    handle.write(f"MODEL     {new_index:4d}\n")
                else:
                    handle.write(line)

@dataclass
class DockingResult:
    """Result record for a single ligand docking run."""

    ligand_name: str
    target_name: str
    best_affinity: float
    all_affinities: list[float] = field(default_factory=list)
    docked_pdbqt: str = ""
    success: bool = False
    error: str = ""
    runtime_seconds: float = 0.0
    best_cnn_score: float | None = None
    best_cnn_affinity: float | None = None
    all_cnn_scores: list[float] = field(default_factory=list)
    all_cnn_affinities: list[float] = field(default_factory=list)
    scoring_engine: str = "vina"
    docking_mode: str = "standard"
    docking_mode_used: str = "RIGID"


_run_warnings: list[str] = []


def clear_run_warnings() -> None:
    """Reset pipeline warnings collected during a docking run."""
    _run_warnings.clear()


def add_run_warning(message: str) -> None:
    """Append a user-facing warning for the current docking run."""
    if message and message not in _run_warnings:
        _run_warnings.append(message)


def consume_run_warnings() -> list[str]:
    """Return and clear warnings from the current docking run."""
    warnings = list(_run_warnings)
    _run_warnings.clear()
    return warnings


def _flex_cache_key(receptor_pdb: str, flex_res_list: list[str]) -> str:
    receptor_fp = file_content_fingerprint(receptor_pdb)
    payload = "|".join(sorted(str(item) for item in flex_res_list)) + f"|{receptor_fp}"
    return hashlib.sha256(payload.encode()).hexdigest()[:12]


def _results_to_dataframe(results: list[dict]) -> pd.DataFrame:
    if not results:
        return empty_screening_dataframe()
    df = pd.DataFrame(results)
    for column in SCREENING_COLUMNS:
        if column not in df.columns:
            df[column] = None
    if "best_affinity" in df.columns and not df.empty:
        df = df.sort_values("best_affinity")
    return df


_FLEX_PREP_FAILED_MARKER = "Flexible receptor prep failed"
_VINA_BATCH_STAMP_SLOP_S = 0.05
_VINA_RESULT_RE = re.compile(r"REMARK\s+VINA\s+RESULT:\s*(-?\d+(?:\.\d+)?)")


def _parse_vina_result_affinity(pdbqt_path: Path) -> float | None:
    try:
        text = Path(pdbqt_path).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    matches = [float(match.group(1)) for match in _VINA_RESULT_RE.finditer(text)]
    if matches:
        return min(matches)
    for line in text.splitlines():
        if "REMARK VINA RESULT" in line.upper():
            parts = line.replace(",", " ").split()
            for token in parts:
                try:
                    value = float(token)
                except ValueError:
                    continue
                if value < 1000:
                    return value
    return None


def _prepare_vina_batch_outputs(ligand_jobs: list[dict]) -> float:
    """Unlink leftover pose files and return the batch start stamp.

    Recover accepts a PDBQT only when it has ``REMARK VINA RESULT`` and an
    mtime at or after this stamp. File existence is not Vina success.
    """
    started = time.time()
    for job in ligand_jobs:
        raw = job.get("output_pdbqt") or ""
        if not raw:
            continue
        output = Path(raw)
        if output.is_file():
            try:
                output.unlink()
            except OSError:
                logger.warning("Could not unlink leftover Vina pose %s", output)
    return started


def _pose_belongs_to_current_batch(output: Path, batch_started_at: float | None) -> bool:
    """True when *output* was written after this batch started (mtime stamp)."""
    if batch_started_at is None:
        return True
    try:
        return output.stat().st_mtime >= (batch_started_at - _VINA_BATCH_STAMP_SLOP_S)
    except OSError:
        return False


def _flex_prep_error_from_worker(stderr: str, stdout: str = "") -> str | None:
    """Return the fail-closed flex message if the isolated worker never finished prep."""
    text = f"{stderr or ''}\n{stdout or ''}"
    if _FLEX_PREP_FAILED_MARKER not in text:
        return None
    for line in text.splitlines():
        stripped = line.strip()
        if _FLEX_PREP_FAILED_MARKER in stripped:
            return stripped.removeprefix("ValueError: ").strip() or stripped
    return _FLEX_PREP_FAILED_MARKER


def pose_mode_from_flex(receptor_flex: str | None) -> str:
    """FLEX when this docking used a flexible receptor layer, otherwise RIGID."""
    return "FLEX" if receptor_flex else "RIGID"


def requested_pose_mode(flex_res_list: list | None) -> str:
    """Mode this run will use when flexible residues are part of the job."""
    return "FLEX" if flex_res_list else "RIGID"


def _record_batch_docking_mode(ligand_jobs: list[dict], mode_used: str) -> None:
    """Persist the mode that prep actually produced so crash recovery can read it."""
    if not ligand_jobs:
        return
    raw = ligand_jobs[0].get("output_pdbqt") or ""
    if not raw:
        return
    marker = Path(raw).parent / ".docking_mode_used"
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(mode_used, encoding="utf-8")
    except OSError:
        logger.warning("Could not record docking mode at %s", marker)


def _mode_from_batch_payload(payload: dict) -> tuple[str, str]:
    """Protocol and flex/rigid mode for rows recovered after a batch worker stops."""
    protocol = str(payload.get("docking_mode") or "standard")
    recorded = ""
    jobs = payload.get("ligand_jobs") or []
    if jobs:
        raw = jobs[0].get("output_pdbqt") or ""
        if raw:
            marker = Path(raw).parent / ".docking_mode_used"
            try:
                recorded = marker.read_text(encoding="utf-8").strip().upper()
            except OSError:
                recorded = ""
    if recorded not in {"FLEX", "RIGID"}:
        recorded = str(payload.get("docking_mode_used") or "").strip().upper()
    if recorded not in {"FLEX", "RIGID"}:
        recorded = requested_pose_mode(payload.get("flex_res_list"))
    return protocol, recorded


def _recover_completed_vina_rows(
    ligand_jobs: list[dict],
    target_name: str,
    error: str,
    *,
    batch_started_at: float | None = None,
    energy_range: float = 3.0,
    scoring_engine: str | None = None,
    docking_mode_used: str | None = None,
    docking_mode: str | None = None,
) -> list[dict]:
    """Preserve ligands whose pose files were completed during this batch.

    A leftover ``REMARK VINA RESULT`` from a prior campaign at the reused
    output path is not success when ``batch_started_at`` is set. Recovered
    hits use ``min(affinities)`` after the energy window and copy engine/mode
    from the payload.
    """
    rows: list[dict] = []
    engine = str(scoring_engine or "vina")
    mode = str(docking_mode_used or "RIGID")
    protocol = str(docking_mode or "standard")
    for job in ligand_jobs:
        output = Path(job.get("output_pdbqt") or "")
        affinities: list[float] = []
        if output.is_file() and _pose_belongs_to_current_batch(output, batch_started_at):
            try:
                affinities = [
                    float(match.group(1))
                    for match in _VINA_RESULT_RE.finditer(
                        output.read_text(encoding="utf-8", errors="ignore")
                    )
                ]
            except OSError:
                affinities = []
            if not affinities:
                parsed = _parse_vina_result_affinity(output)
                if parsed is not None:
                    affinities = [parsed]
        if affinities:
            keep = filter_pose_indices_by_energy_range(affinities, energy_range)
            kept = [affinities[i] for i in keep]
            if keep and output.is_file() and len(keep) < len(affinities):
                trim_pdbqt_models(output, keep)
            rows.append(
                {
                    "ligand_name": job["ligand_name"],
                    "target_name": target_name,
                    "best_affinity": min(kept) if kept else float("inf"),
                    "all_affinities": kept,
                    "docked_pdbqt": str(output),
                    "success": True,
                    "error": "",
                    "runtime_seconds": 0.0,
                    "scoring_engine": str(job.get("scoring_engine") or engine),
                    "docking_mode": str(job.get("docking_mode") or protocol),
                    "docking_mode_used": str(job.get("docking_mode_used") or mode),
                }
            )
        else:
            rows.extend(
                _batch_failure_rows(
                    [job],
                    target_name,
                    error,
                    scoring_engine=str(job.get("scoring_engine") or engine),
                    docking_mode=str(job.get("docking_mode") or protocol),
                    docking_mode_used=str(job.get("docking_mode_used") or mode),
                )
            )
    return rows


def _batch_failure_rows(
    ligand_jobs: list[dict],
    target_name: str,
    error: str,
    *,
    scoring_engine: str = "vina",
    docking_mode: str = "standard",
    docking_mode_used: str = "RIGID",
) -> list[dict]:
    return [
        {
            "ligand_name": job["ligand_name"],
            "target_name": target_name,
            "best_affinity": float("inf"),
            "all_affinities": [],
            "docked_pdbqt": job.get("output_pdbqt", ""),
            "success": False,
            "error": error,
            "runtime_seconds": 0.0,
            "scoring_engine": str(job.get("scoring_engine") or scoring_engine),
            "docking_mode": str(job.get("docking_mode") or docking_mode),
            "docking_mode_used": str(job.get("docking_mode_used") or docking_mode_used),
        }
        for job in ligand_jobs
    ]


def prepare_flexible_receptor(
    receptor_pdb: str,
    receptor_pdbqt: str,
    target_name: str,
    flex_res_list: list[str] | None = None,
    *,
    allow_flexible_rigid_fallback: bool = False,
) -> tuple[str, str | None]:
    """Split receptor into rigid and flexible PDBQT layers when needed."""
    if not flex_res_list or not receptor_pdb.endswith(".pdb"):
        return receptor_pdbqt, None

    base_dir = rel("results", "pdbqt_receptors")
    base_dir.mkdir(parents=True, exist_ok=True)

    pdb_name = Path(receptor_pdb).stem
    flex_key = _flex_cache_key(receptor_pdb, flex_res_list)
    rigid_output = base_dir / f"{pdb_name}_{flex_key}_rigid.pdbqt"
    flex_output = base_dir / f"{pdb_name}_{flex_key}_flex.pdbqt"

    if rigid_output.exists() and flex_output.exists():
        return str(rigid_output), str(flex_output)

    logger.info("Building flexible side-chains for %s", target_name)
    # Meeko writes {basename}_rigid.pdbqt / {basename}_flex.pdbqt from -o {basename}.
    # Run it in a fresh directory for this call so files left by an earlier run
    # with a different residue list can never be mistaken for this run's output
    # (07#4), and promote them only if Meeko reported success.
    work_dir = Path(tempfile.mkdtemp(prefix=f".{pdb_name}_{flex_key}_", dir=base_dir))
    try:
        output_basename = work_dir / pdb_name
        cmd = ["mk_prepare_receptor.py", "-i", receptor_pdb, "-o", str(output_basename), "-p"]
        for res in flex_res_list:
            cmd.extend(["-f", str(res)])
        result = run_external_command(
            cmd, env=clean_subprocess_env(), capture_output=True, text=True
        )
        fresh_rigid = Path(f"{output_basename}_rigid.pdbqt")
        fresh_flex = Path(f"{output_basename}_flex.pdbqt")
        omitted_all = fresh_rigid.is_file() and not fresh_flex.is_file()
        if result.returncode == 0:
            _promote_meeko_flex_outputs(output_basename, rigid_output, flex_output)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

    if result.returncode == 0 and rigid_output.exists() and flex_output.exists():
        return str(rigid_output), str(flex_output)

    reason = (
        (result.stderr or "").strip()
        or (result.stdout or "").strip()
        or (
            "every requested flexible residue was omitted (no movable side-chain atoms)"
            if omitted_all
            else ""
        )
        or (f"mk_prepare_receptor.py exited with code {result.returncode}" if result.returncode else "")
        or "unknown error"
    )

    if not allow_flexible_rigid_fallback:
        raise ValueError(
            f"Flexible receptor prep failed for {target_name} ({reason}). "
            "Set workflow.allow_flexible_rigid_fallback: true to fall back to rigid docking."
        )
    logger.warning(
        "Flexible receptor prep failed (%s); falling back to rigid docking",
        reason,
    )
    add_run_warning(
        f"Flexible side-chains were configured for {target_name} but prep failed "
        f"({reason}). Docking used a rigid receptor — scores may be weaker than "
        "flexible validation runs."
    )
    return receptor_pdbqt, None


def _promote_meeko_flex_outputs(
    meeko_basename: Path, rigid_output: Path, flex_output: Path
) -> None:
    """Move this call's Meeko ``*_rigid.pdbqt`` / ``*_flex.pdbqt`` into cache-key names.

    Both files are promoted or neither is, so a half-written pair is never
    cached.
    """
    fresh_rigid = Path(f"{meeko_basename}_rigid.pdbqt")
    fresh_flex = Path(f"{meeko_basename}_flex.pdbqt")
    if not (fresh_rigid.is_file() and fresh_flex.is_file()):
        return
    os.replace(fresh_rigid, rigid_output)
    os.replace(fresh_flex, flex_output)


def _run_vina_docking_impl(
    receptor_pdbqt: str,
    ligand_pdbqt: str,
    output_pdbqt: str,
    box_params: dict,
    exhaustiveness: int = 32,
    seed: int = 42,
    target_name: str = "",
    receptor_pdb: str = "",
    flex_res_list: list[str] | None = None,
    allow_flexible_rigid_fallback: bool = False,
    num_modes: int = 20,
    min_rmsd: float = 1.0,
    energy_range: float = 3.0,
    n_cpu: int | None = None,
    scoring_engine: str = DEFAULT_SCORING_FUNCTION,
) -> DockingResult:
    """Run Vina in the current process (internal helper)."""
    ligand_name = Path(ligand_pdbqt).stem
    target_display = target_name or Path(receptor_pdbqt).stem
    logger.debug("Docking %s -> %s", ligand_name, target_display)
    start_time = time.time()

    sf_name = resolve_sf_name(scoring_engine)
    result = DockingResult(
        ligand_name=ligand_name,
        target_name=target_display,
        best_affinity=float("inf"),
        docked_pdbqt=output_pdbqt,
        scoring_engine=sf_name,
        docking_mode="standard",
        docking_mode_used=requested_pose_mode(flex_res_list),
    )

    try:
        from vina import Vina

        receptor_rigid, receptor_flex = prepare_flexible_receptor(
            receptor_pdb,
            receptor_pdbqt,
            target_name,
            flex_res_list=flex_res_list,
            allow_flexible_rigid_fallback=allow_flexible_rigid_fallback,
        )
        result.docking_mode_used = pose_mode_from_flex(receptor_flex)
        allocated_cpus = resolve_cpu_count(n_cpu)
        vina = Vina(sf_name=sf_name, cpu=allocated_cpus, seed=seed, verbosity=0)

        if receptor_flex and Path(receptor_rigid).exists() and Path(receptor_flex).exists():
            vina.set_receptor(rigid_pdbqt_filename=receptor_rigid, flex_pdbqt_filename=receptor_flex)
        else:
            vina.set_receptor(rigid_pdbqt_filename=receptor_pdbqt)

        vina.set_ligand_from_file(ligand_pdbqt)
        vina.compute_vina_maps(
            center=[float(x) for x in box_params["center"]],
            box_size=[float(x) for x in box_params["size"]],
            force_even_voxels=True,
        )
        vina.dock(exhaustiveness=exhaustiveness, n_poses=num_modes, min_rmsd=min_rmsd)
        energies = vina.energies(n_poses=num_modes)

        affinities = [float(entry[0]) for entry in energies]
        result.all_affinities = write_and_trim_vina_poses(
            vina, output_pdbqt, affinities, energy_range, num_modes
        )
        result.best_affinity = min(result.all_affinities) if result.all_affinities else float("inf")
        result.success = bool(result.all_affinities)
        del vina
        gc.collect()

    except Exception as exc:
        result.error = str(exc)
        result.success = False
        logger.error("Docking failed for %s: %s", ligand_name, exc)

    result.runtime_seconds = time.time() - start_time
    return result


def run_vina_docking(
    receptor_pdbqt: str,
    ligand_pdbqt: str,
    output_pdbqt: str,
    box_params: dict,
    exhaustiveness: int = 32,
    seed: int = 42,
    target_name: str = "",
    receptor_pdb: str = "",
    flex_res_list: list[str] | None = None,
    allow_flexible_rigid_fallback: bool = False,
    num_modes: int = 20,
    min_rmsd: float = 1.0,
    energy_range: float = 3.0,
    n_cpu: int | None = None,
    dock_timeout_s: int | None = None,
    scoring_engine: str = DEFAULT_SCORING_FUNCTION,
) -> DockingResult:
    """Run a single Vina docking job in an isolated subprocess by default."""
    sf_name = resolve_sf_name(scoring_engine)
    if os.environ.get("_DOCKING_PRO_VINA_WORKER") == "1":
        return _run_vina_docking_impl(
            receptor_pdbqt,
            ligand_pdbqt,
            output_pdbqt,
            box_params,
            exhaustiveness=exhaustiveness,
            seed=seed,
            target_name=target_name,
            receptor_pdb=receptor_pdb,
            flex_res_list=flex_res_list,
            allow_flexible_rigid_fallback=allow_flexible_rigid_fallback,
            num_modes=num_modes,
            min_rmsd=min_rmsd,
            energy_range=energy_range,
            n_cpu=n_cpu,
            scoring_engine=sf_name,
        )

    ligand_name = Path(ligand_pdbqt).stem
    target_display = target_name or Path(receptor_pdbqt).stem
    logger.debug("Docking %s -> %s", ligand_name, target_display)
    payload = {
        "receptor_pdbqt": receptor_pdbqt,
        "ligand_pdbqt": ligand_pdbqt,
        "output_pdbqt": output_pdbqt,
        "box_params": box_params,
        "exhaustiveness": exhaustiveness,
        "seed": seed,
        "target_name": target_name,
        "receptor_pdb": receptor_pdb,
        "flex_res_list": flex_res_list,
        "allow_flexible_rigid_fallback": allow_flexible_rigid_fallback,
        "num_modes": num_modes,
        "min_rmsd": min_rmsd,
        "energy_range": energy_range,
        "n_cpu": n_cpu,
        "scoring_engine": sf_name,
    }
    worker_code = WORKER_PAYLOAD_PREAMBLE + """
from dataclasses import asdict
from docking_pro.pipeline.docking_engine import _run_vina_docking_impl
result = _run_vina_docking_impl(**payload)
print(json.dumps(asdict(result)))
"""
    proc = _run_python_worker(
        worker_code,
        json.dumps(payload),
        max(120, int(dock_timeout_s or DEFAULT_DOCK_TIMEOUT_S)),
    )
    requested_mode = requested_pose_mode(flex_res_list)
    if proc.returncode != 0:
        logger.error(
            "Vina subprocess failed for %s (rc=%s): %s",
            ligand_name,
            proc.returncode,
            proc.stderr.strip() or proc.stdout.strip(),
        )
        return DockingResult(
            ligand_name=ligand_name,
            target_name=target_display,
            best_affinity=float("inf"),
            docked_pdbqt=output_pdbqt,
            success=False,
            error=proc.stderr.strip() or "Vina subprocess failed",
            scoring_engine=sf_name,
            docking_mode="standard",
            docking_mode_used=requested_mode,
        )
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if not lines:
        return DockingResult(
            ligand_name=ligand_name,
            target_name=target_display,
            best_affinity=float("inf"),
            docked_pdbqt=output_pdbqt,
            success=False,
            error="Vina subprocess returned no result",
            scoring_engine=sf_name,
            docking_mode="standard",
            docking_mode_used=requested_mode,
        )
    try:
        data = json.loads(lines[-1])
        return DockingResult(**data)
    except (json.JSONDecodeError, TypeError) as exc:
        logger.error("Invalid Vina subprocess payload for %s: %s", ligand_name, exc)
        return DockingResult(
            ligand_name=ligand_name,
            target_name=target_display,
            best_affinity=float("inf"),
            docked_pdbqt=output_pdbqt,
            success=False,
            error=str(exc),
            scoring_engine=sf_name,
            docking_mode="standard",
            docking_mode_used=requested_mode,
        )


def _dock_worker(
    maps_prefix: str,
    ligand_pdbqt: str,
    output_pdbqt: str,
    exhaustiveness: int,
    num_modes: int,
    min_rmsd: float,
    energy_range: float,
    seed: int,
    n_cpu: int,
    queue,
    scoring_engine: str = DEFAULT_SCORING_FUNCTION,
) -> None:
    try:
        from vina import Vina

        vina = Vina(sf_name=resolve_sf_name(scoring_engine), cpu=n_cpu, seed=seed, verbosity=0)
        vina.load_maps(maps_prefix)
        vina.set_ligand_from_file(ligand_pdbqt)
        vina.dock(exhaustiveness=exhaustiveness, n_poses=num_modes, min_rmsd=min_rmsd)
        energies = vina.energies(n_poses=num_modes)
        affinities = [float(entry[0]) for entry in energies]
        kept = write_and_trim_vina_poses(
            vina, output_pdbqt, affinities, energy_range, num_modes
        )
        queue.put({"affinities": kept, "error": ""})
    except Exception as exc:
        queue.put({"affinities": [], "error": repr(exc)})


def _dock_with_timeout(
    maps_prefix: str,
    ligand_pdbqt: str,
    output_pdbqt: str,
    target_name: str,
    exhaustiveness: int,
    num_modes: int,
    min_rmsd: float,
    energy_range: float,
    seed: int,
    n_cpu: int,
    dock_timeout: int,
    scoring_engine: str = DEFAULT_SCORING_FUNCTION,
) -> DockingResult:
    ligand_name = Path(ligand_pdbqt).stem
    logger.debug("Docking %s -> %s", ligand_name, target_name)
    start_time = time.time()
    sf_name = resolve_sf_name(scoring_engine)
    result = DockingResult(
        ligand_name=ligand_name,
        target_name=target_name,
        best_affinity=float("inf"),
        docked_pdbqt=output_pdbqt,
        scoring_engine=sf_name,
    )

    ctx = multiprocessing.get_context("spawn")
    queue = ctx.Queue()
    proc = ctx.Process(
        target=_dock_worker,
        args=(
            maps_prefix,
            ligand_pdbqt,
            output_pdbqt,
            exhaustiveness,
            num_modes,
            min_rmsd,
            energy_range,
            seed,
            n_cpu,
            queue,
            sf_name,
        ),
    )
    proc.start()
    proc.join(dock_timeout)

    if proc.is_alive():
        # Prefer process-group kill when the child has its own session; otherwise
        # terminate → join → kill so a stuck worker cannot orphan forever.
        from docking_pro.pipeline.cancel import _signal_process_tree

        if proc.pid is not None:
            _signal_process_tree(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
        proc.join(timeout=5)
        if proc.is_alive():
            if proc.pid is not None:
                _signal_process_tree(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
            proc.join(timeout=5)
        result.error = f"timeout after {dock_timeout}s"
        logger.warning("%s exceeded %ss timeout", ligand_name, dock_timeout)
    else:
        try:
            payload = queue.get_nowait()
        except Exception:
            payload = {"affinities": [], "error": "no result returned from worker"}
        if payload.get("affinities"):
            result.all_affinities = payload["affinities"]
            result.best_affinity = min(payload["affinities"])
            result.success = True
        else:
            result.error = payload.get("error", "unknown error")
            logger.error("Docking failed for %s: %s", ligand_name, result.error)

    result.runtime_seconds = time.time() - start_time
    return result


def _dock_with_precomputed_maps(
    maps_prefix: str,
    ligand_pdbqt: str,
    output_pdbqt: str,
    target_name: str,
    exhaustiveness: int,
    num_modes: int,
    min_rmsd: float,
    energy_range: float,
    seed: int,
    n_cpu: int,
    scoring_engine: str = DEFAULT_SCORING_FUNCTION,
) -> DockingResult:
    """Dock one ligand against precomputed Vina maps (in-process, worker-only).

    The maps must have been written by the same scoring function: Vina and
    Vinardo weight different terms, so a Vinardo dock against Vina maps is a
    silently wrong number.
    """
    ligand_name = Path(ligand_pdbqt).stem
    logger.debug("Docking %s -> %s (map reuse)", ligand_name, target_name)
    start_time = time.time()
    sf_name = resolve_sf_name(scoring_engine)
    result = DockingResult(
        ligand_name=ligand_name,
        target_name=target_name,
        best_affinity=float("inf"),
        docked_pdbqt=output_pdbqt,
        scoring_engine=sf_name,
    )
    try:
        from vina import Vina

        vina = Vina(sf_name=sf_name, cpu=n_cpu, seed=seed, verbosity=0)
        vina.load_maps(maps_prefix)
        vina.set_ligand_from_file(ligand_pdbqt)
        vina.dock(exhaustiveness=exhaustiveness, n_poses=num_modes, min_rmsd=min_rmsd)
        energies = vina.energies(n_poses=num_modes)
        affinities = [float(entry[0]) for entry in energies]
        result.all_affinities = write_and_trim_vina_poses(
            vina, output_pdbqt, affinities, energy_range, num_modes
        )
        result.best_affinity = min(result.all_affinities) if result.all_affinities else float("inf")
        result.success = bool(result.all_affinities)
        del vina
        gc.collect()
    except Exception as exc:
        result.error = str(exc)
        logger.error("Map-reuse docking failed for %s: %s", ligand_name, exc)
    result.runtime_seconds = time.time() - start_time
    return result


def _run_vina_screening_batch_impl(payload: dict) -> list[dict]:
    """Run an entire Vina screening batch inside one worker process."""
    ligand_jobs: list[dict] = payload["ligand_jobs"]
    if not ligand_jobs:
        return []

    receptor_pdbqt = payload["receptor_pdbqt"]
    target_name = payload["target_name"]
    box_params = payload["box_params"]
    receptor_pdb = payload.get("receptor_pdb", "")
    flex_res_list = payload.get("flex_res_list")
    allow_flexible_rigid_fallback = bool(payload.get("allow_flexible_rigid_fallback", False))
    exhaustiveness = int(payload.get("exhaustiveness", 8))
    num_modes = int(payload.get("num_modes", 9))
    min_rmsd = float(payload.get("min_rmsd", 1.0))
    energy_range = float(payload.get("energy_range", 3.0))
    seed = int(payload.get("seed", 42))
    allocated_cpus = resolve_cpu_count(payload.get("n_cpu"))
    dock_timeout = int(payload.get("dock_timeout") or DEFAULT_DOCK_TIMEOUT_S)
    sf_name = resolve_sf_name(payload.get("scoring_engine"))
    # Maps are scoring-function specific, so the cache prefix carries the
    # function's name: a Vinardo batch must never load Vina maps left by an
    # earlier batch on the same target.
    map_cache_suffix = f"{payload.get('map_cache_suffix', target_name)}_{sf_name}"
    center = [float(x) for x in box_params["center"]]
    box_size = [float(x) for x in box_params["size"]]

    receptor_rigid, receptor_flex = prepare_flexible_receptor(
        receptor_pdb,
        receptor_pdbqt,
        target_name,
        flex_res_list=flex_res_list,
        allow_flexible_rigid_fallback=allow_flexible_rigid_fallback,
    )
    mode_used = pose_mode_from_flex(receptor_flex)
    _record_batch_docking_mode(ligand_jobs, mode_used)

    maps_prefix = None
    fast_path_ok = False
    if not receptor_flex and len(ligand_jobs) > 1:
        try:
            from vina import Vina

            maps_dir = rel("results", "vina_maps", target_name)
            maps_dir.mkdir(parents=True, exist_ok=True)
            maps_prefix = str(maps_dir / map_cache_suffix)
            for stale in glob.glob(maps_prefix + "*.map") + glob.glob(maps_prefix + "*.fld") + glob.glob(
                maps_prefix + "*.xyz"
            ):
                try:
                    os.remove(stale)
                except OSError:
                    pass
            logger.info("Computing reusable %s maps for %s", sf_name, target_name)
            v_setup = Vina(sf_name=sf_name, cpu=allocated_cpus, seed=seed, verbosity=0)
            v_setup.set_receptor(rigid_pdbqt_filename=receptor_rigid)
            v_setup.compute_vina_maps(center=center, box_size=box_size, force_even_voxels=True)
            v_setup.write_maps(maps_prefix)
            del v_setup
            gc.collect()
            fast_path_ok = True
        except Exception as exc:
            logger.warning("Map reuse unavailable (%s); using per-ligand map computation", exc)

    results: list[dict] = []
    # Already inside an isolated Vina worker: dock in-process to avoid Process-per-ligand
    # overhead. Outer `_run_python_worker` timeout covers stuck batches; per-ligand
    # Process spawn (`_dock_with_timeout`) remains available for non-worker callers.
    in_worker = os.environ.get("_DOCKING_PRO_VINA_WORKER") == "1"
    from docking_pro.pipeline.cancel import check_cancelled

    for job in ligand_jobs:
        check_cancelled()
        ligand_name = job["ligand_name"]
        ligand_pdbqt = job["ligand_pdbqt"]
        output_pdbqt = job["output_pdbqt"]
        if fast_path_ok and maps_prefix:
            if in_worker:
                result = _dock_with_precomputed_maps(
                    maps_prefix,
                    ligand_pdbqt,
                    output_pdbqt,
                    target_name,
                    exhaustiveness,
                    num_modes,
                    min_rmsd,
                    energy_range,
                    seed,
                    allocated_cpus,
                    scoring_engine=sf_name,
                )
            else:
                result = _dock_with_timeout(
                    maps_prefix,
                    ligand_pdbqt,
                    output_pdbqt,
                    target_name,
                    exhaustiveness,
                    num_modes,
                    min_rmsd,
                    energy_range,
                    seed,
                    allocated_cpus,
                    dock_timeout,
                    scoring_engine=sf_name,
                )
        else:
            result = run_vina_docking(
                receptor_pdbqt=receptor_pdbqt,
                ligand_pdbqt=ligand_pdbqt,
                output_pdbqt=output_pdbqt,
                box_params=box_params,
                exhaustiveness=exhaustiveness,
                seed=seed,
                target_name=target_name,
                receptor_pdb=receptor_pdb,
                flex_res_list=flex_res_list,
                allow_flexible_rigid_fallback=allow_flexible_rigid_fallback,
                num_modes=num_modes,
                min_rmsd=min_rmsd,
                energy_range=energy_range,
                n_cpu=allocated_cpus,
                dock_timeout_s=dock_timeout,
                scoring_engine=sf_name,
            )
        result.ligand_name = ligand_name
        result.scoring_engine = sf_name
        result.docking_mode = "standard"
        result.docking_mode_used = mode_used
        results.append(asdict(result))
    return results


def _recover_vina_batch_rows(
    payload: dict,
    error: str,
    *,
    batch_started_at: float,
    stderr: str = "",
    stdout: str = "",
) -> list[dict]:
    """Recover this-batch REMARK files, or raise if flex prep never completed."""
    flex_error = _flex_prep_error_from_worker(stderr, stdout)
    if flex_error:
        raise ValueError(flex_error)
    protocol, mode_used = _mode_from_batch_payload(payload)
    return _recover_completed_vina_rows(
        payload.get("ligand_jobs") or [],
        str(payload.get("target_name", "")),
        error,
        batch_started_at=batch_started_at,
        energy_range=float(payload.get("energy_range", 3.0)),
        scoring_engine=payload.get("scoring_engine") or "vina",
        docking_mode=protocol,
        docking_mode_used=mode_used,
    )


def _run_vina_screening_batch(payload: dict, *, dock_timeout: int) -> list[dict]:
    """Execute Vina virtual screening in one isolated subprocess."""
    ligand_jobs = payload.get("ligand_jobs") or []
    batch_started_at = _prepare_vina_batch_outputs(ligand_jobs)

    if os.environ.get("_DOCKING_PRO_VINA_WORKER") == "1":
        return _run_vina_screening_batch_impl(payload)

    worker_code = WORKER_PAYLOAD_PREAMBLE + """
from docking_pro.pipeline.docking_engine import _run_vina_screening_batch_impl
print(json.dumps(_run_vina_screening_batch_impl(payload)))
"""
    ligand_count = max(1, len(ligand_jobs))
    timeout = max(120, int(dock_timeout) * ligand_count)
    try:
        proc = _run_python_worker(worker_code, json.dumps(payload), timeout)
    except subprocess.TimeoutExpired:
        error = f"Vina batch timed out after {timeout}s"
        logger.error("%s for %s", error, payload.get("target_name", ""))
        return _recover_vina_batch_rows(
            payload,
            error,
            batch_started_at=batch_started_at,
        )
    if proc.returncode != 0:
        logger.error(
            "Vina batch subprocess failed for %s (rc=%s): %s",
            payload.get("target_name", ""),
            proc.returncode,
            proc.stderr.strip() or proc.stdout.strip(),
        )
        error = proc.stderr.strip() or proc.stdout.strip() or "Vina batch subprocess failed"
        return _recover_vina_batch_rows(
            payload,
            error,
            batch_started_at=batch_started_at,
            stderr=proc.stderr,
            stdout=proc.stdout,
        )
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if not lines:
        return _recover_vina_batch_rows(
            payload,
            "Vina batch subprocess returned no result",
            batch_started_at=batch_started_at,
            stderr=proc.stderr,
            stdout=proc.stdout,
        )
    try:
        return json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        logger.error("Invalid Vina batch payload for %s: %s", payload.get("target_name"), exc)
        return _recover_vina_batch_rows(
            payload,
            f"Invalid Vina batch payload: {exc}",
            batch_started_at=batch_started_at,
            stderr=proc.stderr,
            stdout=proc.stdout,
        )


def _shard_ligand_jobs(ligand_jobs: list[dict], shards: int) -> list[list[dict]]:
    """Split a batch into ``shards`` round-robin slices.

    Round-robin, not contiguous blocks, because per-chunk throughput tracks the
    mean heavy-atom count of the chunk (r = +0.92 over the tracked runs): a
    contiguous split of a list that arrives in any size-correlated order -- and
    a directory glob often does -- hands one worker every large compound and
    leaves the rest finishing early. Interleaving spreads composition evenly, so
    the workers finish together and the batch is as fast as its average
    compound rather than its heaviest shard.
    """
    count = max(1, min(int(shards), len(ligand_jobs)))
    if count == 1:
        return [list(ligand_jobs)]
    buckets: list[list[dict]] = [[] for _ in range(count)]
    for index, job in enumerate(ligand_jobs):
        buckets[index % count].append(job)
    return [bucket for bucket in buckets if bucket]


def _order_rows_like_jobs(rows: list[dict], ligand_jobs: list[dict]) -> list[dict]:
    """Return ``rows`` in ``ligand_jobs`` order, keeping anything unmatched.

    The shards come back out of order relative to the batch, and the caller's
    ``progress_callback`` loop pairs results with jobs positionally. Matching on
    ``ligand_name`` -- unique within a batch, since each comes from one file
    stem in one directory -- restores that pairing without assuming every job
    produced exactly one row: a recovered partial shard yields fewer.
    """
    by_name: dict[str, list[dict]] = {}
    for row in rows:
        by_name.setdefault(str(row.get("ligand_name", "")), []).append(row)
    ordered: list[dict] = []
    for job in ligand_jobs:
        ordered.extend(by_name.pop(str(job["ligand_name"]), []))
    for leftover in by_name.values():
        ordered.extend(leftover)
    return ordered


def _run_vina_screening_sharded(
    batch_payload: dict,
    *,
    concurrency,
    dock_timeout: int,
) -> list[dict]:
    """Run one screening batch as ``concurrency.workers`` concurrent workers.

    Each shard is a separate ``_run_vina_screening_batch`` call, which means a
    separate worker *process* -- so the concurrency is real rather than
    GIL-bound, and a shard that dies takes only its own compounds with it.

    Each shard also gets its own ``map_cache_suffix``. The receptor maps are
    written under that prefix and stale files matching it are deleted first, so
    two workers sharing one prefix would race: one would delete the maps the
    other was about to read. A single-shard batch keeps the original prefix
    untouched, so nothing changes for a one-worker run.
    """
    ligand_jobs: list[dict] = batch_payload["ligand_jobs"]
    shards = _shard_ligand_jobs(ligand_jobs, concurrency.workers)
    base_suffix = batch_payload.get("map_cache_suffix") or batch_payload["target_name"]

    payloads: list[dict] = []
    for index, shard in enumerate(shards):
        payload = dict(batch_payload)
        payload["ligand_jobs"] = shard
        payload["n_cpu"] = concurrency.threads_per_worker
        if len(shards) > 1:
            payload["map_cache_suffix"] = f"{base_suffix}_w{index}"
        payloads.append(payload)

    if len(payloads) == 1:
        return _run_vina_screening_batch(payloads[0], dock_timeout=dock_timeout)

    logger.info(
        "Screening %s ligand(s) on %s worker(s) x %s thread(s) of %s core(s) [%s]",
        len(ligand_jobs),
        concurrency.workers,
        concurrency.threads_per_worker,
        concurrency.cpu_cores,
        concurrency.source,
    )
    from concurrent.futures import ThreadPoolExecutor

    # Threads, not processes: each one only waits on a worker subprocess, and
    # the parent must stay the single owner of the result CSV it merges into.
    with ThreadPoolExecutor(max_workers=len(payloads)) as pool:
        futures = [
            pool.submit(_run_vina_screening_batch, payload, dock_timeout=dock_timeout)
            for payload in payloads
        ]
        rows: list[dict] = []
        failure: BaseException | None = None
        for future in futures:
            try:
                rows.extend(future.result())
            except BaseException as exc:  # noqa: BLE001 - re-raised below
                # Let every shard finish before surfacing this: the others are
                # already docking, and abandoning them would leave orphaned
                # Vina processes writing into the run directory.
                failure = failure or exc
    if failure is not None:
        raise failure
    return _order_rows_like_jobs(rows, ligand_jobs)


def virtual_screening(
    ligand_pdbqt_dir: str | Path,
    receptor_pdbqt: str,
    target_name: str,
    box_params: dict,
    output_dir: str | Path | None = None,
    exhaustiveness: int = 32,
    receptor_pdb: str = "",
    flex_res_list: list[str] | None = None,
    allow_flexible_rigid_fallback: bool = False,
    needed_ligands: list[str] | None = None,
    num_modes: int = 20,
    min_rmsd: float = 1.0,
    energy_range: float = 3.0,
    n_cpu: int | None = None,
    screening_workers: int | None = None,
    dock_timeout: int = DEFAULT_DOCK_TIMEOUT_S,
    seed: int = 42,
    merge_mode: str = "additive",
    run_id: str | None = None,
    run_timestamp: str | None = None,
    progress_callback=None,
    scoring_engine: str = "vina",
    cnn_scoring: str = "rescore",
    cnn_model: str | None = None,
    docking_mode: str = "standard",
    conjugate_paths: dict[str, Path] | None = None,
    ligand_meta: dict[str, dict] | None = None,
    covalent_residue: str = "",
    param_fingerprint: str | None = None,
) -> pd.DataFrame:
    """Dock a set of ligands against one receptor target."""
    mode = (docking_mode or "standard").lower().strip()
    if mode == "covalent":
        from docking_pro.pipeline.covalent_engine import virtual_screening_covalent

        if not conjugate_paths:
            raise ValueError("Covalent docking requires prepared conjugate PDBQT paths")
        return virtual_screening_covalent(
            conjugate_paths=conjugate_paths,
            receptor_pdbqt=receptor_pdbqt,
            target_name=target_name,
            box_params=box_params,
            output_dir=output_dir,
            exhaustiveness=exhaustiveness,
            num_modes=num_modes,
            min_rmsd=min_rmsd,
            energy_range=energy_range,
            n_cpu=n_cpu,
            seed=seed,
            merge_mode=merge_mode,
            run_id=run_id,
            run_timestamp=run_timestamp,
            progress_callback=progress_callback,
            ligand_meta=ligand_meta,
            covalent_residue=covalent_residue,
            param_fingerprint=param_fingerprint,
            dock_timeout=dock_timeout,
        )

    engine = (scoring_engine or DEFAULT_SCORING_FUNCTION).lower().strip()
    if engine == "gnina":
        from docking_pro.pipeline.gnina_engine import virtual_screening_gnina

        return virtual_screening_gnina(
            ligand_pdbqt_dir=ligand_pdbqt_dir,
            receptor_pdbqt=receptor_pdbqt,
            target_name=target_name,
            box_params=box_params,
            output_dir=output_dir,
            exhaustiveness=exhaustiveness,
            receptor_pdb=receptor_pdb,
            flex_res_list=flex_res_list,
            allow_flexible_rigid_fallback=allow_flexible_rigid_fallback,
            needed_ligands=needed_ligands,
            num_modes=num_modes,
            min_rmsd=min_rmsd,
            energy_range=energy_range,
            n_cpu=n_cpu,
            dock_timeout=dock_timeout,
            seed=seed,
            merge_mode=merge_mode,
            run_id=run_id,
            run_timestamp=run_timestamp,
            progress_callback=progress_callback,
            cnn_scoring=cnn_scoring,
            cnn_model=cnn_model,
            param_fingerprint=param_fingerprint,
        )

    # Raises on anything that is neither vina nor vinardo, before any work.
    engine = resolve_sf_name(engine)

    ligand_dir = Path(ligand_pdbqt_dir)
    out_dir = Path(output_dir) if output_dir else rel("results", "docked_poses", target_name)
    out_dir.mkdir(parents=True, exist_ok=True)

    if needed_ligands:
        ligand_files = []
        for name in needed_ligands:
            path = ligand_dir / f"{name}.pdbqt"
            if path.exists():
                ligand_files.append(path)
            else:
                logger.warning("Expected ligand file missing: %s", path)
    else:
        ligand_files = list(ligand_dir.glob("*.pdbqt"))

    if not ligand_files:
        csv_path = out_dir / f"{target_name}_screening_results.csv"
        empty = empty_screening_dataframe()
        empty.to_csv(csv_path, index=False)
        return empty

    ligand_jobs = [
        {
            "ligand_name": ligand_path.stem,
            "ligand_pdbqt": str(ligand_path),
            "output_pdbqt": str(out_dir / f"{ligand_path.stem}_{target_name}_docked.pdbqt"),
        }
        for ligand_path in ligand_files
    ]
    batch_payload = {
        "ligand_jobs": ligand_jobs,
        "receptor_pdbqt": receptor_pdbqt,
        "target_name": target_name,
        "box_params": box_params,
        "receptor_pdb": receptor_pdb,
        "flex_res_list": flex_res_list,
        "allow_flexible_rigid_fallback": allow_flexible_rigid_fallback,
        "exhaustiveness": exhaustiveness,
        "num_modes": num_modes,
        "min_rmsd": min_rmsd,
        "energy_range": energy_range,
        "seed": seed,
        "n_cpu": n_cpu,
        "dock_timeout": dock_timeout,
        "map_cache_suffix": f"{target_name}_{param_fingerprint[:12]}"
        if param_fingerprint
        else target_name,
        "scoring_engine": engine,
        "docking_mode": "standard",
        "docking_mode_used": requested_pose_mode(flex_res_list),
    }
    # A nested call -- virtual_screening reached from inside a Vina worker --
    # docks in-process, so fanning it out over threads would run Vina's Python
    # bindings concurrently in one interpreter. One worker there, always.
    concurrency = resolve_screening_concurrency(
        screening_workers, n_cpu=n_cpu, job_count=len(ligand_jobs)
    )
    if os.environ.get("_DOCKING_PRO_VINA_WORKER") == "1" and concurrency.workers > 1:
        concurrency = replace(concurrency, workers=1, source="nested-worker")
    batch_results = _run_vina_screening_sharded(
        batch_payload, concurrency=concurrency, dock_timeout=dock_timeout
    )
    results: list[dict] = []
    for entry in batch_results:
        row = dict(entry)
        row.setdefault("docking_mode", batch_payload["docking_mode"])
        if not str(row.get("docking_mode_used") or "").strip():
            row["docking_mode_used"] = batch_payload["docking_mode_used"]
        if not str(row.get("scoring_engine") or "").strip():
            row["scoring_engine"] = batch_payload["scoring_engine"]
        results.append(row)
    total = len(ligand_jobs)
    for index, job in enumerate(ligand_jobs, start=1):
        if progress_callback and index <= len(results):
            entry = results[index - 1]
            progress_callback(
                index,
                total,
                job["ligand_name"],
                "success" if entry.get("success") else "failed",
            )

    df_new = _results_to_dataframe(results)
    if run_id:
        df_new["run_id"] = run_id
    if run_timestamp:
        df_new["run_timestamp"] = run_timestamp
    if param_fingerprint:
        df_new["param_fingerprint"] = param_fingerprint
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

        if df_old is not None and not df_new.empty and "ligand_name" in df_old.columns:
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
            df = pd.concat([df_old, df_new], ignore_index=True)
            if param_fingerprint and "param_fingerprint" in df.columns:
                fps = df["param_fingerprint"].dropna().astype(str)
                if fps.nunique() > 1:
                    df = df[df["param_fingerprint"].astype(str) == str(param_fingerprint)]
            df = df.sort_values("best_affinity")
        else:
            df = df_new
    else:
        df = df_new

    df.to_csv(csv_path, index=False)
    return df

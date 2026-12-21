"""GNINA CLI docking engine with CNN rescoring (Pro tier)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from docking_pro.licensing.tier_manager import get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import rel
from docking_pro.pipeline.docking_engine import (
    DEFAULT_DOCK_TIMEOUT_S,
    DockingResult,
    _pose_belongs_to_current_batch,
    add_run_warning,
    filter_pose_indices_by_energy_range,
    prepare_flexible_receptor,
    trim_pdbqt_models,
)
from docking_pro.pipeline.pipeline_utils import clean_subprocess_env, resolve_cpu_count
from docking_pro.workflow.results_policy import (
    additive_param_fingerprint_warning,
    drop_old_rows_sharing_parent,
)

logger = get_logger(__name__)

CNN_SCORING_MODES = {"none", "rescore", "refinement", "metrorescore", "metrorefine", "all"}


def resolve_cnn_scoring_mode(cnn_scoring: str | None) -> str:
    mode = (cnn_scoring or "rescore").lower().strip()
    if mode not in CNN_SCORING_MODES:
        raise ValueError(
            f"Unknown GNINA cnn_scoring mode {cnn_scoring!r}. "
            f"Valid modes: {', '.join(sorted(CNN_SCORING_MODES))}."
        )
    return mode


CNN_SCORING_UI_LABELS: dict[str, str] = {
    "rescore": "Rescore (recommended) — fast AI reranking of poses",
    "refinement": "Refinement — slower CNN-guided pose optimization",
    "none": "Vina only — classic scoring, no AI",
    "all": "Full AI search — slowest, most thorough",
}
# One pose-table row: the mode number, then the numeric columns. The match is
# bound to a single line (``[ \t]``, never ``\s``) so a row with fewer columns
# than expected cannot run on into the next row (review 07#6).
POSE_ROW_RE = re.compile(
    r"^[ \t]*(\d+)((?:[ \t]+-?\d+(?:\.\d+)?)+)(?:[ \t]+\S.*)?[ \t]*$",
    re.MULTILINE,
)
# mode, affinity, intramol, CNNscore, CNNaffinity: the four numbers after the mode.
_FULL_CNN_ROW_COLUMNS = 4
AFFINITY_RE = re.compile(r"Affinity:\s*(-?\d+(?:\.\d+)?)", re.IGNORECASE)
CNN_SCORE_RE = re.compile(r"CNNscore:\s*(\d+(?:\.\d+)?)", re.IGNORECASE)
CNN_AFFINITY_RE = re.compile(r"CNNaffinity:\s*(-?\d+(?:\.\d+)?)", re.IGNORECASE)
_VINA_REMARK_RE = re.compile(r"REMARK\s+VINA\s+RESULT:\s*(-?\d+(?:\.\d+)?)")
_CNN_SCORE_REMARK_RE = re.compile(r"REMARK\s+CNNscore:?\s+(\d+(?:\.\d+)?)", re.IGNORECASE)
_CNN_AFFINITY_REMARK_RE = re.compile(r"REMARK\s+CNNaffinity:?\s+(-?\d+(?:\.\d+)?)", re.IGNORECASE)
_GPU_DEVICE_ERROR_MARKERS = (
    "cuda",
    "no kernel image",
    "out of memory",
    "cudnn",
    "nvidia",
)


def gnina_binary() -> str | None:
    return shutil.which("gnina")


def is_gnina_gpu_mode() -> bool:
    """True when the app was started with GPU GNINA support (Docker GPU edition)."""
    return os.environ.get("GNINA_GPU", "0") == "1"


# GNINA ships only in the GPU edition. Every GNINA build links NVIDIA CUDA and
# cuDNN, and NVIDIA licenses those libraries only "for use in systems with
# NVIDIA GPUs", so the CPU image carries no GNINA (see
# docs/decisions/GNINA_CPU_AND_ADFR.md).
GNINA_GPU_ONLY_MESSAGE = (
    "GNINA needs the GPU edition of Arene Docking (a computer with an NVIDIA GPU). "
    "This installation is the standard CPU edition: use Vina instead."
)


def is_gnina_available() -> bool:
    """True when GNINA can run here: the GPU edition with the binary installed."""
    return is_gnina_gpu_mode() and gnina_binary() is not None


def require_gnina_available() -> None:
    if not is_gnina_available():
        raise RuntimeError(GNINA_GPU_ONLY_MESSAGE)


def gnina_runtime_flags() -> list[str]:
    return [] if is_gnina_gpu_mode() else ["--no_gpu"]


def looks_like_gnina_gpu_error(text: str) -> bool:
    """True when a GNINA failure looks like a CUDA/device problem, not chemistry."""
    lowered = (text or "").lower()
    return any(marker in lowered for marker in _GPU_DEVICE_ERROR_MARKERS)


def gnina_job_succeeded(
    *,
    pose_exists: bool,
    affinities: list[float] | None,
    best_cnn_score: float | None,
    best_cnn_affinity: float | None,
) -> bool:
    """Pose file plus at least one real score, including a CNN value of 0.0."""
    return bool(pose_exists) and (
        bool(affinities) or best_cnn_score is not None or best_cnn_affinity is not None
    )


def _run_gnina_subprocess(cmd: list[str], dock_timeout: int) -> tuple[int, str]:
    """Run one GNINA CLI invocation. Return (returncode, combined log text).

    Output is drained while GNINA runs, so a verbose log cannot fill the pipe
    and stall a finished dock until the deadline (same defect as 07#1).
    """
    from docking_pro.pipeline.cancel import run_cancellable_subprocess

    try:
        proc = run_cancellable_subprocess(
            cmd, timeout=max(1, int(dock_timeout)), env=clean_subprocess_env()
        )
    except subprocess.TimeoutExpired as exc:
        raise subprocess.TimeoutExpired(
            cmd,
            dock_timeout,
            output=(exc.output or "") + "\n" + (exc.stderr or ""),
        ) from None
    return int(proc.returncode or 0), (proc.stdout or "") + "\n" + (proc.stderr or "")


def _run_gnina_with_optional_cpu_fallback(
    cmd: list[str],
    dock_timeout: int,
) -> tuple[int, str]:
    """Run GNINA; on GPU, retry once with --no_gpu after a device/CUDA error."""
    try:
        returncode, log_text = _run_gnina_subprocess(cmd, dock_timeout)
    except subprocess.TimeoutExpired:
        raise
    except Exception as exc:
        from docking_pro.pipeline.cancel import PipelineCancelledError

        if isinstance(exc, PipelineCancelledError):
            raise
        if not (
            is_gnina_gpu_mode()
            and "--no_gpu" not in cmd
            and looks_like_gnina_gpu_error(str(exc))
        ):
            raise
        add_run_warning("GNINA GPU was unusable; CNN scoring retried on CPU (--no_gpu).")
        return _run_gnina_subprocess([*cmd, "--no_gpu"], dock_timeout)

    if (
        returncode != 0
        and is_gnina_gpu_mode()
        and "--no_gpu" not in cmd
        and looks_like_gnina_gpu_error(log_text)
    ):
        add_run_warning("GNINA GPU was unusable; CNN scoring retried on CPU (--no_gpu).")
        return _run_gnina_subprocess([*cmd, "--no_gpu"], dock_timeout)
    return returncode, log_text


def parse_gnina_log(text: str) -> tuple[list[float], list[float], list[float]]:
    """Parse GNINA stdout/stderr for pose table rows and summary scores."""
    affinities: list[float] = []
    cnn_scores: list[float] = []
    cnn_affinities: list[float] = []

    for match in POSE_ROW_RE.finditer(text):
        columns = match.group(2).split()
        # Affinity is the first number after the mode in every GNINA/Vina table
        # layout. Only a full CNN row carries CNN columns; a shorter row (for
        # example Vina-only scoring) contributes its affinity and nothing else.
        if len(columns) >= _FULL_CNN_ROW_COLUMNS and float(columns[2]) >= 0:
            affinities.append(float(columns[0]))
            cnn_scores.append(float(columns[2]))
            cnn_affinities.append(float(columns[3]))
        elif "." in columns[0]:
            # A real affinity is printed with decimals; this keeps a stray
            # "<int> <int>" log line from being read as a pose.
            affinities.append(float(columns[0]))

    if not affinities:
        aff_match = AFFINITY_RE.search(text)
        if aff_match:
            affinities.append(float(aff_match.group(1)))
        cnn_match = CNN_SCORE_RE.search(text)
        if cnn_match:
            cnn_scores.append(float(cnn_match.group(1)))
        cnn_aff_match = CNN_AFFINITY_RE.search(text)
        if cnn_aff_match:
            cnn_affinities.append(float(cnn_aff_match.group(1)))

    if not affinities:
        affinities = [float(match.group(1)) for match in _VINA_REMARK_RE.finditer(text)]
    if not cnn_scores:
        cnn_scores = [float(match.group(1)) for match in _CNN_SCORE_REMARK_RE.finditer(text)]
    if not cnn_affinities:
        cnn_affinities = [float(match.group(1)) for match in _CNN_AFFINITY_REMARK_RE.finditer(text)]

    return affinities, cnn_scores, cnn_affinities


def _apply_gnina_scores(
    result: DockingResult,
    affinities: list[float],
    cnn_scores: list[float],
    cnn_affinities: list[float],
    energy_range: float,
    output_pdbqt: str,
) -> list[int]:
    """Fill result score fields and optionally trim the pose file. Return keep indices."""
    if affinities:
        keep_indices = filter_pose_indices_by_energy_range(affinities, energy_range)
        result.all_affinities = [affinities[i] for i in keep_indices]
        result.all_cnn_scores = (
            [cnn_scores[i] for i in keep_indices if i < len(cnn_scores)] if cnn_scores else []
        )
        result.all_cnn_affinities = (
            [cnn_affinities[i] for i in keep_indices if i < len(cnn_affinities)]
            if cnn_affinities
            else []
        )
    else:
        keep_indices = []
        result.all_affinities = []
        result.all_cnn_scores = list(cnn_scores)
        result.all_cnn_affinities = list(cnn_affinities)

    if result.all_affinities:
        result.best_affinity = float(result.all_affinities[0])
    if result.all_cnn_scores:
        result.best_cnn_score = float(result.all_cnn_scores[0])
    if result.all_cnn_affinities:
        result.best_cnn_affinity = float(result.all_cnn_affinities[0])

    if keep_indices and Path(output_pdbqt).is_file():
        if affinities and len(keep_indices) < len(affinities):
            trimmed = len(affinities) - len(keep_indices)
            add_run_warning(
                f"GNINA trimmed {trimmed} pose(s) outside the Vina energy window — "
                "CNN scores refer to the surviving top pose."
            )
        trim_pdbqt_models(output_pdbqt, keep_indices)
    return keep_indices


def _recover_gnina_timeout_partial(
    result: DockingResult,
    output_pdbqt: str,
    log_text: str,
    energy_range: float,
    invocation_started: float,
    dock_timeout: int,
) -> None:
    """Keep this-invocation pose+scores after TimeoutExpired as a warned partial."""
    output = Path(output_pdbqt)
    pose_ok = output.is_file() and _pose_belongs_to_current_batch(output, invocation_started)
    if not pose_ok:
        return
    affinities, cnn_scores, cnn_affinities = parse_gnina_log(log_text or "")
    if not affinities and not cnn_scores and not cnn_affinities:
        try:
            affinities, cnn_scores, cnn_affinities = parse_gnina_log(
                output.read_text(encoding="utf-8", errors="ignore")
            )
        except OSError:
            return
    _apply_gnina_scores(
        result, affinities, cnn_scores, cnn_affinities, energy_range, output_pdbqt
    )
    if not gnina_job_succeeded(
        pose_exists=True,
        affinities=result.all_affinities,
        best_cnn_score=result.best_cnn_score,
        best_cnn_affinity=result.best_cnn_affinity,
    ):
        return
    result.success = True
    add_run_warning(
        f"GNINA timed out after {dock_timeout}s; scores were taken from the surviving pose file."
    )


def build_gnina_command(
    *,
    receptor_pdbqt: str,
    ligand_pdbqt: str,
    output_pdbqt: str,
    box_params: dict,
    exhaustiveness: int,
    num_modes: int,
    min_rmsd: float,
    seed: int,
    cnn_scoring: str,
    cnn_model: str | None,
    receptor_flex: str | None,
    n_cpu: int,
) -> list[str]:
    center = box_params["center"]
    size = box_params["size"]
    cmd = [
        gnina_binary() or "gnina",
        "-r",
        receptor_pdbqt,
        "-l",
        ligand_pdbqt,
        "-o",
        output_pdbqt,
        "--center_x",
        str(float(center[0])),
        "--center_y",
        str(float(center[1])),
        "--center_z",
        str(float(center[2])),
        "--size_x",
        str(float(size[0])),
        "--size_y",
        str(float(size[1])),
        "--size_z",
        str(float(size[2])),
        "--exhaustiveness",
        str(int(exhaustiveness)),
        "--num_modes",
        str(int(num_modes)),
        # GNINA 1.3+ renamed Vina's --min_rmsd to --min_rmsd_filter.
        "--min_rmsd_filter",
        str(float(min_rmsd)),
        "--seed",
        str(int(seed)),
        "--cnn_scoring",
        cnn_scoring,
        "--cpu",
        str(int(n_cpu)),
    ]
    cmd.extend(gnina_runtime_flags())
    if receptor_flex and Path(receptor_flex).is_file():
        cmd.extend(["--flex", receptor_flex])
    if cnn_model and cnn_model not in {"", "default"}:
        cmd.extend(["--cnn", cnn_model])
    if str(cnn_scoring).lower().strip() != "none":
        cmd.extend(["--pose_sort_order", "CNNscore"])
    return cmd


def run_gnina_docking(
    receptor_pdbqt: str,
    ligand_pdbqt: str,
    output_pdbqt: str,
    box_params: dict,
    *,
    exhaustiveness: int = 16,
    seed: int = 42,
    target_name: str = "",
    receptor_pdb: str = "",
    flex_res_list: list[str] | None = None,
    allow_flexible_rigid_fallback: bool = False,
    num_modes: int = 9,
    min_rmsd: float = 1.0,
    energy_range: float = 3.0,
    n_cpu: int | None = None,
    cnn_scoring: str = "rescore",
    cnn_model: str | None = None,
    dock_timeout: int = DEFAULT_DOCK_TIMEOUT_S,
) -> DockingResult:
    """Run a single GNINA docking job via CLI subprocess."""
    get_tier_manager().require_pro("GNINA AI rescoring")
    require_gnina_available()

    ligand_name = Path(ligand_pdbqt).stem
    target_display = target_name or Path(receptor_pdbqt).stem
    logger.info("GNINA docking %s -> %s (cnn_scoring=%s)", ligand_name, target_display, cnn_scoring)
    start_time = time.time()

    result = DockingResult(
        ligand_name=ligand_name,
        target_name=target_display,
        best_affinity=float("inf"),
        docked_pdbqt=output_pdbqt,
        scoring_engine="gnina",
        docking_mode="standard",
        docking_mode_used="FLEX" if flex_res_list else "RIGID",
    )

    mode = resolve_cnn_scoring_mode(cnn_scoring)
    invocation_started = time.time()

    try:
        receptor_rigid, receptor_flex = prepare_flexible_receptor(
            receptor_pdb,
            receptor_pdbqt,
            target_name,
            flex_res_list=flex_res_list,
            allow_flexible_rigid_fallback=allow_flexible_rigid_fallback,
        )
        result.docking_mode_used = "FLEX" if receptor_flex else "RIGID"
        allocated_cpus = resolve_cpu_count(n_cpu)
        Path(output_pdbqt).parent.mkdir(parents=True, exist_ok=True)
        leftover = Path(output_pdbqt)
        if leftover.is_file():
            try:
                leftover.unlink()
            except OSError:
                logger.warning("Could not unlink leftover GNINA pose %s", leftover)
        invocation_started = time.time()
        cmd = build_gnina_command(
            receptor_pdbqt=receptor_rigid,
            ligand_pdbqt=ligand_pdbqt,
            output_pdbqt=output_pdbqt,
            box_params=box_params,
            exhaustiveness=exhaustiveness,
            num_modes=num_modes,
            min_rmsd=min_rmsd,
            seed=seed,
            cnn_scoring=mode,
            cnn_model=cnn_model,
            receptor_flex=receptor_flex,
            n_cpu=allocated_cpus,
        )
        returncode, log_text = _run_gnina_with_optional_cpu_fallback(cmd, dock_timeout)

        affinities, cnn_scores, cnn_affinities = parse_gnina_log(log_text)
        _apply_gnina_scores(
            result, affinities, cnn_scores, cnn_affinities, energy_range, output_pdbqt
        )

        has_scores = gnina_job_succeeded(
            pose_exists=True,
            affinities=result.all_affinities,
            best_cnn_score=result.best_cnn_score,
            best_cnn_affinity=result.best_cnn_affinity,
        )
        pose_ok = Path(output_pdbqt).is_file()
        if returncode != 0 and not has_scores:
            raise RuntimeError(log_text.strip() or f"GNINA failed with exit code {returncode}")

        result.success = pose_ok and has_scores
        if returncode != 0 and result.success:
            add_run_warning(
                f"GNINA exited with status {returncode}; scores were taken from the surviving output."
            )
        if not result.success and not result.error:
            result.error = log_text.strip() or "GNINA produced no parseable scores"

    except subprocess.TimeoutExpired as exc:
        result.error = f"timeout after {dock_timeout}s"
        logger.warning("%s GNINA exceeded %ss timeout", ligand_name, dock_timeout)
        leftover_log = ""
        if getattr(exc, "output", None):
            leftover_log = str(exc.output)
        elif getattr(exc, "stderr", None):
            leftover_log = str(exc.stderr)
        _recover_gnina_timeout_partial(
            result,
            output_pdbqt,
            leftover_log,
            energy_range,
            invocation_started,
            dock_timeout,
        )
    except Exception as exc:
        from docking_pro.pipeline.cancel import PipelineCancelledError

        if isinstance(exc, PipelineCancelledError):
            raise
        result.error = str(exc)
        result.success = False
        logger.error("GNINA docking failed for %s: %s", ligand_name, exc)

    result.runtime_seconds = time.time() - start_time
    return result


def virtual_screening_gnina(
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
    dock_timeout: int = DEFAULT_DOCK_TIMEOUT_S,
    seed: int = 42,
    merge_mode: str = "additive",
    run_id: str | None = None,
    run_timestamp: str | None = None,
    progress_callback=None,
    cnn_scoring: str = "rescore",
    cnn_model: str | None = None,
    param_fingerprint: str | None = None,
) -> pd.DataFrame:
    """Dock ligands with GNINA and CNN rescoring."""
    get_tier_manager().require_pro("GNINA AI rescoring")
    require_gnina_available()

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
        from docking_pro.pipeline.docking_engine import empty_screening_dataframe

        empty = empty_screening_dataframe()
        csv_path = out_dir / f"{target_name}_screening_results.csv"
        empty.to_csv(csv_path, index=False)
        return empty

    results: list[dict] = []
    total = len(ligand_files)
    csv_path = out_dir / f"{target_name}_screening_results.csv"
    df_for_return: pd.DataFrame | None = None
    from docking_pro.pipeline.cancel import check_cancelled

    try:
        for index, ligand_path in enumerate(ligand_files, start=1):
            check_cancelled()
            output_pdbqt = out_dir / f"{ligand_path.stem}_{target_name}_docked.pdbqt"
            result = run_gnina_docking(
                receptor_pdbqt=receptor_pdbqt,
                ligand_pdbqt=str(ligand_path),
                output_pdbqt=str(output_pdbqt),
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
                n_cpu=n_cpu,
                cnn_scoring=cnn_scoring,
                cnn_model=cnn_model,
                dock_timeout=dock_timeout,
            )
            results.append(asdict(result))
            _persist_gnina_screening_csv(
                results,
                csv_path,
                merge_mode=merge_mode,
                run_id=run_id,
                run_timestamp=run_timestamp,
                param_fingerprint=param_fingerprint,
                target_name=target_name,
            )
            if progress_callback:
                progress_callback(
                    index, total, ligand_path.stem, "success" if result.success else "failed"
                )
    finally:
        if results:
            df_for_return = _persist_gnina_screening_csv(
                results,
                csv_path,
                merge_mode=merge_mode,
                run_id=run_id,
                run_timestamp=run_timestamp,
                param_fingerprint=param_fingerprint,
                target_name=target_name,
            )
    if df_for_return is None:
        from docking_pro.pipeline.docking_engine import empty_screening_dataframe

        return empty_screening_dataframe()
    return df_for_return


def _persist_gnina_screening_csv(
    results: list[dict],
    csv_path: Path,
    *,
    merge_mode: str,
    run_id: str | None,
    run_timestamp: str | None,
    param_fingerprint: str | None,
    target_name: str,
) -> pd.DataFrame:
    """Write screening rows so an API kill does not drop already-finished ligands."""
    from docking_pro.pipeline.docking_engine import empty_screening_dataframe

    df_new = pd.DataFrame(results)
    if df_new.empty:
        df_new = empty_screening_dataframe()
    elif "best_cnn_affinity" in df_new.columns and df_new["best_cnn_affinity"].notna().any():
        df_new = df_new.sort_values("best_cnn_affinity", ascending=False)
    elif "best_affinity" in df_new.columns:
        df_new = df_new.sort_values("best_affinity")
    if run_id:
        df_new["run_id"] = run_id
    if run_timestamp:
        df_new["run_timestamp"] = run_timestamp
    if param_fingerprint:
        df_new["param_fingerprint"] = param_fingerprint

    if csv_path.exists() and merge_mode == "additive":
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
            if (
                param_fingerprint
                and "param_fingerprint" in df.columns
                and df["param_fingerprint"].dropna().astype(str).nunique() > 1
            ):
                df_for_return = df_new
            else:
                if "best_cnn_affinity" in df.columns and df["best_cnn_affinity"].notna().any():
                    df = df.sort_values("best_cnn_affinity", ascending=False)
                elif "best_affinity" in df.columns:
                    df = df.sort_values("best_affinity")
                df_for_return = df
        else:
            df = df_new
            df_for_return = df_new
    else:
        df = df_new
        df_for_return = df_new

    df.to_csv(csv_path, index=False)
    return df_for_return

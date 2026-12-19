"""Enterprise cloud offloading (Slurm and AWS Batch)."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import textwrap
import time
import uuid
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from docking_pro.cloud.aws_batch import poll_aws_batch_job, submit_aws_batch_job
from docking_pro.licensing.tier_manager import get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import active_station_context, get_active_station, get_project_root, rel

logger = get_logger(__name__)

SLURM_JOB_RE = re.compile(r"Submitted batch job (\d+)")


def _cloud_jobs_dir() -> Path:
    path = rel("results", "cloud_jobs")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _batch_workspace(config: dict[str, Any], ligands: dict[str, str], *, backend: str) -> tuple[Path, str]:
    """Create this submission's own input directory.

    10#10: the id was ``batch_<unix seconds>_<ligand count>_<backend>``, so two
    submissions with the same backend and ligand count in the same second — a
    double-click, two API clients, or two stations sharing
    ``DOCKING_PRO_CLOUD_OUT`` — shared a job directory, an S3 prefix and a
    metadata file. One job then ran on the other's inputs, and the first job's
    ``aws_job_id``/``slurm_id`` was overwritten, dropping it out of tracking
    entirely. The random suffix makes the id unique, and the directory is
    created exclusively so a collision fails loudly instead of merging.
    """
    out_root = Path(os.environ.get("DOCKING_PRO_CLOUD_OUT", str(rel("results", "cloud_batch"))))
    out_root.mkdir(parents=True, exist_ok=True)
    for _attempt in range(5):
        job_id = f"batch_{int(time.time())}_{len(ligands)}_{backend}_{uuid.uuid4().hex[:8]}"
        job_dir = out_root / job_id
        try:
            job_dir.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            continue
        return job_dir, job_id
    raise RuntimeError("Could not allocate a unique cloud batch directory")


def _write_batch_inputs(
    job_dir: Path,
    config: dict[str, Any],
    ligands: dict[str, str],
    *,
    receptor_name: str,
    receptor_info: dict[str, Any],
) -> tuple[Path, Path]:
    ligands_csv = job_dir / "ligands.csv"
    pd.DataFrame([{"ligand_id": name, "smiles": smiles} for name, smiles in ligands.items()]).to_csv(
        ligands_csv, index=False
    )
    batch_config = {
        "project_name": config.get("project_name", "Arene Docking Batch"),
        "docking_params": config.get("docking_params", {}),
        "workflow": config.get("workflow", {}),
        "receptor_name": receptor_name,
        "receptor_info": receptor_info,
    }
    config_yaml = job_dir / "batch_config.yaml"
    config_yaml.write_text(yaml.safe_dump(batch_config, default_flow_style=False, sort_keys=False), encoding="utf-8")
    return ligands_csv, config_yaml


def _slurm_script(
    job_dir: Path,
    config_yaml: Path,
    ligands_csv: Path,
    *,
    project_root: Path,
    station_id: str | None,
    receptor_name: str,
    ligand_count: int,
    project_name: str,
    enable_plip: bool = False,
) -> str:
    work_dir = job_dir.resolve()
    root_dir = project_root.resolve()
    config_abs = config_yaml.resolve()
    ligands_abs = ligands_csv.resolve()
    quoted_project_name = shlex.quote(project_name)
    quoted_receptor_name = shlex.quote(receptor_name)
    plip_flag = "" if enable_plip else " --no-plip"
    station_lines = ""
    if station_id:
        station_lines = f'export DOCKING_PRO_STATION={shlex.quote(station_id)}\n'
    script = textwrap.dedent(
        f"""\
        #!/bin/bash
        #SBATCH --job-name=docking_pro_batch
        #SBATCH --output={work_dir}/docking_pro_%j.out
        #SBATCH --error={work_dir}/docking_pro_%j.err
        #SBATCH --time=24:00:00
        #SBATCH --cpus-per-task=8
        #SBATCH --mem=16G

        set -euo pipefail
        export DOCKING_PRO_ROOT={shlex.quote(str(root_dir))}
        {station_lines}cd {shlex.quote(str(root_dir))}
        echo "Arene Docking Enterprise batch — "{quoted_project_name}
        echo "Receptor: "{quoted_receptor_name}" · Ligands: {ligand_count}"

        python -m docking_pro.batch.queue_runner \\
            --config {shlex.quote(str(config_abs))} \\
            --ligands-csv {shlex.quote(str(ligands_abs))} \\
            --receptor-name {shlex.quote(receptor_name)}{plip_flag}
        """
    )
    return script


def sync_cloud_batch_results(
    receptor_name: str,
    *,
    job_dir: Path | str | None = None,
) -> Path | None:
    """Copy batch_results.csv and screening outputs into the active station results/.

    N-015: never short-circuit on a stale station-level ``batch_results.csv``.
    When ``job_dir`` is provided, always sync from that job; only return an
    existing CSV without syncing when no ``job_dir`` is given.
    """
    results_dir = rel("results")
    results_dir.mkdir(parents=True, exist_ok=True)
    batch_csv = results_dir / "batch_results.csv"

    if not job_dir:
        return batch_csv if batch_csv.is_file() else None

    source_root = Path(job_dir)
    source_csv = source_root / "batch_results.csv"
    if source_csv.is_file():
        shutil.copy2(source_csv, batch_csv)

    source_poses = source_root / "docked_poses" / receptor_name
    if source_poses.is_dir():
        dest_poses = results_dir / "docked_poses" / receptor_name
        dest_poses.mkdir(parents=True, exist_ok=True)
        for path in source_poses.iterdir():
            if path.is_file():
                shutil.copy2(path, dest_poses / path.name)

    screening_name = f"{receptor_name}_screening_results.csv"
    source_screening = source_root / screening_name
    if source_screening.is_file():
        dest_poses = results_dir / "docked_poses" / receptor_name
        dest_poses.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_screening, dest_poses / screening_name)

    return batch_csv if batch_csv.is_file() else None


def submit_batch(
    config: dict[str, Any],
    ligands: dict[str, str],
    *,
    backend: str = "slurm",
    receptor_name: str = "",
    receptor_info: dict[str, Any] | None = None,
    enable_plip: bool = False,
) -> dict[str, str]:
    """Package a batch job for remote execution. Returns submission metadata."""
    get_tier_manager().require_enterprise("Cloud batch offloading")

    station_id = get_active_station() or ""
    backend = backend or os.environ.get("DOCKING_PRO_CLOUD_BACKEND", "slurm")
    if backend == "aws":
        if not receptor_name:
            raise ValueError("receptor_name is required for AWS Batch submission")
        job_dir, job_id = _batch_workspace(config, ligands, backend=backend)
        _write_batch_inputs(
            job_dir,
            config,
            ligands,
            receptor_name=receptor_name,
            receptor_info=receptor_info or {},
        )
        metadata: dict[str, str] = {
            "job_id": job_id,
            "backend": backend,
            "receptor_name": receptor_name,
            "ligand_count": str(len(ligands)),
            "job_dir": str(job_dir),
            "station_id": station_id,
        }
        try:
            aws_result = submit_aws_batch_job(
                job_dir,
                job_id,
                receptor_name=receptor_name,
                ligand_count=len(ligands),
                station_id=station_id or None,
                enable_plip=enable_plip,
            )
            metadata.update(aws_result)
        except Exception as exc:
            metadata["status"] = "submitted_stub"
            metadata["message"] = (
                f"AWS Batch submission unavailable: {exc}. "
                "Set DOCKING_PRO_AWS_S3_BUCKET, DOCKING_PRO_AWS_BATCH_QUEUE, "
                "and DOCKING_PRO_AWS_BATCH_JOB_DEFINITION."
            )
            logger.warning("AWS Batch stub for %s: %s", job_id, exc)
        metadata_path = _cloud_jobs_dir() / f"{job_id}.json"
        metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        metadata["metadata_path"] = str(metadata_path)
        return metadata
    if backend != "slurm":
        raise ValueError(f"Unsupported cloud backend: {backend}")

    if not receptor_name:
        raise ValueError("receptor_name is required for Slurm batch submission")

    job_dir, job_id = _batch_workspace(config, ligands, backend=backend)
    ligands_csv, config_yaml = _write_batch_inputs(
        job_dir,
        config,
        ligands,
        receptor_name=receptor_name,
        receptor_info=receptor_info or {},
    )
    script_path = job_dir / f"{job_id}.sbatch"
    script_path.write_text(
        _slurm_script(
            job_dir,
            config_yaml,
            ligands_csv,
            project_root=get_project_root(),
            station_id=station_id or None,
            receptor_name=receptor_name,
            ligand_count=len(ligands),
            project_name=str(config.get("project_name", "Arene Docking Batch")),
            enable_plip=enable_plip,
        ),
        encoding="utf-8",
    )

    metadata: dict[str, str] = {
        "job_id": job_id,
        "backend": backend,
        "script_path": str(script_path),
        "ligands_csv": str(ligands_csv),
        "config_path": str(config_yaml),
        "receptor_name": receptor_name,
        "ligand_count": str(len(ligands)),
        "job_dir": str(job_dir),
        "station_id": station_id,
    }

    sbatch = shutil.which("sbatch")
    if sbatch:
        result = subprocess.run([sbatch, str(script_path)], capture_output=True, text=True, check=False)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "sbatch failed")
        match = SLURM_JOB_RE.search(result.stdout)
        slurm_id = match.group(1) if match else ""
        metadata["slurm_id"] = slurm_id
        metadata["status"] = "submitted"
        metadata["message"] = f"Slurm job submitted (ID {slurm_id})." if slurm_id else "Slurm job submitted."
        logger.info("Submitted Slurm batch %s as job %s", job_id, slurm_id)
    else:
        metadata["status"] = "submitted_stub"
        metadata["message"] = "Slurm not available in this environment. Script written to: " + str(script_path)

    metadata_path = _cloud_jobs_dir() / f"{job_id}.json"
    metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    metadata["metadata_path"] = str(metadata_path)
    return metadata


def load_cloud_job(job_id: str) -> dict[str, Any] | None:
    path = _cloud_jobs_dir() / f"{job_id}.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _station_context(station_id: str | None):
    if station_id:
        return active_station_context(station_id)
    return nullcontext()


def poll_slurm_job(
    slurm_id: str,
    *,
    station_id: str | None = None,
    receptor_name: str | None = None,
    job_dir: str | Path | None = None,
) -> dict[str, str]:
    """Poll Slurm job state via squeue/sacct when available."""
    if not slurm_id:
        return {"status": "failed", "message": "Missing Slurm job ID"}

    squeue = shutil.which("squeue")
    if squeue:
        result = subprocess.run(
            [squeue, "-h", "-j", slurm_id, "-o", "%T"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            state = result.stdout.strip().splitlines()[0].strip().upper()
            if state in {"PENDING", "RUNNING", "CONFIGURING", "COMPLETING"}:
                return {"status": "running", "slurm_state": state}
            if state in {"COMPLETED"}:
                with _station_context(station_id):
                    synced = sync_cloud_batch_results(
                        receptor_name or "",
                        job_dir=job_dir,
                    )
                    if synced is not None:
                        return {
                            "status": "completed",
                            "slurm_state": state,
                            "results_path": str(synced),
                        }
                return {"status": "completed", "slurm_state": state}
            return {"status": "failed", "slurm_state": state}

    sacct = shutil.which("sacct")
    if sacct:
        result = subprocess.run(
            [sacct, "-j", slurm_id, "-n", "-X", "-o", "State"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            state = result.stdout.strip().splitlines()[0].strip().upper()
            if state.startswith("COMPLETED"):
                with _station_context(station_id):
                    synced = sync_cloud_batch_results(
                        receptor_name or "",
                        job_dir=job_dir,
                    )
                    if synced is not None:
                        return {
                            "status": "completed",
                            "slurm_state": state,
                            "results_path": str(synced),
                        }
                return {"status": "completed", "slurm_state": state}
            if state.startswith("RUNNING") or state.startswith("PENDING"):
                return {"status": "running", "slurm_state": state}
            return {"status": "failed", "slurm_state": state}

    return {"status": "unknown", "message": "Could not poll Slurm (squeue/sacct unavailable)"}


_TERMINAL_CLOUD_STATUSES = frozenset({"completed", "completed_with_errors", "failed", "cancelled"})


def _stored_terminal_status(submission: dict[str, Any]) -> dict[str, str] | None:
    """Return a finished job's recorded status, or None if it is still live.

    10#6: polling re-runs the result sync, which ``copy2``s that job's
    ``batch_results.csv`` and poses over the station's ``results/``. Polling a
    job that has already finished therefore overwrote newer local results with
    an old cloud run's — silently, and for every completed record each time
    "refresh all" ran. A finished job's status is already known, so it is
    reported from the record instead of being polled again.
    """
    current = str(submission.get("status") or "").strip().lower()
    if current not in _TERMINAL_CLOUD_STATUSES:
        return None
    stored: dict[str, str] = {"status": current}
    for field in ("results_path", "slurm_state", "aws_state", "message"):
        value = submission.get(field)
        if value:
            stored[field] = str(value)
    return stored


def poll_cloud_job(submission: dict[str, Any]) -> dict[str, str]:
    """Poll a cloud batch submission by backend type."""
    if str(submission.get("status") or "") == "submitted_stub":
        message = str(submission.get("message") or "Cloud batch submission failed.")
        return {"status": "failed", "message": message}
    finished = _stored_terminal_status(submission)
    if finished is not None:
        return finished
    station_id = str(submission.get("station_id", "") or "") or None
    receptor_name = str(submission.get("receptor_name", "") or "") or None
    job_dir = submission.get("job_dir")
    backend = str(submission.get("backend", "slurm")).lower()
    if backend == "aws":
        return poll_aws_batch_job(
            str(submission.get("aws_job_id", "")),
            s3_prefix=str(submission.get("s3_prefix", "") or "") or None,
            station_id=station_id,
            receptor_name=receptor_name,
            job_dir=job_dir,
        )
    return poll_slurm_job(
        str(submission.get("slurm_id", "")),
        station_id=station_id,
        receptor_name=receptor_name,
        job_dir=job_dir,
    )


def refresh_all_cloud_jobs() -> int:
    """Poll every persisted cloud job across stations and merge status into metadata."""
    from docking_pro.workspace.manager import list_stations

    refreshed = 0
    for station in list_stations():
        station_id = station["id"]
        with active_station_context(station_id):
            jobs_dir = rel("results", "cloud_jobs")
            if not jobs_dir.is_dir():
                continue
            for path in sorted(jobs_dir.glob("*.json")):
                try:
                    record = json.loads(path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    continue
                job_id = str(record.get("job_id", "") or path.stem)
                if not job_id:
                    continue
                if not record.get("station_id"):
                    record["station_id"] = station_id
                if _stored_terminal_status(record) is not None:
                    # 10#6: nothing to learn, and polling would re-sync this
                    # job's results over the station's current ones.
                    continue
                status = poll_cloud_job(record)
                update_cloud_job_status(job_id, status)
                refreshed += 1
    return refreshed


def update_cloud_job_status(job_id: str, status: dict[str, str]) -> None:
    """Merge poll status into persisted cloud job metadata."""
    record = load_cloud_job(job_id)
    if not record:
        return
    record["poll_status"] = status
    polled = str(status.get("status") or "").strip()
    if polled:
        record["status"] = polled
    record["last_polled_at"] = time.time()
    path = _cloud_jobs_dir() / f"{job_id}.json"
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")

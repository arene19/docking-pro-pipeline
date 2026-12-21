"""AWS Batch submission and polling for Enterprise cloud docking."""

from __future__ import annotations

import os
import shutil
import tempfile
from contextlib import nullcontext
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from docking_pro.logging_config import get_logger
from docking_pro.paths import active_station_context, rel

logger = get_logger(__name__)


def aws_batch_configured() -> bool:
    """Return True when required AWS Batch environment variables are set."""
    return bool(
        os.environ.get("DOCKING_PRO_AWS_BATCH_QUEUE")
        and os.environ.get("DOCKING_PRO_AWS_BATCH_JOB_DEFINITION")
        and os.environ.get("DOCKING_PRO_AWS_S3_BUCKET")
    )


def _batch_client():
    import boto3

    region = os.environ.get("AWS_DEFAULT_REGION") or os.environ.get("AWS_REGION") or "us-east-1"
    return boto3.client("batch", region_name=region)


def _s3_client():
    import boto3

    region = os.environ.get("AWS_DEFAULT_REGION") or os.environ.get("AWS_REGION") or "us-east-1"
    return boto3.client("s3", region_name=region)


_TIER_ENV_VARS = (
    "DOCKING_PRO_TIER",
    "DOCKING_PRO_LICENSE_KEY",
    "DOCKING_PRO_DEPLOY",
    "DOCKING_PRO_USE_PREBUILT",
    "DOCKING_PRO_FORCE_DOWNGRADE",
)


def _tier_environment_overrides() -> list[dict[str, str]]:
    """Forward the submitter's tier/license env vars to the Batch container.

    Without this, an AWS Batch worker resolves its own tier purely from
    whatever environment the job definition/AMI happens to have baked in,
    which can silently diverge from the tier the submitting user actually
    has (e.g. a GNINA/covalent job submitted under a licensed Enterprise
    session could silently re-run as Academic on the worker, producing a
    degraded result with no warning). Only variables actually set in the
    submitting process are forwarded, so unset vars don't blank out
    whatever defaults are baked into the job definition.
    """
    overrides: list[dict[str, str]] = []
    for name in _TIER_ENV_VARS:
        value = os.environ.get(name, "").strip()
        if value:
            overrides.append({"name": name, "value": value})
    return overrides


def upload_batch_inputs_to_s3(job_dir: Path, job_id: str) -> str:
    """Upload batch input files to S3 and return the s3:// URI prefix."""
    bucket = os.environ["DOCKING_PRO_AWS_S3_BUCKET"]
    prefix_root = os.environ.get("DOCKING_PRO_AWS_S3_PREFIX", "docking-pro/batch").strip("/")
    s3_prefix = f"{prefix_root}/{job_id}"
    s3 = _s3_client()
    for path in sorted(job_dir.iterdir()):
        if path.is_file():
            key = f"{s3_prefix}/{path.name}"
            s3.upload_file(str(path), bucket, key)
            logger.info("Uploaded batch input s3://%s/%s", bucket, key)
    return f"s3://{bucket}/{s3_prefix}/"


def submit_aws_batch_job(
    job_dir: Path,
    job_id: str,
    *,
    receptor_name: str,
    ligand_count: int,
    station_id: str | None = None,
    enable_plip: bool = False,
) -> dict[str, str]:
    """Submit an AWS Batch job that runs queue_runner against S3-staged inputs."""
    if not aws_batch_configured():
        raise RuntimeError(
            "AWS Batch is not configured. Set DOCKING_PRO_AWS_S3_BUCKET, "
            "DOCKING_PRO_AWS_BATCH_QUEUE, and DOCKING_PRO_AWS_BATCH_JOB_DEFINITION."
        )

    s3_prefix = upload_batch_inputs_to_s3(job_dir, job_id)
    queue = os.environ["DOCKING_PRO_AWS_BATCH_QUEUE"]
    job_definition = os.environ["DOCKING_PRO_AWS_BATCH_JOB_DEFINITION"]
    batch = _batch_client()
    response = batch.submit_job(
        jobName=job_id[:128],
        jobQueue=queue,
        jobDefinition=job_definition,
        containerOverrides={
            "command": [
                "python",
                "-m",
                "docking_pro.batch.queue_runner",
                "--s3-input-prefix",
                s3_prefix,
                "--receptor-name",
                receptor_name,
                *([] if enable_plip else ["--no-plip"]),
            ],
            "environment": [
                {"name": "DOCKING_PRO_BATCH_S3_PREFIX", "value": s3_prefix},
                {"name": "DOCKING_PRO_AWS_S3_BUCKET", "value": os.environ["DOCKING_PRO_AWS_S3_BUCKET"]},
                *(
                    [{"name": "DOCKING_PRO_STATION", "value": station_id}]
                    if station_id
                    else []
                ),
                *_tier_environment_overrides(),
            ],
        },
        parameters={
            "job_id": job_id,
            "receptor_name": receptor_name,
            "ligand_count": str(ligand_count),
        },
    )
    aws_job_id = response["jobId"]
    logger.info("Submitted AWS Batch job %s as %s", job_id, aws_job_id)
    return {
        "aws_job_id": aws_job_id,
        "s3_prefix": s3_prefix,
        "status": "submitted",
        "message": f"AWS Batch job submitted (ID {aws_job_id}).",
    }


def _station_context(station_id: str | None):
    if station_id:
        return active_station_context(station_id)
    return nullcontext()


def _cleanup_s3_input_prefix(s3_prefix: str) -> None:
    """Delete staged S3 inputs when env-gated cleanup is enabled."""
    if os.environ.get("DOCKING_PRO_AWS_CLEANUP_INPUTS", "").strip() != "1":
        return
    try:
        parsed = urlparse(s3_prefix.rstrip("/") + "/")
        bucket = parsed.netloc
        prefix = parsed.path.lstrip("/")
        if not bucket or not prefix:
            return
        s3 = _s3_client()
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            for obj in page.get("Contents", []) or []:
                s3.delete_object(Bucket=bucket, Key=str(obj["Key"]))
        logger.info("Cleaned up S3 input prefix s3://%s/%s", bucket, prefix)
    except Exception as exc:
        logger.warning("S3 input cleanup failed for %s: %s", s3_prefix, exc)


def poll_aws_batch_job(
    aws_job_id: str,
    s3_prefix: str | None = None,
    *,
    station_id: str | None = None,
    receptor_name: str | None = None,
    job_dir: str | Path | None = None,
) -> dict[str, str]:
    """Poll AWS Batch job status via describe_jobs."""
    if not aws_job_id:
        return {"status": "failed", "message": "Missing AWS Batch job ID"}
    try:
        batch = _batch_client()
        response = batch.describe_jobs(jobs=[aws_job_id])
    except Exception as exc:
        return {"status": "unknown", "message": f"AWS Batch poll failed: {exc}"}

    jobs = response.get("jobs") or []
    if not jobs:
        return {"status": "unknown", "message": f"AWS Batch job not found: {aws_job_id}"}

    job = jobs[0]
    aws_status = str(job.get("status", "UNKNOWN")).upper()
    if aws_status in {"SUBMITTED", "PENDING", "RUNNABLE", "STARTING", "RUNNING"}:
        return {"status": "running", "aws_state": aws_status}
    if aws_status == "SUCCEEDED":
        imported = False
        with _station_context(station_id):
            if s3_prefix:
                parsed = urlparse(s3_prefix.rstrip("/") + "/")
                bucket = parsed.netloc
                prefix = parsed.path.lstrip("/")
                if bucket and prefix:
                    try:
                        import_results_from_s3(bucket, prefix)
                        imported = True
                    except Exception as exc:
                        return {"status": "failed", "aws_state": aws_status, "message": f"S3 import failed: {exc}"}
            if not imported:
                bucket = os.environ.get("AWS_BATCH_RESULTS_BUCKET", "").strip()
                prefix = os.environ.get("AWS_BATCH_RESULTS_PREFIX", "").strip()
                if bucket and prefix:
                    try:
                        import_results_from_s3(bucket, prefix)
                    except Exception as exc:
                        return {"status": "failed", "aws_state": aws_status, "message": f"S3 import failed: {exc}"}
            from docking_pro.cloud.job_submitter import sync_cloud_batch_results

            synced = sync_cloud_batch_results(receptor_name or "", job_dir=job_dir)
            batch_csv = synced or rel("results", "batch_results.csv")
        payload: dict[str, str] = {"status": "completed", "aws_state": aws_status}
        if batch_csv.is_file():
            payload["results_path"] = str(batch_csv)
        return payload
    if aws_status in {"FAILED", "CANCELLED"}:
        if s3_prefix:
            _cleanup_s3_input_prefix(s3_prefix)
        reason = ((job.get("statusReason") or {}).get("statusReason") if isinstance(job.get("statusReason"), dict) else job.get("statusReason")) or aws_status
        return {"status": "failed", "aws_state": aws_status, "message": str(reason)}
    return {"status": "unknown", "aws_state": aws_status}


def download_s3_prefix(s3_prefix: str, dest: Path) -> None:
    """Download all objects under an s3://bucket/prefix/ URI into dest."""
    parsed = urlparse(s3_prefix.rstrip("/") + "/")
    bucket = parsed.netloc
    prefix = parsed.path.lstrip("/")
    if not bucket or not prefix:
        raise ValueError(f"Invalid S3 prefix: {s3_prefix}")

    s3 = _s3_client()
    paginator = s3.get_paginator("list_objects_v2")
    found = False
    dest_root = dest.resolve()
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []) or []:
            key = str(obj["Key"])
            if key.endswith("/"):
                continue
            found = True
            rel_name = key[len(prefix) :].lstrip("/")
            target = (dest / rel_name).resolve()
            if dest_root not in target.parents and target != dest_root:
                logger.warning("Skipping S3 object outside destination: %s", key)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file(bucket, key, str(target))
    if not found:
        raise FileNotFoundError(f"No objects found at {s3_prefix}")


class ResultsUploadError(RuntimeError):
    """The worker could not put its results where the submitter will look for them."""


def upload_results_to_s3(s3_prefix: str, results_dir: Path, receptor_name: str) -> list[str]:
    """Upload a finished worker's results to the prefix ``import_results_from_s3`` reads.

    10#4: nothing uploaded the worker's output, so a SUCCEEDED job had no results
    on S3. This runs in the Batch container after the run. It writes
    ``batch_results.csv`` and the receptor's ``docked_poses/<receptor>/`` files
    to ``<s3_prefix>/`` using the same relative paths ``import_results_from_s3``
    copies back under ``results/``. Plain overwrite of fixed keys, so a job image
    that also uploads the same files is harmless.

    Raises ``ResultsUploadError`` if there is no ``batch_results.csv`` to upload
    or any upload fails (typically the job role lacking ``s3:PutObject`` on the
    prefix). It must not be swallowed: the job would then report SUCCEEDED with
    nothing for the submitter to import.
    """
    parsed = urlparse(s3_prefix.rstrip("/") + "/")
    bucket = parsed.netloc
    prefix = parsed.path.strip("/")
    if not bucket or not prefix:
        raise ResultsUploadError(f"Cannot upload results: invalid S3 prefix {s3_prefix!r}")

    batch_csv = results_dir / "batch_results.csv"
    if not batch_csv.is_file():
        raise ResultsUploadError(
            f"Cannot upload results to s3://{bucket}/{prefix}/: the run wrote no "
            f"batch_results.csv under {results_dir}"
        )
    files = [batch_csv]
    poses = results_dir / "docked_poses" / receptor_name
    if poses.is_dir():
        files.extend(sorted(path for path in poses.rglob("*") if path.is_file()))

    uploaded: list[str] = []
    try:
        s3 = _s3_client()
        for path in files:
            key = f"{prefix}/{path.relative_to(results_dir).as_posix()}"
            s3.upload_file(str(path), bucket, key)
            uploaded.append(key)
            logger.info("Uploaded batch result s3://%s/%s", bucket, key)
    except Exception as exc:
        raise ResultsUploadError(
            f"Could not upload results to s3://{bucket}/{prefix}/ ({exc}). The job role "
            f"needs s3:PutObject on arn:aws:s3:::{bucket}/{prefix}/*; without it the "
            "results never reach the submitter."
        ) from exc
    return uploaded


def import_results_from_s3(bucket: str, prefix: str, *, station_id: str | None = None) -> Path:
    """Download remote batch results into the active station results directory.

    10#4: the download used to land straight in ``results/`` and then only
    checked that ``results/batch_results.csv`` existed. A prefix holding just the
    staged inputs (``ligands.csv``, ``batch_config.yaml``), which is all that is
    there when nothing uploads the worker's output, therefore "succeeded" on any
    station that already had a ``batch_results.csv`` from an earlier run, and the
    job was reported ``completed`` with that unrelated file as its result. The
    objects are now staged first and copied into ``results/`` only if this
    prefix actually delivered a ``batch_results.csv``, so a missing upload fails
    the import and leaves the station's existing results untouched.
    """
    with _station_context(station_id):
        s3_uri = f"s3://{bucket.strip('/')}/{prefix.strip('/')}/"
        results_dir = rel("results")
        results_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="docking_pro_s3_import_") as tmp:
            staged = Path(tmp)
            download_s3_prefix(s3_uri, staged)
            if not (staged / "batch_results.csv").is_file():
                raise FileNotFoundError(
                    f"batch_results.csv was not found under {s3_uri}: the worker did not "
                    "upload its results there, so there is nothing to import"
                )
            shutil.copytree(staged, results_dir, dirs_exist_ok=True)
        return results_dir / "batch_results.csv"

"""Headless REST API for docking jobs.

The job routes are Pro-gated only in Streamlit-only installs: in React UI mode
(the default, and what the customer pack ships) the app's own screens are the
first client of these routes, so they answer on every tier. See
``_require_jobs_api``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import signal
import tempfile
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from docking_pro.api.body_limit import BodyLimitMiddleware
from docking_pro.api.auth import (
    api_rbac_active,
    assert_api_caller_can_run,
    assert_job_readable,
    assert_station_access,
    assert_station_id_required,
    caller_request_identity,
    startup_api_security_error,
    verify_and_resolve_api_caller,
)
from docking_pro.api.job_store import (
    prune_expired_jobs,
    CorruptJobStoreError,
    JobStoreWriteError,
    clear_jobs,
    get_job as store_get_job,
    load_jobs,
    upsert_job,
)
from docking_pro.api.error_handlers import register_error_handlers
from docking_pro.api.ligand_records import build_ligand_entries
from docking_pro.errors import AreneError, log_error
from docking_pro.licensing.tier_manager import (
    Feature,
    ProductTier,
    get_tier_manager,
    sanitize_tier_artifacts,
)
from docking_pro.pipeline.cancel import (
    PipelineCancelledError,
    clear_cancel,
    job_cancel_scope,
    request_batch_cancel,
    request_cancel,
    request_job_cancel,
)
from docking_pro.pipeline.config_utils import load_config
from docking_pro.pipeline.dry_run import validate_pipeline_config
from docking_pro.pipeline.orchestrator import run_pipeline
from docking_pro.pipeline.run_defaults import (
    PipelineRunOptions,
    effective_enable_plip,
    merge_run_defaults,
    pipeline_options_from_workflow,
)
from docking_pro.pipeline.run_lock import PipelineLockError, release_lock
from docking_pro.workspace.manager import station_exists
from docking_pro.ui_mode import resolve_ui_mode

logger = logging.getLogger(__name__)


def _require_jobs_api() -> None:
    """Pro REST API, or React UI mode (Academic dual-run needs job routes)."""
    if get_tier_manager().is_feature_enabled(Feature.REST_API):
        return
    if resolve_ui_mode() == "react":
        return
    # The tier wording stays in the detail: the SDK and the log want to know
    # which gate refused, while the user gets the catalogue's tier hint.
    raise AreneError("E5003", detail="REST API requires Pro tier or DOCKING_PRO_UI=react")

_jobs: dict[str, dict[str, Any]] = load_jobs()
_jobs_lock = threading.Lock()
_accepting_jobs = True
_api_shutdown_requested = False
_current_job_id: str | None = None


class _FairJobQueue:
    """Round-robin dequeue across per-station queues so one station cannot starve others."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._queues: dict[str | None, deque[tuple[str, str, PipelineRunOptions, str | None]]] = {}
        self._station_order: deque[str | None] = deque()
        self._shutdown = False

    def put(self, item: tuple[str, str, PipelineRunOptions, str | None], station_id: str | None) -> None:
        with self._cond:
            if self._shutdown:
                return
            is_new = station_id not in self._queues
            bucket = self._queues.setdefault(station_id, deque())
            if is_new:
                self._station_order.append(station_id)
            bucket.append(item)
            self._cond.notify()

    def get(self) -> tuple[str, str, PipelineRunOptions, str | None] | None:
        with self._cond:
            while True:
                if self._shutdown and not any(self._queues.values()):
                    return None
                for _ in range(len(self._station_order) or 0):
                    station_id = self._station_order[0]
                    self._station_order.rotate(-1)
                    bucket = self._queues.get(station_id)
                    if not bucket:
                        continue
                    item = bucket.popleft()
                    if not bucket:
                        del self._queues[station_id]
                        try:
                            self._station_order.remove(station_id)
                        except ValueError:
                            pass
                    return item
                if self._shutdown:
                    return None
                self._cond.wait()

    def request_shutdown(self) -> None:
        with self._cond:
            self._shutdown = True
            self._cond.notify_all()

    def cancel_queued(self, job_id: str) -> tuple[str, str, PipelineRunOptions, str | None] | None:
        """Remove a still-queued job from the fair queue. Returns the item if found."""
        with self._cond:
            for station_id, bucket in list(self._queues.items()):
                kept: deque[tuple[str, str, PipelineRunOptions, str | None]] = deque()
                found: tuple[str, str, PipelineRunOptions, str | None] | None = None
                for item in bucket:
                    if item[0] == job_id:
                        found = item
                        continue
                    kept.append(item)
                if found is not None:
                    if kept:
                        self._queues[station_id] = kept
                    else:
                        del self._queues[station_id]
                        try:
                            self._station_order.remove(station_id)
                        except ValueError:
                            pass
                    return found
            return None

    def drain(self) -> None:
        with self._cond:
            self._queues.clear()
            self._station_order.clear()
            self._shutdown = False
            self._cond.notify_all()


_job_queue = _FairJobQueue()
_worker_lock = threading.Lock()
_worker_thread: threading.Thread | None = None
_recovery_done = False
_rate_limit_lock = threading.Lock()
_rate_limit_windows: dict[str, deque[float]] = {}

try:
    from pydantic import AliasChoices, BaseModel, ConfigDict, Field

    class DockJobRequestModel(BaseModel):
        model_config = ConfigDict(populate_by_name=True)

        ligands: dict[str, str] = Field(..., description="ligand_id -> SMILES")
        receptor_name: str = Field(
            default="",
            description="Single target name (legacy). Prefer receptors for multi-target.",
        )
        receptor_info: dict[str, Any] = Field(
            default_factory=dict,
            description="Single target info when receptor_name is set",
        )
        receptors: dict[str, dict[str, Any]] | None = Field(
            default=None,
            description="Multi-target map name -> receptor_info (Streamlit all-active parity)",
        )
        enable_plip: bool | None = Field(
            default=None,
            description=(
                "Run PLIP interaction profiling. None (the default) means the "
                "caller did not say, and workflow.run_enable_plip decides -- the "
                "same precedence the batch routes and the UI already use."
            ),
        )
        # None = the caller did not say, and workflow.run_enable_flexible /
        # run_force_reprotonation / run_report_current_only decide (defaults
        # True / False / True), exactly as enable_plip does. An explicit value wins.
        enable_flexible: bool | None = None
        force_reprotonation: bool | None = None
        report_current_only: bool | None = None
        project_name: str = "API docking job"
        station_id: str | None = Field(
            default=None,
            description="Docking Station workspace id; scopes runs/results to that station",
        )
        workflow: dict[str, Any] | None = Field(
            default=None,
            description="Optional workflow overrides (merged with station defaults)",
        )
        docking_params: dict[str, Any] | None = Field(
            default=None,
            description="Optional docking_params overrides (merged with defaults)",
        )
        run_validation: bool = Field(
            default=True,
            validation_alias=AliasChoices("run_validation", "validate"),
            description="Run dry-run validation before queueing (returns 400 on failure)",
        )

except ImportError:
    DockJobRequestModel = None  # type: ignore[misc, assignment]


def _product_version() -> str:
    root = Path(os.environ.get("DOCKING_PRO_ROOT", "/app"))
    version_path = root / "VERSION"
    if version_path.is_file():
        return version_path.read_text(encoding="utf-8").strip()
    return "unknown"


def _api_redact_enabled() -> bool:
    raw = os.environ.get("DOCKING_PRO_API_REDACT_JOBS", "").strip().lower()
    if raw in {"0", "false", "no"}:
        return False
    if raw in {"1", "true", "yes"}:
        return True
    return api_rbac_active()


_ERROR_ABSOLUTE_PATH_RE = re.compile(
    r"(?:/[A-Za-z0-9_./\-]+)|(?:[A-Za-z]:\\(?:[^\\\s]+\\)*[^\\\s]*)"
)
_ERROR_SMILES_LABEL_RE = re.compile(r"(?i)(SMILES\s*[=:]\s*)(\S+)")


def _known_smiles_from_job(job: dict[str, Any] | None) -> list[str]:
    """Collect submitted SMILES strings from a job request for summary redaction."""
    if not job:
        return []
    request = job.get("request")
    if not isinstance(request, dict):
        return []
    ligands = request.get("ligands")
    if not isinstance(ligands, dict):
        return []
    known: list[str] = []
    for value in ligands.values():
        if isinstance(value, str):
            smiles = value.strip()
            if smiles:
                known.append(smiles)
        elif isinstance(value, dict):
            smiles = str(value.get("smiles") or "").strip()
            if smiles:
                known.append(smiles)
    return known


def _redact_error_text(text: str, known_smiles: list[str] | None = None) -> str:
    """Scrub SMILES and filesystem paths from job error strings (N-009)."""
    if not text:
        return text
    redacted = text
    for smiles in sorted({s for s in (known_smiles or []) if s}, key=len, reverse=True):
        redacted = redacted.replace(smiles, "[redacted]")
    redacted = _ERROR_SMILES_LABEL_RE.sub(r"\1[redacted]", redacted)
    redacted = _ERROR_ABSOLUTE_PATH_RE.sub("[REDACTED]", redacted)
    return redacted


def _store_error_detail(exc: Exception, public_detail: str) -> str:
    """503 detail for a job-store or legal-hold failure (N-009).

    The exception text holds server paths and OS error text: it always goes to
    the log, and to the caller only while API redaction is off.
    """
    logger.error("%s: %s", type(exc).__name__, exc)
    return public_detail if _api_redact_enabled() else str(exc)


def _redact_job_response(job: dict[str, Any]) -> dict[str, Any]:
    sanitized = dict(job)
    # Never return submitter key material (hash or legacy plaintext) to clients.
    sanitized.pop("submitted_api_key", None)
    if not _api_redact_enabled():
        return sanitized
    request = sanitized.get("request")
    if isinstance(request, dict) and isinstance(request.get("ligands"), dict):
        request = dict(request)
        request["ligands"] = {key: "[redacted]" for key in request["ligands"]}
        sanitized["request"] = request
    error = sanitized.get("error")
    if isinstance(error, str) and error:
        sanitized["error"] = _redact_error_text(error, _known_smiles_from_job(job))
    return sanitized


def _redact_summary_report(text: str, known_smiles: list[str] | None = None) -> str:
    """Scrub SMILES from summary report text when API redaction is enabled."""
    if not _api_redact_enabled():
        return text
    redacted = text
    # Longest first so overlapping substrings redact cleanly.
    for smiles in sorted({s for s in (known_smiles or []) if s}, key=len, reverse=True):
        redacted = redacted.replace(smiles, "[redacted]")
    redacted = _ERROR_SMILES_LABEL_RE.sub(r"\1[redacted]", redacted)
    return redacted


def _queue_position(job_id: str, station_id: str | None) -> int | None:
    with _jobs_lock:
        queued = [
            jid
            for jid, job in _jobs.items()
            if str(job.get("status", "")) == "queued" and job.get("station_id") == station_id
        ]
        if job_id not in queued:
            return None
        return queued.index(job_id) + 1


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= minimum else minimum


def _api_key_required() -> bool:
    from docking_pro.api.auth import _api_key_required as _auth_api_key_required

    return _auth_api_key_required()


def _startup_api_security_error() -> str | None:
    return startup_api_security_error()


def _request_identity(
    client_host: str | None,
    api_key: str | None,
    *,
    desktop_client_id: str | None = None,
) -> str:
    return caller_request_identity(
        None,
        client_host=client_host,
        api_key=api_key,
        desktop_client_id=desktop_client_id,
    )


def _enforce_rate_limit(
    *,
    scope: str,
    client_host: str | None,
    api_key: str | None,
    limit: int,
    window_seconds: int = 60,
    caller=None,
    desktop_client_id: str | None = None,
) -> None:
    from fastapi import HTTPException

    # Identity key: user:/api_key:/ip:…|desktop:… — see caller_request_identity.
    identity = caller_request_identity(
        caller,
        client_host=client_host,
        api_key=api_key,
        desktop_client_id=desktop_client_id,
    )
    now = time.monotonic()
    key = f"{scope}:{identity}"
    with _rate_limit_lock:
        bucket = _rate_limit_windows.setdefault(key, deque())
        cutoff = now - float(window_seconds)
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            raise HTTPException(status_code=429, detail="Rate limit exceeded")
        bucket.append(now)
        # Hard cap map size so expired/abandoned keys cannot grow without bound.
        _MAX_RATE_LIMIT_KEYS = 2048
        if len(_rate_limit_windows) > _MAX_RATE_LIMIT_KEYS:
            stale = [
                k
                for k, dq in _rate_limit_windows.items()
                if not dq or dq[-1] <= cutoff
            ]
            for k in stale:
                _rate_limit_windows.pop(k, None)
            while len(_rate_limit_windows) > _MAX_RATE_LIMIT_KEYS:
                _rate_limit_windows.pop(next(iter(_rate_limit_windows)), None)


def _verify_api_key(api_key: str | None) -> None:
    verify_and_resolve_api_caller(api_key)


def _assert_job_owner(job: dict[str, Any], *, api_key: str | None, caller=None) -> None:
    assert_job_readable(caller, job, api_key=api_key)


def _already_finished(job_id: str, status: str) -> AreneError:
    """The 409 a cancel gets once the job is terminal.

    The status travels in ``fields`` because the Run page restores its badge
    from it: before the catalogue it read the word back out of the sentence
    "Job already finished (cancelled)", and a coded body has no sentence to
    read.
    """
    return AreneError(
        "E3021",
        detail=f"Cancel arrived after job {job_id} finished as {status}",
        fields={"job_status": status},
        job_id=job_id,
    )


def _no_results_yet(job_id: str, status: Any) -> AreneError:
    """The 409 for results or poses on a job that has not completed."""
    return AreneError(
        "E4012",
        detail=f"Job {job_id} is in status {status}, so it has no results",
        fields={"job_status": str(status or "")},
        job_id=job_id,
    )


def _load_screening_rows(job: dict[str, Any], *, limit: int | None = None) -> list[dict[str, Any]]:
    import glob

    import pandas as pd

    from docking_pro.paths import active_station_context, clear_paths_cache, rel

    station_id = job.get("station_id")
    with active_station_context(station_id):
        clear_paths_cache()
        try:
            pattern = str(rel("results", "docked_poses", "*", "*_screening_results.csv"))
            rows: list[dict[str, Any]] = []
            run_id = job.get("run_id")
            max_rows = limit if limit is not None and limit > 0 else None
            for csv_path in glob.glob(pattern):
                if max_rows is not None and len(rows) >= max_rows:
                    break
                try:
                    # Prefer column filter before materializing full frame when run-scoped.
                    if run_id:
                        # Read only needed columns when present; filter early.
                        df = pd.read_csv(csv_path)
                        if "run_id" not in df.columns:
                            continue
                        df = df[df["run_id"].astype(str) == str(run_id)]
                    else:
                        # Cap rows scanned for unscoped pages to bound memory.
                        scan_cap = max_rows if max_rows is not None else 50_000
                        df = pd.read_csv(csv_path, nrows=scan_cap)
                except Exception:
                    continue
                # Fail closed (N-003): when the job is run-scoped but the CSV has
                # no run_id column, skip it — never return full station history.
                if df.empty:
                    continue
                df = df.copy()
                df["target"] = Path(csv_path).parent.name
                chunk = df.to_dict(orient="records")
                if max_rows is not None:
                    remaining = max_rows - len(rows)
                    rows.extend(chunk[:remaining])
                else:
                    rows.extend(chunk)
            return _redact_screening_rows(rows)
        finally:
            clear_paths_cache()


def _redact_screening_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    manager = get_tier_manager()
    if not manager.is_feature_enabled(Feature.GNINA):
        rows = [{key: value for key, value in row.items() if "cnn" not in str(key).lower()} for row in rows]
    if not _api_redact_enabled():
        return rows
    return [
        {
            key: ("[redacted]" if "smiles" in str(key).lower() else value)
            for key, value in row.items()
        }
        for row in rows
    ]


def _map_manifest_to_job_status(manifest_status: str | None) -> str:
    status = (manifest_status or "failed").strip().lower()
    if status == "completed":
        return "completed"
    if status == "completed_with_errors":
        return "completed_with_errors"
    return "failed"


_TERMINAL_JOB_STATUSES = frozenset({"completed", "completed_with_errors", "failed", "cancelled"})

# 02#8: `_jobs` was never pruned, so every job ever submitted stayed in memory
# with its full ligand list, and `_queue_position` and `/jobs/active` scanned all
# of it under `_jobs_lock` on every poll. Finished jobs are on disk and every
# read falls back to the store, so memory only has to hold the recent ones.
_DEFAULT_MAX_TERMINAL_JOBS_IN_MEMORY = 200


def _max_terminal_jobs_in_memory() -> int:
    return _env_int(
        "DOCKING_PRO_MAX_TERMINAL_JOBS_IN_MEMORY",
        default=_DEFAULT_MAX_TERMINAL_JOBS_IN_MEMORY,
    )


def _job_sort_key(job: dict[str, Any]) -> str:
    for field in ("completed_at", "started_at", "submitted_at", "created_at"):
        value = job.get(field)
        if value:
            return str(value)
    return ""


def _prune_jobs_in_memory() -> None:
    """Drop expired and surplus finished jobs from `_jobs`. Call under `_jobs_lock`.

    Expiry uses the job store's own TTL, so memory and disk agree on what has
    aged out. Past that, the newest `_max_terminal_jobs_in_memory()` finished
    jobs are kept and the rest are dropped from memory only — they stay in the
    store and are still served from it.
    """
    kept = prune_expired_jobs(_jobs)
    if len(kept) != len(_jobs):
        _jobs.clear()
        _jobs.update(kept)

    limit = _max_terminal_jobs_in_memory()
    if limit < 1:
        return
    terminal = [
        (job_id, job)
        for job_id, job in _jobs.items()
        if str(job.get("status", "")).strip().lower() in _TERMINAL_JOB_STATUSES
    ]
    if len(terminal) <= limit:
        return
    terminal.sort(key=lambda item: _job_sort_key(item[1]))
    for job_id, _job in terminal[: len(terminal) - limit]:
        _jobs.pop(job_id, None)


def _set_job_fields(job_id: str, **fields: Any) -> None:
    with _jobs_lock:
        job = dict(_jobs.get(job_id) or store_get_job(job_id) or {})
        if "job_id" not in job:
            job["job_id"] = job_id
        job.update(fields)
        _jobs[job_id] = job
        upsert_job(job_id, job)
        # Only once the store write has succeeded: a job that is not persisted
        # must not be dropped from memory (02#8).
        _prune_jobs_in_memory()


def _set_job_fields_unless_finished(job_id: str, **fields: Any) -> str | None:
    """Apply ``fields`` only while the job is still unfinished.

    Re-reads the job under ``_jobs_lock``, so a status read earlier (outside
    the lock) cannot be acted on after the job finished. Returns the finished
    status and writes nothing when the job is already terminal (review 02#4).
    """
    with _jobs_lock:
        job = dict(_jobs.get(job_id) or store_get_job(job_id) or {})
        status = str(job.get("status") or "")
        if status in _TERMINAL_JOB_STATUSES:
            return status
        if "job_id" not in job:
            job["job_id"] = job_id
        job.update(fields)
        _jobs[job_id] = job
        upsert_job(job_id, job)
        return None


def _resolve_job_receptors(payload: DockJobRequestModel) -> dict[str, dict[str, Any]]:
    """Build receptors dict: multi-target map or legacy single receptor_name."""
    if payload.receptors:
        out: dict[str, dict[str, Any]] = {}
        for name, info in payload.receptors.items():
            key = str(name).strip()
            if not key:
                continue
            entry = dict(info or {})
            entry["active"] = True
            out[key] = entry
        if out:
            return out
    name = str(payload.receptor_name or "").strip()
    if not name:
        raise ValueError("Provide receptor_name or a non-empty receptors map")
    return {name: {**(payload.receptor_info or {}), "active": True}}


def _build_runtime_config(payload: DockJobRequestModel) -> dict[str, Any]:
    base = merge_run_defaults(load_config())
    workflow = {**base.get("workflow", {}), **(payload.workflow or {})}
    docking_params = {**base.get("docking_params", {}), **(payload.docking_params or {})}
    # The request carries name -> SMILES only; the warhead chosen on the Ligands screen
    # is read from the station's saved record (see ligand_records).
    ligand_entries = build_ligand_entries(payload.station_id, payload.ligands)
    return {
        "project_name": payload.project_name,
        "docking_params": docking_params,
        "workflow": workflow,
        "receptors": _resolve_job_receptors(payload),
        "ligands": ligand_entries,
    }


def _merged_workflow(workflow: dict[str, Any] | None) -> dict[str, Any]:
    """The caller's workflow over the station's persisted defaults.

    The same merge :func:`_build_runtime_config` writes into the run's
    ``config_snapshot.yaml``, so what the snapshot records a caller asked for
    and what the run options resolve from cannot drift apart.
    """
    return {**merge_run_defaults(load_config()).get("workflow", {}), **(workflow or {})}


def _plip_request(explicit: bool | None, workflow: dict[str, Any]) -> bool:
    """What the caller asked for, before any tier gate is applied.

    ``workflow.run_enable_plip`` is the switch everywhere else in the product:
    ``run_defaults.pipeline_options_from_workflow`` reads it, the batch routes
    read it, ``ui/app.py`` writes it and ``export/methods_export`` documents it.
    These two single-job callers alone used to read the body field only, so a
    job that set the documented key was accepted, written to the snapshot, and
    then run without PLIP -- with nothing in ``manifest.warnings``, Run Caveats
    or the methods paragraph to say so, because ``plip_requested`` was false and
    there was therefore no refusal to disclose. An explicit body field still
    wins, including an explicit ``false``.
    """
    if explicit is not None:
        return bool(explicit)
    return bool(workflow.get("run_enable_plip", False))


def _run_flag(explicit: bool | None, workflow: dict[str, Any], key: str, default: bool) -> bool:
    """An explicit request value, else the workflow key, else the documented default."""
    if explicit is not None:
        return bool(explicit)
    return bool(workflow.get(key, default))


def _run_options_from_payload(payload: DockJobRequestModel) -> PipelineRunOptions:
    workflow = _merged_workflow(payload.workflow)
    requested = _plip_request(payload.enable_plip, workflow)
    enable_plip = effective_enable_plip(
        requested,
        bool(workflow.get("post_dock_enforce_hbond", False)),
        workflow.get("required_hbond_residues"),
    )
    return PipelineRunOptions(
        enable_plip=enable_plip,
        # The request itself, not the gate's answer: run_pipeline cannot
        # disclose a refused PLIP request it cannot see (see PipelineRunOptions).
        plip_requested=requested,
        enable_flexible=_run_flag(payload.enable_flexible, workflow, "run_enable_flexible", True),
        force_reprotonation=_run_flag(
            payload.force_reprotonation, workflow, "run_force_reprotonation", False
        ),
        report_all=not _run_flag(payload.report_current_only, workflow, "run_report_current_only", True),
        skip_pre_dock_filter=False,
    )


def _run_options_from_request_dict(request: dict[str, Any]) -> PipelineRunOptions:
    # Merged, not ``request["workflow"]`` alone: job recovery rebuilds the
    # config through ``_build_runtime_config``, which merges. Resolving the
    # options from the unmerged workflow meant a recovered job could run with
    # different PLIP and H-bond settings from the submission it is recovering.
    workflow = _merged_workflow(request.get("workflow"))
    requested = _plip_request(request.get("enable_plip"), workflow)
    enable_plip = effective_enable_plip(
        requested,
        bool(workflow.get("post_dock_enforce_hbond", False)),
        workflow.get("required_hbond_residues"),
    )
    return PipelineRunOptions(
        enable_plip=enable_plip,
        plip_requested=requested,
        enable_flexible=_run_flag(request.get("enable_flexible"), workflow, "run_enable_flexible", True),
        force_reprotonation=_run_flag(
            request.get("force_reprotonation"), workflow, "run_force_reprotonation", False
        ),
        report_all=not _run_flag(
            request.get("report_current_only"), workflow, "run_report_current_only", True
        ),
        skip_pre_dock_filter=False,
    )


def _write_temp_config(config: dict[str, Any]) -> str:
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as handle:
        yaml.safe_dump(config, handle, default_flow_style=False, sort_keys=False)
        return handle.name


def _execute_job(
    job_id: str,
    temp_config: str,
    run_options: PipelineRunOptions,
    station_id: str | None,
) -> None:
    outcome: dict[str, Any] = {}

    from docking_pro.paths import active_station_context, clear_paths_cache

    lock_user: str | None = None
    with _jobs_lock:
        job = _jobs.get(job_id) or store_get_job(job_id)
        if job:
            email = str(job.get("submitted_by_email") or "").strip()
            lock_user = email or None

    # The job's own cancel scope (D4): request_job_cancel(job_id) reaches only
    # this run and its worker subprocess, and nothing another job, batch queue
    # or redock request does can clear this job's cancel or replace its tracked
    # subprocess. Opened before the cancel_requested check below, so a cancel
    # that lands after that check still stops the run.
    with active_station_context(station_id), job_cancel_scope(job_id):
        clear_paths_cache()
        try:
            _set_job_fields(
                job_id,
                status="running",
                started_at=datetime.now(timezone.utc).isoformat(),
            )
            # Cancel may have won the dequeue race (status still queued/running but
            # cancel_requested set, or already marked cancelled) — do not clear that.
            with _jobs_lock:
                pre = _jobs.get(job_id) or store_get_job(job_id) or {}
            if pre.get("cancel_requested") or str(pre.get("status") or "") == "cancelled":
                _set_job_fields(
                    job_id,
                    status="cancelled",
                    pipeline_status="cancelled",
                    error="Cancelled by user",
                    completed_at=datetime.now(timezone.utc).isoformat(),
                )
            else:
                # The scope is new, so it holds no leftover cancel; a cancel
                # set in it already is for this job and must not be cleared.
                run_pipeline(
                    config_path=temp_config,
                    outcome=outcome,
                    lock_user=lock_user,
                    reset_cancel=False,
                    **run_options.as_kwargs(),
                )
                if outcome.get("run_id"):
                    _set_job_fields(job_id, checkpoint_run_id=outcome.get("run_id"))

                # Cancel may land after the pipeline's last cooperative check: the
                # cancel route already wrote "cancelled", so keep it (and the manifest).
                with _jobs_lock:
                    post = _jobs.get(job_id) or store_get_job(job_id) or {}
                cancelled_meanwhile = bool(post.get("cancel_requested")) or (
                    str(post.get("status") or "") == "cancelled"
                )

                # Shutdown may have marked this job failed while run_pipeline was still
                # finishing — never overwrite that with a completed status.
                if cancelled_meanwhile and not _api_shutdown_requested:
                    run_id = outcome.get("run_id")
                    _mark_manifest_cancelled(station_id, run_id)
                    _set_job_fields(
                        job_id,
                        status="cancelled",
                        run_id=run_id,
                        pipeline_status="cancelled",
                        error="Cancelled by user",
                        checkpoint_run_id=run_id,
                        completed_at=datetime.now(timezone.utc).isoformat(),
                    )
                elif _api_shutdown_requested:
                    _set_job_fields(
                        job_id,
                        status="failed",
                        run_id=outcome.get("run_id"),
                        pipeline_status=outcome.get("status") or "interrupted",
                        error="Job interrupted — API server is shutting down",
                        checkpoint_run_id=outcome.get("run_id"),
                        completed_at=datetime.now(timezone.utc).isoformat(),
                    )
                else:
                    job_status = _map_manifest_to_job_status(outcome.get("status"))
                    _set_job_fields(
                        job_id,
                        status=job_status,
                        run_id=outcome.get("run_id"),
                        pipeline_status=outcome.get("status"),
                        error=outcome.get("error"),
                        checkpoint_run_id=outcome.get("run_id"),
                        completed_at=datetime.now(timezone.utc).isoformat(),
                    )
        except PipelineCancelledError:
            cancel_msg = (
                "Job interrupted — API server is shutting down"
                if _api_shutdown_requested
                else "Cancelled by user"
            )
            _set_job_fields(
                job_id,
                status="cancelled",
                run_id=outcome.get("run_id"),
                pipeline_status="cancelled",
                error=cancel_msg,
                checkpoint_run_id=outcome.get("run_id"),
                completed_at=datetime.now(timezone.utc).isoformat(),
            )
        except PipelineLockError as exc:
            # Another run (UI, batch, or a different API worker) holds the exclusive
            # pipeline lock for this station — same shared guard as everywhere else
            # (P3-001). Fail fast rather than silently retrying/queuing forever.
            coded = log_error(logger, AreneError("E3001", detail=str(exc), job_id=job_id))
            _set_job_fields(
                job_id,
                status="failed",
                run_id=outcome.get("run_id"),
                pipeline_status="lock_held",
                error=str(exc),
                error_code=coded.code,
                error_ref=coded.ref,
                error_title=coded.title,
                error_hint=coded.hint,
                completed_at=datetime.now(timezone.utc).isoformat(),
            )
        except Exception as exc:
            # Every failed job carries a code and a ref, so "my run failed" from a
            # lab resolves to a line in the log instead of a description.
            coded = log_error(logger, exc)
            _set_job_fields(
                job_id,
                status="failed",
                run_id=outcome.get("run_id"),
                pipeline_status=outcome.get("status") or "failed",
                error=outcome.get("error") or str(exc),
                error_code=coded.code,
                error_ref=coded.ref,
                error_title=coded.title,
                error_hint=coded.hint,
                completed_at=datetime.now(timezone.utc).isoformat(),
            )
        finally:
            clear_paths_cache()
    Path(temp_config).unlink(missing_ok=True)


def _mark_manifest_cancelled(station_id: str | None, run_id: str | None) -> None:
    """Record ``cancelled`` on the run manifest unless it already says so."""
    if not run_id:
        return
    manifest = _read_run_manifest(station_id, run_id)
    if manifest is not None and str(manifest.get("status") or "") == "cancelled":
        return
    try:
        from docking_pro.paths import active_station_context, clear_paths_cache, rel
        from docking_pro.workflow.run_manager import mark_run_cancelled

        with active_station_context(station_id):
            clear_paths_cache()
            try:
                run_dir = rel("runs", str(run_id))
                if run_dir.is_dir():
                    mark_run_cancelled(run_dir, "Cancelled by user")
            finally:
                clear_paths_cache()
    except Exception:
        logger.exception("Could not mark run %s cancelled", run_id)


def _read_run_manifest(station_id: str | None, run_id: str | None) -> dict[str, Any] | None:
    if not run_id:
        return None
    from docking_pro.paths import active_station_context, clear_paths_cache, rel

    with active_station_context(station_id):
        clear_paths_cache()
        try:
            manifest_path = rel("runs", str(run_id), "manifest.json")
            if not manifest_path.is_file():
                return None
            return json.loads(manifest_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
        finally:
            clear_paths_cache()


def _run_folder_exists(station_id: str | None, run_id: str | None) -> bool:
    if not run_id:
        return False
    from docking_pro.paths import active_station_context, clear_paths_cache, rel

    with active_station_context(station_id):
        clear_paths_cache()
        try:
            return rel("runs", str(run_id)).is_dir()
        finally:
            clear_paths_cache()


def _live_in_progress_run(station_id: str | None, run_id: str | None) -> bool:
    manifest = _read_run_manifest(station_id, run_id)
    return manifest is not None and str(manifest.get("status", "")) == "in_progress"


def _initiate_graceful_shutdown() -> None:
    """Stop accepting jobs, interrupt in-flight work, and release the pipeline lock."""
    global _accepting_jobs, _api_shutdown_requested
    _accepting_jobs = False
    _api_shutdown_requested = True
    # Cooperative cancel interrupts docking workers and batch workers separately.
    request_cancel()
    request_batch_cancel()
    interrupted = "Job interrupted — API server is shutting down"
    now = datetime.now(timezone.utc).isoformat()
    with _jobs_lock:
        for job_id, job in list(_jobs.items()):
            if str(job.get("status", "")) != "running":
                continue
            updated = dict(job)
            updated.update({"status": "failed", "error": interrupted, "completed_at": now})
            _jobs[job_id] = updated
            upsert_job(job_id, updated)
    try:
        from docking_pro.workflow.run_manager import sweep_interrupted_runs_all_stations

        # Not keep_live_lock_owner=False: another process's dock may be running
        # against these stations, and its run must not be failed here (11#12).
        sweep_interrupted_runs_all_stations(interrupted)
    except Exception:
        logger.warning("Could not finalize in-progress run folders during shutdown", exc_info=True)
    release_lock(os.getpid())
    _job_queue.request_shutdown()
    logger.info("API graceful shutdown initiated")


def _fail_job_from_worker(job_id: str, temp_config: str, error: str) -> None:
    """Record a job failure from the worker thread. Never raises (review 02#7).

    An exception here would end the thread and stall every queued job. When the
    job store cannot be written, the in-memory job still reads as failed.
    """
    try:
        _set_job_fields(
            job_id,
            status="failed",
            error=error,
            completed_at=datetime.now(timezone.utc).isoformat(),
        )
    except Exception:
        logger.exception("Could not record that job %s failed", job_id)
    try:
        Path(temp_config).unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not remove temp config %s", temp_config, exc_info=True)


def _worker_loop() -> None:
    global _current_job_id
    while True:
        item = _job_queue.get()
        if item is None:
            break
        job_id, temp_config, run_options, station_id = item
        if _api_shutdown_requested:
            _fail_job_from_worker(job_id, temp_config, "Job interrupted — API server is shutting down")
            continue
        _current_job_id = job_id
        try:
            _execute_job(job_id, temp_config, run_options, station_id)
        except Exception as exc:
            logger.exception("API worker failed on job %s", job_id)
            _fail_job_from_worker(job_id, temp_config, str(exc))
        finally:
            _current_job_id = None


def _ensure_worker() -> None:
    global _worker_thread
    with _worker_lock:
        if _worker_thread is None or not _worker_thread.is_alive():
            _worker_thread = threading.Thread(target=_worker_loop, daemon=True, name="docking-pro-api-worker")
            _worker_thread.start()


def _recover_pending_jobs() -> None:
    """Re-queue jobs left queued/running when the API process restarted."""
    global _recovery_done
    if _recovery_done or os.environ.get("DOCKING_PRO_API_SYNC"):
        _recovery_done = True
        return

    to_enqueue: list[tuple[str, str, PipelineRunOptions, str | None]] = []
    with _jobs_lock:
        for job_id, job in load_jobs().items():
            _jobs[job_id] = dict(job)
            status = str(job.get("status", ""))
            if status not in {"queued", "running"}:
                continue
            station_id = job.get("station_id")
            request = job.get("request") if isinstance(job.get("request"), dict) else {}
            if not station_id and isinstance(request, dict):
                station_id = request.get("station_id")
            run_id = job.get("checkpoint_run_id") or job.get("run_id")
            if status == "running" and (
                _live_in_progress_run(station_id, run_id) or _run_folder_exists(station_id, run_id)
            ):
                job = dict(_jobs.get(job_id) or {})
                job.update(
                    {
                        "status": "failed",
                        "error": (
                            f"Job interrupted during run {run_id} — "
                            "partial results may exist; submit a new job to continue."
                        ),
                    }
                )
                _jobs[job_id] = job
                upsert_job(job_id, job)
                continue
            if status == "running" and job.get("checkpoint_run_id"):
                job = dict(_jobs.get(job_id) or {})
                job.update(
                    {
                        "status": "failed",
                        "error": (
                            f"Job interrupted during run {job.get('checkpoint_run_id')} — "
                            "partial results may exist; submit a new job to continue."
                        ),
                    }
                )
                _jobs[job_id] = job
                upsert_job(job_id, job)
                continue
            if not isinstance(request, dict):
                job = dict(_jobs.get(job_id) or {})
                job.update(
                    {
                        "status": "failed",
                        "error": "Job interrupted — request payload missing, cannot resume",
                    }
                )
                _jobs[job_id] = job
                upsert_job(job_id, job)
                continue
            try:
                config = _build_runtime_config_from_dict(request)
            except Exception as exc:
                job = dict(_jobs.get(job_id) or {})
                job.update({"status": "failed", "error": f"Could not rebuild job config: {exc}"})
                _jobs[job_id] = job
                upsert_job(job_id, job)
                continue
            temp_config = _write_temp_config(config)
            run_options = _run_options_from_request_dict(request)
            station_id = request.get("station_id")
            if _live_in_progress_run(station_id, run_id) or _run_folder_exists(station_id, run_id):
                job = dict(_jobs.get(job_id) or {})
                job.update(
                    {
                        "status": "failed",
                        "error": (
                            f"Job interrupted during run {run_id} — "
                            "partial results may exist; submit a new job to continue."
                        ),
                    }
                )
                _jobs[job_id] = job
                upsert_job(job_id, job)
                Path(temp_config).unlink(missing_ok=True)
                continue
            job = dict(_jobs.get(job_id) or {})
            job.update({"status": "queued", "error": "Recovered after API restart"})
            _jobs[job_id] = job
            upsert_job(job_id, job)
            to_enqueue.append((job_id, temp_config, run_options, station_id))
            logger.info("Recovered pending API job %s", job_id)

    for job_id, temp_config, run_options, station_id in to_enqueue:
        _job_queue.put((job_id, temp_config, run_options, station_id), station_id)

    if to_enqueue:
        _ensure_worker()
    _recovery_done = True


def _build_runtime_config_from_dict(request: dict[str, Any]) -> dict[str, Any]:
    if DockJobRequestModel is None:
        raise RuntimeError("pydantic is required for API job recovery")
    payload = DockJobRequestModel.model_validate(request)
    return _build_runtime_config(payload)


def _reset_job_runtime() -> None:
    """Clear in-memory jobs and drain the worker queue (for tests)."""
    global _recovery_done, _accepting_jobs, _api_shutdown_requested, _current_job_id
    _recovery_done = False
    _accepting_jobs = True
    _api_shutdown_requested = False
    _current_job_id = None
    clear_cancel()
    with _jobs_lock:
        _jobs.clear()
    with _rate_limit_lock:
        _rate_limit_windows.clear()
    clear_jobs()
    # `_job_queue` is sometimes replaced with a plain `queue.Queue` in unit tests.
    # Only `queue.Queue` supports `get_nowait()`; it does not have `.drain()`.
    try:
        drain = getattr(_job_queue, "drain", None)
        if callable(drain):
            drain()
        else:
            import queue as _queue

            while True:
                try:
                    _job_queue.get_nowait()
                except _queue.Empty:
                    break
    except Exception:
        # Best-effort only; runtime correctness is covered by job-store recovery tests.
        pass
    global _worker_thread
    with _worker_lock:
        _worker_thread = None


def _enqueue_job(
    job_id: str,
    temp_config: str,
    run_options: PipelineRunOptions,
    station_id: str | None,
) -> None:
    if os.environ.get("DOCKING_PRO_API_SYNC"):
        _execute_job(job_id, temp_config, run_options, station_id)
        return
    _job_queue.put((job_id, temp_config, run_options, station_id), station_id)
    _ensure_worker()


# Backward-compatible alias for tests that patch _run_job
def _run_job(job_id: str, temp_config: str, enable_plip: bool, station_id: str | None) -> None:
    _execute_job(
        job_id,
        temp_config,
        PipelineRunOptions(enable_plip=enable_plip),
        station_id,
    )


def _health_payload() -> dict[str, str]:
    from docking_pro.install_identity import identity_payload

    payload = {"status": "ok"}
    # app / install_id / ui_bundle let launchers confirm this is *their* API.
    payload.update(identity_payload())
    show_tier = os.environ.get("DOCKING_PRO_HEALTH_SHOW_TIER", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    if show_tier:
        payload["tier"] = get_tier_manager().tier.value
    return payload


def _log_startup_warnings() -> None:
    from docking_pro.identity import enterprise_unauthenticated_attribution_warnings
    from docking_pro.licensing.license_manager import enforce_production_deploy, validate_deploy_secrets

    from docking_pro.licensing.license_manager import log_license_status

    enforce_production_deploy()
    # Never fall back to Academic silently: say which license state we booted with.
    # (Logged once per state; main() and create_app() both run this hook.)
    log_license_status(logger)
    startup_error = _startup_api_security_error()
    if startup_error:
        logger.error(startup_error)
    for message in validate_deploy_secrets():
        logger.warning(message)
    for message in enterprise_unauthenticated_attribution_warnings():
        logger.warning(message)


def _validate_job_payload(payload: DockJobRequestModel, *, station_scope: bool) -> dict[str, Any]:
    from docking_pro.paths import active_station_context, clear_paths_cache
    from fastapi import HTTPException

    if payload.station_id and not station_exists(payload.station_id):
        raise AreneError("E3023", detail=f"Unknown station_id: {payload.station_id}")

    try:
        config = _build_runtime_config(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    scoped_station = payload.station_id if station_scope else None
    with active_station_context(scoped_station):
        clear_paths_cache()
        try:
            result = validate_pipeline_config(
                config,
                enable_flexible=_run_flag(
                    payload.enable_flexible,
                    _merged_workflow(payload.workflow),
                    "run_enable_flexible",
                    True,
                ),
            )
        finally:
            clear_paths_cache()

    return {
        "ok": result.ok,
        "messages": result.messages,
        "errors": result.errors,
    }


def create_app(*, recover_jobs: bool = False):
    try:
        from fastapi import FastAPI, Header, HTTPException, Request
        from fastapi.responses import JSONResponse
    except ImportError as exc:
        raise ImportError("Install fastapi and uvicorn to use the Arene Docking API.") from exc
    globals()["Request"] = Request

    if DockJobRequestModel is None:
        raise ImportError("Install pydantic to use the Arene Docking API.")

    app = FastAPI(title="Arene Docking API", version=_product_version())
    # 02#2: reject oversized bodies before FastAPI resolves File(...) params and
    # spools them to disk. Added first so it wraps everything else.
    app.add_middleware(BodyLimitMiddleware)
    sanitize_tier_artifacts()
    _log_startup_warnings()
    startup_error = _startup_api_security_error()
    jobs_rate_limit = _env_int("DOCKING_PRO_API_RATE_LIMIT_POST_JOBS", default=30)
    sse_rate_limit = _env_int("DOCKING_PRO_API_RATE_LIMIT_SSE", default=20)
    dry_run_rate_limit = _env_int("DOCKING_PRO_API_RATE_LIMIT_DRY_RUN", default=jobs_rate_limit)
    # Desktop auth/session is IP-keyed (no API key); allow a slightly higher
    # burst than job submit so NAT'd thin clients are less likely to collide.
    desktop_rate_limit = _env_int("DOCKING_PRO_API_RATE_LIMIT_DESKTOP", default=45)
    rate_limit_window_seconds = _env_int("DOCKING_PRO_API_RATE_LIMIT_WINDOW_SECONDS", default=60)
    try:
        from docking_pro.workflow.run_manager import sweep_interrupted_runs_all_stations

        sweep_interrupted_runs_all_stations("API startup recovery")
    except Exception:
        logger.warning("Could not sweep leftover in-progress runs at startup", exc_info=True)
    if recover_jobs:
        _recover_pending_jobs()

    # SCIM 2.0 Users API (Enterprise Identity & metering): mounted only when
    # Feature.IDENTITY_METERING is on and DOCKING_PRO_SCIM_TOKEN is set.
    try:
        from docking_pro.api.scim_router import mount_scim_routes

        mount_scim_routes(app)
    except Exception:
        logger.exception("Failed to mount SCIM routes")

    try:
        from docking_pro.api.workspace_routes import mount_workspace_routes

        mount_workspace_routes(app)
    except Exception:
        logger.exception("Failed to mount workspace routes")

    # Cross-run compound registry (compound view, triage decisions, backfill).
    try:
        from docking_pro.api.compound_registry_routes import mount_compound_registry_routes

        mount_compound_registry_routes(app)
    except Exception:
        logger.exception("Failed to mount compound registry routes")

    # Browser SSO for React (must mount before SPA catch-all under /app).
    try:
        from docking_pro.api.oauth_browser import mount_oauth_browser_routes

        mount_oauth_browser_routes(app)
    except Exception:
        logger.exception("Failed to mount browser OAuth routes")

    # Serve built React SPA when present (DOCKING_PRO_UI=react production path).
    try:
        from docking_pro.api.react_static import mount_react_static

        mount_react_static(app)
    except Exception:
        logger.exception("Failed to mount React static assets")

    def _register_shutdown_handlers() -> None:
        def _handle_sigterm(_signum: int, _frame: object) -> None:
            try:
                _initiate_graceful_shutdown()
            finally:
                # Uvicorn StatReload waits on process.join() after SIGTERM.
                # The process has to exit or the next src/ save never loads.
                os._exit(0)

        try:
            signal.signal(signal.SIGTERM, _handle_sigterm)
        except (ValueError, OSError):
            pass

    _register_shutdown_handlers()

    @app.middleware("http")
    async def shutdown_guard(request: Request, call_next):
        if (
            not _accepting_jobs
            and request.method == "POST"
            and request.url.path in {"/jobs", "/jobs/dry-run"}
        ):
            return JSONResponse(status_code=503, content={"detail": "API server is shutting down"})
        return await call_next(request)

    @app.middleware("http")
    async def startup_security_guard(request: Request, call_next):
        if startup_error:
            return JSONResponse(status_code=503, content={"detail": startup_error})
        return await call_next(request)

    # The coded-error pair now lives in api/error_handlers so the workspace
    # router gets it on any app, not only this one.
    register_error_handlers(app, logger=logger)

    @app.exception_handler(CorruptJobStoreError)
    async def corrupt_job_store_handler(_request: Request, exc: CorruptJobStoreError):
        detail = _store_error_detail(
            exc,
            "The job store is corrupt, so the request was not saved. "
            "Ask an administrator to check the server log.",
        )
        return JSONResponse(status_code=503, content={"detail": detail})

    @app.exception_handler(JobStoreWriteError)
    async def job_store_write_handler(_request: Request, exc: JobStoreWriteError):
        detail = _store_error_detail(
            exc,
            "The job store could not be written, so the request was not saved. "
            "Ask an administrator to check the server log.",
        )
        return JSONResponse(status_code=503, content={"detail": detail})

    # Legal holds fail closed: an unreadable hold store blocks retention and
    # hold edits until it is fixed (review finding 10#3).
    from docking_pro.compliance.pack.retention_policy import LegalHoldStoreError
    from docking_pro.compliance.retention import LegalHoldCheckError

    @app.exception_handler(LegalHoldStoreError)
    async def legal_hold_store_handler(_request: Request, exc: LegalHoldStoreError):
        detail = _store_error_detail(
            exc,
            "Legal holds could not be checked, so the operation was stopped. "
            "Ask an administrator to check the server log.",
        )
        return JSONResponse(status_code=503, content={"detail": detail})

    @app.exception_handler(LegalHoldCheckError)
    async def legal_hold_check_handler(_request: Request, exc: LegalHoldCheckError):
        detail = _store_error_detail(
            exc,
            "Legal holds could not be checked, so the operation was stopped. "
            "Ask an administrator to check the server log.",
        )
        return JSONResponse(status_code=503, content={"detail": detail})

    @app.get("/health")
    def health() -> dict[str, str]:
        return _health_payload()

    # Registered before GET /jobs/{job_id} so "active" is not read as a job id.
    @app.get("/jobs/active")
    def active_job(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        """Newest queued/running job for ``station_id`` the caller may read, or null.

        Lets the Run page restore its Cancel button and status badge after a
        browser refresh or an API restart, from the persistent job store.
        """
        caller = verify_and_resolve_api_caller(x_api_key)
        assert_api_caller_can_run(caller)
        _require_jobs_api()
        sid = str(station_id or "").strip()
        if not sid:
            raise AreneError("E3024", detail="GET /jobs/active requires station_id")
        assert_station_access(caller, sid)
        with _jobs_lock:
            merged = load_jobs()
            merged.update({k: dict(v) for k, v in _jobs.items()})
        candidates = [
            job
            for job in merged.values()
            if isinstance(job, dict)
            and str(job.get("station_id") or "") == sid
            and str(job.get("status") or "") in {"queued", "running"}
        ]
        candidates.sort(key=lambda j: str(j.get("created_at") or ""), reverse=True)
        for job in candidates:
            try:
                _assert_job_owner(job, api_key=x_api_key, caller=caller)
            except HTTPException:
                continue
            body = _redact_job_response(dict(job))
            position = _queue_position(str(job.get("job_id")), sid)
            if position is not None:
                body["queue_position"] = position
            return {"job": body}
        return {"job": None}

    @app.get("/jobs/{job_id}/events")
    def job_events(
        job_id: str,
        request: Request,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        from fastapi.responses import StreamingResponse

        caller = verify_and_resolve_api_caller(x_api_key)
        assert_api_caller_can_run(caller)
        _require_jobs_api()
        _enforce_rate_limit(
            scope="jobs_events",
            client_host=request.client.host if request.client else None,
            api_key=x_api_key,
            limit=sse_rate_limit,
            window_seconds=rate_limit_window_seconds,
            caller=caller,
        )
        terminal = {"completed", "completed_with_errors", "failed", "cancelled"}
        with _jobs_lock:
            owner_job = _jobs.get(job_id) or store_get_job(job_id)
        if not owner_job:
            raise AreneError("E3020", detail=f"No job {job_id} in the store", job_id=job_id)
        _assert_job_owner(owner_job, api_key=x_api_key, caller=caller)

        def _read_job() -> dict[str, Any] | None:
            with _jobs_lock:
                return _jobs.get(job_id) or store_get_job(job_id)

        async def event_stream():
            # 02#3: this used to be a sync generator, so Starlette ran every
            # tick in the shared anyio threadpool (40 threads by default) and
            # each tick blocked in time.sleep(1) — about 40 open streams on long
            # jobs occupied every worker thread, and /health, /jobs and every
            # other `def` route hung behind them. As an async generator the wait
            # costs no thread at all, and only the job read briefly borrows one.
            last_payload: dict[str, Any] | None = None
            deadline = time.time() + 3600
            while time.time() < deadline:
                job = await asyncio.to_thread(_read_job)
                if not job:
                    yield f"data: {json.dumps({'error': 'Job not found'})}\n\n"
                    return
                payload = {
                    "job_id": job_id,
                    "status": job.get("status"),
                    "run_id": job.get("run_id"),
                    "pipeline_status": job.get("pipeline_status"),
                    "error": job.get("error"),
                }
                if _api_redact_enabled():
                    error = payload.get("error")
                    if isinstance(error, str) and error:
                        payload["error"] = _redact_error_text(
                            error, _known_smiles_from_job(job)
                        )
                if payload != last_payload:
                    yield f"data: {json.dumps(payload)}\n\n"
                    last_payload = payload
                if str(job.get("status", "")) in terminal:
                    return
                await asyncio.sleep(1)

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    @app.post("/jobs/dry-run")
    def dry_run_job(
        payload: DockJobRequestModel,
        request: Request,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        caller = verify_and_resolve_api_caller(x_api_key)
        assert_api_caller_can_run(caller)
        _enforce_rate_limit(
            scope="jobs_dry_run",
            client_host=request.client.host if request.client else None,
            api_key=x_api_key,
            limit=dry_run_rate_limit,
            window_seconds=rate_limit_window_seconds,
            caller=caller,
        )
        _require_jobs_api()
        assert_station_id_required(caller, payload.station_id)
        if payload.station_id and not station_exists(payload.station_id):
            raise AreneError("E3023", detail=f"Unknown station_id: {payload.station_id}")
        assert_station_access(caller, payload.station_id)
        result = _validate_job_payload(payload, station_scope=True)
        if payload.station_id:
            from docking_pro.paths import active_station_context, clear_paths_cache
            from docking_pro.pipeline.config_utils import write_dry_run_passed

            with active_station_context(payload.station_id):
                clear_paths_cache()
                write_dry_run_passed(payload.station_id, bool(result.get("ok")))
        return result

    @app.post("/jobs")
    def submit_job(
        payload: DockJobRequestModel,
        request: Request,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, str]:
        caller = verify_and_resolve_api_caller(x_api_key)
        assert_api_caller_can_run(caller)
        _enforce_rate_limit(
            scope="jobs_submit",
            client_host=request.client.host if request.client else None,
            api_key=x_api_key,
            limit=jobs_rate_limit,
            window_seconds=rate_limit_window_seconds,
            caller=caller,
        )
        _require_jobs_api()

        assert_station_id_required(caller, payload.station_id)
        if payload.station_id and not station_exists(payload.station_id):
            raise AreneError("E3023", detail=f"Unknown station_id: {payload.station_id}")

        assert_station_access(caller, payload.station_id)

        if payload.run_validation:
            validation = _validate_job_payload(payload, station_scope=True)
            if not validation["ok"]:
                raise HTTPException(status_code=400, detail=validation)

        try:
            config = _build_runtime_config(payload)
            from docking_pro.pipeline.grid_box import assert_config_grids_allowed

            assert_config_grids_allowed(config)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        run_options = _run_options_from_payload(payload)
        temp_config = _write_temp_config(config)
        job_id = str(uuid.uuid4())

        from docking_pro.db.workspace_db import hash_user_api_key

        try:
            _set_job_fields(
                job_id,
                status="queued",
                run_id=None,
                station_id=payload.station_id,
                pipeline_status=None,
                error=None,
                # Persist only a SHA-256 of the key — never plaintext (N-001).
                submitted_api_key=hash_user_api_key(x_api_key) if x_api_key else None,
                submitted_by_email=caller.email if caller else None,
                request=payload.model_dump(),
                created_at=datetime.now(timezone.utc).isoformat(),
            )
        except (CorruptJobStoreError, JobStoreWriteError):
            # Not persisted, so never queued: drop the in-memory row and temp config.
            with _jobs_lock:
                _jobs.pop(job_id, None)
            Path(temp_config).unlink(missing_ok=True)
            raise

        _enqueue_job(job_id, temp_config, run_options, payload.station_id)
        return {"job_id": job_id, "status": "queued"}

    @app.post("/jobs/{job_id}/cancel")
    def cancel_job(job_id: str, x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> dict[str, Any]:
        """Cancel a queued or running docking job (cooperative in-process cancel)."""
        caller = verify_and_resolve_api_caller(x_api_key)
        assert_api_caller_can_run(caller)
        _require_jobs_api()
        with _jobs_lock:
            job = _jobs.get(job_id) or store_get_job(job_id)
        if not job:
            raise AreneError("E3020", detail=f"No job {job_id} in the store", job_id=job_id)
        _assert_job_owner(job, api_key=x_api_key, caller=caller)
        status = str(job.get("status") or "")
        if status in {"completed", "completed_with_errors", "failed", "cancelled"}:
            raise _already_finished(job_id, status)

        if status == "queued":
            removed = _job_queue.cancel_queued(job_id)
            if removed is not None:
                now = datetime.now(timezone.utc).isoformat()
                _set_job_fields(
                    job_id,
                    status="cancelled",
                    pipeline_status="cancelled",
                    error="Cancelled by user",
                    completed_at=now,
                )
                Path(removed[1]).unlink(missing_ok=True)
                return {
                    "job_id": job_id,
                    "status": "cancelled",
                    "cancelled": True,
                    "was_queued": True,
                }
            # Already dequeued — race with worker; fall through to running cancel.
            finished = _set_job_fields_unless_finished(job_id, cancel_requested=True)
            if finished is not None:
                raise _already_finished(job_id, finished)

        # Running (or about to run): cooperative cancel for the in-process worker.
        if _current_job_id == job_id or status in {"running", "queued"}:
            if status == "running":
                finished = _set_job_fields_unless_finished(
                    job_id, cancel_requested=True, status="cancelled", pipeline_status="cancelled"
                )
            else:
                # The worker has dequeued this job but has not changed it to
                # running yet. Keep the durable state queued until the worker
                # observes cancel_requested; otherwise another process can
                # mistake a still-executing job for a terminal cancellation.
                finished = _set_job_fields_unless_finished(job_id, cancel_requested=True)
            if finished is not None:
                # The job finished after the snapshot above: keep its real
                # status and do not cancel anything (02#4 path A).
                raise _already_finished(job_id, finished)
            # Only this job's scope: a job queued in the store but not running
            # in this process (02#4 path B), or one that finished meanwhile,
            # cancels nothing else.
            request_job_cancel(job_id)
            # Prefer marking the run folder cancelled when we already know the run_id
            run_id = job.get("run_id") or job.get("checkpoint_run_id")
            if run_id:
                try:
                    from docking_pro.paths import active_station_context, clear_paths_cache, rel
                    from docking_pro.workflow.run_manager import mark_run_cancelled

                    with active_station_context(job.get("station_id")):
                        clear_paths_cache()
                        try:
                            mark_run_cancelled(rel("runs", str(run_id)), "Cancelled by user")
                        finally:
                            clear_paths_cache()
                except Exception:
                    logger.exception("Could not mark run cancelled after cancel")
            return {
                "job_id": job_id,
                "status": "cancelled",
                "cancelled": True,
                "cancel_requested": True,
                "previous_status": status if status == "running" else "queued",
            }

        raise AreneError(
            "E3022",
            detail=f"Cancel refused: job {job_id} is in status {status}",
            fields={"job_status": status},
            job_id=job_id,
        )

    @app.get("/jobs/{job_id}")
    def get_job_status(job_id: str, x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> dict[str, Any]:
        caller = verify_and_resolve_api_caller(x_api_key)
        assert_api_caller_can_run(caller)
        _require_jobs_api()
        with _jobs_lock:
            job = _jobs.get(job_id) or store_get_job(job_id)
        if not job:
            raise AreneError("E3020", detail=f"No job {job_id} in the store", job_id=job_id)
        _assert_job_owner(job, api_key=x_api_key, caller=caller)
        body = _redact_job_response(dict(job))
        position = _queue_position(job_id, job.get("station_id"))
        if position is not None:
            body["queue_position"] = position
        return body

    @app.get("/jobs/{job_id}/results")
    def get_job_results(job_id: str, x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> dict[str, Any]:
        caller = verify_and_resolve_api_caller(x_api_key)
        assert_api_caller_can_run(caller)
        _require_jobs_api()
        with _jobs_lock:
            job = _jobs.get(job_id) or store_get_job(job_id)
        if not job:
            raise AreneError("E3020", detail=f"No job {job_id} in the store", job_id=job_id)
        _assert_job_owner(job, api_key=x_api_key, caller=caller)

        job_status = job.get("status")
        if job_status not in {"completed", "completed_with_errors"}:
            raise _no_results_yet(job_id, job_status)

        from docking_pro.paths import active_station_context, clear_paths_cache, rel

        station_id = job.get("station_id")
        with active_station_context(station_id):
            clear_paths_cache()
            try:
                run_id = job.get("run_id")
                # Fail closed when run-scoped: never attribute the station-wide
                # summary to this job's run_id (NEW-002).
                if run_id:
                    summary = rel("runs", str(run_id), "docking_summary_report.txt")
                else:
                    summary = rel("results", "docking_summary_report.txt")
                if not summary.is_file():
                    raise AreneError(
                        "E4013",
                        detail=f"No summary report on disk for job {job_id}",
                        job_id=job_id,
                        run_id=str(run_id or ""),
                    )

                summary_text = summary.read_text(encoding="utf-8")
                payload: dict[str, Any] = {
                    "job_id": job_id,
                    "run_id": run_id,
                    "station_id": station_id,
                    "status": job_status,
                    "pipeline_status": job.get("pipeline_status"),
                    "summary_report": _redact_summary_report(
                        summary_text,
                        _known_smiles_from_job(job),
                    ),
                }
                if job_status == "completed_with_errors":
                    warning = job.get("error") or "Pipeline completed with errors"
                    if _api_redact_enabled():
                        warning = _redact_error_text(str(warning), _known_smiles_from_job(job))
                    payload["warning"] = warning
                return payload
            finally:
                clear_paths_cache()

    @app.post("/desktop/auth")
    def desktop_auth(request: Request, body: dict[str, Any]) -> dict[str, str]:
        """Desktop OAuth handoff (ADR-001 Model C, Enterprise SSO only).

        Accepts a verified OIDC id_token from the Tauri desktop process,
        verifies it against the IdP's JWKS, and returns a one-use
        ``desktop_auth_code`` (UUID, 60 s TTL).  The desktop WebView then
        navigates to ``<streamlit_url>/?desktop_auth_code=<uuid>`` to
        establish the Streamlit session.

        This endpoint does **not** require an X-API-Key — it is protected by
        the cryptographic id_token verification against the IdP's public keys.
        It is a no-op on non-Enterprise installs.
        """
        from docking_pro.shared.desktop_sso import (
            handle_desktop_auth_request,
            IdTokenVerificationError,
            parse_remember_me_flag,
        )
        from docking_pro.shared.sso import sso_active

        _enforce_rate_limit(
            scope="desktop_auth",
            client_host=request.client.host if request.client else None,
            api_key=None,
            limit=desktop_rate_limit,
            window_seconds=rate_limit_window_seconds,
            desktop_client_id=request.headers.get("X-Arene-Desktop"),
        )

        if not sso_active():
            raise HTTPException(status_code=403, detail="Enterprise SSO is not enabled on this server")

        provider = str(body.get("provider", "") or "").strip()
        id_token = str(body.get("id_token", "") or "").strip()
        nonce = str(body.get("nonce", "") or "").strip()
        remember_me = parse_remember_me_flag(body.get("remember_me"))

        if not provider or not id_token or not nonce:
            raise HTTPException(
                status_code=400,
                detail="Request must include 'provider', 'id_token', and 'nonce'",
            )

        try:
            desktop_auth_code, desktop_session_token = handle_desktop_auth_request(
                provider,
                id_token,
                nonce,
                remember_me=remember_me,
            )
        except IdTokenVerificationError as exc:
            logger.warning("Desktop auth failed: %s", exc)
            raise HTTPException(status_code=401, detail=str(exc)) from exc

        payload: dict[str, str] = {"desktop_auth_code": desktop_auth_code}
        if desktop_session_token:
            payload["desktop_session_token"] = desktop_session_token
        return payload

    @app.post("/desktop/session")
    def desktop_session_refresh(request: Request, body: dict[str, Any]) -> dict[str, str]:
        """Exchange a saved desktop session token for a fresh desktop_auth_code."""
        from docking_pro.shared.desktop_sso import handle_desktop_session_refresh, IdTokenVerificationError
        from docking_pro.shared.sso import sso_active

        _enforce_rate_limit(
            scope="desktop_session",
            client_host=request.client.host if request.client else None,
            api_key=None,
            limit=desktop_rate_limit,
            window_seconds=rate_limit_window_seconds,
            desktop_client_id=request.headers.get("X-Arene-Desktop"),
        )

        if not sso_active():
            raise HTTPException(status_code=403, detail="Enterprise SSO is not enabled on this server")

        session_token = str(body.get("desktop_session_token", "") or "").strip()
        if not session_token:
            raise HTTPException(status_code=400, detail="Request must include 'desktop_session_token'")

        try:
            desktop_auth_code = handle_desktop_session_refresh(session_token)
        except IdTokenVerificationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

        return {"desktop_auth_code": desktop_auth_code}

    @app.post("/desktop/session/revoke")
    def desktop_session_revoke(request: Request, body: dict[str, Any]) -> dict[str, bool]:
        """Revoke a saved desktop session token (secure logout on this device)."""
        from docking_pro.shared.desktop_sso import revoke_desktop_session_token
        from docking_pro.shared.sso import sso_active

        _enforce_rate_limit(
            scope="desktop_session_revoke",
            client_host=request.client.host if request.client else None,
            api_key=None,
            limit=desktop_rate_limit,
            window_seconds=rate_limit_window_seconds,
            desktop_client_id=request.headers.get("X-Arene-Desktop"),
        )

        if not sso_active():
            raise HTTPException(status_code=403, detail="Enterprise SSO is not enabled on this server")

        session_token = str(body.get("desktop_session_token", "") or "").strip()
        if not session_token:
            raise HTTPException(status_code=400, detail="Request must include 'desktop_session_token'")

        revoked = revoke_desktop_session_token(session_token)
        return {"revoked": revoked}

    @app.get("/jobs/{job_id}/results/screening")
    def get_job_screening_results(
        job_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        limit: int = 1000,
        offset: int = 0,
    ) -> dict[str, Any]:
        caller = verify_and_resolve_api_caller(x_api_key)
        assert_api_caller_can_run(caller)
        _require_jobs_api()
        with _jobs_lock:
            job = _jobs.get(job_id) or store_get_job(job_id)
        if not job:
            raise AreneError("E3020", detail=f"No job {job_id} in the store", job_id=job_id)
        _assert_job_owner(job, api_key=x_api_key, caller=caller)
        job_status = job.get("status")
        if job_status not in {"completed", "completed_with_errors"}:
            raise _no_results_yet(job_id, job_status)
        if limit < 1:
            raise HTTPException(status_code=400, detail="limit must be >= 1")
        if offset < 0:
            raise HTTPException(status_code=400, detail="offset must be >= 0")
        page_limit = min(int(limit), 5000)
        page_offset = int(offset)
        # Load the full run-scoped set for an accurate total_count, then page in memory.
        # Unscoped station-wide scans still use an internal row cap inside _load_screening_rows.
        rows = _load_screening_rows(job, limit=None)
        total_count = len(rows)
        page = rows[page_offset : page_offset + page_limit]
        return {
            "job_id": job_id,
            "run_id": job.get("run_id"),
            "station_id": job.get("station_id"),
            "status": job_status,
            "row_count": len(page),
            "total_count": total_count,
            "limit": page_limit,
            "offset": page_offset,
            "screening_results": page,
        }

    try:
        from docking_pro.desktop_launch import remember_running_api

        remember_running_api()
    except Exception:
        logger.debug("Could not stamp the active desktop UI URL", exc_info=True)

    return app


def main() -> None:
    import uvicorn

    _log_startup_warnings()
    host = os.environ.get("DOCKING_PRO_API_BIND", "127.0.0.1")
    port = int(os.environ.get("DOCKING_PRO_API_PORT", "8000"))
    # Live-reload Python when developing against bind-mounted src/ (desktop WSL).
    reload = os.environ.get("DOCKING_PRO_API_RELOAD", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    } or os.environ.get("DOCKING_PRO_USE_PREBUILT", "true").strip().lower() in {
        "0",
        "false",
        "no",
        "off",
    }
    if reload:
        # Factory path required for uvicorn --reload.
        from pathlib import Path

        here = Path(__file__).resolve()
        reload_dirs = [
            str(path)
            for path in (Path("/app/src"), here.parents[2], here.parents[1])
            if path.is_dir()
        ]
        uvicorn.run(
            "docking_pro.api.server:create_app",
            factory=True,
            host=host,
            port=port,
            reload=True,
            reload_dirs=reload_dirs or ["src"],
        )
    else:
        uvicorn.run(create_app(recover_jobs=True), host=host, port=port)


if __name__ == "__main__":
    main()

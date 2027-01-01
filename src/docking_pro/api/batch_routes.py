"""Batch CSV queue + cloud batch routes for the React UI (Prompt 4).

Mounted onto the workspace router. Wraps ``queue_runner`` and
``cloud.job_submitter`` without Streamlit session state.
"""

from __future__ import annotations

import csv
import io
import threading
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Header, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from docking_pro.api.auth import (
    ApiCaller,
    api_rbac_active,
    assert_station_access,
    assert_station_id_required,
)
from docking_pro.api.upload_limits import batch_csv_max_bytes, read_upload_capped
from docking_pro.batch.queue_runner import (
    checkpoint_finished_count,
    clear_batch_checkpoint,
    load_batch_checkpoint,
    parse_ligand_csv,
    run_batch_queue,
)
from docking_pro.licensing.rbac import Permission, has_permission
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import active_station_context, clear_paths_cache, is_safe_path_component, rel
from docking_pro.pipeline.cancel import PipelineCancelledError, request_batch_cancel
from docking_pro.pipeline.run_lock import PipelineLockError
from docking_pro.pipeline.config_utils import active_receptor_names
from docking_pro.workflow.pre_dock_filter import filter_ligands_pre_dock
from docking_pro.workspace.manager import station_exists, validate_station_id

logger = get_logger(__name__)

MAX_BATCH_DISPLAY_ROWS = 500
_workers_lock = threading.Lock()
_batch_workers: dict[str, "_BatchWorker"] = {}


def _load_master(station_id: str) -> dict[str, Any]:
    from docking_pro.pipeline.config_utils import load_master_config

    return dict(load_master_config(station_id))


def _require_feature(feature: Feature, label: str) -> None:
    if not get_tier_manager().is_feature_enabled(feature):
        tier_hint = "Enterprise" if feature == Feature.CLOUD_BATCH else "Pro"
        raise HTTPException(status_code=403, detail=f"{label} requires {tier_hint} tier or higher")


def _station_guard(station_id: str, caller: ApiCaller | None) -> str:
    try:
        station_id = validate_station_id(station_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    assert_station_id_required(caller, station_id)
    assert_station_access(caller, station_id)
    if not station_exists(station_id):
        raise HTTPException(status_code=404, detail="Station not found")
    return station_id


def _require_permission(caller: ApiCaller | None, permission: Permission, label: str) -> None:
    if caller is None or not getattr(caller, "rbac_enforced", False):
        return
    if not has_permission(caller.role, permission):
        raise HTTPException(status_code=403, detail=f"{label} requires {permission.value} permission")


def _checkpoint_summary(checkpoint: dict[str, Any] | None) -> dict[str, Any] | None:
    if not checkpoint:
        return None
    remaining = checkpoint.get("remaining_ligands") or {}
    pending = checkpoint.get("pending_ligands") or {}
    return {
        "receptor_name": checkpoint.get("receptor_name"),
        "total": int(checkpoint.get("total") or 0),
        "completed": checkpoint_finished_count(checkpoint),
        "status": checkpoint.get("status") or "paused",
        "remaining_count": len(remaining) if isinstance(remaining, dict) else 0,
        "pending_count": len(pending) if isinstance(pending, dict) else 0,
        "results_count": len(checkpoint.get("results") or []),
    }


@dataclass
class _BatchWorker:
    station_id: str
    thread: threading.Thread
    progress: list[tuple[int, int, str, str]] = field(default_factory=list)
    holder: dict[str, Any] = field(default_factory=dict)
    top_n: int = 0
    receptor_name: str = ""
    launched: bool = False

    @property
    def running(self) -> bool:
        # 04#7: a worker that holds the station's slot but whose thread has not
        # been started yet still counts as running. Otherwise a second
        # ``batch/start`` arriving between registration and ``Thread.start()``
        # sees an idle slot, launches a second queue over the same station, and
        # replaces this worker in the registry — leaving the first batch running
        # with nothing tracking or cancelling it.
        return not self.launched or self.thread.is_alive()


def _current_run_has_no_results(station_id: str) -> bool:
    """True while this station's batch has not written a results file.

    Download must not return an older CSV after a cancel, lock, or failure
    that produced no file. A finished run that wrote one is allowed through.
    """
    worker = _get_worker(station_id)
    if worker is None:
        return False
    return not bool(worker.holder.get("wrote_results"))


def _get_worker(station_id: str) -> _BatchWorker | None:
    with _workers_lock:
        worker = _batch_workers.get(station_id)
        if worker and not worker.running and worker.holder.get("done"):
            return worker
        if worker and not worker.running:
            _batch_workers.pop(station_id, None)
            return None
        return worker


def _plain_status_text(message: object) -> str:
    """Lock text uses markdown markers; the batch card shows plain text."""
    return str(message).replace("**", "").replace("`", "")


def _run_batch_worker(
    *,
    station_id: str,
    ligands: dict[str, str],
    receptor_name: str,
    receptor_info: dict[str, Any],
    enable_plip: bool,
    docking_params: dict[str, Any],
    workflow_cfg: dict[str, Any],
    resume: bool,
    skip_pre_dock_filter: bool,
    progress_updates: list[tuple[int, int, str, str]],
    result_holder: dict[str, Any],
) -> None:
    def _callback(current: int, total: int, ligand_id: str, status: str) -> None:
        progress_updates.append((current, total, ligand_id, status))

    from docking_pro.pipeline.cancel import batch_cancel_scope

    try:
        # This station's own batch cancel scope (04#4): cancelling another
        # station's batch, or starting one, never touches this one.
        with batch_cancel_scope(station_id), active_station_context(station_id):
            clear_paths_cache()
            stale_results = rel("results", "batch_results.csv")
            if stale_results.is_file():
                stale_results.unlink()
            df = run_batch_queue(
                ligands,
                receptor_name=receptor_name,
                receptor_info=receptor_info,
                enable_plip=enable_plip,
                docking_params=docking_params,
                workflow=workflow_cfg,
                progress_callback=_callback,
                resume=resume,
                skip_pre_dock_filter=skip_pre_dock_filter,
            )
        records = (
            df.where(df.notna(), None).to_dict(orient="records") if df is not None else []
        )
        result_holder["df_records"] = records
        result_holder["wrote_results"] = True
        failed = [
            row
            for row in records
            if isinstance(row, dict) and str(row.get("status") or "") == "failed"
        ]
        if failed:
            detail = str(failed[0].get("error") or "").strip() or "Batch chunk failed"
            result_holder["error"] = _plain_status_text(detail)
            result_holder["error_type"] = "BatchChunkError"
            result_holder["outcome"] = "failed"
        else:
            result_holder["error"] = None
            result_holder["error_type"] = None
            result_holder["outcome"] = "completed"
    except PipelineCancelledError as exc:
        result_holder["error"] = _plain_status_text(exc)
        result_holder["error_type"] = type(exc).__name__
        result_holder["outcome"] = "cancelled"
        result_holder["wrote_results"] = False
    except PipelineLockError as exc:
        result_holder["error"] = _plain_status_text(exc)
        result_holder["error_type"] = type(exc).__name__
        result_holder["outcome"] = "locked"
        result_holder["wrote_results"] = False
    except Exception as exc:
        logger.exception("Batch queue failed for station %s", station_id)
        result_holder["error"] = _plain_status_text(exc)
        result_holder["error_type"] = type(exc).__name__
        result_holder["outcome"] = "failed"
        result_holder["wrote_results"] = False
    finally:
        result_holder["done"] = True


class BatchStartBody(BaseModel):
    receptor_name: str
    ligands: dict[str, str] | None = None
    resume: bool = False
    top_n: int = 0
    enable_plip: bool | None = None
    skip_pre_dock_filter: bool = False
    cloud: bool | None = None
    cloud_backend: str | None = None


class CloudSubmitBody(BaseModel):
    receptor_name: str
    ligands: dict[str, str]
    backend: str = Field(default="slurm")
    enable_plip: bool | None = None


def register_batch_routes(router: APIRouter, *, auth_fn) -> None:
    """Attach Prompt-4 batch / cloud endpoints to ``router``."""

    @router.get("/stations/{station_id}/batch/capabilities")
    def batch_capabilities(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        tm = get_tier_manager()
        role = getattr(caller, "role", None) if caller else None
        rbac = bool(caller and getattr(caller, "rbac_enforced", False))
        perms = {
            "run_jobs": (not rbac) or (role is not None and has_permission(role, Permission.RUN_JOBS)),
            "manage_cloud_batch": (not rbac)
            or (role is not None and has_permission(role, Permission.MANAGE_CLOUD_BATCH)),
            "manage_aws": (not rbac)
            or (role is not None and has_permission(role, Permission.MANAGE_AWS_CREDENTIALS)),
        }
        return {
            "station_id": station_id,
            "tier": tm.tier.value if hasattr(tm.tier, "value") else str(tm.tier),
            "max_batch_ligands": tm.limits.max_batch_ligands,
            "cloud_backends": list(tm.limits.cloud_backends),
            "features": {
                "local_batch": tm.is_feature_enabled(Feature.LOCAL_BATCH),
                "cloud_batch": tm.is_feature_enabled(Feature.CLOUD_BATCH),
                "plip": tm.is_feature_enabled(Feature.PLIP),
            },
            "permissions": perms,
            "max_display_rows": MAX_BATCH_DISPLAY_ROWS,
        }

    @router.get("/stations/{station_id}/batch/checkpoint")
    def get_checkpoint(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.LOCAL_BATCH, "Batch CSV queue")
        with active_station_context(station_id):
            clear_paths_cache()
            checkpoint = load_batch_checkpoint()
        return {"checkpoint": _checkpoint_summary(checkpoint), "raw": checkpoint}

    @router.delete("/stations/{station_id}/batch/checkpoint")
    def delete_checkpoint(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.LOCAL_BATCH, "Batch CSV queue")
        _require_permission(caller, Permission.RUN_JOBS, "Clear batch checkpoint")
        with active_station_context(station_id):
            clear_paths_cache()
            clear_batch_checkpoint()
        return {"ok": True}

    @router.post("/stations/{station_id}/batch/csv/parse")
    async def parse_csv(
        station_id: str,
        file: UploadFile = File(...),
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.LOCAL_BATCH, "Batch CSV queue")
        raw = await read_upload_capped(
            file, max_bytes=batch_csv_max_bytes(), label="Batch CSV upload"
        )
        if not raw:
            raise HTTPException(status_code=400, detail="Empty CSV upload")
        suffix = Path(file.filename or "batch.csv").suffix or ".csv"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(raw)
            tmp_path = Path(tmp.name)
        try:
            with active_station_context(station_id):
                clear_paths_cache()
                ligands, errors, warnings = parse_ligand_csv(tmp_path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            tmp_path.unlink(missing_ok=True)

        master = _load_master(station_id)
        workflow_cfg = master.get("workflow") or {}
        filtered = ligands
        skip_messages: list[str] = []
        if ligands:
            filtered, skip_messages = filter_ligands_pre_dock(
                ligands,
                skip_pains=bool(workflow_cfg.get("pre_dock_filter_pains", True)),
                max_sa_score=float(workflow_cfg.get("pre_dock_max_sa", 6.0)),
                skip_sa=not bool(workflow_cfg.get("pre_dock_filter_sa", True)),
            )
        return {
            "ligands": ligands,
            "filtered_ligands": filtered,
            "errors": errors,
            "warnings": warnings,
            "skip_messages": skip_messages[:50],
            "skip_count": len(skip_messages),
            "count": len(ligands),
            "filtered_count": len(filtered),
        }

    @router.post("/stations/{station_id}/batch/start")
    def start_batch(
        station_id: str,
        body: BatchStartBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.LOCAL_BATCH, "Batch CSV queue")
        _require_permission(caller, Permission.RUN_JOBS, "Run batch queue")

        existing = _get_worker(station_id)
        if existing and existing.running:
            raise HTTPException(status_code=409, detail="A batch queue is already running on this station")

        master = _load_master(station_id)
        receptors = master.get("receptors") or {}
        active = active_receptor_names(receptors)
        receptor_name = (body.receptor_name or "").strip()
        if receptor_name not in active:
            raise HTTPException(status_code=400, detail="Select an active target receptor for batch screening")
        receptor_info = dict(receptors.get(receptor_name) or {})
        docking_params = dict(master.get("docking_params") or {})
        workflow_cfg = dict(master.get("workflow") or {})
        enable_plip = (
            bool(body.enable_plip)
            if body.enable_plip is not None
            else bool(workflow_cfg.get("run_enable_plip"))
        )

        ligands: dict[str, str] = {}
        resume = bool(body.resume)
        with active_station_context(station_id):
            clear_paths_cache()
            checkpoint = load_batch_checkpoint() if resume else None

        if resume:
            if not checkpoint:
                raise HTTPException(status_code=400, detail="No batch checkpoint to resume")
            ligands = dict(checkpoint.get("pending_ligands") or {})
            ligands.update(checkpoint.get("remaining_ligands") or {})
            ck_receptor = str(checkpoint.get("receptor_name") or "")
            if ck_receptor and ck_receptor != receptor_name:
                raise HTTPException(
                    status_code=400,
                    detail=f"Checkpoint receptor '{ck_receptor}' does not match '{receptor_name}'",
                )
            if not ligands:
                raise HTTPException(status_code=400, detail="No ligands left to resume")
        else:
            ligands = dict(body.ligands or {})
            if not ligands:
                raise HTTPException(status_code=400, detail="Upload or provide ligands to queue")
            if not body.skip_pre_dock_filter:
                ligands, _ = filter_ligands_pre_dock(
                    ligands,
                    skip_pains=bool(workflow_cfg.get("pre_dock_filter_pains", True)),
                    max_sa_score=float(workflow_cfg.get("pre_dock_max_sa", 6.0)),
                    skip_sa=not bool(workflow_cfg.get("pre_dock_filter_sa", True)),
                )
            if not ligands:
                raise HTTPException(status_code=400, detail="All ligands were filtered out before docking")

        unsafe_ids = sorted(str(name) for name in ligands if not is_safe_path_component(name))
        if unsafe_ids:
            raise HTTPException(
                status_code=400,
                detail="Invalid ligand id(s) — names cannot contain '/' or '\\', a drive prefix, "
                "control characters, or be '.' / '..': " + ", ".join(repr(n) for n in unsafe_ids[:20]),
            )

        max_ligands = get_tier_manager().limits.max_batch_ligands
        if max_ligands and len(ligands) > max_ligands:
            raise HTTPException(
                status_code=400,
                detail=f"Batch exceeds tier limit of {max_ligands} ligands ({len(ligands)} provided)",
            )

        # Cloud path when requested or workflow cloud_backend is set.
        # cloud=true with a local backend must not fall through into the local queue.
        cloud_backend = (body.cloud_backend or workflow_cfg.get("cloud_backend") or "local").strip().lower()
        if body.cloud is True:
            use_cloud = True
        elif body.cloud is False:
            use_cloud = False
        else:
            use_cloud = cloud_backend not in ("", "local")
        if use_cloud and cloud_backend in ("", "local"):
            raise HTTPException(
                status_code=400,
                detail="Select Slurm or AWS before submitting a cloud batch.",
            )
        if use_cloud and cloud_backend not in ("", "local"):
            _require_feature(Feature.CLOUD_BATCH, "Cloud batch")
            _require_permission(caller, Permission.MANAGE_CLOUD_BATCH, "Submit cloud batch")
            if cloud_backend == "aws":
                _require_permission(caller, Permission.MANAGE_AWS_CREDENTIALS, "AWS Batch submission")
            from docking_pro.cloud.job_submitter import submit_batch

            with active_station_context(station_id):
                clear_paths_cache()
                try:
                    submission = submit_batch(
                        {
                            "project_name": master.get("project_name"),
                            "docking_params": docking_params,
                            "workflow": workflow_cfg,
                        },
                        ligands,
                        backend=cloud_backend,
                        receptor_name=receptor_name,
                        receptor_info=receptor_info,
                        enable_plip=enable_plip,
                    )
                except Exception as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
            return {"mode": "cloud", "submission": submission}

        progress_updates: list[tuple[int, int, str, str]] = []
        result_holder: dict[str, Any] = {"done": False, "progress_ref": progress_updates}
        thread = threading.Thread(
            target=_run_batch_worker,
            kwargs={
                "station_id": station_id,
                "ligands": ligands,
                "receptor_name": receptor_name,
                "receptor_info": receptor_info,
                "enable_plip": enable_plip,
                "docking_params": docking_params,
                "workflow_cfg": workflow_cfg,
                "resume": resume,
                "skip_pre_dock_filter": resume or body.skip_pre_dock_filter,
                "progress_updates": progress_updates,
                "result_holder": result_holder,
            },
            daemon=True,
            name=f"batch-{station_id}",
        )
        worker = _BatchWorker(
            station_id=station_id,
            thread=thread,
            progress=progress_updates,
            holder=result_holder,
            top_n=int(body.top_n or 0),
            receptor_name=receptor_name,
        )
        # 04#7: claim the station's slot and re-check in the same critical
        # section. The early check above only fails fast; on its own it left a
        # window in which two concurrent starts both passed it and both
        # launched.
        with _workers_lock:
            current = _batch_workers.get(station_id)
            if current is not None and current.running:
                raise HTTPException(
                    status_code=409, detail="A batch queue is already running on this station"
                )
            _batch_workers[station_id] = worker
        try:
            # Start first, then flag: while ``launched`` is False ``running``
            # is True, so a status/cancel poll in between cannot see a dead
            # thread and de-register a live batch.
            thread.start()
            worker.launched = True
        except BaseException:
            with _workers_lock:
                if _batch_workers.get(station_id) is worker:
                    _batch_workers.pop(station_id, None)
            raise
        return {
            "mode": "local",
            "running": True,
            "ligand_count": len(ligands),
            "receptor_name": receptor_name,
            "resume": resume,
        }

    @router.post("/stations/{station_id}/batch/cancel")
    def cancel_batch(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.LOCAL_BATCH, "Batch CSV queue")
        _require_permission(caller, Permission.RUN_JOBS, "Cancel batch")
        worker = _get_worker(station_id)
        if not worker or not worker.running:
            raise HTTPException(status_code=404, detail="No running batch queue on this station")
        request_batch_cancel(station_id)
        return {"ok": True, "message": "Cancellation requested — finishing current ligand, then stopping."}

    @router.get("/stations/{station_id}/batch/status")
    def batch_status(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.LOCAL_BATCH, "Batch CSV queue")
        worker = _get_worker(station_id)
        with active_station_context(station_id):
            clear_paths_cache()
            checkpoint = _checkpoint_summary(load_batch_checkpoint())

        if worker is None:
            return {
                "running": False,
                "done": False,
                "outcome": None,
                "progress": None,
                "error": None,
                "results": [],
                "checkpoint": checkpoint,
            }

        progress = None
        if worker.progress:
            current, total, ligand_id, status = worker.progress[-1]
            progress = {
                "current": current,
                "total": total,
                "ligand_id": ligand_id,
                "status": status,
                "updates": len(worker.progress),
            }

        done = bool(worker.holder.get("done")) and not worker.running
        results = worker.holder.get("df_records") or []
        if done and isinstance(results, list) and worker.top_n > 0:
            scored = [
                r
                for r in results
                if isinstance(r, dict) and r.get("docking_score_kcal_mol") is not None
            ]
            scored.sort(key=lambda r: float(r["docking_score_kcal_mol"]))
            results = scored[: worker.top_n]

        return {
            "running": worker.running,
            "done": done,
            "outcome": worker.holder.get("outcome"),
            "progress": progress,
            "error": worker.holder.get("error"),
            "error_type": worker.holder.get("error_type"),
            "results": results[:MAX_BATCH_DISPLAY_ROWS] if done else [],
            "results_total": len(worker.holder.get("df_records") or []) if done else 0,
            "top_n": worker.top_n,
            "receptor_name": worker.receptor_name,
            "checkpoint": checkpoint,
        }

    @router.get("/stations/{station_id}/batch/results")
    def batch_results(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        top_n: int = 0,
        limit: int = MAX_BATCH_DISPLAY_ROWS,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.LOCAL_BATCH, "Batch CSV queue")
        limit = max(1, min(int(limit or MAX_BATCH_DISPLAY_ROWS), MAX_BATCH_DISPLAY_ROWS))
        if _current_run_has_no_results(station_id):
            return {"rows": [], "total": 0, "truncated": False}
        with active_station_context(station_id):
            clear_paths_cache()
            path = rel("results", "batch_results.csv")
            if not path.is_file():
                return {"rows": [], "total": 0}
            with path.open(newline="", encoding="utf-8") as fh:
                rows = [dict(row) for row in csv.DictReader(fh)]
        if top_n > 0:
            scored = [r for r in rows if r.get("docking_score_kcal_mol") not in (None, "")]
            try:
                scored.sort(key=lambda r: float(r["docking_score_kcal_mol"]))
            except (TypeError, ValueError):
                pass
            rows = scored[: int(top_n)]
        return {"rows": rows[:limit], "total": len(rows), "truncated": len(rows) > limit}

    @router.get("/stations/{station_id}/batch/results/download")
    def batch_results_download(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        top_n: int = 0,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.LOCAL_BATCH, "Batch CSV queue")
        if _current_run_has_no_results(station_id):
            raise HTTPException(status_code=404, detail="No batch results CSV for this run")
        with active_station_context(station_id):
            clear_paths_cache()
            path = rel("results", "batch_results.csv")
            if not path.is_file():
                raise HTTPException(status_code=404, detail="No batch results CSV yet")
            text = path.read_text(encoding="utf-8")
        if top_n > 0:
            reader = csv.DictReader(io.StringIO(text))
            fieldnames = reader.fieldnames or ["ligand_id", "smiles", "status"]
            rows = list(reader)
            scored = [r for r in rows if r.get("docking_score_kcal_mol") not in (None, "")]
            try:
                scored.sort(key=lambda r: float(r["docking_score_kcal_mol"]))
            except (TypeError, ValueError):
                pass
            buf = io.StringIO()
            writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(scored[: int(top_n)])
            text = buf.getvalue()
            filename = f"{station_id}_batch_top{top_n}.csv"
        else:
            filename = f"{station_id}_batch_results.csv"
        return Response(
            content=text.encode("utf-8"),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # ── Cloud batch ──────────────────────────────────────────────────────────

    @router.post("/stations/{station_id}/cloud/batch/submit")
    def cloud_submit(
        station_id: str,
        body: CloudSubmitBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.CLOUD_BATCH, "Cloud batch")
        _require_permission(caller, Permission.MANAGE_CLOUD_BATCH, "Submit cloud batch")
        backend = (body.backend or "slurm").strip().lower()
        if backend == "aws":
            _require_permission(caller, Permission.MANAGE_AWS_CREDENTIALS, "AWS Batch submission")
        if backend not in get_tier_manager().limits.cloud_backends:
            raise HTTPException(status_code=403, detail=f"Cloud backend '{backend}' not available on this tier")
        if not body.ligands:
            raise HTTPException(status_code=400, detail="ligands required")

        master = _load_master(station_id)
        receptors = master.get("receptors") or {}
        receptor_name = body.receptor_name.strip()
        if receptor_name not in active_receptor_names(receptors):
            raise HTTPException(status_code=400, detail="Select an active target receptor")
        workflow_cfg = dict(master.get("workflow") or {})
        enable_plip = (
            bool(body.enable_plip)
            if body.enable_plip is not None
            else bool(workflow_cfg.get("run_enable_plip"))
        )
        from docking_pro.cloud.job_submitter import submit_batch

        with active_station_context(station_id):
            clear_paths_cache()
            try:
                submission = submit_batch(
                    {
                        "project_name": master.get("project_name"),
                        "docking_params": master.get("docking_params") or {},
                        "workflow": workflow_cfg,
                    },
                    dict(body.ligands),
                    backend=backend,
                    receptor_name=receptor_name,
                    receptor_info=dict(receptors.get(receptor_name) or {}),
                    enable_plip=enable_plip,
                )
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"submission": submission}

    @router.get("/stations/{station_id}/cloud/jobs")
    def list_cloud_jobs(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.CLOUD_BATCH, "Cloud batch")
        with active_station_context(station_id):
            clear_paths_cache()
            jobs_dir = rel("results", "cloud_jobs")
            jobs: list[dict[str, Any]] = []
            if jobs_dir.is_dir():
                for path in sorted(jobs_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                    try:
                        import json

                        jobs.append(json.loads(path.read_text(encoding="utf-8")))
                    except (OSError, ValueError):
                        continue
        return {"jobs": jobs[:50]}

    @router.get("/stations/{station_id}/cloud/jobs/{job_id}")
    def get_cloud_job(
        station_id: str,
        job_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.CLOUD_BATCH, "Cloud batch")
        from docking_pro.cloud.job_submitter import load_cloud_job

        with active_station_context(station_id):
            clear_paths_cache()
            job = load_cloud_job(Path(job_id).name)
        if not job:
            raise HTTPException(status_code=404, detail="Cloud job not found")
        return {"job": job}

    @router.post("/stations/{station_id}/cloud/jobs/{job_id}/poll")
    def poll_cloud_job_route(
        station_id: str,
        job_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.CLOUD_BATCH, "Cloud batch")
        from docking_pro.cloud.job_submitter import load_cloud_job, poll_cloud_job, update_cloud_job_status

        with active_station_context(station_id):
            clear_paths_cache()
            job = load_cloud_job(Path(job_id).name)
            if not job:
                raise HTTPException(status_code=404, detail="Cloud job not found")
            status = poll_cloud_job(job)
            update_cloud_job_status(Path(job_id).name, status)
            refreshed = load_cloud_job(Path(job_id).name) or job
        return {"job": refreshed, "status": status}

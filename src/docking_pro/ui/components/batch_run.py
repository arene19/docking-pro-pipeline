"""Batch CSV docking queue UI."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from docking_pro.batch.queue_runner import (
    checkpoint_finished_count,
    clear_batch_checkpoint,
    load_batch_checkpoint,
    run_batch_queue,
)
from docking_pro.licensing.rbac import Permission
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.paths import rel
from docking_pro.pipeline.cancel import PipelineCancelledError, batch_cancel_scope, request_batch_cancel
from docking_pro.pipeline.config_utils import active_receptor_names
from docking_pro.ui.auth import can
from docking_pro.ui.components.ligand_input import render_csv_batch_upload
from docking_pro.ui.components.progress_panel import render_progress_panel
from docking_pro.ui.session_keys import station_key
from docking_pro.workflow.pre_dock_filter import filter_ligands_pre_dock

CLOUD_POLL_INTERVAL_S = 5
BATCH_POLL_INTERVAL_S = 1
MAX_BATCH_DISPLAY_ROWS = 500


def _batch_state_key(station_id: str | None, suffix: str) -> str:
    return station_key(station_id, f"batch_state_{suffix}")


def _cloud_job_key(station_id: str | None, suffix: str) -> str:
    return station_key(station_id, f"cloud_batch_{suffix}")


def _show_capped_dataframe(df: pd.DataFrame, *, caption_prefix: str = "batch results") -> None:
    """Mirror results_table's 500-row display cap (P6-015)."""
    total = len(df)
    if total > MAX_BATCH_DISPLAY_ROWS:
        st.caption(
            f"Showing first {MAX_BATCH_DISPLAY_ROWS} of {total} {caption_prefix} rows. "
            "Download the CSV for the full table."
        )
        st.dataframe(df.head(MAX_BATCH_DISPLAY_ROWS), use_container_width=True)
    else:
        st.dataframe(df, use_container_width=True)


def _queued_ligands_from_checkpoint(checkpoint: dict[str, Any] | None) -> dict[str, str]:
    """Ligands still queued on disk. Failed rows that remain are included."""
    if not checkpoint:
        return {}
    ligands = dict(checkpoint.get("pending_ligands") or {})
    ligands.update(checkpoint.get("remaining_ligands") or {})
    return {str(ligand_id): str(smiles) for ligand_id, smiles in ligands.items() if smiles}


def _show_batch_paused_message(checkpoint: dict[str, Any] | None) -> None:
    if not checkpoint:
        return
    completed = checkpoint_finished_count(checkpoint)
    total = int(checkpoint.get("total", 0))
    status = str(checkpoint.get("status", "paused"))
    if status == "cancelled":
        st.warning(f"Batch cancelled — paused at {completed}/{total}. Resume or clear checkpoint.")
    else:
        st.warning(f"Batch paused at {completed}/{total} — resume or clear checkpoint.")


def _show_cloud_results(status: dict[str, str]) -> None:
    if status.get("status") != "completed":
        return
    results_path = Path(status.get("results_path") or rel("results", "batch_results.csv"))
    if results_path.is_file():
        df = pd.read_csv(results_path)
        st.success(f"Cloud batch complete — {len(df)} ligand(s) processed.")
        _show_capped_dataframe(df, caption_prefix="cloud batch")


def _poll_and_store_cloud_job(cloud_job: dict[str, Any], station_id: str | None) -> dict[str, str]:
    from docking_pro.cloud.job_submitter import poll_cloud_job, update_cloud_job_status

    status = poll_cloud_job(cloud_job)
    st.session_state[_cloud_job_key(station_id, "status")] = status
    job_id = str(cloud_job.get("job_id", ""))
    if job_id:
        update_cloud_job_status(job_id, status)
    return status


@st.fragment(run_every=CLOUD_POLL_INTERVAL_S)
def _cloud_job_auto_poll_fragment(cloud_job: dict[str, Any], station_id: str | None) -> None:
    """Auto-poll Slurm/AWS cloud jobs every few seconds while running."""
    from docking_pro.ui.tab_nav import MAIN_TAB_RUN, is_active_main_tab

    if not is_active_main_tab(station_id, MAIN_TAB_RUN):
        return
    if not st.session_state.get(_cloud_job_key(station_id, "auto_poll"), True):
        return
    # Stub / failed local submissions never become real remote jobs — stop polling.
    if str(cloud_job.get("status") or "") == "submitted_stub":
        return
    status = st.session_state.get(_cloud_job_key(station_id, "status"))
    if status and status.get("status") in {"completed", "failed", "submitted_stub"}:
        if status.get("status") in {"failed", "submitted_stub"}:
            st.error(str(status.get("message") or "Cloud batch failed."))
        return
    status = _poll_and_store_cloud_job(cloud_job, station_id)
    backend = str(cloud_job.get("backend", "slurm"))
    if backend == "aws" and cloud_job.get("aws_job_id"):
        st.caption(f"AWS Batch job ID: {cloud_job['aws_job_id']} · state: {status.get('aws_state', status.get('status'))}")
    elif cloud_job.get("slurm_id"):
        st.caption(f"Slurm job ID: {cloud_job['slurm_id']} · state: {status.get('slurm_state', status.get('status'))}")
    st.json(status)
    _show_cloud_results(status)


def _render_cloud_job_panel(cloud_job: dict[str, Any], *, station_id: str | None = None) -> None:
    if cloud_job.get("status") == "submitted_stub":
        st.error(cloud_job.get("message", "Cloud batch submission failed — AWS is not configured."))
    else:
        st.info(cloud_job.get("message", "Cloud batch submitted."))
    backend = str(cloud_job.get("backend", "slurm"))
    if backend == "aws" and cloud_job.get("aws_job_id"):
        st.caption(f"AWS Batch job ID: {cloud_job['aws_job_id']}")
    if cloud_job.get("slurm_id"):
        st.caption(f"Slurm job ID: {cloud_job['slurm_id']}")
    if cloud_job.get("s3_prefix"):
        st.caption(f"S3 inputs: {cloud_job['s3_prefix']}")

    st.checkbox(
        "Auto-refresh job status (every 5s)",
        value=st.session_state.get(_cloud_job_key(station_id, "auto_poll"), True),
        key=_cloud_job_key(station_id, "auto_poll"),
    )
    if st.button("Poll cloud job now", key=station_key(station_id, "batch_poll_cloud_btn")):
        status = _poll_and_store_cloud_job(cloud_job, station_id)
        from docking_pro.ui.fragment_utils import fragment_rerun

        fragment_rerun()

    # Never mount the auto-poll fragment for stub failures (not real remote jobs).
    if str(cloud_job.get("status") or "") == "submitted_stub":
        return

    if st.session_state.get(_cloud_job_key(station_id, "auto_poll"), True):
        _cloud_job_auto_poll_fragment(cloud_job, station_id)
    else:
        status = st.session_state.get(_cloud_job_key(station_id, "status"))
        if status:
            st.json(status)
            _show_cloud_results(status)


def _run_batch_worker(
    *,
    station_id: str | None = None,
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

    try:
        # This station's own batch cancel scope (04#4): the Cancel button of
        # another station's session never reaches this queue.
        with batch_cancel_scope(station_id):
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
        result_holder["df"] = df
        result_holder["error"] = None
    except Exception as exc:
        result_holder["error"] = exc
    finally:
        result_holder["done"] = True


def _launch_local_batch(
    *,
    station_id: str | None,
    ligands: dict[str, str],
    receptor_name: str,
    receptor_info: dict[str, Any],
    enable_plip: bool,
    docking_params: dict[str, Any],
    workflow_cfg: dict[str, Any],
    resume: bool,
    progress_bar,
) -> None:
    """Start the local queue. Resume reads ligands from the caller (disk checkpoint)."""
    progress_bar.progress(0.0, text="Batch queue starting...")
    progress_updates: list[tuple[int, int, str, str]] = []
    result_holder: dict[str, Any] = {"done": False, "progress_ref": progress_updates}
    st.session_state[_batch_state_key(station_id, "holder")] = result_holder
    st.session_state[_batch_state_key(station_id, "progress")] = []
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
            "skip_pre_dock_filter": bool(resume or ligands),
            "progress_updates": progress_updates,
            "result_holder": result_holder,
        },
        daemon=True,
    )
    st.session_state[_batch_state_key(station_id, "thread")] = thread
    thread.start()


@st.fragment(run_every=BATCH_POLL_INTERVAL_S)
def _batch_progress_fragment(
    *,
    station_id: str | None,
    progress_bar,
    status_table,
    top_n: int,
) -> None:
    from docking_pro.ui.tab_nav import MAIN_TAB_RUN, is_active_main_tab

    if not is_active_main_tab(station_id, MAIN_TAB_RUN):
        return

    thread: threading.Thread | None = st.session_state.get(_batch_state_key(station_id, "thread"))
    holder: dict[str, Any] | None = st.session_state.get(_batch_state_key(station_id, "holder"))
    if thread is None or holder is None:
        return

    updates: list[tuple[int, int, str, str]] = st.session_state.setdefault(
        _batch_state_key(station_id, "progress"), []
    )
    progress_ref = holder.get("progress_ref")
    if progress_ref:
        while len(updates) < len(progress_ref):
            updates.append(progress_ref[len(updates)])

    if updates:
        current, total, ligand_id, status = updates[-1]
        render_progress_panel(current, total, ligand_id, status, progress_bar=progress_bar)

    if thread.is_alive():
        if st.button("Cancel batch", key=station_key(station_id, "batch_cancel_btn")):
            request_batch_cancel(station_id)
            st.warning("Cancellation requested — finishing current ligand, then stopping.")
        return

    st.session_state.pop(_batch_state_key(station_id, "thread"), None)
    st.session_state.pop(_batch_state_key(station_id, "progress"), None)

    error = holder.get("error")
    if error is not None:
        _show_batch_paused_message(load_batch_checkpoint())
        if isinstance(error, PipelineCancelledError):
            st.warning(str(error))
        else:
            st.error(f"Batch queue failed: {error}")
        st.session_state.pop(_batch_state_key(station_id, "holder"), None)
        from docking_pro.ui.fragment_utils import fragment_rerun

        fragment_rerun()
        return

    df = holder.get("df")
    st.session_state.pop(_batch_state_key(station_id, "holder"), None)
    if df is None:
        return

    if int(top_n) > 0 and not df.empty and "docking_score_kcal_mol" in df.columns:
        filtered = df.dropna(subset=["docking_score_kcal_mol"]).nsmallest(int(top_n), "docking_score_kcal_mol")
        st.success(f"Batch complete — top {len(filtered)} binders by affinity.")
        display = filtered.head(MAX_BATCH_DISPLAY_ROWS)
        if len(filtered) > MAX_BATCH_DISPLAY_ROWS:
            st.caption(
                f"Showing first {MAX_BATCH_DISPLAY_ROWS} of {len(filtered)} rows. "
                "Download the CSV for the full table."
            )
        status_table.dataframe(display, use_container_width=True)
        stamp = __import__("datetime").datetime.now().strftime("%Y%m%d_%H%M")
        st.download_button(
            "Download top-N batch CSV",
            data=filtered.to_csv(index=False).encode("utf-8"),
            file_name=f"batch_top{int(top_n)}_{stamp}.csv",
            mime="text/csv",
            use_container_width=True,
        )
    else:
        st.success(f"Batch complete — {len(df)} ligand(s) processed.")
        display = df.head(MAX_BATCH_DISPLAY_ROWS)
        if len(df) > MAX_BATCH_DISPLAY_ROWS:
            st.caption(
                f"Showing first {MAX_BATCH_DISPLAY_ROWS} of {len(df)} rows. "
                "Download the CSV for the full table."
            )
        status_table.dataframe(display, use_container_width=True)
    clear_batch_checkpoint()
    from docking_pro.ui.fragment_utils import fragment_rerun

    fragment_rerun()


def render_batch_run_panel(
    master: dict[str, Any],
    docking_params: dict[str, Any],
    *,
    enable_plip: bool = False,
    station_id: str | None = None,
) -> None:
    """Wire batch CSV upload to the queue runner with optional resume."""
    st.subheader("Batch screening (CSV queue)")
    st.caption("Upload a CSV with `ligand_id,smiles` columns to dock many compounds sequentially.")
    if get_tier_manager().is_feature_enabled(Feature.LOCAL_BATCH):
        st.caption(
            "Tip: load a screening preset under Ligands first, then queue from the library / CSV."
        )

    receptors = master.get("receptors") or {}
    active_targets = active_receptor_names(receptors)
    if not active_targets:
        st.warning("Enable at least one target in Setup before batch screening.")
        return

    target_name = st.selectbox("Batch target receptor", active_targets, key=station_key(station_id, "batch_target_sel"))
    receptor_info = receptors.get(target_name, {})
    top_n = st.number_input("Keep top N by affinity (0 = all)", min_value=0, value=0, step=1, key=station_key(station_id, "batch_top_n"))
    workflow_cfg = master.get("workflow") or {}

    batch_thread: threading.Thread | None = st.session_state.get(_batch_state_key(station_id, "thread"))
    batch_running = batch_thread is not None and batch_thread.is_alive()

    can_run = can(Permission.RUN_JOBS)
    checkpoint = load_batch_checkpoint()
    if checkpoint and not batch_running:
        _show_batch_paused_message(checkpoint)
        finished = checkpoint_finished_count(checkpoint)
        st.info(
            f"Checkpoint found — {finished}/{int(checkpoint.get('total') or 0)} "
            f"ligands completed. Resume or clear to start fresh."
        )
        c1, c2 = st.columns(2)
        with c1:
            if st.button(
                "Resume batch",
                type="primary",
                use_container_width=True,
                key=station_key(station_id, "batch_resume_btn"),
                disabled=not can_run,
            ):
                if not can(Permission.RUN_JOBS):
                    st.error("Insufficient permissions to run jobs.")
                    return
                fresh = load_batch_checkpoint()
                queued = _queued_ligands_from_checkpoint(fresh)
                if not fresh or not queued:
                    st.error("No batch checkpoint to resume" if not fresh else "No ligands left to resume")
                else:
                    resume_receptor = str(fresh.get("receptor_name") or target_name)
                    resume_info = receptors.get(resume_receptor) or receptor_info
                    progress_bar = st.progress(0.0, text="Batch queue idle...")
                    _launch_local_batch(
                        station_id=station_id,
                        ligands=queued,
                        receptor_name=resume_receptor if resume_receptor in receptors else target_name,
                        receptor_info=resume_info if resume_receptor in receptors else receptor_info,
                        enable_plip=enable_plip,
                        docking_params=docking_params,
                        workflow_cfg=workflow_cfg,
                        resume=True,
                        progress_bar=progress_bar,
                    )
                    st.rerun()
        with c2:
            if st.button(
                "Clear checkpoint",
                use_container_width=True,
                key=station_key(station_id, "batch_clear_ckpt_btn"),
                disabled=not can_run,
            ):
                if not can(Permission.RUN_JOBS):
                    st.error("Insufficient permissions to run jobs.")
                    return
                clear_batch_checkpoint()
                st.rerun()

    batch_ligands, batch_errors, batch_warnings = render_csv_batch_upload(key=station_key(station_id, "batch_csv_upload"))
    for err in batch_errors:
        st.error(err)
    for warn in batch_warnings:
        st.warning(warn)

    ligands = batch_ligands

    if ligands:
        filtered, skip_messages = filter_ligands_pre_dock(
            ligands,
            skip_pains=bool(workflow_cfg.get("pre_dock_filter_pains", True)),
            max_sa_score=float(workflow_cfg.get("pre_dock_max_sa", 6.0)),
            skip_sa=not bool(workflow_cfg.get("pre_dock_filter_sa", True)),
        )
        if skip_messages:
            st.warning(f"Pre-dock filter would skip {len(skip_messages)} ligand(s):")
            for message in skip_messages[:10]:
                st.caption(message)
            if len(skip_messages) > 10:
                st.caption(f"... and {len(skip_messages) - 10} more")
        ligands = filtered

    if not ligands and not batch_running:
        st.caption("Upload a CSV to queue ligands.")
        return

    cloud_job = st.session_state.get(_cloud_job_key(station_id, "job"))
    if cloud_job and get_tier_manager().is_feature_enabled(Feature.CLOUD_BATCH):
        _render_cloud_job_panel(cloud_job, station_id=station_id)

    progress_bar = st.progress(0.0, text="Batch queue idle...")
    status_table = st.empty()

    if batch_running:
        _batch_progress_fragment(
            station_id=station_id,
            progress_bar=progress_bar,
            status_table=status_table,
            top_n=int(top_n),
        )
        return

    run_disabled = (
        batch_running
        or st.session_state.get("pipeline_proc") is not None
        or not can_run
    )
    if not can_run:
        st.caption("Your role cannot run batch jobs.")
    if st.button(
        "Run batch queue",
        type="primary",
        use_container_width=True,
        key=station_key(station_id, "batch_run_btn"),
        disabled=run_disabled,
    ):
        if not can(Permission.RUN_JOBS):
            st.error("Insufficient permissions to run jobs.")
            return
        if get_tier_manager().is_feature_enabled(Feature.CLOUD_BATCH) and workflow_cfg.get("cloud_backend") not in (None, "", "local"):
            cloud_backend = str(workflow_cfg.get("cloud_backend", "slurm"))
            if not (can(Permission.MANAGE_AWS_CREDENTIALS) or can(Permission.MANAGE_CLOUD_BATCH)):
                st.error("Manager+ role is required to submit cloud batch jobs.")
                return
            if cloud_backend == "aws" and not can(Permission.MANAGE_AWS_CREDENTIALS):
                st.error("AWS Batch submission requires AWS credentials permission (Manager+).")
                return
            try:
                from docking_pro.cloud.job_submitter import submit_batch

                submission = submit_batch(
                    {
                        "project_name": master.get("project_name"),
                        "docking_params": docking_params,
                        "workflow": workflow_cfg,
                    },
                    ligands,
                    backend=str(workflow_cfg.get("cloud_backend", "slurm")),
                    receptor_name=target_name,
                    receptor_info=receptor_info,
                    enable_plip=enable_plip,
                )
                st.session_state[_cloud_job_key(station_id, "job")] = submission
                st.session_state.pop(_cloud_job_key(station_id, "status"), None)
                st.session_state[_cloud_job_key(station_id, "auto_poll")] = True
                st.info(submission.get("message", "Cloud batch submitted."))
                st.json(submission)
                time.sleep(0.3)
                st.rerun()
            except Exception as exc:
                st.error(f"Cloud batch submission failed: {exc}")
                return

        _launch_local_batch(
            station_id=station_id,
            ligands=ligands,
            receptor_name=target_name,
            receptor_info=receptor_info,
            enable_plip=enable_plip,
            docking_params=docking_params,
            workflow_cfg=workflow_cfg,
            resume=False,
            progress_bar=progress_bar,
        )
        st.rerun()

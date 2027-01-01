"""Arene Docking Streamlit application — warfarin hub parity with Docking Stations."""

from __future__ import annotations

import glob
import io
import json
import logging
import os
import re
import subprocess
import sys
import time
import traceback
import yaml
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from docking_pro.chemistry.enantiomer_tools import (
    canonicalize_ligand_smiles,
    count_chiral_centers,
    enumerate_undefined_stereoisomers,
    format_stereocenters,
    generate_rs_enantiomer_pair,
)
from docking_pro.chemistry.tautomer_tools import enumerate_tautomers
from docking_pro.logging_config import configure_logging
from docking_pro.paths import UnsafePathError, rel, set_active_station
from docking_pro.pipeline.config_utils import (
    active_ligand_names,
    active_receptor_names,
    build_active_config,
    get_smiles,
    is_active,
    load_master_config,
    master_config_path,
    MasterConfigSaveBlockedError,
    read_dry_run_passed,
    save_master_config,
    set_station_load_failed,
    station_load_failed,
    write_dry_run_passed,
)
from docking_pro.pipeline.run_defaults import DEFAULT_DOCKING_PARAMS, DEFAULT_WORKFLOW, effective_enable_plip
from docking_pro.pipeline.dry_run import validate_pipeline_config
from docking_pro.integrations.webhooks import validate_webhook_url
from docking_pro.pipeline.gnina_engine import (
    CNN_SCORING_UI_LABELS,
    GNINA_GPU_ONLY_MESSAGE,
    is_gnina_available,
    is_gnina_gpu_mode,
)
from docking_pro.pipeline.plip_backfill import backfill_missing_plip, find_missing_plip_jobs
from docking_pro.export.methods_export import build_methods_paragraph, export_methods_bytes
from docking_pro.export.report_export import build_export_dataframe
from docking_pro.ui.components.admet_dashboard import render_admet_dashboard
from docking_pro.ui.components.client_timezone import ensure_client_timezone
from docking_pro.ui.components.complexity_panel import render_pre_run_complexity_panel
from docking_pro.ui.components.batch_run import render_batch_run_panel
from docking_pro.ui.components.export_panel import render_export_panel
from docking_pro.ui.components.help_text import GLOSSARY_MARKDOWN, HELP
from docking_pro.ui.components.library_tables import (
    render_ligand_library_editor,
    render_pdb_cache_status,
    render_quick_add_target,
    render_receptor_library_editor,
)
from docking_pro.ui.components.upgrade_panel import (
    render_academic_limits_caption,
    render_tier_comparison_table,
)
from docking_pro.ui.components.benchmark_panel import render_benchmark_panel
from docking_pro.ui.components.vs_metrics_panel import render_vs_metrics_panel
from docking_pro.ui.components.ligand_detail import render_ligand_detail_drawer
from docking_pro.ui.components.ligand_input import (
    merge_structure_imports,
    render_csv_batch_upload,
    render_single_smiles_input,
    render_structure_batch_upload,
)
from docking_pro.ui.components.library_presets_panel import render_library_presets_loader
from docking_pro.ui.components.matrix_results import render_multi_target_matrix
from docking_pro.ui.components.onboarding import render_demo_onboarding_wizard, render_onboarding_checklist
from docking_pro.ui.components.plip_panel import render_plip_panel
from docking_pro.ui.components.progress_panel import render_progress_panel
from docking_pro.ui.components.receptor_input import render_receptor_input
from docking_pro.ui.components.receptor_prep_badge import (
    load_receptor_prep_sidecar,
    render_receptor_prep_badges,
)
from docking_pro.ui.components.pdb_quality_badge import (
    render_pdb_quality_badges,
    render_pdb_quality_setup_info,
)
from docking_pro.ui.components.result_previews import render_inline_result_previews
from docking_pro.ui.components.results_filters import apply_results_filters, render_export_ranking_options
from docking_pro.ui.components.results_scope import render_results_scope_controls, resolve_scope_from_session
from docking_pro.ui.components.results_table import render_results_table
from docking_pro.ui.components.run_comparison import render_run_comparison_panel
from docking_pro.ui.components.station_selector import render_station_selector, render_station_setup_main
from docking_pro.ui.components.structure_viewer import render_structure_viewer
from docking_pro.ui.live_log import read_live_log_snippet
from docking_pro.ui.session_keys import (
    pocket_cache_key,
    selected_pocket_cache_key,
    station_key,
    validation_cache_key,
    validation_text_key,
)
from docking_pro.ui.fragment_utils import fragment_rerun
from docking_pro.ui.tab_nav import (
    MAIN_TAB_LABELS,
    MAIN_TAB_RUN,
    is_active_main_tab,
    main_tab_session_key,
)
from docking_pro.licensing.license_manager import validate_deploy_secrets
from docking_pro.identity import enterprise_unauthenticated_attribution_warnings
from docking_pro.licensing.tier import enterprise_feature_label, pro_feature_label
from docking_pro.licensing.tier_manager import (
    Feature,
    get_limits,
    get_tier_manager,
    sanitize_tier_artifacts,
    withheld_tier_artifacts,
)
from docking_pro.licensing.rbac import Permission
from docking_pro.ui.auth import can, current_identity, enforce_sso_gate, render_identity_sidebar
from docking_pro.ui.components.admin_tab import render_admin_tab
from docking_pro.ui.components.user_management import render_sidebar_pending_badge
from docking_pro.pipeline.cancel import terminate_subprocess_tree
from docking_pro.pipeline.run_lock import (
    PipelineLockError,
    LOCK_OWNER_ENV,
    acquire_lock,
    clear_stale_lock,
    format_pipeline_lock_holder,
    is_lock_active,
    new_lock_owner,
    read_lock,
    release_lock,
    sync_session_pipeline_from_lock,
)
from docking_pro.workflow.complexity_estimate import estimate_run_complexity
from docking_pro.workflow.duplicate_ligands import find_duplicate_smiles
from docking_pro.workflow.pharmacophore_filter import parse_required_residues
from docking_pro.workflow.results_policy import DEFAULT_RESULTS_POLICY, RESULTS_POLICIES
from docking_pro.workflow.results_view import scope_banner_text, scope_filter_warning
from docking_pro.workflow.run_manager import list_run_history, mark_run_cancelled, mark_run_failed
from docking_pro.workflow.station_io import (
    export_station_zip,
    import_station_zip,
    station_zip_max_bytes,
    station_zip_max_mb,
)
from docking_pro.validation.receptor_validation import (
    format_report_text,
    REDOCKING_RMSD_MARGINAL_ANGSTROM,
    REDOCKING_RMSD_PASS_ANGSTROM,
    RedockingResult,
    save_redocking_result,
    suggest_ref_ligand,
    validate_receptor,
    validate_target_redocking,
)
from docking_pro.viz.chimerax_export import export_chimerax_visualizations
from docking_pro.viz.publication_plots import generate_publication_figures
from docking_pro.workflow.cache_manager import (
    archive_previous_results,
    clear_ligand_cache,
    find_archivable_results,
    find_ligand_cache_files,
    sweep_ligand_meta_files,
)

configure_logging()
sanitize_tier_artifacts()
for _deploy_warning in validate_deploy_secrets():
    logging.getLogger(__name__).warning(_deploy_warning)
for _identity_warning in enterprise_unauthenticated_attribution_warnings():
    logging.getLogger(__name__).warning(_identity_warning)
try:
    from docking_pro.licensing.license_manager import ProductionDeployError, enforce_production_deploy

    enforce_production_deploy()
    st.session_state.pop("_production_deploy_error", None)
except ProductionDeployError as _deploy_error:
    st.session_state["_production_deploy_error"] = str(_deploy_error)
    st.session_state["_production_deploy_fix_hint"] = getattr(_deploy_error, "fix_hint", "")

STATUS_FILES = [
    ("config_master.yaml", "config_master.yaml"),
    ("config.yaml", "config.yaml"),
    ("Summary Report", "results/docking_summary_report.txt"),
    ("ADMET Profile", "results/admet_profile.csv"),
    ("PLIP Profile", "results/interaction_profile.csv"),
]


def _get_master(station_id: str) -> dict[str, Any]:
    """Return cached master config for a station, loading from disk when needed."""
    cache = st.session_state.setdefault("master_config", {})
    prev = st.session_state.get("_loaded_master_station")
    if prev != station_id or station_id not in cache:
        try:
            cache[station_id] = load_master_config(station_id)
            set_station_load_failed(station_id, False)
            path = master_config_path(station_id)
            if path.is_file():
                st.session_state[f"_master_disk_mtime_{station_id}"] = path.stat().st_mtime_ns
        except Exception as exc:
            if not st.session_state.get(f"_master_load_error_shown_{station_id}"):
                st.error(f"Could not load station config: {exc}")
                st.error(
                    "Fix `config_master.yaml` on disk, then refresh this page. "
                    "Editing is disabled until the file loads successfully."
                )
                st.session_state[f"_master_load_error_shown_{station_id}"] = True
            set_station_load_failed(station_id, True)
            return {
                "project_name": station_id or "Arene Docking Run",
                "ligands": {},
                "receptors": {},
            }
        st.session_state.pop(f"_master_load_error_shown_{station_id}", None)
        st.session_state["_loaded_master_station"] = station_id
    return cache[station_id]


def _webhook_url_for_save(*, proposed: str, existing: str) -> str:
    """Resolve webhook URL on Save run settings (N-019).

    When SSO identity is present and the caller lacks MANAGE_CLOUD_BATCH,
    keep the on-disk/existing webhook and ignore any client-supplied change.
    Chemists may still save other run settings. When RBAC is inactive
    (``current_identity()`` is None), ``can`` grants all permissions.
    """
    if current_identity() is not None and not can(Permission.MANAGE_CLOUD_BATCH):
        return str(existing or "").strip()
    return str(proposed or "").strip()


def _master_config_save_allowed(station_id: str) -> bool:
    if station_load_failed(station_id):
        st.error(
            "Cannot save — station config failed to load from disk. "
            "Fix `config_master.yaml` and refresh the page."
        )
        return False
    return True


def _save_master_safe(station_id: str, master: dict[str, Any]) -> bool:
    """Save the station master config. ``False`` when it did not reach disk (15#7).

    This used to return ``None`` either way, having shown an ``st.error``, so a
    caller could not tell a blocked save from a successful one. Start Docking
    went on to validate the in-memory config and then run the subprocess against
    ``config.yaml`` *on disk* — the old ligands, targets and parameters — so the
    results did not match the settings on screen.
    """
    if not _master_config_save_allowed(station_id):
        return False
    try:
        save_master_config(master, station_id)
    except (MasterConfigSaveBlockedError, UnsafePathError) as exc:
        st.error(str(exc))
        return False
    path = master_config_path(station_id)
    if path.is_file():
        st.session_state[f"_master_disk_mtime_{station_id}"] = path.stat().st_mtime_ns
    return True


def _maybe_reload_master_from_disk(station_id: str) -> None:
    """Reload master config when the file changes on disk outside the UI."""
    path = master_config_path(station_id)
    if not path.is_file():
        return
    mtime_key = f"_master_disk_mtime_{station_id}"
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return
    prev_mtime = st.session_state.get(mtime_key)
    if prev_mtime is None:
        st.session_state[mtime_key] = mtime
        return
    if prev_mtime == mtime:
        return
    st.session_state[mtime_key] = mtime
    try:
        loaded = load_master_config(station_id)
        st.session_state.setdefault("master_config", {})[station_id] = loaded
        st.session_state["_loaded_master_station"] = station_id
        set_station_load_failed(station_id, False)
        st.toast("Reloaded station config from disk.")
    except Exception as exc:
        set_station_load_failed(station_id, True)
        st.warning(f"Station config changed on disk but could not reload: {exc}")


def _terminate_pipeline_proc(proc: subprocess.Popen) -> None:
    """Terminate the pipeline process and its child workers (Vina/GNINA)."""
    terminate_subprocess_tree(proc)


def _set_master(station_id: str, master: dict[str, Any]) -> None:
    st.session_state.setdefault("master_config", {})[station_id] = master


def _master_yaml_snapshot(config: dict[str, Any]) -> str:
    return yaml.safe_dump(config, sort_keys=True, default_flow_style=False)


def _is_library_dirty(station_id: str, master: dict[str, Any]) -> bool:
    try:
        disk = load_master_config(station_id)
    except Exception as exc:
        logging.getLogger(__name__).warning("Could not read disk config for dirty check: %s", exc)
        return True
    session_lib = {"receptors": master.get("receptors", {}), "ligands": master.get("ligands", {})}
    disk_lib = {"receptors": disk.get("receptors", {}), "ligands": disk.get("ligands", {})}
    return _master_yaml_snapshot(session_lib) != _master_yaml_snapshot(disk_lib)


def _is_run_settings_dirty(
    master: dict[str, Any],
    *,
    project_name: str,
    exhaustiveness: int,
    num_modes: int,
    energy_range: float,
    min_rmsd: float,
    num_conformers: int,
    random_seed: int,
    n_cpu_ui: int,
    dock_timeout_s: int,
    results_policy: str,
    physiological_protonation: bool,
    protonation_dominant_only: bool,
    tautomer_enum: bool,
    pre_dock_filter_pains: bool,
    pre_dock_filter_sa: bool,
    pre_dock_max_sa: float,
    post_dock_enforce_hbond: bool,
    cloud_backend: str,
    webhook_url: str,
    required_hbond_residues: str,
    scoring_engine: str,
    cnn_scoring: str,
    cnn_model: str,
    docking_mode: str,
    enable_flexible: bool = True,
    enable_plip: bool = False,
    force_reprotonation: bool = False,
    report_current_only: bool = True,
) -> bool:
    preview = _apply_sidebar_params(
        dict(master),
        project_name=project_name,
        exhaustiveness=exhaustiveness,
        num_modes=num_modes,
        energy_range=energy_range,
        min_rmsd=min_rmsd,
        num_conformers=num_conformers,
        random_seed=random_seed,
        n_cpu_ui=n_cpu_ui,
        dock_timeout_s=dock_timeout_s,
        results_policy=results_policy,
        physiological_protonation=physiological_protonation,
        protonation_dominant_only=protonation_dominant_only,
        tautomer_enum=tautomer_enum,
        pre_dock_filter_pains=pre_dock_filter_pains,
        pre_dock_filter_sa=pre_dock_filter_sa,
        pre_dock_max_sa=pre_dock_max_sa,
        post_dock_enforce_hbond=post_dock_enforce_hbond,
        cloud_backend=cloud_backend,
        webhook_url=webhook_url,
        required_hbond_residues=required_hbond_residues,
        scoring_engine=scoring_engine,
        cnn_scoring=cnn_scoring,
        cnn_model=cnn_model,
        docking_mode=docking_mode,
        enable_flexible=enable_flexible,
        enable_plip=enable_plip,
        force_reprotonation=force_reprotonation,
        report_current_only=report_current_only,
    )
    keys = ("project_name", "docking_params", "workflow")
    current_slice = {key: master.get(key) for key in keys}
    preview_slice = {key: preview.get(key) for key in keys}
    return _master_yaml_snapshot(current_slice) != _master_yaml_snapshot(preview_slice)


def _read_product_version() -> str:
    version_path = ROOT / "VERSION"
    if version_path.is_file():
        try:
            return version_path.read_text(encoding="utf-8").strip()
        except OSError:
            pass
    return os.environ.get("DOCKING_PRO_IMAGE", "unknown").split(":")[-1]


def _diagnostics_user_id() -> str:
    """The current user's identity for scoping DB reads (team runs, etc.) —
    the SSO email when a session identity is resolved, else the legacy
    DOCKING_PRO_USER fallback (unchanged when SSO is disabled/inactive)."""
    identity = current_identity()
    return identity.email if identity is not None else os.environ.get("DOCKING_PRO_USER", "local")


def _diagnostics_user() -> str:
    identity = current_identity()
    if identity is not None:
        return f"{identity.email} ({identity.role.value})"
    return os.environ.get("DOCKING_PRO_USER", "local")


_AWS_SENSITIVE_ENV_VARS = frozenset(
    {
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_SECURITY_TOKEN",
    }
)

_AWS_CONFIG_ENV_VARS = (
    "DOCKING_PRO_AWS_S3_BUCKET",
    "DOCKING_PRO_AWS_BATCH_QUEUE",
    "DOCKING_PRO_AWS_BATCH_JOB_DEFINITION",
    "AWS_DEFAULT_REGION",
    "AWS_REGION",
)


def _aws_diagnostics_lines() -> list[str]:
    if not can(Permission.MANAGE_AWS_CREDENTIALS):
        return []
    lines = ["--- AWS cloud batch ---"]
    for name in _AWS_CONFIG_ENV_VARS:
        value = os.environ.get(name, "").strip()
        lines.append(f"{name}: {'set' if value else 'not set'}")
    for name in sorted(_AWS_SENSITIVE_ENV_VARS):
        if os.environ.get(name, "").strip():
            lines.append(f"{name}: [redacted]")
    return lines


def _redact_diagnostics_text(text: str) -> str:
    from docking_pro.shared.diagnostics import redact_diagnostics_text

    return redact_diagnostics_text(text)


def _sanitize_diagnostics_log_lines(lines: list[str]) -> list[str]:
    from docking_pro.shared.diagnostics import sanitize_diagnostics_log_lines

    return sanitize_diagnostics_log_lines(lines)


def _build_diagnostics_bundle(*, minimal: bool = False) -> str:
    from docking_pro.shared.diagnostics import build_diagnostics_bundle

    last_run = None
    if not minimal and get_tier_manager().is_feature_enabled(Feature.RUN_HISTORY):
        history = list_run_history(limit=1)
        if history:
            latest = history[0]
            manifest_path = Path(str(latest.get("path", ""))) / "manifest.json"
            last_run = {
                "run_id": latest.get("run_id"),
                "status": latest.get("status"),
                "manifest_path": manifest_path if manifest_path.is_file() else None,
            }
    return build_diagnostics_bundle(
        tier_display=get_tier_manager().display_name(),
        user_label=_diagnostics_user(),
        version=_read_product_version(),
        include_aws=not minimal,
        aws_lines=_aws_diagnostics_lines() if not minimal else None,
        last_run=last_run,
        log_path=None if minimal else rel("logs", "docking_pro.log"),
        minimal=minimal,
    ).rstrip("\n")


PIPELINE_POLL_INTERVAL_S = 2


def _resolve_pipeline_handle(station_id: str | None) -> Any | None:
    """Return the in-memory pipeline handle, recovering from the lock file if needed."""
    proc = st.session_state.get("pipeline_proc")
    if proc is None:
        sync_session_pipeline_from_lock(station_id)
        proc = st.session_state.get("pipeline_proc")
    return proc


def _finalize_pipeline_if_exited(station_id: str | None) -> int | None:
    """If the tracked subprocess has exited, clear session state and return its exit code."""
    proc = _resolve_pipeline_handle(station_id)
    if proc is None:
        return None
    exit_code = proc.poll()
    if exit_code is None:
        return None
    st.session_state.pop("pipeline_proc", None)
    release_lock(getattr(proc, "pid", None))
    clear_stale_lock()
    st.session_state["_pipeline_finished_code"] = exit_code
    st.session_state["_keep_live_log_open"] = True
    return exit_code


def _pin_main_tab(station_id: str | None, tab_label: str) -> None:
    if tab_label in MAIN_TAB_LABELS:
        st.session_state[main_tab_session_key(station_id)] = tab_label
        # Keep the radio widget in sync (single source of truth for navigation).
        st.session_state[station_key(station_id, "main_tab_radio")] = tab_label


def render_main_tab_nav(station_id: str | None) -> str:
    """Persist the selected workspace tab across reruns (st.tabs resets to the first tab).

    Use a single source of truth for the radio widget key — do not pass ``index=``
    when the widget key already exists (Streamlit then fights the click and the
    tab appears stuck on Setup).
    """
    key = main_tab_session_key(station_id)
    radio_key = station_key(station_id, "main_tab_radio")
    prev_key = f"{key}_prev"
    current = st.session_state.get(key, MAIN_TAB_LABELS[0])
    if current not in MAIN_TAB_LABELS:
        current = MAIN_TAB_LABELS[0]
    # Seed widget state once; afterwards the radio owns the value via ``key``.
    if radio_key not in st.session_state:
        st.session_state[radio_key] = current
    elif st.session_state.get(radio_key) not in MAIN_TAB_LABELS:
        st.session_state[radio_key] = current
    choice = st.radio(
        "Section",
        MAIN_TAB_LABELS,
        horizontal=True,
        key=radio_key,
        label_visibility="collapsed",
    )
    if choice not in MAIN_TAB_LABELS:
        choice = current
    previous = st.session_state.get(prev_key)
    if previous != choice:
        if previous == MAIN_TAB_RUN and choice != MAIN_TAB_RUN:
            st.session_state.pop("_keep_live_log_open", None)
            st.session_state.pop("_pipeline_needs_rerun", None)
        st.session_state[prev_key] = choice
    st.session_state[key] = choice
    return choice


def _sync_pipeline_session_state(station_id: str | None, main_tab: str) -> None:
    """Finalize pipeline state when the Run tab is not active (avoids stale reruns / live log bleed)."""
    if not station_id:
        return
    if main_tab != MAIN_TAB_RUN:
        st.session_state.pop("_keep_live_log_open", None)

    if _resolve_pipeline_handle(station_id) is None:
        st.session_state.pop("_pipeline_needs_rerun", None)
        return

    if _finalize_pipeline_if_exited(station_id) is not None:
        st.session_state.pop("_keep_live_log_open", None)
    st.session_state.pop("_pipeline_needs_rerun", None)


def _render_main_workspace(ctx: dict[str, Any]) -> None:

    """Render tab nav + one main workspace tab (isolated for fragment reruns)."""

    active_station = ctx['active_station']

    _sso_identity = ctx.get('sso_identity')

    enable_plip = ctx['enable_plip']

    force_reprotonation = ctx['force_reprotonation']

    enable_flexible = ctx['enable_flexible']

    report_current_only = ctx['report_current_only']

    results_policy = ctx['results_policy']

    project_name = ctx['project_name']

    exhaustiveness = ctx['exhaustiveness']

    num_modes = ctx['num_modes']

    energy_range = ctx['energy_range']

    min_rmsd = ctx['min_rmsd']

    num_conformers = ctx['num_conformers']

    random_seed = ctx['random_seed']

    n_cpu_ui = ctx['n_cpu_ui']

    dock_timeout_s = ctx['dock_timeout_s']

    physiological_protonation = ctx['physiological_protonation']

    protonation_dominant_only = ctx['protonation_dominant_only']

    tautomer_enum = ctx['tautomer_enum']

    pre_dock_filter_pains = ctx['pre_dock_filter_pains']

    pre_dock_filter_sa = ctx.get('pre_dock_filter_sa', True)

    pre_dock_max_sa = ctx['pre_dock_max_sa']

    post_dock_enforce_hbond = ctx['post_dock_enforce_hbond']

    cloud_backend = ctx['cloud_backend']

    webhook_url = ctx['webhook_url']

    required_hbond_residues = ctx['required_hbond_residues']

    scoring_engine = ctx['scoring_engine']

    cnn_scoring = ctx['cnn_scoring']

    cnn_model = ctx['cnn_model']

    docking_mode = ctx['docking_mode']

    main_tab = render_main_tab_nav(active_station)

    _sync_pipeline_session_state(active_station, main_tab)



    # ── Setup tab ─────────────────────────────────────────────────────────────────



    if main_tab == "1. Setup":

        if not active_station:

            st.warning("Create or select a Docking Station in the sidebar before configuring targets.")

        else:

            master = _get_master(active_station)

            master = render_receptor_library_editor(master, station_id=active_station)

            with st.expander("PDB cache status", expanded=False):
                render_pdb_cache_status(master.get("receptors", {}))

            st.caption("Target library edits apply after **Apply table changes** or **Save target library to disk**.")

            with st.expander("Quick-add target", expanded=False):
                master = render_quick_add_target(master, station_id=active_station)

            _set_master(active_station, master)

            with st.expander("Grid box overrides", expanded=False):
                master = _render_grid_override(master, active_station)
                _set_master(active_station, master)

            with st.expander("Validate target setup (redocking)", expanded=False):
                st.subheader("Validate target setup")
                _render_validate_target(master, active_station)



    # ── Ligands tab ───────────────────────────────────────────────────────────────



    elif main_tab == "2. Ligands":

        if not active_station:

            st.warning("Select a Docking Station first.")

        else:

            master = _get_master(active_station)

            st.caption(HELP["input_mode"])

            master = render_ligand_library_editor(master, station_id=active_station)

            st.caption("Ligand library edits apply after **Apply table changes** or **Save ligand library to disk**.")

            _set_master(active_station, master)



            master = _render_smiles_add_expander(master, active_station)



            with st.expander("SMILES format guide & naming conventions"):

                st.info(

                    "Ligand names must be unique with no spaces — use underscores (`BENZ_R`, `p_nitro_S`). "

                    "Encode stereochemistry with `@` / `@@`. Use `_R` / `_S` suffixes for enantiomer pairs "

                    "to enable stereoselectivity analysis."

                )

                st.markdown(GLOSSARY_MARKDOWN)



            _render_cache_clear_expander(master, active_station)

            lk = lambda name: station_key(active_station, name)



            with st.expander("Expand stereoisomers (Pro)", expanded=False):

                if not get_tier_manager().is_feature_enabled(Feature.STEREOISOMER_ENUM):

                    st.info(pro_feature_label("Stereoisomer enumerator"))

                else:

                    stereo_base = st.text_input("Base name", placeholder="analog_01", key=lk("stereo_enum_base"))

                    stereo_smiles = st.text_area(

                        "SMILES (enumerates all 2^n even if stereo is assigned)", height=80, key=lk("stereo_enum_smiles")

                    )

                    max_iso = st.slider("Max isomers", 2, 64, 16, key=lk("stereo_enum_max"))

                    if st.button("Expand stereoisomers", type="primary", key=lk("stereo_enum_btn")):

                        if not stereo_base or not stereo_smiles:

                            st.error("Base name and SMILES are required.")

                        else:

                            try:

                                entries = enumerate_undefined_stereoisomers(stereo_base, stereo_smiles, max_iso)

                                master = dict(_get_master(active_station))

                                ligands = dict(master.get("ligands", {}))

                                replaced = [name for name, _canon in entries if name in ligands]

                                for name, canon in entries:

                                    ligands[name] = {"smiles": canon, "active": True}

                                master["ligands"] = ligands

                                _set_master(active_station, master)

                                _save_master_safe(active_station, master)

                                fresh = len(entries) - len(replaced)

                                if replaced and fresh:

                                    st.success(

                                        f"Added {fresh} stereoisomer(s). Replaced {', '.join(replaced)}."

                                    )

                                elif replaced:

                                    st.success(f"Replaced {', '.join(replaced)}.")

                                else:

                                    st.success(f"Added {len(entries)} stereoisomer(s).")

                                st.dataframe(

                                    pd.DataFrame([{"Ligand": n, "SMILES": s} for n, s in entries]),

                                    use_container_width=True,

                                )

                                st.rerun()

                            except Exception as exc:

                                st.error(str(exc))



            with st.expander("Preview tautomers (Pro)", expanded=False):

                if not get_tier_manager().is_feature_enabled(Feature.TAUTOMER_ENUM):

                    st.info(pro_feature_label("Tautomer preview"))

                else:

                    st.caption(

                        "Enable **Enumerate tautomers before docking** in the sidebar to dock all states automatically."

                    )

                    taut_base = st.text_input("Base name", placeholder="analog_01", key=lk("tautomer_preview_base"))

                    taut_smiles = st.text_area("SMILES", height=80, key=lk("tautomer_preview_smiles"))

                    max_taut = st.slider("Max tautomers", 1, 8, 3, key=lk("tautomer_preview_max"))

                    preview_rows: list[dict[str, str]] = []

                    if st.button("Preview tautomers", key=lk("tautomer_preview_btn")):

                        if not taut_base or not taut_smiles:

                            st.error("Base name and SMILES are required.")

                        else:

                            try:

                                tautomers = enumerate_tautomers(taut_smiles, max_tautomers=max_taut)

                                preview_rows = [

                                    {"name": f"{taut_base}_taut_{idx}", "SMILES": smi}

                                    for idx, smi in enumerate(tautomers, start=1)

                                ]

                                st.session_state[lk("tautomer_preview_rows")] = preview_rows

                            except Exception as exc:

                                st.error(str(exc))

                    preview_rows = st.session_state.get(lk("tautomer_preview_rows")) or preview_rows

                    if preview_rows:

                        st.dataframe(pd.DataFrame(preview_rows), use_container_width=True)

                    if st.button("Add tautomers to library", type="primary", key=lk("tautomer_add_btn")):

                        rows = st.session_state.get(lk("tautomer_preview_rows")) or []

                        if not rows:

                            st.error("Preview tautomers first.")

                        else:

                            master = dict(_get_master(active_station))

                            ligands = dict(master.get("ligands", {}))

                            replaced = [row["name"] for row in rows if row["name"] in ligands]

                            for row in rows:

                                ligands[row["name"]] = {"smiles": row["SMILES"], "active": True}

                            master["ligands"] = ligands

                            _set_master(active_station, master)

                            _save_master_safe(active_station, master)

                            fresh = len(rows) - len(replaced)

                            if replaced and fresh:

                                st.success(

                                    f"Added {fresh} tautomer(s) to the library. Replaced {', '.join(replaced)}."

                                )

                            elif replaced:

                                st.success(f"Replaced {', '.join(replaced)}.")

                            else:

                                st.success(f"Added {len(rows)} tautomer(s) to the library.")

                            st.rerun()



            with st.expander("Load screening preset"):

                preset_master = render_library_presets_loader(

                    _get_master(active_station),

                    station_id=active_station,

                )

                if preset_master is not None:

                    _set_master(active_station, preset_master)

                    _save_master_safe(active_station, preset_master)

                    st.rerun()



            with st.expander("Batch CSV upload (legacy)"):

                if not get_tier_manager().is_feature_enabled(Feature.LOCAL_BATCH):

                    st.info(pro_feature_label("Batch CSV ligand import"))

                else:

                    legacy_csv_key = station_key(active_station, "ligand_csv_legacy")

                    batch_ligands, batch_errors, batch_warnings = render_csv_batch_upload(key=legacy_csv_key)

                    for err in batch_errors:

                        st.error(err)

                    for warn in batch_warnings:

                        st.warning(warn)

                    if batch_ligands:

                        st.caption(f"{len(batch_ligands)} valid ligand(s) ready to import from CSV.")

                        if st.button("Add CSV ligands to library", key=station_key(active_station, "batch_csv_import_btn")):

                            try:

                                master = dict(_get_master(active_station))

                                ligands = dict(master.get("ligands", {}))

                                for name, smiles in batch_ligands.items():

                                    ligands[name] = {"smiles": smiles, "active": True}

                                master["ligands"] = ligands

                                _set_master(active_station, master)

                                _save_master_safe(active_station, master)

                                st.session_state.pop(f"{legacy_csv_key}_path", None)

                                st.success(f"Added {len(batch_ligands)} ligand(s) from CSV.")

                                st.rerun()

                            except Exception as exc:

                                st.error(f"Could not import CSV ligands: {exc}")



            with st.expander("SDF / MOL2 library upload"):

                struct_ligands, struct_errors, struct_drop_keys, struct_submitted = render_structure_batch_upload(

                    key=station_key(active_station, "ligand_structure_library"),

                )

                for err in struct_errors:

                    st.error(err)

                if struct_submitted and struct_ligands:

                    try:

                        master = dict(_get_master(active_station))

                        ligands = dict(master.get("ligands", {}))

                        master["ligands"] = merge_structure_imports(ligands, struct_ligands, struct_drop_keys)

                        _set_master(active_station, master)

                        _save_master_safe(active_station, master)

                        st.success(

                            f"Added {len(struct_ligands)} structure(s) to the library: "

                            + ", ".join(struct_ligands.keys())

                        )

                        st.rerun()

                    except Exception as exc:

                        st.error(f"Could not import structures: {exc}")

                elif struct_submitted and not struct_ligands:

                    st.error("No valid structures were parsed from that file.")



    # ── Run tab ───────────────────────────────────────────────────────────────────



    elif main_tab == "3. Run":

        if not active_station:

            st.info("Create or select a Docking Station in the sidebar to enable docking.")

        else:

            sync_session_pipeline_from_lock(active_station)

            master = _get_master(active_station)

            active_names = active_ligand_names(master.get("ligands") or {})

            receptor_names = active_receptor_names(master.get("receptors") or {})



            st.subheader("Pipeline execution")

            st.write(

                f"Ready to dock **{len(active_names)}** active ligand(s) against "

                f"**{len(receptor_names)}** active target(s)."

            )



            duplicates = find_duplicate_smiles(master.get("ligands") or {})

            for _canon, _example, names in duplicates:

                st.warning(f"Duplicate SMILES detected across active ligands: {', '.join(names)}")



            st.caption(f"Results policy for next run: **{results_policy.replace('_', ' ')}**")

            render_receptor_prep_badges(
                load_receptor_prep_sidecar(),
                receptors_config=master.get("receptors") or {},
                title="Receptor prep quality (prior runs)",
            )

            active_cfg = build_active_config(master)

            complexity_estimate = estimate_run_complexity(active_cfg, tautomer_enum=tautomer_enum)

            render_pre_run_complexity_panel(

                complexity_estimate,

                tier_manager=get_tier_manager(),

                station_id=active_station,

                n_cpu=n_cpu_ui if n_cpu_ui else None,

                cloud_backend=cloud_backend,

            )



            col_dry, col_run = st.columns(2)

            with col_dry:

                _can_run_jobs_dry = can(Permission.RUN_JOBS)
                dry_clicked = st.button(

                    "Dry-run validation",

                    use_container_width=True,

                    key=station_key(active_station, "dry_run_btn"),

                    help=HELP["dry_run_validation"],

                    disabled=not _can_run_jobs_dry,

                )

                st.caption("Validate config and PDB files without docking.")

                if read_dry_run_passed(active_station):

                    st.caption("Last dry-run for this station: **passed** (saved on disk).")

            with col_run:

                lock_holder = read_lock() if is_lock_active() else None
                if lock_holder:
                    st.warning(format_pipeline_lock_holder(lock_holder))

                _can_run_jobs = can(Permission.RUN_JOBS)
                run_clicked = st.button(

                    "Start Docking",

                    type="primary",

                    use_container_width=True,

                    key=station_key(active_station, "run_btn"),

                    help=HELP["start_docking"],

                    disabled=(
                        st.session_state.get("pipeline_proc") is not None
                        or not _can_run_jobs
                    ),

                )

                if not _can_run_jobs:
                    st.caption("Your role cannot start docking jobs.")
                else:
                    st.caption("Saves run settings, then starts the pipeline.")



            def _sync_run_config():

                """Sync sidebar params into the in-memory master config without persisting to disk."""

                run_enable_plip = effective_enable_plip(

                    enable_plip,

                    post_dock_enforce_hbond,

                    required_hbond_residues,

                )

                synced = _apply_sidebar_params(

                    _get_master(active_station),

                    project_name=project_name,

                    exhaustiveness=exhaustiveness,

                    num_modes=num_modes,

                    energy_range=energy_range,

                    min_rmsd=min_rmsd,

                    num_conformers=num_conformers,

                    random_seed=random_seed,

                    n_cpu_ui=n_cpu_ui,

                    dock_timeout_s=dock_timeout_s,

                    results_policy=results_policy,

                    physiological_protonation=physiological_protonation,

                    protonation_dominant_only=protonation_dominant_only,

                    tautomer_enum=tautomer_enum,

                    pre_dock_filter_pains=pre_dock_filter_pains,

                    pre_dock_filter_sa=pre_dock_filter_sa,

                    pre_dock_max_sa=pre_dock_max_sa,

                    post_dock_enforce_hbond=post_dock_enforce_hbond,

                    cloud_backend=cloud_backend,

                    webhook_url=webhook_url,

                    required_hbond_residues=required_hbond_residues,

                    scoring_engine=scoring_engine,

                    cnn_scoring=cnn_scoring,

                    cnn_model=cnn_model,

                    docking_mode=docking_mode,

                    enable_flexible=enable_flexible,

                    enable_plip=run_enable_plip,

                    force_reprotonation=force_reprotonation,

                    report_current_only=report_current_only,

                )

                _set_master(active_station, synced)

                return synced



            def _persist_run_config() -> Path | None:

                """The config a run will load, or None if the settings could not be saved."""

                synced = _sync_run_config()

                if not _save_master_safe(active_station, synced):

                    return None

                return rel("config.yaml")



            if dry_clicked and st.session_state.get("pipeline_proc") is None:

                if not can(Permission.RUN_JOBS):

                    st.error("You don't have permission to run jobs.")

                else:

                    synced_cfg = _sync_run_config()

                    active_cfg = build_active_config(synced_cfg)

                    config_path = rel("config.yaml")

                    with st.spinner("Running dry-run validation..."):

                        stdout_buf = io.StringIO()

                        try:

                            with redirect_stdout(stdout_buf), redirect_stderr(stdout_buf):

                                result = validate_pipeline_config(active_cfg)

                        except Exception as exc:

                            st.error(f"Dry-run failed: {exc}")

                        else:

                            for msg in result.messages:

                                st.success(msg)

                            for err in result.errors:

                                st.error(err)

                            if stdout_buf.getvalue().strip():

                                st.expander("Dry-run log", expanded=False).code(stdout_buf.getvalue())

                            if result.ok:

                                # Settings are only written to disk once validation has passed,

                                # so an invalid configuration is never persisted (see HELP["dry_run_validation"]).

                                if _save_master_safe(active_station, synced_cfg):

                                    write_dry_run_passed(active_station, True)

                                    st.success("Dry-run passed — configuration looks ready.")

                                else:

                                    # 15#7: the validated config never reached disk, so a

                                    # green light here would be for settings no run will use.

                                    write_dry_run_passed(active_station, False)

                                    st.error(

                                        "Configuration validated, but it could not be saved — "

                                        "a run would still use the previous settings from disk."

                                    )

                            else:

                                write_dry_run_passed(active_station, False)

                                st.error(f"Dry-run failed with {len(result.errors)} error(s).")

                                offline_errors = [e for e in result.errors if "offline" in e.lower() or "pre-stage" in e.lower()]

                                if offline_errors:

                                    st.warning(

                                        "Air-gapped / offline: copy PDB files into "

                                        f"`workspaces/{active_station}/proteins/raw/` before docking. "

                                        "See Setup tab PDB cache status."

                                    )

                            st.caption(f"Validated active config: `{config_path}`")



            if run_clicked and st.session_state.get("pipeline_proc") is None:

                if not can(Permission.RUN_JOBS):

                    st.error("You don't have permission to run jobs.")

                else:

                    _pin_main_tab(active_station, "3. Run")

                    if not active_names:

                        st.error("No active ligands — enable compounds in the Ligands tab.")

                    elif not receptor_names:

                        st.error("No active targets — enable receptors in the Setup tab.")

                    else:

                        config_path = _persist_run_config()

                        if config_path is None:

                            # 15#7: the save was refused, so config.yaml on disk still

                            # describes the previous settings — running now would dock

                            # something other than what is on screen.

                            st.error(

                                "Settings could not be saved, so the run was not started — "

                                "it would have used the previous configuration from disk. "

                                "Fix `config_master.yaml` and refresh the page."

                            )

                            st.stop()

                        active_cfg = build_active_config(_get_master(active_station))

                        preflight = validate_pipeline_config(active_cfg)

                        if not preflight.ok:

                            write_dry_run_passed(active_station, False)

                            st.error(

                                f"Run blocked by configuration validation ({len(preflight.errors)} error(s)). "

                                "Fix the issues or run Dry-run validation for details."

                            )

                            for err in preflight.errors[:8]:

                                st.error(err)

                        else:

                            write_dry_run_passed(active_station, True)

                            run_enable_plip = effective_enable_plip(

                                enable_plip,

                                post_dock_enforce_hbond,

                                required_hbond_residues,

                            )

                            try:

                                st.session_state.pop("_keep_live_log_open", None)

                                log_path = rel("logs", "docking_pro.log")
                                st.session_state[station_key(active_station, "live_log_byte_offset")] = (
                                    log_path.stat().st_size if log_path.is_file() else 0
                                )

                                st.session_state["pipeline_proc"] = _start_pipeline_subprocess(

                                    config_path,

                                    station_id=active_station,

                                    enable_plip=run_enable_plip,

                                    force_reprotonation=force_reprotonation,

                                    enable_flexible=enable_flexible,

                                    report_all=not report_current_only,

                                )

                            except PipelineLockError as exc:

                                st.error(format_pipeline_lock_holder(exc.holder))



            _finalize_pipeline_if_exited(active_station)
            finished_code = st.session_state.pop("_pipeline_finished_code", None)
            if finished_code is not None:
                if finished_code != 0:
                    st.error(f"Docking run failed (exit code {finished_code}).")
                _render_pipeline_completion_banner(active_station)

            pipeline_proc = st.session_state.get("pipeline_proc")
            pipeline_running = pipeline_proc is not None

            if pipeline_running:
                _pipeline_live_log_fragment(active_station)

            if not pipeline_running:

                _render_live_log_panel(
                    expanded=bool(
                        st.session_state.get("_keep_live_log_open")
                        or finished_code is not None
                    ),
                    station_id=active_station,
                    run_scoped=True,
                )



            st.divider()

            if get_tier_manager().is_feature_enabled(Feature.LOCAL_BATCH):

                render_batch_run_panel(

                    _get_master(active_station),

                    _docking_params(_get_master(active_station)),

                    enable_plip=enable_plip,

                    station_id=active_station,

                )

            else:

                st.info(pro_feature_label("Batch screening queue (CSV upload)"))



    # ── Results tab ───────────────────────────────────────────────────────────────



    elif main_tab == "4. Results":

        if not active_station:

            st.warning("Select a Docking Station to view results.")

        else:

            if not st.session_state.get("_results_score_disclaimer_shown"):

                st.info(

                    "Docking scores are computational estimates, not binding affinities. "

                    "See [Scientific Limitations](docs/SCIENTIFIC_LIMITATIONS.md)."

                )

                st.session_state["_results_score_disclaimer_shown"] = True

            if (
                get_limits().plip_max_poses == 3
                and get_tier_manager().is_feature_enabled(Feature.PLIP)
                and not st.session_state.get(station_key(active_station, "_plip_pose_cap_disclaimer_shown"))
            ):
                st.info("PLIP analyzes up to 3 poses per ligand — not exhaustive.")
                st.session_state[station_key(active_station, "_plip_pose_cap_disclaimer_shown")] = True

            master = _get_master(active_station)

            workflow_cfg = {**DEFAULT_WORKFLOW, **(master.get("workflow") or {})}

            view_scope, selected_run_id = render_results_scope_controls(key_prefix=f"results_{active_station}")

            collapse_by_parent, include_all_enumerants = render_export_ranking_options(station_id=active_station)

            try:

                scoped_df = build_export_dataframe(
                    view_scope=view_scope,
                    selected_run_id=selected_run_id,
                    collapse_by_parent=collapse_by_parent,
                    include_all_enumerants=include_all_enumerants,
                )

            except Exception as exc:

                st.error(f"Could not load results: {exc}")

                scoped_df = pd.DataFrame()

            st.info(scope_banner_text(scoped_df, view_scope, workflow_cfg.get("results_policy", DEFAULT_RESULTS_POLICY), selected_run_id))

            scope_warning = scope_filter_warning(scoped_df, view_scope)

            if scope_warning:

                st.warning(scope_warning)

            latest_manifest = _load_latest_manifest()

            if latest_manifest and str(latest_manifest.get("status")) == "completed_with_errors":

                st.warning(

                    "Latest run finished with errors on one or more targets. "

                    "Scores shown may be partial — check the run summary and logs."

                )

                if latest_manifest.get("error"):

                    st.error(str(latest_manifest["error"]))



            filtered_df = apply_results_filters(

                scoped_df,

                default_hbond_residues=_format_hbond_residues(workflow_cfg.get("required_hbond_residues")),

                station_id=active_station,

            )

            viewer_target = (

                active_receptor_names(master.get("receptors") or {})[0]

                if active_receptor_names(master.get("receptors") or {})

                else "Custom_Target"

            )

            if not filtered_df.empty and "Target" in filtered_df.columns and st.session_state.get("last_ligand_id"):

                ligand_rows = filtered_df[filtered_df["Ligand_ID"] == st.session_state.last_ligand_id]

                last_target = st.session_state.get("last_target")

                if last_target:

                    target_rows = ligand_rows[ligand_rows["Target"].astype(str) == str(last_target)]

                    if not target_rows.empty:

                        ligand_rows = target_rows

                if not ligand_rows.empty:

                    viewer_target = str(ligand_rows.iloc[0]["Target"])

            receptor_entry = (master.get("receptors") or {}).get(viewer_target, {})



            overview_tab, hits_tab, interactions_tab, structures_tab, compare_tab = st.tabs(

                ["Overview", "Hits table", "Interactions", "Structures", "Compare"]

            )

            with overview_tab:

                st.subheader("Results dashboard")

                render_inline_result_previews(

                    station_id=active_station,

                    view_scope=view_scope,

                    selected_run_id=selected_run_id,

                )

                render_benchmark_panel(
                    filtered_df,
                    target_name=viewer_target,
                    run_id=selected_run_id,
                )
                render_vs_metrics_panel(filtered_df)

                render_receptor_prep_badges(
                    load_receptor_prep_sidecar(),
                    receptors_config=master.get("receptors") or {},
                )
                render_pdb_quality_badges(master.get("receptors"))

                render_multi_target_matrix(view_scope=view_scope, selected_run_id=selected_run_id)

            with hits_tab:

                render_results_table(filtered_df, station_id=active_station)

                render_ligand_detail_drawer(filtered_df, station_id=active_station)

            with interactions_tab:

                if get_tier_manager().is_feature_enabled(Feature.PLIP):

                    missing_plip = find_missing_plip_jobs()

                    if missing_plip:

                        missing_names = ", ".join(sorted({job["ligand_id"] for job in missing_plip}))

                        st.info(

                            f"**{len(missing_plip)} docked compound(s) missing PLIP analysis:** {missing_names}. "

                            "Enable PLIP on Tab 3 when docking, or analyze them now."

                        )

                        if st.button("Analyze missing PLIP interactions", key=station_key(active_station, "plip_backfill_btn")):

                            try:

                                with st.spinner("Running PLIP for missing docked poses…"):

                                    analyzed = backfill_missing_plip()

                            except Exception as exc:

                                st.error(f"PLIP backfill failed: {exc}")

                            else:

                                if analyzed:

                                    st.success(f"PLIP analysis completed for: {', '.join(analyzed)}")

                                else:

                                    st.warning("No PLIP profiles were added. Check logs for details.")

                                st.rerun()

                    render_plip_panel(view_scope=view_scope, selected_run_id=selected_run_id, station_id=active_station)

                else:

                    st.info(pro_feature_label("PLIP interaction analysis and pocket residue highlights"))

                render_admet_dashboard(filtered_df)

            with structures_tab:

                render_structure_viewer(

                    ligand_id=st.session_state.get("last_ligand_id"),

                    target_name=viewer_target,

                    box_center=receptor_entry.get("force_center"),

                    box_size=receptor_entry.get("force_size"),

                )

            with compare_tab:

                render_run_comparison_panel()



            summary_path = rel("results", "docking_summary_report.txt")

            if not summary_path.is_file():

                summary_path = rel("results", "summary_report.txt")

            plip_path = rel("results", "interaction_profile.csv")

            admet_path = rel("results", "admet_profile.csv")



            with st.expander("Advanced: raw report files", expanded=False):

                s1, s2, s3 = st.columns(3)

                if summary_path.is_file():

                    s1.success("Summary report ready")

                else:

                    s1.info("Summary report — pending")

                if plip_path.is_file():

                    s2.success("PLIP profile ready")

                else:

                    s2.info("PLIP profile — pending")

                if admet_path.is_file() and get_tier_manager().is_feature_enabled(Feature.ADMET_DASHBOARD):

                    s3.success("ADMET profile ready")

                elif get_tier_manager().is_feature_enabled(Feature.ADMET_DASHBOARD):

                    s3.info("ADMET profile — pending")

                else:

                    s3.caption("ADMET profile — Pro tier")



                col_rpt, col_plip = st.columns(2)

                with col_rpt:

                    with st.container(border=True):

                        st.markdown("**Docking summary report**")

                        if summary_path.is_file():

                            try:

                                summary_text = summary_path.read_text(encoding="utf-8")

                            except OSError as exc:

                                st.error(f"Could not read summary report: {exc}")

                            else:

                                st.text_area(

                                    "summary_view",

                                    value=summary_text,

                                    height=320,

                                    label_visibility="collapsed",

                                )

                        else:

                            st.info("Run docking to generate the summary report.")

                with col_plip:

                    with st.container(border=True):

                        st.markdown("**PLIP interaction profile**")

                        if plip_path.is_file():

                            try:

                                plip_df = pd.read_csv(plip_path)

                            except Exception as exc:

                                st.error(f"Could not read PLIP profile: {exc}")

                            else:

                                if view_scope != "all" and "run_id" in plip_df.columns and selected_run_id:

                                    plip_df = plip_df[plip_df["run_id"].astype(str) == str(selected_run_id)]

                                st.dataframe(plip_df, use_container_width=True, height=320)

                        else:

                            st.info("Enable PLIP and run docking to populate this table.")



                if admet_path.is_file() and get_tier_manager().is_feature_enabled(Feature.ADMET_DASHBOARD):

                    with st.container(border=True):

                        st.markdown("**ADMET physicochemical profile**")

                        from docking_pro.export.limitations import ADMET_HEURISTIC_CAPTION

                        st.caption(ADMET_HEURISTIC_CAPTION)

                        try:

                            st.dataframe(pd.read_csv(admet_path), use_container_width=True)

                        except Exception as exc:

                            st.error(f"Could not read ADMET profile: {exc}")

                elif admet_path.is_file():

                    st.caption("ADMET profile on disk is hidden on Academic tier — upgrade to Pro to view.")



            st.markdown("---")

            st.subheader("Post-docking analysis suite")

            selected_ligands = _render_ligand_scope_selector(master)

            block_run = selected_ligands is not None and len(selected_ligands) == 0



            suite1, suite2 = st.columns(2)

            with suite1:

                with st.container(border=True):

                    st.markdown("**Publication figures**")

                    st.caption("Heatmap, stereoselectivity, ADMET table, residue fingerprint, chemical space.")

                    if st.button(

                        "Generate publication figures",

                        type="primary",

                        use_container_width=True,

                        disabled=block_run,

                        key="pub_figs_btn",

                    ):

                        try:

                            with st.spinner("Rendering publication figures..."):

                                out_dir = generate_publication_figures(

                                    config_path=rel("config.yaml"),

                                    selected_ligands=selected_ligands,

                                )

                        except Exception as exc:

                            st.error(f"Publication figure export failed: {exc}")

                        else:

                            st.success(f"Figures saved to `{out_dir}/`.")



            with suite2:

                with st.container(border=True):

                    st.markdown("**ChimeraX visualization export**")

                    st.caption("Session scripts and ligand coordinate files for docked poses.")

                    if st.button(

                        "Build ChimeraX sessions & PDB files",

                        type="primary",

                        use_container_width=True,

                        disabled=block_run,

                        key="chimerax_btn",

                    ):

                        try:

                            with st.spinner("Exporting ChimeraX assets..."):

                                success, total = export_chimerax_visualizations(

                                    config_path=rel("config.yaml"),

                                    selected_ligands=selected_ligands,

                                )

                        except Exception as exc:

                            st.error(f"ChimeraX export failed: {exc}")

                        else:

                            vis_dir = rel("results", "visualizations")

                            st.success(f"Wrote {success}/{total} ChimeraX session script(s) and coordinate file(s).")

                            st.info(

                                f"Saved under: `{vis_dir}/` — one folder per target "

                                f"(e.g. `{vis_dir}/HIV_Protease/warfarin_S_load.cxc`)."

                            )

                            st.caption(

                                "Open each `*_load.cxc` in UCSF ChimeraX. "

                                "Headless PNG rendering requires ChimeraX on the host — "

                                "inside Docker only scripts and PDB/PDBQT files are written."

                            )



    # ── Export tab ────────────────────────────────────────────────────────────────



    elif main_tab == "5. Export":

        if not active_station:

            st.warning("Select a Docking Station to export results.")

        else:

            export_view_scope, export_selected_run = resolve_scope_from_session(key_prefix=f"results_{active_station}")

            st.subheader("Export results")

            with st.spinner("Loading export data..."):
                try:
                    export_df = build_export_dataframe(
                        view_scope=export_view_scope,
                        selected_run_id=export_selected_run,
                    )
                except Exception as exc:
                    st.error(f"Could not prepare export data: {exc}")
                    export_df = pd.DataFrame()

            render_export_panel(

                project_name=_get_master(active_station).get("project_name"),

                export_df=export_df,

                view_scope=export_view_scope,

                selected_run_id=export_selected_run,

            )



            with st.expander("Methods paragraph export"):

                # The collapse claim is about the table exported beside this
                # paragraph, so read the very checkbox that drove it
                # (``render_export_ranking_options``). Absent -- the control has
                # not been rendered this session -- stays None: no claim.
                methods_collapse = st.session_state.get(
                    station_key(active_station, "collapse_by_parent")
                )

                methods_text = build_methods_paragraph(
                    _get_master(active_station), collapse_by_parent=methods_collapse
                )

                st.text_area("Methods", value=methods_text, height=160, label_visibility="collapsed")

                st.download_button(

                    "Download methods paragraph (.txt)",

                    data=export_methods_bytes(
                        _get_master(active_station), collapse_by_parent=methods_collapse
                    ),

                    file_name="docking_methods.txt",

                    mime="text/plain",

                    use_container_width=True,

                )



            with st.expander("Station backup & collaboration"):

                # Same rule as the server (export_station_zip) and the React Export page:
                # station zip is Pro and Enterprise.
                if not get_tier_manager().is_feature_enabled(Feature.REST_API):

                    st.info(pro_feature_label("Station zip import/export"))

                else:

                    st.caption("Export the full station workspace as a zip, or import a collaborator's station.")

                    if active_station and st.button(
                        "Prepare station zip download",
                        key="export_station_zip_btn",
                        use_container_width=True,
                    ):
                        try:
                            from docking_pro.ui.auth import can, current_identity

                            identity = current_identity()
                            if identity is not None and not can(Permission.EXPORT_DATA):
                                raise PermissionError(
                                    "Station zip export requires the 'export_data' permission."
                                )
                            zip_bytes = export_station_zip(
                                active_station,
                                caller_email=identity.email if identity else None,
                                caller_role=identity.role if identity else None,
                            )
                        except Exception as exc:
                            st.error(f"Could not build station zip: {exc}")
                        else:
                            st.download_button(
                                "Download station (.zip)",
                                data=zip_bytes,
                                file_name=f"{active_station}_backup.zip",
                                mime="application/zip",
                                use_container_width=True,
                                key="export_station_zip_download",
                            )

                    from docking_pro.ui.auth import can as _can_import, current_identity as _import_identity

                    _import_id = _import_identity()
                    _may_import = _import_id is None or _can_import(Permission.MANAGE_USERS)
                    if not _may_import:
                        st.caption(
                            "Station zip import requires the Admin role. "
                            "Ask an administrator to import a collaborator's station."
                        )
                    else:
                        uploaded_zip = st.file_uploader(
                            "Import station zip", type=["zip"], key="import_station_zip"
                        )

                        import_name = st.text_input(
                            "Imported station name (optional)", key="import_station_name"
                        )

                        max_import_bytes = station_zip_max_bytes()
                        max_import_mb = station_zip_max_mb()

                        if uploaded_zip is not None:
                            zip_size = (
                                uploaded_zip.size
                                if uploaded_zip.size is not None
                                else len(uploaded_zip.getvalue())
                            )
                            size_label = (
                                f"{zip_size / (1024 * 1024):.1f} MB"
                                if zip_size >= 1024 * 1024
                                else f"{zip_size / 1024:.1f} KB"
                            )
                            st.caption(
                                f"Selected: **{uploaded_zip.name}** ({size_label}). "
                                f"Maximum import size: **{max_import_mb} MB** "
                                f"(override via `DOCKING_PRO_STATION_ZIP_MAX_MB` in `.env`)."
                            )
                            if zip_size > max_import_bytes:
                                st.warning(f"File exceeds the {max_import_mb} MB import limit.")

                        if uploaded_zip and st.button("Import station", key="import_station_btn"):

                            zip_bytes = uploaded_zip.getvalue()

                            if len(zip_bytes) > max_import_bytes:

                                st.error(f"Station zip exceeds {max_import_mb} MB limit.")

                            elif not zip_bytes.startswith(b"PK"):

                                st.error("File does not look like a valid zip archive.")

                            else:

                                try:

                                    progress = st.progress(0, text="Reading station archive…")
                                    progress.progress(20, text="Extracting files…")
                                    new_id = import_station_zip(
                                        zip_bytes,
                                        import_name or None,
                                        caller_email=_import_id.email if _import_id else None,
                                        caller_role=_import_id.role if _import_id else None,
                                    )
                                    progress.progress(90, text="Finalizing station metadata…")

                                    st.success(f"Imported station **{new_id}**.")

                                    # Route through the same funnel as every other
                                    # "enter a station" path (Task 1 per-station RBAC):
                                    # auto-grant the importer access to their own new
                                    # station, then load it via _load_station_into_session
                                    # (not a direct st.session_state poke) so the
                                    # can_access_station guard applies here too.
                                    from docking_pro.ui.components.station_selector import (
                                        _auto_grant_own_station,
                                        _load_station_into_session,
                                    )

                                    _auto_grant_own_station(new_id)

                                    _load_station_into_session(new_id)

                                    progress.progress(100, text="Import complete.")
                                    st.rerun()

                                except Exception as exc:

                                    st.error(str(exc))



            st.divider()

            _render_archive_expander()



    # ── Admin tab ─────────────────────────────────────────────────────────────────



    elif main_tab == "6. Admin":

        render_admin_tab(active_station=active_station, sso_identity=_sso_identity)



@st.fragment
def _main_workspace_fragment() -> None:
    """Tab switches rerun only this region — avoids full-page white flash and tab bleed."""
    ctx = st.session_state.get("_workspace_ctx")
    if not ctx or not ctx.get("active_station"):
        return
    _render_main_workspace(ctx)


def _render_pipeline_completion_banner(active_station: str) -> None:
    """Show success/partial/failure after a pipeline subprocess exits."""
    master = _get_master(active_station)
    active_names = active_ligand_names(master.get("ligands") or {})
    if active_names:
        st.session_state.last_ligand_id = active_names[0]
    latest = _load_latest_manifest()
    if latest:
        run_id = latest.get("run_id")
        if run_id and get_tier_manager().is_enterprise_accessible():
            try:
                from docking_pro.compliance.audit_trail import load_audit_trail

                audit = load_audit_trail(str(run_id))
            except Exception:
                audit = None
            if audit and audit.get("user_source") == "env_fallback":
                st.warning(
                    "**Unauthenticated env fallback** — this run's manifest user comes from "
                    "`DOCKING_PRO_USER`, not a signed-in SSO identity."
                )
        for warning in latest.get("warnings") or []:
            st.warning(warning)
        render_receptor_prep_badges(
            latest.get("receptor_prep"),
            receptors_config=master.get("receptors") or {},
        )
        status = str(latest.get("status", "completed"))
        if status == "completed_with_errors":
            st.warning("Docking finished with errors on one or more targets.")
            if latest.get("error"):
                st.error(str(latest["error"]))
            st.success("Partial results were saved — review the Results tab.")
        elif status == "failed":
            st.error("Docking run failed.")
            if latest.get("error"):
                st.error(str(latest["error"]))
        else:
            st.success("Docking run completed successfully.")
            st.balloons()
    else:
        st.success("Docking run completed successfully.")
        st.balloons()


def _render_live_log_panel(
    *,
    expanded: bool = True,
    station_id: str | None = None,
    run_scoped: bool = False,
) -> None:
    """Show the pipeline log file in an expander."""
    with st.expander("Live log", expanded=expanded):
        log_path = rel("logs", "docking_pro.log")
        start_offset = None
        if run_scoped and station_id is not None:
            start_offset = st.session_state.get(station_key(station_id, "live_log_byte_offset"))
        snippet = read_live_log_snippet(log_path, start_offset=start_offset)
        if snippet is not None:
            if run_scoped and start_offset is not None:
                st.caption("Showing output for the current run only.")
            st.code(snippet)
        else:
            st.caption("No pipeline log yet — start a docking run to stream output here.")


@st.fragment(run_every=PIPELINE_POLL_INTERVAL_S)
def _pipeline_live_log_fragment(active_station: str) -> None:
    """Refresh live log without rerunning the whole page (avoids white flash)."""
    if not is_active_main_tab(active_station, MAIN_TAB_RUN):
        return
    was_running = st.session_state.get("pipeline_proc") is not None
    exit_code = _finalize_pipeline_if_exited(active_station)
    _render_live_log_panel(expanded=True, station_id=active_station, run_scoped=True)
    if exit_code is not None:
        fragment_rerun()
        return
    if st.session_state.get("pipeline_proc") is not None:
        st.info("Pipeline running — use **Cancel running pipeline** in the sidebar to stop.")
        return
    if was_running:
        fragment_rerun()


def _start_pipeline_subprocess(
    config_path: Path,
    *,
    station_id: str | None,
    enable_plip: bool,
    force_reprotonation: bool,
    enable_flexible: bool,
    report_all: bool,
) -> subprocess.Popen:
    """Launch the pipeline subprocess, guarded by the same exclusive run lock
    used by the REST API and batch queue runner (P3-001).

    Checked here first for a fast UI-level refusal (no wasted subprocess
    spawn), and again immediately after spawning to close the race window —
    if we still lose the race, the subprocess we just started is terminated
    and the lock error is propagated to the caller.
    """
    if is_lock_active():
        raise PipelineLockError(read_lock())

    cmd = [sys.executable, "-m", "docking_pro.pipeline.orchestrator", "--config", str(config_path)]
    if enable_plip:
        cmd.append("--plip")
    if force_reprotonation:
        cmd.append("--force-reprotonation")
    if not enable_flexible:
        cmd.append("--no-flexible")
    if report_all:
        cmd.append("--report-all")
    env = os.environ.copy()
    # Carry the SSO-verified identity across the subprocess boundary (see
    # docking_pro/identity.py) — set only in this invocation's env dict, never
    # on the parent process's os.environ, since that's shared across every
    # concurrent Streamlit session and must not leak one user's identity into
    # another's run.
    identity = current_identity()
    if identity is not None:
        env["DOCKING_PRO_SSO_AUTHENTICATED_USER"] = identity.email
    if station_id:
        env["DOCKING_PRO_STATION"] = station_id
    # The lock is held under this token, acquired here for the child's pid;
    # the child adopts it via the env var instead of taking the lock again.
    # Without the token the child could not tell this hand-over from a second
    # run in its own process (review 06#7).
    lock_owner = new_lock_owner()
    env[LOCK_OWNER_ENV] = lock_owner
    proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env, start_new_session=True)
    lock_user = identity.email if identity is not None else None
    try:
        acquire_lock(proc.pid, station_id, user=lock_user, owner=lock_owner)
    except PipelineLockError:
        terminate_subprocess_tree(proc)
        raise
    return proc


def _docking_params(master: dict[str, Any]) -> dict[str, Any]:
    return {**DEFAULT_DOCKING_PARAMS, **(master.get("docking_params") or {})}


def _format_hbond_residues(raw: Any) -> str:
    return ", ".join(parse_required_residues(raw))


def _apply_sidebar_params(
    master: dict[str, Any],
    *,
    project_name: str,
    exhaustiveness: int,
    num_modes: int,
    energy_range: float,
    min_rmsd: float,
    num_conformers: int,
    random_seed: int,
    n_cpu_ui: int,
    dock_timeout_s: int,
    results_policy: str = DEFAULT_RESULTS_POLICY,
    physiological_protonation: bool = True,
    protonation_dominant_only: bool = False,
    tautomer_enum: bool = False,
    pre_dock_filter_pains: bool = True,
    pre_dock_filter_sa: bool = True,
    pre_dock_max_sa: float = 6.0,
    post_dock_enforce_hbond: bool = False,
    cloud_backend: str = "local",
    webhook_url: str = "",
    required_hbond_residues: str = "",
    scoring_engine: str = "vina",
    cnn_scoring: str = "rescore",
    cnn_model: str = "default",
    docking_mode: str = "standard",
    enable_flexible: bool = True,
    enable_plip: bool = False,
    force_reprotonation: bool = False,
    report_current_only: bool = True,
) -> dict[str, Any]:
    master = dict(master)
    master["project_name"] = str(project_name).strip() or "Arene Docking Run"
    n_cpu_cfg = int(n_cpu_ui) if int(n_cpu_ui) > 0 else None
    master["docking_params"] = {
        "exhaustiveness": int(exhaustiveness),
        "num_modes": int(num_modes),
        "energy_range": float(energy_range),
        "min_rmsd": float(min_rmsd),
        "num_conformers": int(num_conformers),
        "random_seed": int(random_seed),
        "n_cpu": n_cpu_cfg,
        "dock_timeout_s": int(dock_timeout_s),
        "scoring_engine": str(scoring_engine or "vina"),
        "cnn_scoring": str(cnn_scoring or "rescore"),
        "cnn_model": str(cnn_model or "default"),
        "docking_mode": str(docking_mode or "standard"),
    }
    workflow = dict(master.get("workflow") or DEFAULT_WORKFLOW)
    # 15#1, second layer: a run must not carry a destructive policy from stale
    # config or widget state when this user may not remove results.
    requested_policy = results_policy if results_policy in RESULTS_POLICIES else DEFAULT_RESULTS_POLICY
    if requested_policy != DEFAULT_RESULTS_POLICY and not _can_remove_results():
        requested_policy = DEFAULT_RESULTS_POLICY
    workflow["results_policy"] = requested_policy
    workflow["physiological_protonation"] = bool(physiological_protonation)
    workflow["protonation_dominant_only"] = bool(protonation_dominant_only)
    workflow["tautomer_enum"] = bool(tautomer_enum)
    workflow["pre_dock_filter_pains"] = bool(pre_dock_filter_pains)
    workflow["pre_dock_filter_sa"] = bool(pre_dock_filter_sa)
    workflow["pre_dock_max_sa"] = float(pre_dock_max_sa)
    workflow["post_dock_enforce_hbond"] = bool(post_dock_enforce_hbond)
    workflow["cloud_backend"] = str(cloud_backend or "local")
    workflow["webhook_url"] = str(webhook_url or "").strip()
    workflow["required_hbond_residues"] = parse_required_residues(required_hbond_residues)
    workflow["run_enable_flexible"] = bool(enable_flexible)
    workflow["run_enable_plip"] = bool(enable_plip)
    workflow["run_force_reprotonation"] = bool(force_reprotonation)
    workflow["run_report_current_only"] = bool(report_current_only)
    master["workflow"] = workflow
    return master


def _count_targets(master: dict[str, Any]) -> tuple[int, int]:
    receptors = master.get("receptors") or {}
    total = len(receptors)
    active = sum(1 for entry in receptors.values() if is_active(entry, default=True))
    return active, total


def _count_ligands(master: dict[str, Any]) -> tuple[int, int]:
    ligands = master.get("ligands") or {}
    total = len(ligands)
    active = sum(1 for entry in ligands.values() if is_active(entry))
    return active, total


def _render_status_dots() -> None:
    if not st.session_state.get("active_station"):
        return
    withheld = {str(path) for path in withheld_tier_artifacts()}
    for label, rel_path in STATUS_FILES:
        path = rel(rel_path)
        # A withheld paid-tier artifact stays on disk (it is the lab's own
        # result) but must not be advertised as ready on a tier that cannot
        # open it.
        exists = path.is_file() and str(path) not in withheld
        icon = "●" if exists else "○"
        color = "#34D399" if exists else "#8699B0"
        st.markdown(
            f'<p style="color:{color};font-size:0.78rem;margin:0.1rem 0;">{icon}&nbsp; {label}</p>',
            unsafe_allow_html=True,
        )


def _load_affinity_ranking() -> list[str]:
    """Rank ligands by primary docking score (GNINA CNN affinity when present)."""
    from docking_pro.pipeline.analysis import _primary_score_column
    from docking_pro.shared.score_direction import lower_is_better_key

    frames: list[pd.DataFrame] = []
    for csv_path in glob.glob(str(rel("results", "docked_poses", "*", "*_screening_results.csv"))):
        try:
            df = pd.read_csv(csv_path)
            if "ligand_name" not in df.columns:
                continue
            engine = "vina"
            if "scoring_engine" in df.columns:
                engines = {str(v).lower().strip() for v in df["scoring_engine"].dropna().unique()}
                if "gnina" in engines:
                    engine = "gnina"
            elif "best_cnn_affinity" in df.columns and df["best_cnn_affinity"].notna().any():
                engine = "gnina"
            score_col, _ = _primary_score_column(df, engine)
            if score_col not in df.columns:
                continue
            chunk = df[["ligand_name"]].copy()
            # Ascending = best for either engine (CNN affinity is negated).
            chunk["_rank_score"] = lower_is_better_key(df[score_col], score_col).to_numpy()
            frames.append(chunk)
        except Exception:
            continue
    if not frames:
        return []
    merged = pd.concat(frames, ignore_index=True)
    merged["_rank_score"] = pd.to_numeric(merged["_rank_score"], errors="coerce")
    merged = merged.dropna(subset=["_rank_score"])
    merged = merged.sort_values("_rank_score", kind="mergesort").drop_duplicates("ligand_name")
    return merged["ligand_name"].astype(str).tolist()


def _render_ligand_scope_selector(master: dict[str, Any]) -> set[str] | None:
    """Return selected ligand names, or None for all available."""
    available = sorted((master.get("ligands") or {}).keys())
    ranked = _load_affinity_ranking()
    pickable = sorted(set(available) | set(ranked))

    mode = st.radio(
        "Ligands to include",
        options=["All available", "Top N by affinity", "Pick specific"],
        horizontal=True,
        help="Scope publication figures and ChimeraX export.",
    )

    if mode == "All available":
        st.caption(f"Including all available ligands ({len(pickable)}).")
        return None

    if mode == "Top N by affinity":
        if not ranked:
            st.warning("No docked affinities found yet — run docking first, or use another mode.")
            return set()
        top_n = st.slider("How many top binders?", 1, len(ranked), min(5, len(ranked)))
        selected = ranked[:top_n]
        st.caption("Top binders: " + ", ".join(selected))
        return set(selected)

    selected = st.multiselect(
        "Choose ligands",
        options=pickable,
        default=[],
        placeholder="Start typing to add ligands…",
    )
    if selected:
        st.caption(f"Scoped to {len(selected)} of {len(pickable)} ligand(s).")
    else:
        st.caption("No ligands chosen yet — pick at least one above.")
    return set(selected)


class _StreamlitLogHandler(logging.Handler):
    def __init__(self, placeholder: Any) -> None:
        super().__init__()
        self.placeholder = placeholder
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))
        self.placeholder.code("\n".join(self.lines))


def _attach_streamlit_logging(placeholder: Any) -> _StreamlitLogHandler:
    root = logging.getLogger()
    for existing in list(root.handlers):
        if isinstance(existing, _StreamlitLogHandler):
            root.removeHandler(existing)
    handler = _StreamlitLogHandler(placeholder)
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S"))
    root.addHandler(handler)
    return handler


def _detach_streamlit_logging(handler: _StreamlitLogHandler) -> None:
    root = logging.getLogger()
    if handler in root.handlers:
        root.removeHandler(handler)


def _safe_coord_triplet(value: Any, default: list[float]) -> list[float]:
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        try:
            return [float(value[0]), float(value[1]), float(value[2])]
        except (TypeError, ValueError):
            pass
    return list(default)


def _safe_results_policy_index(workflow_cfg: dict[str, Any]) -> int:
    policy = workflow_cfg.get("results_policy", DEFAULT_RESULTS_POLICY)
    if policy not in RESULTS_POLICIES:
        policy = DEFAULT_RESULTS_POLICY
    return list(RESULTS_POLICIES).index(policy)


def _safe_n_cpu_value(params: dict[str, Any]) -> int:
    cfg_ncpu = params.get("n_cpu")
    try:
        return int(cfg_ncpu) if cfg_ncpu else 0
    except (TypeError, ValueError):
        return 0


def _load_latest_manifest() -> dict[str, Any] | None:
    marker = rel("runs", "_latest_run_id")
    if marker.is_file():
        run_id = marker.read_text(encoding="utf-8").strip()
        manifest_path = rel("runs", run_id, "manifest.json")
        if manifest_path.is_file():
            try:
                return json.loads(manifest_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                return None
    runs_dir = rel("runs")
    if runs_dir.is_dir():
        manifests = sorted(runs_dir.glob("run_*/manifest.json"))
        if manifests:
            try:
                return json.loads(manifests[-1].read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                return None
    return None


def _render_grid_override(master: dict[str, Any], station_id: str) -> dict[str, Any]:
    sk = lambda name: station_key(station_id, name)
    with st.expander("Grid box override (force_center / force_size)", expanded=False):
        st.caption(
            "Set explicit Vina grid coordinates for a target. Leave blank to use automatic "
            "native-ligand box detection from the receptor table."
        )
        receptors = master.get("receptors") or {}
        target_names = list(receptors.keys())
        if not target_names:
            st.info("Add a target in the registry above first.")
            return master

        target_name = st.selectbox("Target", target_names, key=sk("grid_override_target"))
        entry = dict(receptors.get(target_name, {}))
        force_center = _safe_coord_triplet(entry.get("force_center"), [0.0, 0.0, 0.0])
        force_size = _safe_coord_triplet(entry.get("force_size"), [20.0, 20.0, 20.0])

        st.markdown("**Force center (Å)**")
        c1, c2, c3 = st.columns(3)
        with c1:
            cx = st.number_input("X", value=float(force_center[0]), key=sk(f"grid_cx_{target_name}"))
        with c2:
            cy = st.number_input("Y", value=float(force_center[1]), key=sk(f"grid_cy_{target_name}"))
        with c3:
            cz = st.number_input("Z", value=float(force_center[2]), key=sk(f"grid_cz_{target_name}"))

        st.markdown("**Force size (Å)**")
        s1, s2, s3 = st.columns(3)
        with s1:
            sx = st.number_input("Size X", value=float(force_size[0]), min_value=1.0, key=sk(f"grid_sx_{target_name}"))
        with s2:
            sy = st.number_input("Size Y", value=float(force_size[1]), min_value=1.0, key=sk(f"grid_sy_{target_name}"))
        with s3:
            sz = st.number_input("Size Z", value=float(force_size[2]), min_value=1.0, key=sk(f"grid_sz_{target_name}"))

        use_override = st.checkbox(
            "Use forced grid for this target",
            value=bool(entry.get("force_center") and entry.get("force_size")),
            key=sk(f"grid_use_override_{target_name}"),
        )

        st.markdown("**Auto-detect binding sites**")
        pocket_limits = get_limits()
        pocket_method = "fpocket"
        if "p2rank" in pocket_limits.pocket_engines:
            pocket_method = st.radio(
                "Detection method",
                options=list(pocket_limits.pocket_engines),
                index=0 if entry.get("pocket_method", "fpocket") != "p2rank" else 1,
                horizontal=True,
                key=sk(f"pocket_method_{target_name}"),
            )
        else:
            st.caption(pro_feature_label("P2Rank pocket detection"))

        if st.button("Auto-detect binding sites", key=sk("pocket_detect_btn")):
            from docking_pro.pipeline.pocket_detection import detect_pockets
            from docking_pro.pipeline.receptor_paths import resolve_custom_receptor_pdb

            pdb_path = resolve_custom_receptor_pdb(target_name, entry)
            if pdb_path is None:
                pdb_path = rel("proteins", "raw", f"{entry.get('pdb_id', '6WV3')}.pdb")
            if not pdb_path.is_file():
                st.error("Upload a custom PDB or download a structure before detecting pockets.")
            else:
                try:
                    pockets = detect_pockets(
                        pdb_path,
                        method=pocket_method,
                        padding=float(entry.get("padding", 6.0)),
                    )
                    st.session_state[pocket_cache_key(station_id, target_name)] = [p.to_dict() for p in pockets]
                    st.success(
                        f"Detected {len(pockets)} pocket(s) via {pocket_method}. Select one below, then Apply."
                    )
                except Exception as exc:
                    st.error(str(exc))

        detected = st.session_state.get(pocket_cache_key(station_id, target_name)) or entry.get("detected_pockets") or []
        selected_pocket_id = entry.get("selected_pocket")
        if detected:
            pocket_labels = []
            for pocket in detected:
                score = pocket.get("score", 0.0)
                center = pocket.get("center") or [0.0, 0.0, 0.0]
                pocket_id = pocket.get("pocket_id", "?")
                pocket_labels.append(
                    f"Pocket {pocket_id} — score {float(score):.3f} — center "
                    f"({float(center[0]):.1f}, {float(center[1]):.1f}, {float(center[2]):.1f})"
                )
            if not pocket_labels:
                st.warning("Detected pockets could not be displayed — re-run pocket detection.")
            else:
                pick_index = 0
                if selected_pocket_id is not None:
                    for idx, pocket in enumerate(detected):
                        if pocket.get("pocket_id") == selected_pocket_id:
                            pick_index = idx
                            break
                picked = st.radio(
                    "Select detected pocket",
                    pocket_labels,
                    index=pick_index,
                    key=sk(f"pocket_pick_{target_name}"),
                )
                chosen = detected[pocket_labels.index(picked)]
                st.session_state[selected_pocket_cache_key(station_id, target_name)] = chosen

        st.markdown("**Advanced receptor fields** (native ligand, padding, chains — see ? for A + B)")
        updated_info = render_receptor_input(
            default_pdb_id=str(entry.get("pdb_id", "6WV3")),
            existing=entry,
            target_name=target_name,
            station_id=station_id,
        )
        clean_info = {k: v for k, v in updated_info.items() if not str(k).startswith("_")}

        render_pdb_quality_setup_info(
            str(updated_info.get("pdb_id", "")),
            custom_pdb=bool(updated_info.get("custom_pdb_path")),
            key_prefix=f"{station_id}_{target_name}_",
        )

        st.markdown("**Redocking validation (self-docking sanity check)**")
        st.caption(
            "Redocks the native co-crystal ligand into its own pocket and measures RMSD "
            "to the crystal pose — the standard PDBbind/CASF self-docking check. Runs a "
            "real (slower) docking job; only runs when you click the button below."
        )
        # Session-only badge: do not show the persisted sidecar on page load —
        # user must click Validate again after restart (sidecar still saved for Benchmark).
        session_redock_key = sk(f"redock_session_result_{target_name}")
        session_redock = st.session_state.get(session_redock_key)
        if session_redock is not None:
            _render_redocking_result(session_redock)
        else:
            st.caption("Not yet validated this session — click Validate below.")

        if st.button(
            "Validate this target (redock native ligand)",
            key=sk(f"redock_validate_btn_{target_name}"),
        ):
            with st.spinner(
                f"Redocking native ligand for {target_name} — this runs a real docking "
                "job and may take a minute or more..."
            ):
                try:
                    redock_result = validate_target_redocking(
                        target_name,
                        clean_info,
                        dock_cfg=_docking_params(master),
                        workflow=master.get("workflow") if isinstance(master.get("workflow"), dict) else {},
                        library_ligands=master.get("ligands") or {},
                    )
                except Exception as exc:
                    st.error(f"Redocking validation failed unexpectedly: {exc}")
                    redock_result = None
            if redock_result is not None:
                save_redocking_result(redock_result)
                st.session_state[session_redock_key] = redock_result
                _render_redocking_result(redock_result)

        st.caption(
            "After redocking, generate an enrichment report under **Results → Benchmark**."
        )

        if st.button("Apply grid & receptor overrides", key=sk("grid_apply_btn")):
            grid_errors: list[str] = []
            for label, value in (("Center X", cx), ("Center Y", cy), ("Center Z", cz)):
                if abs(float(value)) > 1000.0:
                    grid_errors.append(f"{label} must be between -1000 and 1000 Å.")
            for label, value in (("Size X", sx), ("Size Y", sy), ("Size Z", sz)):
                if float(value) < 1.0 or float(value) > 200.0:
                    grid_errors.append(f"{label} must be between 1 and 200 Å.")
            if grid_errors:
                for message in grid_errors:
                    st.error(message)
            else:
                master = dict(master)
                receptors = dict(master.get("receptors", {}))
                merged = {**receptors.get(target_name, {}), **clean_info}
                chosen_pocket = st.session_state.get(selected_pocket_cache_key(station_id, target_name))
                detected_pockets = st.session_state.get(pocket_cache_key(station_id, target_name)) or entry.get("detected_pockets")
                if chosen_pocket:
                    merged["selected_pocket"] = chosen_pocket.get("pocket_id")
                    merged["pocket_method"] = chosen_pocket.get("method", "fpocket")
                    merged["detected_pockets"] = detected_pockets or [chosen_pocket]
                    merged["force_center"] = list(chosen_pocket.get("center", force_center))
                    merged["force_size"] = list(chosen_pocket.get("size", force_size))
                elif use_override:
                    merged["force_center"] = [float(cx), float(cy), float(cz)]
                    merged["force_size"] = [float(sx), float(sy), float(sz)]
                else:
                    merged.pop("force_center", None)
                    merged.pop("force_size", None)
                    merged.pop("selected_pocket", None)
                    merged.pop("pocket_method", None)
                receptors[target_name] = merged
                master["receptors"] = receptors
                _set_master(station_id, master)
                st.success(
                    f"Updated grid overrides for **{target_name}** in session. "
                    "Click **Save target library** to persist."
                )
                st.rerun()

    return master


def _render_redocking_result(result: RedockingResult) -> None:
    """Show a pass/marginal/fail badge for a stored or freshly-run redocking check."""
    if result.status == "pass":
        st.success(
            f"✅ Pass — RMSD {result.rmsd_angstrom:.2f} Å to crystal "
            f"{result.native_ligand_resname} (< {REDOCKING_RMSD_PASS_ANGSTROM:.1f} Å). "
            "The grid box/pocket/prep setup for this target recovers the known binding pose."
        )
    elif result.status == "marginal":
        st.warning(
            f"⚠️ Marginal — RMSD {result.rmsd_angstrom:.2f} Å to crystal "
            f"{result.native_ligand_resname} ({REDOCKING_RMSD_PASS_ANGSTROM:.1f}\u2013"
            f"{REDOCKING_RMSD_MARGINAL_ANGSTROM:.1f} Å). Borderline pose recovery — treat "
            "downstream rankings for this target with reduced confidence."
        )
    elif result.status == "fail":
        st.error(
            f"❌ Fail — RMSD {result.rmsd_angstrom:.2f} Å to crystal "
            f"{result.native_ligand_resname} (> {REDOCKING_RMSD_MARGINAL_ANGSTROM:.1f} Å). "
            "The current grid box/pocket/prep setup does not recover the known binding pose — "
            "review the grid box, chain selection, or receptor prep before trusting scores "
            "for this target."
        )
    elif result.status == "no_native_ligand":
        st.info(f"ℹ️ {result.detail}")
    else:
        st.error(f"Redocking validation could not complete: {result.detail}")
    st.caption(
        "See `docs/VALIDATION_CHECKLIST.md` for what to do with a pass/marginal/fail result."
    )
    if result.checked_at:
        st.caption(f"Last checked: {result.checked_at}")


def _render_validate_target(master: dict[str, Any], station_id: str) -> None:
    sk = lambda name: station_key(station_id, name)
    receptors = master.get("receptors") or {}
    target_names = list(receptors.keys()) or ["(add a target first)"]
    target_name = st.selectbox("Target to validate", target_names, key=sk("validate_target_sel"))

    ref_options = ["Auto-detect reference ligand"]
    for name in (master.get("ligands") or {}):
        if str(name).endswith("_ref"):
            ref_options.append(name)
    ref_choice = st.selectbox("Reference ligand (RMSD / contacts)", ref_options, key=sk("validate_ref_sel"))

    if st.button("Run validation checklist", type="primary", key=sk("validate_run_btn")):
        if target_name == "(add a target first)":
            st.warning("Add a target first.")
            return

        receptor_info = dict(receptors.get(target_name, {}))
        receptor_info = {k: v for k, v in receptor_info.items() if k != "active"}

        ref_name, ref_smiles = None, None
        if ref_choice != "Auto-detect reference ligand":
            ref_name = ref_choice
            ref_smiles = get_smiles((master.get("ligands") or {}).get(ref_name, ""))
        else:
            ref_name, ref_smiles = suggest_ref_ligand(target_name, master.get("ligands"))

        with st.spinner(f"Validating {target_name}..."):
            try:
                report = validate_receptor(
                    target_name,
                    receptor_info,
                    ref_ligand_name=ref_name,
                    ref_ligand_smiles=ref_smiles,
                )
            except Exception as exc:
                st.error(f"Validation failed: {exc}")
                return
        st.session_state[validation_cache_key(station_id)] = report.to_dict()
        st.session_state[validation_text_key(station_id)] = format_report_text(report)

    cached = st.session_state.get(validation_cache_key(station_id), {})
    if cached.get("target_name") == target_name:
        if cached.get("overall_pass"):
            st.success(f"Overall: PASS — {target_name} is ready for docking.")
        else:
            st.warning("Overall: needs attention — review failed checks below.")

        for check in cached.get("checks", []):
            optional = str(check.get("check_id", "")).startswith("optional_")
            icon = "✅" if check.get("passed") else ("ℹ️" if optional else "❌")
            st.markdown(f"{icon} **{check.get('label', '')}**")
            if check.get("detail"):
                st.caption(check["detail"])

        with st.expander("Full validation log"):
            st.code(st.session_state.get(validation_text_key(station_id), ""))


def _render_smiles_add_expander(master: dict[str, Any], station_id: str) -> dict[str, Any]:
    sk = lambda name: station_key(station_id, name)
    with st.expander("Add compounds from SMILES", expanded=False):
        with st.container(border=True):
            st.markdown("**Quick single SMILES**")
            ligand_id, single_smiles = render_single_smiles_input()
            if st.button("Add quick SMILES entry", key=sk("quick_smiles_add_btn")):
                if ligand_id and single_smiles:
                    try:
                        canon = canonicalize_ligand_smiles(single_smiles)
                        master = dict(_get_master(station_id))
                        ligands = dict(master.get("ligands", {}))
                        ligands[str(ligand_id).strip()] = {"smiles": canon, "active": True}
                        master["ligands"] = ligands
                        _set_master(station_id, master)
                        _save_master_safe(station_id, master)
                        st.success(f"Added **{ligand_id}**.")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
                else:
                    st.error("Enter both ligand ID and SMILES.")

        add_mode = st.radio(
            "Add mode",
            options=["R/S enantiomer pair", "Single ligand (no enantiomers)"],
            horizontal=True,
            key=sk("lig_add_mode"),
        )

        col1, col2 = st.columns([1, 2])
        with col1:
            if add_mode.startswith("R/S"):
                base_name = st.text_input(
                    "Base name (no _R/_S suffix)",
                    placeholder="m_nitro",
                    key=sk("en_base_name"),
                )
            else:
                base_name = st.text_input(
                    "Ligand name",
                    placeholder="my_compound",
                    key=sk("single_lig_name"),
                )
            mark_active = st.checkbox("Mark as Active", value=False, key=sk("en_active"))
            overwrite = st.checkbox("Overwrite if name already exists", value=False, key=sk("en_overwrite"))
        with col2:
            smiles = st.text_area("SMILES", height=100, key=sk("en_smiles"))
            if smiles:
                n_chiral = count_chiral_centers(smiles)
                if add_mode.startswith("R/S") and n_chiral == 0:
                    st.info("No chiral centers detected — switch to **Single ligand** mode.")
                elif not add_mode.startswith("R/S") and n_chiral > 0:
                    st.caption(f"{n_chiral} chiral center(s) detected — stored with the stereo you provide.")

        preview_col, add_col = st.columns(2)
        do_preview = preview_col.button("Preview", use_container_width=True, key=sk("en_preview_btn"))
        btn_label = "Generate & add R/S pair" if add_mode.startswith("R/S") else "Add single ligand"
        do_add = add_col.button(btn_label, type="primary", use_container_width=True, key=sk("en_add_btn"))

        if do_preview or do_add:
            if not base_name or not smiles:
                st.error("Name and SMILES are both required.")
            elif add_mode.startswith("R/S"):
                try:
                    pair = generate_rs_enantiomer_pair(base_name, smiles)
                    preview_df = pd.DataFrame(
                        [
                            {
                                "Ligand Name": pair.r_name,
                                "Suffix": pair.r_name[len(pair.base_name) + 1 :],
                                "Stereocenters": format_stereocenters(pair.r_chiral_centers),
                                "SMILES": pair.r_smiles,
                            },
                            {
                                "Ligand Name": pair.s_name,
                                "Suffix": pair.s_name[len(pair.base_name) + 1 :],
                                "Stereocenters": format_stereocenters(pair.s_chiral_centers),
                                "SMILES": pair.s_smiles,
                            },
                        ]
                    )
                    st.dataframe(preview_df, use_container_width=True, hide_index=True)
                    for warning in pair.warnings:
                        st.warning(warning)

                    if do_add:
                        ligands = dict(master.get("ligands", {}))
                        conflicts = [n for n in (pair.r_name, pair.s_name) if n in ligands]
                        if conflicts and not overwrite:
                            st.error(f"Already in library: {', '.join(conflicts)}.")
                        else:
                            ligands[pair.r_name] = {"smiles": pair.r_smiles, "active": bool(mark_active)}
                            ligands[pair.s_name] = {"smiles": pair.s_smiles, "active": bool(mark_active)}
                            master = dict(master)
                            master["ligands"] = ligands
                            _set_master(station_id, master)
                            _save_master_safe(station_id, master)
                            st.success(f"Added **{pair.r_name}** and **{pair.s_name}**.")
                            st.rerun()
                except Exception as exc:
                    st.error(f"Could not generate enantiomer pair: {exc}")
            else:
                try:
                    canon = canonicalize_ligand_smiles(smiles)
                    single_name = str(base_name).strip()
                    preview_df = pd.DataFrame(
                        [{"Ligand Name": single_name, "Chiral centers": count_chiral_centers(canon), "SMILES": canon}]
                    )
                    st.dataframe(preview_df, use_container_width=True, hide_index=True)
                    if do_add:
                        ligands = dict(master.get("ligands", {}))
                        if single_name in ligands and not overwrite:
                            st.error(f"**{single_name}** already exists.")
                        else:
                            ligands[single_name] = {"smiles": canon, "active": bool(mark_active)}
                            master = dict(master)
                            master["ligands"] = ligands
                            _set_master(station_id, master)
                            _save_master_safe(station_id, master)
                            st.success(f"Added **{single_name}**.")
                            st.rerun()
                except Exception as exc:
                    st.error(f"Could not add ligand: {exc}")

    return master


def _render_cache_clear_expander(master: dict[str, Any], station_id: str) -> None:
    sk = lambda name: station_key(station_id, name)
    with st.expander("Clear ligand cache", expanded=False):
        cache_names = sorted((master.get("ligands") or {}).keys())
        scope = st.radio(
            "Scope",
            options=["Single ligand", "All ligands in library"],
            horizontal=True,
            key=sk("cache_scope"),
        )
        cache_all = scope.startswith("All")
        cache_pick = st.selectbox(
            "Ligand",
            options=cache_names or ["(no ligands in library)"],
            key=sk("cache_ligand_pick"),
            disabled=cache_all,
        )

        c1, c2, c3 = st.columns(3)
        clear_input = c1.checkbox("Input cache (SDF + PDBQT)", value=False, key=sk("cache_clear_input"))
        clear_docked = c2.checkbox("Docked poses", value=False, key=sk("cache_clear_docked"))
        clear_csv = c3.checkbox("Screening CSV rows", value=False, key=sk("cache_clear_csv"))

        def _entry_matches(entry: dict) -> bool:
            if entry["action"] == "delete_file":
                if entry["category"].startswith("Docked pose"):
                    return clear_docked
                return clear_input
            if entry["action"] == "remove_csv_row":
                return clear_csv
            return False

        preview_rows: list[dict] = []
        if cache_names and (clear_input or clear_docked or clear_csv):
            preview_ligands = cache_names if cache_all else ([cache_pick] if cache_pick in cache_names else [])
            for ligand_name in preview_ligands:
                for entry in find_ligand_cache_files(ligand_name):
                    if not _entry_matches(entry):
                        continue
                    row = {
                        "Type": entry["category"],
                        "Path": entry["path"],
                        "Size (KB)": entry["size_kb"] if entry["size_kb"] is not None else "—",
                        "Action": "Delete file" if entry["action"] == "delete_file" else "Remove CSV row",
                    }
                    if cache_all:
                        row = {"Ligand": ligand_name, **row}
                    preview_rows.append(row)

        if preview_rows:
            st.dataframe(pd.DataFrame(preview_rows[:100]), use_container_width=True, hide_index=True)
        elif cache_names:
            st.caption("No cache files match the selected options.")

        confirm_label = (
            f"I want to clear cache for **all ligands** ({len(cache_names)} compounds)"
            if cache_all
            else f"I want to clear cache for **{cache_pick}**"
        )
        confirmed = st.checkbox(confirm_label, value=False, key=sk("cache_confirm"))

        if st.button("Clear selected cache", type="primary", key=sk("cache_clear_btn")):
            # 15#1: this hard-deletes poses, inputs and CSV rows for every
            # ligand in the station.
            if not _can_remove_results():
                st.error("Clearing cached results requires Manager or Admin permission.")
            elif not cache_names:
                st.warning("No ligands in the library.")
            elif not (clear_input or clear_docked or clear_csv):
                st.warning("Select at least one cache category.")
            elif not confirmed:
                st.warning("Check the confirmation box first.")
            elif not cache_all and cache_pick not in cache_names:
                st.warning("No ligand selected.")
            else:
                targets = cache_names if cache_all else [cache_pick]
                manifest: list[dict] = []
                errors: list[str] = []
                for ligand_name in targets:
                    cleared, errs = clear_ligand_cache(
                        ligand_name,
                        clear_input=clear_input,
                        clear_docked=clear_docked,
                        clear_csv_rows=clear_csv,
                    )
                    for item in cleared:
                        manifest.append({**item, "ligand": ligand_name})
                    errors.extend(errs)
                leftover_meta: list[str] = []
                if clear_input:
                    extra, extra_errs, leftover_meta = sweep_ligand_meta_files(
                        library_names=set(cache_names),
                        clear_names=set(targets),
                    )
                    manifest.extend(extra)
                    errors.extend(extra_errs)
                if manifest:
                    st.success(f"Cleared {len(manifest)} item(s).")
                    st.dataframe(pd.DataFrame(manifest), use_container_width=True, hide_index=True)
                elif leftover_meta:
                    st.warning(
                        "Leftover ligand .meta files remain: " + ", ".join(leftover_meta)
                    )
                else:
                    st.info("Nothing to clear — cache was already empty.")
                for err in errors:
                    st.error(err)
                if manifest and not errors:
                    st.rerun()


def _can_remove_results() -> bool:
    """N-017: removing existing results is Manager+ (VIEW_AUDIT_TRAIL) or Admin
    (DELETE_STATIONS).

    Every entry point that archives or deletes results asks this, not just the
    archive expander: the Fresh/Replace run policies and the cache-clear button
    reached the same deletions with no check (15#1).
    """
    return can(Permission.DELETE_STATIONS) or can(Permission.VIEW_AUDIT_TRAIL)


def _render_archive_expander() -> None:
    with st.expander("Start Fresh — archive previous results", expanded=False):
        # N-017: destructive archive is Manager+ (VIEW_AUDIT_TRAIL) or Admin
        # (DELETE_STATIONS). Chemists may view the expander but cannot archive.
        if not _can_remove_results():
            st.caption(
                "Archiving results requires Manager or Admin permission."
            )
            return

        archivable = find_archivable_results()
        if archivable:
            st.caption(f"{len(archivable)} file(s) will move to `results/archive/run_<timestamp>/`.")
            with st.expander("Preview files that will be archived"):
                for path in archivable:
                    kb = round(Path(path).stat().st_size / 1024.0, 1)
                    st.markdown(f"- `{path}` — {kb} KB")
        else:
            st.caption("No accumulating result files found.")

        confirm_key = "_confirm_archive_results"
        if st.button("Archive Results & Start Fresh", disabled=not archivable, key="archive_btn"):
            st.session_state[confirm_key] = True

        if st.session_state.get(confirm_key) and archivable:
            st.error(
                f"Archive **{len(archivable)}** result file(s) and start fresh? "
                "Files move to `results/archive/` — this cannot be undone from the UI."
            )
            col_yes, col_no = st.columns(2)
            with col_yes:
                if st.button("Yes, archive", type="primary", key="archive_confirm_yes"):
                    try:
                        name, archive_dir, manifest = archive_previous_results()
                    except Exception as exc:
                        st.error(f"Archive failed: {exc}")
                        st.session_state.pop(confirm_key, None)
                    else:
                        st.session_state.pop(confirm_key, None)
                        total_kb = round(sum(item["size_kb"] for item in manifest), 1)
                        st.success(f"Archived {len(manifest)} file(s) — next run starts clean.")
                        m1, m2, m3 = st.columns(3)
                        m1.metric("Files archived", len(manifest))
                        m2.metric("Total size", f"{total_kb:.1f} KB")
                        m3.metric("Archive name", name)
                        st.info(f"Saved to: `{archive_dir}/`")
                        st.dataframe(pd.DataFrame(manifest), use_container_width=True, hide_index=True)
            with col_no:
                if st.button("Cancel", key="archive_confirm_no"):
                    st.session_state.pop(confirm_key, None)
                    st.rerun()


# ── Page setup ──────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Arene Docking",
    page_icon="🧬",
    layout="wide",
    initial_sidebar_state="expanded",
)

styles_path = Path(__file__).parent / "styles.css"
if styles_path.exists():
    st.markdown(f"<style>{styles_path.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)

# Enterprise SSO gate (decision #1: Enterprise tier + DOCKING_PRO_SSO_ENABLED
# opt-in only — a silent no-op on Academic/Pro, see docking_pro.ui.auth).
# Must run after st.set_page_config() (Streamlit requires that call to be
# first) but before anything else renders, so a login/pending screen fully
# replaces the app rather than appearing alongside a partial one.
_sso_identity = enforce_sso_gate()

st.markdown(
    """
    <div class="hero-card">
      <div class="step-badge">Docking Stations · AutoDock Vina · PLIP · ChimeraX</div>
      <h1>Arene Docking Pipeline</h1>
      <p>Configure targets and compound libraries, run multi-target virtual screening,
      and review docking outcomes — from a single unified interface.</p>
    </div>
    """,
    unsafe_allow_html=True,
)


SCORING_ENGINE_UI_LABELS = {
    "vina": "Classic Vina",
    "vinardo": "Vinardo (second physics function, CPU)",
    "gnina": "GNINA (AI rescoring)",
}

if "last_ligand_id" not in st.session_state:
    st.session_state.last_ligand_id = None

ensure_client_timezone()

# First-run licence notice (tier hardening, requirement 3): an install with no
# verified licence says which edition it is on before anything else, so a lab
# learns it here rather than at the first locked feature. Shown at the top of
# every session until dismissed for that session; logged once per change.
from docking_pro.licensing.license_manager import first_run_licence_notice, log_license_status

log_license_status(logging.getLogger(__name__))
_licence_notice = first_run_licence_notice()
if _licence_notice and not st.session_state.get("_licence_notice_dismissed"):
    _show = st.error if _licence_notice["severity"] == "error" else st.warning
    _show(f"**{_licence_notice['headline']}** {_licence_notice['body']}")
    if st.button("I understand — hide this for now", key="dismiss_licence_notice"):
        st.session_state["_licence_notice_dismissed"] = True
        st.rerun()

_deploy_err = st.session_state.get("_production_deploy_error")
if _deploy_err:
    st.error(f"**Deployment configuration error:** {_deploy_err}")
    _deploy_hint = st.session_state.get("_production_deploy_fix_hint", "")
    if _deploy_hint:
        st.info(_deploy_hint)
    st.markdown("See **CUSTOMER_INSTALL.md** in your install folder or contact your vendor.")
    with st.expander("Diagnostics (minimal)"):
        st.code(_build_diagnostics_bundle(minimal=True))

# ── Sidebar ─────────────────────────────────────────────────────────────────

with st.sidebar:
    active_station = render_station_selector()
    tier_manager = get_tier_manager()
    tier_limits = get_limits()
    _tier = tier_manager.tier.value
    st.markdown(
        f'<span class="tier-badge tier-badge-{_tier}">{tier_manager.display_name()}</span>',
        unsafe_allow_html=True,
    )
    if _tier == "academic":
        st.caption("Upgrade to Pro for GNINA, ensemble docking, ADMET, and REST API.")
        render_academic_limits_caption()
        with st.expander("Compare plans", expanded=False):
            render_tier_comparison_table()
    if _sso_identity is not None:
        render_identity_sidebar(_sso_identity)
        render_sidebar_pending_badge()
    st.caption("UI v2.0 · Warfarin hub parity")
    st.divider()

    master: dict[str, Any] = {}
    params = DEFAULT_DOCKING_PARAMS

    if active_station:
        master = _get_master(active_station)
        params = _docking_params(master)
        sk = lambda name: station_key(active_station, name)

        st.header("Run settings")
        st.caption("Hover the **?** icon beside any control for a plain-language explanation.")

        project_name = st.text_input(
            "Project name",
            value=master.get("project_name", "Arene Docking Run"),
            help=HELP["project_name"],
            key=sk("project_name"),
        )

        exhaustiveness = st.slider(
            "Exhaustiveness",
            4,
            64,
            int(params.get("exhaustiveness", 16)),
            step=4,
            help=HELP["exhaustiveness"],
            key=sk("exhaustiveness"),
        )
        col_a, col_b = st.columns(2)
        with col_a:
            num_modes = st.number_input(
                "Number of poses",
                1,
                100,
                int(params.get("num_modes", 9)),
                help=HELP["num_modes"],
                key=sk("num_modes"),
            )
        with col_b:
            energy_range = st.number_input(
                "ΔG range (kcal/mol)",
                1.0,
                10.0,
                float(params.get("energy_range", 3.0)),
                step=0.5,
                help=HELP["energy_range"],
                key=sk("energy_range"),
            )

        col_c, col_d = st.columns(2)
        with col_c:
            min_rmsd = st.number_input(
                "Pose min RMSD (Å)",
                0.0,
                5.0,
                float(params.get("min_rmsd", 1.0)),
                step=0.5,
                help=HELP["min_rmsd"],
                key=sk("min_rmsd"),
            )
        with col_d:
            num_conformers = st.number_input(
                "Conformers / ligand",
                1,
                200,
                int(params.get("num_conformers", 20)),
                help=HELP["num_conformers"],
                key=sk("num_conformers"),
            )

        random_seed = st.number_input(
            "Random seed (3D conformers)",
            0,
            999999,
            int(params.get("random_seed", 42)),
            help="Fixed seed for reproducible RDKit conformer generation.",
            key=sk("random_seed"),
        )

        col_e, col_f = st.columns(2)
        with col_e:
            n_cpu_ui = st.number_input(
                "CPU cores (0 = all)",
                0,
                256,
                _safe_n_cpu_value(params),
                help=HELP["n_cpu"],
                key=sk("n_cpu"),
            )
        with col_f:
            dock_timeout_s = st.number_input(
                "Dock timeout (s)",
                30,
                7200,
                int(params.get("dock_timeout_s", 900)),
                step=30,
                help=HELP["dock_timeout_s"],
                key=sk("dock_timeout_s"),
            )

        st.markdown("**Scoring functions (Pro)**")
        if tier_manager.is_feature_enabled(Feature.GNINA):
            # Vinardo is CPU-only-friendly, so it stays on offer in the standard
            # edition where GNINA cannot start at all.
            engine_options = [
                engine
                for engine in tier_limits.scoring_engines
                if engine != "gnina" or is_gnina_available()
            ]
            if not is_gnina_available():
                st.info(GNINA_GPU_ONLY_MESSAGE)
            current_engine = str(params.get("scoring_engine", "vina"))
            if current_engine not in engine_options:
                current_engine = "vina"
            scoring_engine = st.radio(
                "Scoring engine",
                options=engine_options,
                index=engine_options.index(current_engine),
                format_func=lambda value: SCORING_ENGINE_UI_LABELS.get(value, value),
                help=(
                    "Vinardo is a second physics-based function (no GPU needed). Its kcal/mol "
                    "are NOT on the Vina scale, and the Vina-derived binder band is suppressed "
                    "for it. GNINA runs a Vina-style search then reranks poses with a CNN."
                ),
                key=sk("scoring_engine"),
            )
            if scoring_engine == "vinardo":
                st.caption(
                    "Vinardo scores are not comparable with Vina scores — never mix the two "
                    "in one ranking table. See docs/SCIENTIFIC_LIMITATIONS.md."
                )
            cnn_scoring = "rescore"
            cnn_model = str(params.get("cnn_model", "default"))
            if scoring_engine == "gnina":
                cnn_modes = ["rescore", "refinement", "none", "all"]
                current_cnn = str(params.get("cnn_scoring", "rescore"))
                if current_cnn not in cnn_modes:
                    current_cnn = "rescore"
                if is_gnina_gpu_mode():
                    st.success("GPU acceleration is active — AI refinement runs faster.")
                else:
                    st.info(
                        "AI scoring runs on CPU. **Rescore** is the fastest option; "
                        "refinement modes take longer on this setup."
                    )
                cnn_scoring = st.selectbox(
                    "AI scoring mode",
                    options=cnn_modes,
                    index=cnn_modes.index(current_cnn),
                    format_func=lambda value: CNN_SCORING_UI_LABELS.get(value, value),
                    help=(
                        "Rescore applies AI ranking to poses from the initial search (recommended). "
                        "Refinement spends more time optimizing each pose before scoring."
                    ),
                    key=sk("cnn_scoring"),
                )
                if cnn_scoring in {"refinement", "all"} and not is_gnina_gpu_mode():
                    st.caption(
                        "Refinement can take several minutes per ligand on CPU. "
                        "Try **Rescore** first if runs feel too slow."
                    )
        else:
            scoring_engine = "vina"
            cnn_scoring = "rescore"
            cnn_model = "default"
            st.info(pro_feature_label("GNINA AI rescoring"))

        st.markdown("**Covalent docking (Pro)**")
        if tier_manager.is_feature_enabled(Feature.COVALENT_DOCKING):
            mode_options = list(tier_limits.docking_modes)
            current_mode = str(params.get("docking_mode", "standard"))
            if current_mode not in mode_options:
                current_mode = "standard"
            docking_mode = st.radio(
                "Docking mode",
                options=mode_options,
                index=mode_options.index(current_mode),
                format_func=lambda value: (
                    "Standard (non-covalent)"
                    if value == "standard"
                    else "Covalent (TCI) — not in this build"
                ),
                help=(
                    "Standard: non-covalent GNINA docking. Covalent (TCI) is not available in "
                    "this build — the shipped engine cannot search the tethered conjugate, so a "
                    "covalent run is refused."
                    if scoring_engine == "gnina"
                    else HELP["docking_mode"]
                ),
                key=sk("docking_mode"),
            )
            if docking_mode == "covalent":
                # Neither GNINA nor Vinardo is supported for covalent docking.
                scoring_engine = "vina"
                cnn_scoring = "rescore"
                from docking_pro.pipeline.covalent_engine import (
                    COVALENT_UNAVAILABLE_MESSAGE,
                )

                # Said here rather than only at the dry run, so the mode is not
                # chosen and saved before anyone learns it cannot run.
                st.error(COVALENT_UNAVAILABLE_MESSAGE)
        else:
            docking_mode = "standard"
            st.info(pro_feature_label("Covalent docking for targeted covalent inhibitors"))

        workflow_cfg = {**DEFAULT_WORKFLOW, **(master.get("workflow") or {})}

        st.divider()
        enable_flexible = st.toggle(
            "Flexible side-chain docking",
            value=bool(workflow_cfg.get("run_enable_flexible", True)),
            help=HELP["enable_flexible"],
            key=sk("enable_flexible"),
        )
        force_reprotonation = st.toggle(
            "Force re-protonation",
            value=bool(workflow_cfg.get("run_force_reprotonation", False)),
            help=HELP["force_reprotonation"],
            key=sk("force_reprotonation"),
        )
        if force_reprotonation:
            st.warning("Cached receptor structures will be cleared on next run.")

        enable_plip = False
        if tier_manager.is_feature_enabled(Feature.PLIP):
            enable_plip = st.toggle(
                "Run PLIP interaction profiling",
                value=bool(workflow_cfg.get("run_enable_plip", False)),
                help=HELP["enable_plip"],
                key=sk("enable_plip"),
            )
        else:
            st.info(pro_feature_label("PLIP interaction profiling (up to 3 poses per ligand)"))
        report_current_only = st.toggle(
            "Summary report: this run only",
            value=bool(workflow_cfg.get("run_report_current_only", True)),
            help=HELP["report_current_only"],
            key=sk("report_current_only"),
        )

        # 15#1: "Fresh" archives every result and "Replace" deletes run-scoped
        # poses and CSV rows — the same removals the archive expander gates.
        may_remove_results = _can_remove_results()
        results_policy = st.radio(
            "Results handling",
            options=list(RESULTS_POLICIES) if may_remove_results else [DEFAULT_RESULTS_POLICY],
            index=_safe_results_policy_index(workflow_cfg) if may_remove_results else 0,
            format_func=lambda value: {
                "additive": "Additive — merge into campaign totals",
                "replace_run": "Replace — clear current run scope first",
                "fresh": "Fresh — archive all results, then dock",
            }[value],
            help=HELP["results_policy"],
            key=sk("results_policy"),
        )
        if not may_remove_results:
            st.caption(
                "Archiving or replacing existing results requires Manager or Admin permission."
            )

        physiological_protonation = st.toggle(
            "Physiological pH protonation (Dimorphite-DL)",
            value=bool(workflow_cfg.get("physiological_protonation", True)),
            help="Adjust amine/acid charge states for pH 7.4 before 3D generation.",
            key=sk("physiological_protonation"),
        )
        if physiological_protonation:
            protonation_dominant_only = st.toggle(
                "Dock dominant protomer only",
                value=bool(workflow_cfg.get("protonation_dominant_only", False)),
                help=HELP["protonation_dominant_only"],
                key=sk("protonation_dominant_only"),
            )
        else:
            protonation_dominant_only = False
            st.caption("Warning: neutral SMILES may dock with incorrect charge states.")

        if tier_manager.is_feature_enabled(Feature.TAUTOMER_ENUM):
            tautomer_enum = st.toggle(
                "Enumerate tautomers before docking",
                value=bool(workflow_cfg.get("tautomer_enum", False)),
                help="Dock up to 3 tautomers per ligand and report the best score.",
                key=sk("tautomer_enum"),
            )
        else:
            tautomer_enum = False
            st.info(pro_feature_label("Tautomer enumeration"))

        pre_dock_filter_pains = st.toggle(
            "Pre-dock PAINS filter",
            value=bool(workflow_cfg.get("pre_dock_filter_pains", True)),
            help="Skip ligands matching PAINS structural alerts before docking.",
            key=sk("pre_dock_filter_pains"),
        )
        pre_dock_filter_sa = st.toggle(
            "Filter by synthetic accessibility (SA)",
            value=bool(workflow_cfg.get("pre_dock_filter_sa", True)),
            help="Skip hard-to-synthesize ligands before docking (Ertl SA). Turn off for known actives, fragments, or SAR. SA is still computed for results/export.",
            key=sk("pre_dock_filter_sa"),
        )
        pre_dock_max_sa = st.number_input(
            "Max SA_Score (pre-dock)",
            min_value=1.0,
            max_value=10.0,
            value=float(workflow_cfg.get("pre_dock_max_sa", 6.0)),
            step=0.5,
            help="Skip ligands with Ertl SA_Score above this threshold (1=easy, 10=hard). Ignored when SA filter is off.",
            key=sk("pre_dock_max_sa"),
            disabled=not pre_dock_filter_sa,
        )

        required_hbond_residues = st.text_input(
            "Required H-bond residues (pharmacophore)",
            value=_format_hbond_residues(workflow_cfg.get("required_hbond_residues")),
            help="Comma-separated residue IDs (e.g. ASP217, A:217). Pre-filled in Results filters.",
            key=sk("required_hbond_residues"),
        )
        hbond_preview = parse_required_residues(required_hbond_residues)
        if required_hbond_residues.strip() and not hbond_preview:
            st.error("Could not parse pharmacophore residues — use comma-separated IDs like ASP217 or A:217.")
        elif hbond_preview:
            st.caption(f"Parsed {len(hbond_preview)} residue filter(s): {', '.join(hbond_preview)}")
        post_dock_enforce_hbond = st.toggle(
            "Enforce H-bond pharmacophore after docking",
            value=bool(workflow_cfg.get("post_dock_enforce_hbond", False)),
            help=(
                "When enabled with required residues set, ligands whose poses lack the "
                "specified H-bonds are dropped after PLIP on each target. PLIP runs automatically."
            ),
            key=sk("post_dock_enforce_hbond"),
        )
        if post_dock_enforce_hbond and hbond_preview and not enable_plip:
            st.info(
                "Post-dock H-bond enforcement requires PLIP — interaction profiling will run "
                "automatically for this job even if the PLIP toggle is off."
            )

        if tier_manager.is_feature_enabled(Feature.CLOUD_BATCH):
            backend_options = list(tier_limits.cloud_backends)
            current_backend = str(
                st.session_state.get(sk("batch_cloud_backend"))
                or workflow_cfg.get("cloud_backend", "local")
            )
            if current_backend not in backend_options:
                current_backend = "local"
            if can(Permission.MANAGE_CLOUD_BATCH):
                cloud_backend = st.selectbox(
                    "Batch backend",
                    options=backend_options,
                    index=backend_options.index(current_backend),
                    key=sk("batch_cloud_backend"),
                    help="Enterprise: submit batch CSV jobs to Slurm or AWS Batch instead of running locally.",
                )
                if cloud_backend == "aws":
                    if can(Permission.MANAGE_AWS_CREDENTIALS):
                        st.caption(
                            "AWS: set DOCKING_PRO_AWS_S3_BUCKET, DOCKING_PRO_AWS_BATCH_QUEUE, "
                            "DOCKING_PRO_AWS_BATCH_JOB_DEFINITION, and AWS credentials."
                        )
                    else:
                        st.caption(
                            "AWS Batch requires Manager+ AWS credentials permission. "
                            "Contact your administrator to configure cloud credentials."
                        )
            else:
                # Preserve the station's configured backend — never clobber shared
                # config_master.yaml to "local" when a Chemist saves other settings.
                cloud_backend = str(workflow_cfg.get("cloud_backend", "local") or "local")
                if cloud_backend not in backend_options:
                    cloud_backend = "local"
                if cloud_backend != "local":
                    st.info(
                        f"Batch backend is **{cloud_backend}** (read-only). "
                        "Manager+ role is required to change it."
                    )
                else:
                    st.caption("Manager+ role is required to change the batch backend.")
        else:
            cloud_backend = str(workflow_cfg.get("cloud_backend", "local"))
            if cloud_backend != "local":
                st.caption(enterprise_feature_label("Slurm cloud batch"))

        if tier_manager.is_feature_enabled(Feature.WEBHOOK_NOTIFICATIONS):
            if can(Permission.MANAGE_CLOUD_BATCH):
                webhook_url = st.text_input(
                    "Webhook URL (Slack/Teams/custom)",
                    value=str(workflow_cfg.get("webhook_url", "") or ""),
                    key=sk("webhook_url"),
                    help=(
                        "POST a JSON notification when docking jobs complete or fail. "
                        "Works with Slack/Teams incoming webhooks and custom endpoints."
                    ),
                )
            else:
                webhook_url = str(workflow_cfg.get("webhook_url", "") or "")
                if webhook_url:
                    st.caption("Manager+ role is required to change the notification webhook.")
        else:
            webhook_url = str(workflow_cfg.get("webhook_url", "") or "")
            if webhook_url:
                st.caption(enterprise_feature_label("Job completion/failure webhooks"))

        st.divider()
        st.markdown("**Environment status**")
        _render_status_dots()

        st.divider()
        st.caption(f"Arene Docking v{_read_product_version()}")
        render_onboarding_checklist(master, active_station)
        st.caption(f"Results saved in `workspaces/{active_station}/results/`")
        st.caption("Scientific scope and limitations: see `docs/SCIENTIFIC_LIMITATIONS.md` in the install folder.")

        st.divider()
        if can(Permission.VIEW_REPORTS) or can(Permission.VIEW_AUDIT_TRAIL) or can(Permission.MANAGE_USERS):
            diagnostics = _build_diagnostics_bundle()
            st.download_button(
                "Download diagnostics",
                data=diagnostics.encode("utf-8"),
                file_name="docking_pro_diagnostics.txt",
                mime="text/plain",
                use_container_width=True,
                help="Tier, versions, last run manifest, and last 50 log lines for support.",
            )
        else:
            st.caption("Diagnostics download requires Chemist+ (view reports).")
        st.caption("[Scientific limitations](docs/SCIENTIFIC_LIMITATIONS.md) — score interpretation, ADMET heuristics, salt SMILES.")

        pipeline_proc = st.session_state.get("pipeline_proc")
        if pipeline_proc is not None and pipeline_proc.poll() is None:
            st.warning("Pipeline is running.")
            if st.button("Cancel running pipeline", key=station_key(active_station, "sidebar_cancel_pipeline")):
                proc_pid = getattr(pipeline_proc, "pid", None)
                _terminate_pipeline_proc(pipeline_proc)
                # Prefer the in-flight run_id from the lock (set after create_run_folder).
                # Never mark _latest_run_id while the lock still says pending — that
                # marker may still point at the previous completed run (NEW-003).
                lock = read_lock() or {}
                lock_run_id = str(lock.get("run_id") or "").strip()
                if lock_run_id and lock_run_id.lower() != "pending":
                    mark_run_cancelled(rel("runs", lock_run_id), "Cancelled by user")
                release_lock(proc_pid)
                st.session_state["pipeline_proc"] = None
                st.rerun()
    else:
        project_name = "Arene Docking Run"
        exhaustiveness = int(DEFAULT_DOCKING_PARAMS["exhaustiveness"])
        num_modes = int(DEFAULT_DOCKING_PARAMS["num_modes"])
        energy_range = float(DEFAULT_DOCKING_PARAMS["energy_range"])
        min_rmsd = float(DEFAULT_DOCKING_PARAMS["min_rmsd"])
        num_conformers = int(DEFAULT_DOCKING_PARAMS["num_conformers"])
        random_seed = int(DEFAULT_DOCKING_PARAMS["random_seed"])
        n_cpu_ui = 0
        dock_timeout_s = int(DEFAULT_DOCKING_PARAMS["dock_timeout_s"])
        enable_flexible = True
        force_reprotonation = False
        enable_plip = False
        report_current_only = True
        results_policy = DEFAULT_RESULTS_POLICY
        physiological_protonation = True
        protonation_dominant_only = False
        tautomer_enum = False
        pre_dock_filter_pains = True
        pre_dock_filter_sa = True
        pre_dock_max_sa = 6.0
        post_dock_enforce_hbond = False
        cloud_backend = "local"
        webhook_url = ""
        required_hbond_residues = ""
        scoring_engine = "vina"
        cnn_scoring = "rescore"
        cnn_model = "default"
        docking_mode = "standard"
        st.caption("Select or create a Docking Station to configure run settings.")

# ── Main page header ────────────────────────────────────────────────────────

if not active_station:
    active_station = render_station_setup_main()

if render_demo_onboarding_wizard():
    st.stop()

if not active_station:
    st.warning("Create a Docking Station above before configuring receptors or running docking.")
else:
    set_active_station(active_station)
    _maybe_reload_master_from_disk(active_station)
    master = _get_master(active_station)
    n_rec_active, _n_rec_total = _count_targets(master)
    n_lig_active, _n_lig_total = _count_ligands(master)

    mc1, mc2, mc3, mc4 = st.columns(4)
    mc1.metric("Active Targets", str(n_rec_active))
    mc2.metric("Active Compounds", str(n_lig_active))
    mc3.metric("Exhaustiveness", str(exhaustiveness))
    mc4.metric("Output Poses", str(num_modes))

    st.markdown("<div style='height:0.5rem'></div>", unsafe_allow_html=True)

    library_dirty = _is_library_dirty(active_station, master)
    run_dirty = _is_run_settings_dirty(
        master,
        project_name=project_name,
        exhaustiveness=exhaustiveness,
        num_modes=num_modes,
        energy_range=energy_range,
        min_rmsd=min_rmsd,
        num_conformers=num_conformers,
        random_seed=random_seed,
        n_cpu_ui=n_cpu_ui,
        dock_timeout_s=dock_timeout_s,
        results_policy=results_policy,
        physiological_protonation=physiological_protonation,
        protonation_dominant_only=protonation_dominant_only,
        tautomer_enum=tautomer_enum,
        pre_dock_filter_pains=pre_dock_filter_pains,
        pre_dock_filter_sa=pre_dock_filter_sa,
        pre_dock_max_sa=pre_dock_max_sa,
        post_dock_enforce_hbond=post_dock_enforce_hbond,
        cloud_backend=cloud_backend,
        webhook_url=webhook_url,
        required_hbond_residues=required_hbond_residues,
        scoring_engine=scoring_engine,
        cnn_scoring=cnn_scoring,
        cnn_model=cnn_model,
        docking_mode=docking_mode,
        enable_flexible=enable_flexible,
        enable_plip=enable_plip,
        force_reprotonation=force_reprotonation,
        report_current_only=report_current_only,
    )
    if library_dirty or run_dirty:
        parts = []
        if library_dirty:
            parts.append("target/ligand libraries")
        if run_dirty:
            parts.append("run settings")
        st.warning(
            f"Unsaved changes in {' and '.join(parts)}. "
            "Use **Save target/ligand library** in Setup/Ligands or **Save run settings** below."
        )

    save_col, help_col = st.columns([10, 1])
    with save_col:
        save_clicked = st.button(
            "Save run settings",
            type="primary",
            use_container_width=True,
            key=station_key(active_station, "save_settings_btn"),
        )
    with help_col:
        with st.popover("?"):
            st.markdown(HELP["save_run_settings"])
    if save_clicked:
        existing_webhook = str((master.get("workflow") or {}).get("webhook_url", "") or "")
        webhook_to_save = _webhook_url_for_save(
            proposed=str(webhook_url or ""),
            existing=existing_webhook,
        )
        save_allowed = True
        # Validate only when the caller may change the webhook (Manager+/no SSO).
        # Chemists keep the existing URL and must not fail save on ignored input.
        if can(Permission.MANAGE_CLOUD_BATCH) and webhook_to_save:
            validated_webhook = validate_webhook_url(webhook_to_save)
            if validated_webhook is None:
                st.error(
                    "Webhook URL must use HTTPS and cannot target private, link-local, "
                    "or metadata addresses."
                )
                save_allowed = False
            else:
                webhook_to_save = validated_webhook
        if save_allowed:
            master = _apply_sidebar_params(
                master,
                project_name=project_name,
                exhaustiveness=exhaustiveness,
                num_modes=num_modes,
                energy_range=energy_range,
                min_rmsd=min_rmsd,
                num_conformers=num_conformers,
                random_seed=random_seed,
                n_cpu_ui=n_cpu_ui,
                dock_timeout_s=dock_timeout_s,
                results_policy=results_policy,
                physiological_protonation=physiological_protonation,
                protonation_dominant_only=protonation_dominant_only,
                tautomer_enum=tautomer_enum,
                pre_dock_filter_pains=pre_dock_filter_pains,
                pre_dock_filter_sa=pre_dock_filter_sa,
                pre_dock_max_sa=pre_dock_max_sa,
                post_dock_enforce_hbond=post_dock_enforce_hbond,
                cloud_backend=cloud_backend,
                webhook_url=webhook_to_save,
                required_hbond_residues=required_hbond_residues,
                scoring_engine=scoring_engine,
                cnn_scoring=cnn_scoring,
                cnn_model=cnn_model,
                docking_mode=docking_mode,
                enable_flexible=enable_flexible,
                enable_plip=enable_plip,
                force_reprotonation=force_reprotonation,
                report_current_only=report_current_only,
            )
            _set_master(active_station, master)
            _save_master_safe(active_station, master)
            st.toast("Run settings saved", icon="💾")
            st.success(f"Saved run settings to `{rel('config_master.yaml')}`.")
            st.rerun()

    st.session_state["_workspace_ctx"] = {
        "active_station": active_station,
        "sso_identity": _sso_identity,
        "enable_plip": enable_plip,
        "force_reprotonation": force_reprotonation,
        "enable_flexible": enable_flexible,
        "report_current_only": report_current_only,
        "results_policy": results_policy,
        "project_name": project_name,
        "exhaustiveness": exhaustiveness,
        "num_modes": num_modes,
        "energy_range": energy_range,
        "min_rmsd": min_rmsd,
        "num_conformers": num_conformers,
        "random_seed": random_seed,
        "n_cpu_ui": n_cpu_ui,
        "dock_timeout_s": dock_timeout_s,
        "physiological_protonation": physiological_protonation,
        "protonation_dominant_only": protonation_dominant_only,
        "tautomer_enum": tautomer_enum,
        "pre_dock_filter_pains": pre_dock_filter_pains,
        "pre_dock_filter_sa": pre_dock_filter_sa,
        "pre_dock_max_sa": pre_dock_max_sa,
        "post_dock_enforce_hbond": post_dock_enforce_hbond,
        "cloud_backend": cloud_backend,
        "webhook_url": webhook_url,
        "required_hbond_residues": required_hbond_residues,
        "scoring_engine": scoring_engine,
        "cnn_scoring": cnn_scoring,
        "cnn_model": cnn_model,
        "docking_mode": docking_mode,
    }
    _main_workspace_fragment()


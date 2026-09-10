"""Pre-run computational load panel for the Run tab."""

from __future__ import annotations

import streamlit as st

from docking_pro.licensing.tier_manager import Feature, ProductTier, TierManager
from docking_pro.ui.session_keys import station_key
from docking_pro.workflow.complexity_estimate import ComplexityEstimate

ACADEMIC_WARN_THRESHOLD = 100
PRO_ENTERPRISE_NOTIFY_THRESHOLD = 500

TASK_COUNT_PROXY_CAPTION = (
    "Task-count proxy only — not wall-clock or cloud cost. "
    "Protonation uses max_protonation_states (or ×1 when dominant-only / disabled). "
    "Still omits conformer generation, exhaustiveness, PLIP, and GNINA CNN work."
)


def format_total_tasks_formula(estimate: ComplexityEstimate) -> str:
    """Markdown line for the panel's task-count formula display."""
    return (
        f"**Total Tasks Generated** = {estimate.active_ligands} "
        f"× {estimate.protonation_multiplier} × {estimate.tautomer_multiplier} "
        f"× {estimate.receptor_conformations} "
        f"= **{estimate.total_tasks:,}**"
    )


def exceeds_academic_warn_threshold(total_tasks: int) -> bool:
    return total_tasks > ACADEMIC_WARN_THRESHOLD


def exceeds_large_workload_threshold(total_tasks: int) -> bool:
    return total_tasks > PRO_ENTERPRISE_NOTIFY_THRESHOLD


def render_pre_run_complexity_panel(
    estimate: ComplexityEstimate,
    *,
    tier_manager: TierManager,
    station_id: str | None = None,
    n_cpu: int | None = None,
    cloud_backend: str = "local",
) -> bool:
    """Render complexity breakdown and tier-aware warnings.

    Returns True when Enterprise user opts into cloud offload recommendation.
    """
    with st.container(border=True):
        st.markdown("**Pre-Run Computational Load**")

        col_lig, col_prot, col_taut, col_conf = st.columns(4)
        col_lig.metric("Active Ligands", str(estimate.active_ligands))
        col_prot.metric("Protonation multiplier", f"×{estimate.protonation_multiplier}")
        col_taut.metric("Tautomer multiplier", f"×{estimate.tautomer_multiplier}")
        col_conf.metric("Receptor conformations", f"×{estimate.receptor_conformations}")

        st.markdown(format_total_tasks_formula(estimate))
        st.caption(TASK_COUNT_PROXY_CAPTION)

        if estimate.active_targets > 1:
            detail = ", ".join(
                f"{name}: ×{frames}" for name, frames in sorted(estimate.per_target_frames.items())
            )
            st.caption(f"Per-target conformations: {detail}")

    offload_recommended = False
    tier = tier_manager.tier

    if tier == ProductTier.ACADEMIC and exceeds_academic_warn_threshold(estimate.total_tasks):
        st.warning(
            "High local compute load detected. We recommend applying pre-dock optimization "
            "filters for local execution."
        )

    if tier == ProductTier.PRO and exceeds_large_workload_threshold(estimate.total_tasks):
        cpu_note = f" Current allocation: {n_cpu} core(s)." if n_cpu else ""
        st.info(
            "Large screening workload detected. Verify your CPU core allocations in the "
            f"sidebar run settings before starting.{cpu_note}"
        )

    if tier == ProductTier.ENTERPRISE and exceeds_large_workload_threshold(estimate.total_tasks):
        st.warning(
            "Large screening workload detected for local container execution. "
            "Consider offloading this campaign to cloud batch."
        )
        if tier_manager.is_feature_enabled(Feature.CLOUD_BATCH):
            from docking_pro.licensing.rbac import Permission
            from docking_pro.ui.auth import can

            if can(Permission.MANAGE_CLOUD_BATCH):
                offload_state_key = station_key(station_id, "complexity_cloud_offload")
                offload_recommended = st.toggle(
                    "Offload this screening to cloud batch",
                    value=bool(st.session_state.get(offload_state_key, False)),
                    key=station_key(station_id, "complexity_cloud_offload_toggle"),
                )
                st.session_state[offload_state_key] = offload_recommended
                if offload_recommended:
                    recommended = st.selectbox(
                        "Recommended backend",
                        options=["slurm", "aws"],
                        index=0 if cloud_backend != "aws" else 1,
                        key=station_key(station_id, "complexity_cloud_backend_sel"),
                    )
                    st.session_state[station_key(station_id, "batch_cloud_backend")] = recommended
                    st.caption(
                        "Batch backend in the sidebar will update on the next rerun to match this selection."
                    )
            else:
                st.caption(
                    "Manager+ role is required to offload to cloud batch. "
                    "Ask an administrator to set the batch backend in the sidebar."
                )
        if cloud_backend != "local":
            st.success(f"Batch backend is set to **{cloud_backend}** — cloud routing is configured.")

    return offload_recommended

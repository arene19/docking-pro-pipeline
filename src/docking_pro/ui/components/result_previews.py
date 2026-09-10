"""Inline result plot previews with target selection."""

from __future__ import annotations

import glob
from pathlib import Path

import pandas as pd
import streamlit as st

from docking_pro.licensing.tier import pro_feature_label
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.paths import rel
from docking_pro.ui.session_keys import station_key
from docking_pro.workflow.results_view import filter_dataframe_by_scope


def _find_affinity_plots() -> dict[str, Path]:
    plots: dict[str, Path] = {}
    figures_dir = rel("figures")
    if figures_dir.is_dir():
        for path in sorted(figures_dir.glob("*_affinities.png")):
            target = path.name.replace("_affinities.png", "")
            plots[target] = path
    return plots


def _find_heatmaps() -> dict[str, Path]:
    plots: dict[str, Path] = {}
    plots_dir = rel("results", "plots")
    if plots_dir.is_dir():
        for path in sorted(plots_dir.glob("*interaction_heatmap*.png")):
            target = path.name.replace("_interaction_heatmap.png", "")
            plots[target] = path
    return plots


def _targets_from_screening_csvs() -> list[str]:
    """List all docked targets, including those with failed runs and no plot yet."""
    targets: set[str] = set()
    pattern = rel("results", "docked_poses", "*", "*_screening_results.csv")
    for csv_path in glob.glob(str(pattern)):
        targets.add(Path(csv_path).parent.name)
    return sorted(targets)


def _scoped_screening_df(
    target: str,
    view_scope: str,
    selected_run_id: str | None,
) -> pd.DataFrame | None:
    """Load a target's screening CSV filtered to the active results view scope.

    Returns ``None`` when no CSV exists for the target yet.
    """
    csv_glob = rel("results", "docked_poses", target, f"{target}_screening_results.csv")
    csv_matches = glob.glob(str(csv_glob))
    if not csv_matches:
        return None
    try:
        df = pd.read_csv(csv_matches[0])
    except Exception:
        return None
    return filter_dataframe_by_scope(df, view_scope, selected_run_id)


def render_inline_result_previews(
    selected_target: str | None = None,
    *,
    station_id: str | None = None,
    view_scope: str = "all",
    selected_run_id: str | None = None,
) -> None:
    """Show affinity bar plots and PLIP heatmap thumbnails when available.

    The cached ``*_affinities.png`` / ``*_interaction_heatmap.png`` files always
    reflect the full accumulated campaign for a target (additive merge across
    runs), so they can only be shown as-is when ``view_scope == "all"``. For
    "latest"/"selected" scopes a live chart is rendered from the scoped rows
    instead, so the preview never silently shows data from a different run
    than the rest of the Results tab.
    """
    affinity_plots = _find_affinity_plots()
    heatmaps = _find_heatmaps()
    screening_targets = _targets_from_screening_csvs()

    if not affinity_plots and not heatmaps and not screening_targets:
        st.caption("Run docking to generate affinity previews and interaction heatmaps.")
        return

    targets = sorted(set(screening_targets) | set(affinity_plots) | set(heatmaps))
    if targets:
        if selected_target is None or selected_target not in targets:
            selected_target = st.selectbox("Preview target", targets, key=station_key(station_id, "result_preview_target"))

    scoped_df = _scoped_screening_df(selected_target, view_scope, selected_run_id) if selected_target else None

    col_a, col_b = st.columns(2)
    with col_a:
        st.markdown("**Binding affinity preview**")
        st.caption("Vina ΔG in kcal/mol — lower (more negative) values indicate stronger predicted binding.")
        affinity_path = affinity_plots.get(selected_target or "")
        if view_scope != "all" and selected_target:
            # The cached PNG reflects the whole campaign, not this scope — render
            # a scoped chart from the filtered rows instead of a mismatched image.
            if scoped_df is not None and not scoped_df.empty and {"ligand_name", "best_affinity"} <= set(scoped_df.columns):
                chart_df = (
                    scoped_df[["ligand_name", "best_affinity"]]
                    .dropna()
                    .drop_duplicates(subset="ligand_name")
                    .set_index("ligand_name")
                    .sort_values("best_affinity")
                )
                if not chart_df.empty:
                    scope_label = "latest run" if view_scope == "latest" else "selected run"
                    st.caption(f"Scoped to {scope_label} — {len(chart_df)} ligand(s).")
                    st.bar_chart(chart_df)
                else:
                    st.info(f"No successful dockings for **{selected_target}** in the current view scope.")
            elif scoped_df is not None and scoped_df.empty:
                st.info(f"No docking results for **{selected_target}** in the current view scope.")
            else:
                st.info("Affinity plot pending — complete a docking run.")
        elif affinity_path and affinity_path.is_file():
            st.image(str(affinity_path), use_container_width=True, caption=affinity_path.name)
        elif selected_target and scoped_df is not None:
            if "success" in scoped_df.columns:
                successes = int(scoped_df["success"].astype(bool).sum())
                failures = len(scoped_df) - successes
                if successes == 0:
                    st.warning(
                        f"No successful dockings for **{selected_target}** yet "
                        f"({failures} failed). Check the live log or summary report for errors."
                    )
                else:
                    st.info(
                        f"Affinity plot pending for **{selected_target}** "
                        f"({successes} successful, {failures} failed)."
                    )
            else:
                st.info("Affinity plot pending — complete a docking run.")
        else:
            st.info("Affinity plot pending — complete a docking run.")

    with col_b:
        st.markdown("**Interaction heatmap preview**")
        heatmap_path = heatmaps.get(selected_target or "")
        if view_scope != "all":
            st.info(
                "Interaction heatmap preview reflects the full campaign and is only shown for "
                "**All runs** scope. Switch scope above, or see the Interactions tab for "
                "run-scoped PLIP data."
            )
        elif heatmap_path and heatmap_path.is_file():
            st.image(str(heatmap_path), use_container_width=True, caption=heatmap_path.name)
        elif get_tier_manager().is_feature_enabled(Feature.PLIP):
            st.info(
                "Heatmap pending — turn on **Run PLIP interaction profiling** in the sidebar "
                "(Run tab) and complete a docking run."
            )
        else:
            st.info(pro_feature_label("PLIP interaction heatmaps"))

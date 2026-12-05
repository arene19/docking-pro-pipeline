"""Results table filters."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from docking_pro.export.report_export import (
    build_export_dataframe,
    docking_score_column_label,
    resolve_binder_band_column,
    sort_export_dataframe,
)
from docking_pro.ui.session_keys import station_key
from docking_pro.workflow.pharmacophore_filter import filter_dataframe_by_required_hbonds, parse_required_residues


def render_export_ranking_options(*, station_id: str | None = None) -> tuple[bool, bool]:
    """Return ``(collapse_by_parent, include_all_enumerants)`` for export/ranking."""
    collapse_by_parent = st.checkbox(
        "Count one hit per parent compound (collapse tautomers/stereoisomers)",
        value=True,
        key=station_key(station_id, "collapse_by_parent"),
        help="When enabled, only the best-scoring variant per Parent_Ligand_ID is kept for ranking.",
    )
    include_all_enumerants = st.checkbox(
        "Include all enumerated variants (pre-collapse)",
        value=False,
        key=station_key(station_id, "include_all_enumerants"),
        help="Show tautomer/protomer rows from pre-collapse run CSVs when available.",
    )
    return collapse_by_parent, include_all_enumerants


def apply_results_filters(
    df: pd.DataFrame,
    *,
    default_hbond_residues: str = "",
    station_id: str | None = None,
) -> pd.DataFrame:
    """Apply sidebar filter controls to the export dataframe."""
    if df.empty:
        return df

    filtered = df.copy()
    targets = sorted(filtered["Target"].dropna().astype(str).unique())
    if targets:
        target_pick = st.multiselect("Filter by target", targets, default=targets, key=station_key(station_id, "results_filter_target"))
        if target_pick:
            filtered = filtered[filtered["Target"].astype(str).isin(target_pick)]

    band_col = resolve_binder_band_column(filtered)
    if band_col:
        bands = sorted(filtered[band_col].dropna().astype(str).unique())
        if bands:
            band_pick = st.multiselect(
                "Filter by binder strength",
                bands,
                default=bands,
                key=station_key(station_id, "results_filter_band"),
            )
            if band_pick:
                filtered = filtered[filtered[band_col].astype(str).isin(band_pick)]

    search = st.text_input("Search ligand name", key=station_key(station_id, "results_filter_search")).strip()
    if search:
        filtered = filtered[filtered["Ligand_ID"].astype(str).str.contains(search, case=False, na=False)]

    status_values = sorted(filtered["Status"].dropna().astype(str).unique())
    if status_values:
        status_pick = st.multiselect("Status", status_values, default=status_values, key=station_key(station_id, "results_filter_status"))
        if status_pick:
            filtered = filtered[filtered["Status"].astype(str).isin(status_pick)]

    if "PAINS_Pass" in filtered.columns and st.checkbox("Hide PAINS alerts", key=station_key(station_id, "results_filter_pains")):
        filtered = filtered[filtered["PAINS_Pass"].astype(str).str.lower().isin(["true", "1", "yes"])]

    if "SA_Pass" in filtered.columns and st.checkbox("Require synthesizable (SA_Score pass)", key=station_key(station_id, "results_filter_sa")):
        filtered = filtered[filtered["SA_Pass"].astype(str).str.lower().isin(["true", "1", "yes"])]

    hbond_key = station_key(station_id, f"results_filter_hbond_{abs(hash(default_hbond_residues))}")
    hbond_required = st.text_input(
        "Require H-bond with residue (e.g. A:217)",
        value=default_hbond_residues,
        key=hbond_key,
        help="Hide poses that do not form a hydrogen bond with the specified residue. "
        "Saved default comes from sidebar pharmacophore settings.",
    ).strip()
    if hbond_required:
        filtered = filter_dataframe_by_required_hbonds(filtered, parse_required_residues(hbond_required))

    return sort_export_dataframe(filtered)

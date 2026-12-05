"""Results table display with affinity color coding."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from docking_pro.export.report_export import (
    binder_band_value,
    build_export_dataframe,
    docking_score_column_label,
    resolve_binder_band_column,
    sort_export_dataframe,
)
from docking_pro.ui.components.help_text import HELP
from docking_pro.ui.session_keys import station_key

MAX_TABLE_ROWS = 500
STYLE_ROW_LIMIT = 200


def slice_results_for_display(
    df: pd.DataFrame,
    *,
    show_all: bool,
    max_rows: int = MAX_TABLE_ROWS,
) -> pd.DataFrame:
    """Return the performance-capped display slice for the results table."""
    if show_all or len(df) <= max_rows:
        return df
    return df.head(max_rows)


def should_apply_row_style(n_rows: int, *, limit: int = STYLE_ROW_LIMIT) -> bool:
    """Row-wise binder styling is skipped above *limit* for performance."""
    return n_rows <= limit


def results_table_column_keys(df: pd.DataFrame) -> list[str]:
    """Column keys that receive Streamlit column_config in the results table."""
    keys: list[str] = []
    if "Docking_Score_kcal_mol" in df.columns:
        keys.append("Docking_Score_kcal_mol")
    if "Scoring_Engine" in df.columns:
        keys.append("Scoring_Engine")
    return keys


def render_results_table(
    df: pd.DataFrame | None = None,
    *,
    view_scope: str = "all",
    selected_run_id: str | None = None,
    station_id: str | None = None,
) -> pd.DataFrame:
    """Show aggregated docking results with binder strength bands."""
    display = df if df is not None else build_export_dataframe(
        view_scope=view_scope,
        selected_run_id=selected_run_id,
    )
    if display.empty:
        st.info("No results yet. Run docking to populate this table.")
        return display

    styled_df = sort_export_dataframe(display)
    total_rows = len(styled_df)

    show_all = total_rows <= MAX_TABLE_ROWS
    if total_rows > MAX_TABLE_ROWS:
        show_all = st.checkbox(
            f"Show all {total_rows} rows (capped at {MAX_TABLE_ROWS} by default for performance)",
            value=False,
            key=station_key(station_id, "results_table_show_all"),
        )

    visible_df = slice_results_for_display(styled_df, show_all=show_all)
    if total_rows > MAX_TABLE_ROWS and not show_all:
        st.caption(
            f"Showing top {len(visible_df)} of {total_rows} rows by docking score. "
            "Enable **Show all** to load the full table."
        )

    band_col = resolve_binder_band_column(visible_df)

    def _style_row(row: pd.Series) -> list[str]:
        band = binder_band_value(row)
        if band == "Strong":
            color = "#064e3b"
        elif band == "Medium":
            color = "#92400e"
        elif band == "Weak":
            color = "#7f1d1d"
        else:
            color = "#334155"
        highlight_col = band_col or ""
        return [f"color: {color}; font-weight: 600" if col == highlight_col else "" for col in row.index]

    use_row_style = should_apply_row_style(len(visible_df))
    table_payload = visible_df.style.apply(_style_row, axis=1) if use_row_style else visible_df
    column_config = {}
    for score_col in results_table_column_keys(styled_df):
        if score_col == "Docking_Score_kcal_mol":
            column_config[score_col] = st.column_config.NumberColumn(
                docking_score_column_label(styled_df),
                format="%.2f",
                help=HELP["docking_score"],
            )
        elif score_col == "Scoring_Engine":
            column_config[score_col] = st.column_config.TextColumn(
                "Scoring engine",
                help="Docking score engine used for this row (vina or gnina).",
            )

    event = st.dataframe(
        table_payload,
        use_container_width=True,
        height=360,
        on_select="rerun",
        selection_mode="single-row",
        column_config=column_config or None,
        key=station_key(station_id, "results_table_select"),
    )
    selection = getattr(getattr(event, "selection", None), "rows", None) or []
    if selection:
        row_idx = int(selection[0])
        if 0 <= row_idx < len(visible_df):
            selected_row = visible_df.iloc[row_idx]
            st.session_state.last_ligand_id = str(selected_row["Ligand_ID"])
            if "Target" in selected_row.index and pd.notna(selected_row["Target"]):
                st.session_state.last_target = str(selected_row["Target"])

    st.caption(
        "Select a row to preview that ligand in the **Structures** tab. "
        "Binder strength: Strong ≤ −8.0 · Medium ≤ −6.0 · Weak > −6.0 kcal/mol"
    )
    return styled_df

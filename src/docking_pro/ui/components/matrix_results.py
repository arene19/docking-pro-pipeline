"""Multi-target matrix results view."""

from __future__ import annotations

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st

from docking_pro.shared.matrix_results import (  # noqa: F401 — re-export for Streamlit / tests
    _finite_affinities,
    build_multi_target_long_table,
    build_multi_target_matrix,
)


def _render_affinity_heatmap(matrix: pd.DataFrame) -> None:
    """Render a readable ligand × target heatmap (avoids Streamlit Styler gradient artifacts)."""
    display = matrix.apply(pd.to_numeric, errors="coerce")
    finite = display.to_numpy(dtype=float)
    valid = finite[np.isfinite(finite)]
    if valid.size == 0:
        st.info("No finite docking scores available for the affinity matrix.")
        return

    vmin = float(np.min(valid))
    vmax = float(np.max(valid))
    if vmin == vmax:
        vmin -= 0.5
        vmax += 0.5

    n_rows, n_cols = display.shape
    fig_w = max(4.5, min(12.0, 1.1 * n_cols + 2.0))
    fig_h = max(2.8, min(10.0, 0.55 * n_rows + 2.0))
    fig, ax = plt.subplots(figsize=(fig_w, fig_h))
    masked = np.ma.masked_invalid(finite)
    cmap = plt.get_cmap("RdYlGn_r").copy()
    cmap.set_bad(color="#f3f4f6")
    im = ax.imshow(masked, aspect="auto", cmap=cmap, vmin=vmin, vmax=vmax)

    ax.set_xticks(np.arange(n_cols))
    ax.set_xticklabels([str(col) for col in display.columns], rotation=35, ha="right")
    ax.set_yticks(np.arange(n_rows))
    ax.set_yticklabels([str(idx) for idx in display.index])
    ax.set_xlabel("Target")
    ax.set_ylabel("Ligand")

    for row_idx in range(n_rows):
        for col_idx in range(n_cols):
            value = finite[row_idx, col_idx]
            label = f"{value:.2f}" if np.isfinite(value) else "—"
            text_color = "white" if np.isfinite(value) and (value <= vmin + 0.35 * (vmax - vmin)) else "black"
            ax.text(col_idx, row_idx, label, ha="center", va="center", fontsize=9, color=text_color)

    cbar = fig.colorbar(im, ax=ax, shrink=0.85, pad=0.02)
    cbar.set_label("Ranking score (kcal/mol)")
    ax.set_title("Docking score", fontsize=11, pad=12)
    fig.tight_layout()
    st.pyplot(fig, use_container_width=True)
    plt.close(fig)


def _engine_signature_from_row_engines(engines: set[str]) -> set[str]:
    return {e.lower().strip() or "vina" for e in engines if str(e).strip()}


def _render_engine_disclosure_if_mixed(long_table: pd.DataFrame) -> None:
    """Warn when the merged rows span runs that used different scoring engines/tiers.

    Scores from different engines (e.g. Vina vs GNINA) or tier-gated modes are not
    directly comparable, so mixing them silently in one matrix would be misleading.

    N-014: still warn when ``run_id`` is missing if ``scoring_engine`` /
    ``Scoring_Engine`` columns show mixed engines.
    """
    # Prefer run-history fingerprints when run_id is present.
    if "run_id" in long_table.columns:
        run_ids = sorted({str(v) for v in long_table["run_id"].dropna().unique()})
        if len(run_ids) >= 2:
            from docking_pro.workflow.run_manager import list_run_history

            history = {item.get("run_id"): item for item in list_run_history(limit=200)}
            signatures: dict[str, str] = {}
            for run_id in run_ids:
                docking_params = ((history.get(run_id) or {}).get("inputs") or {}).get("docking_params") or {}
                engine = str(docking_params.get("scoring_engine") or "vina")
                mode = str(docking_params.get("docking_mode") or "standard")
                signatures[run_id] = f"{engine}/{mode}"

            distinct = set(signatures.values())
            if len(distinct) > 1:
                details = ", ".join(f"`{run_id}` = {sig}" for run_id, sig in signatures.items())
                st.warning(
                    "⚠️ This view merges results from multiple runs that used **different scoring "
                    f"engines and/or docking modes** ({details}). Vina affinities and GNINA CNN "
                    "scores are not on the same scale, and tier-gated columns may differ across "
                    "these runs — comparisons across runs here are directional only."
                )
                return

    # Fallback: Scoring_Engine / scoring_engine column without run_id (N-014).
    engine_col = None
    for candidate in ("scoring_engine", "Scoring_Engine"):
        if candidate in long_table.columns:
            engine_col = candidate
            break
    if engine_col is None:
        return
    engines = _engine_signature_from_row_engines(
        {str(v) for v in long_table[engine_col].dropna().unique()}
    )
    if len(engines) > 1:
        details = ", ".join(sorted(f"`{e}`" for e in engines))
        st.warning(
            "⚠️ This view merges results that used **different scoring engines** "
            f"({details}). Vina affinities and GNINA CNN scores are not on the same "
            "scale — comparisons here are directional only."
        )


def render_multi_target_matrix(view_scope: str = "all", selected_run_id: str | None = None) -> None:
    """Show ligand × target affinity table in the Results tab."""
    long_table = build_multi_target_long_table(view_scope, selected_run_id)
    if long_table.empty:
        st.info("Run docking to populate affinity results.")
        return

    _render_engine_disclosure_if_mixed(long_table)

    n_targets = long_table["Target"].nunique()
    if n_targets < 2:
        st.markdown("**Docking scores by compound** (kcal/mol — more negative is better)")
        display = long_table[["Ligand", "Target", "Best_Affinity_kcal_mol"]].copy()
        display = display.rename(columns={"Best_Affinity_kcal_mol": "Docking score (kcal/mol)"})
        st.dataframe(
            display.style.format({"Docking score (kcal/mol)": "{:.2f}"}),
            use_container_width=True,
            hide_index=True,
            height=min(320, 40 + 28 * len(display)),
        )
        return

    matrix = build_multi_target_matrix(view_scope, selected_run_id)
    st.markdown("**Multi-target docking score matrix** (kcal/mol)")
    _render_affinity_heatmap(matrix)

    table_display = matrix.apply(pd.to_numeric, errors="coerce")
    table_display = table_display.where(np.isfinite(table_display), other=np.nan)
    st.dataframe(
        table_display.style.format("{:.2f}", na_rep="—"),
        use_container_width=True,
        height=min(420, 40 + 28 * len(table_display)),
    )

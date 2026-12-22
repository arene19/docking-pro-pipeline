"""Compare docking scores between two runs (Pro tier)."""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.ui.components.upgrade_panel import render_upgrade_panel
from docking_pro.shared.score_direction import VINA_SCORE_COLUMN, higher_is_better, score_label
from docking_pro.workflow.run_manager import list_run_history, manifest_best_ligand_scores


def _run_engine_signature(history_item: dict) -> dict[str, str]:
    """Extract the docking-engine/tier-relevant settings used for a historical run.

    These settings determine whether scores from two runs are directly comparable
    (e.g. Vina affinity kcal/mol is not on the same scale as GNINA CNN scores).
    """
    docking_params = ((history_item or {}).get("inputs") or {}).get("docking_params") or {}
    return {
        "scoring_engine": str(docking_params.get("scoring_engine") or "vina"),
        "cnn_scoring": str(docking_params.get("cnn_scoring") or ""),
        "docking_mode": str(docking_params.get("docking_mode") or "standard"),
    }


def _render_engine_mismatch_banner(sig_a: dict[str, str], sig_b: dict[str, str], run_a: str, run_b: str) -> None:
    """Warn when compared runs used different engines/modes, or when tier-gated
    settings could differ, so scores are not silently treated as comparable."""
    mismatches = []
    if sig_a.get("scoring_engine") != sig_b.get("scoring_engine"):
        mismatches.append(
            f"scoring engine (`{run_a}` used **{sig_a['scoring_engine']}**, "
            f"`{run_b}` used **{sig_b['scoring_engine']}**)"
        )
    if sig_a.get("docking_mode") != sig_b.get("docking_mode"):
        mismatches.append(
            f"docking mode (`{run_a}` used **{sig_a['docking_mode']}**, "
            f"`{run_b}` used **{sig_b['docking_mode']}**)"
        )
    if mismatches:
        st.warning(
            "⚠️ These runs are **not directly comparable** — they differ in "
            + " and ".join(mismatches)
            + ". Vina affinities and GNINA CNN scores use different scales, and "
            "tier-gated scoring options can change which columns/metrics are available. "
            "Treat the delta below as directional only."
        )
    else:
        st.caption(
            "ℹ️ Both runs used the same scoring engine/docking mode. Scores may still "
            "differ if run under different license tiers with different tier-gated features enabled."
        )


def _scores_from_manifest(run_id: str) -> tuple[dict[str, float], str]:
    """Return ``({ligand: best score across targets}, score_column)`` for a run."""
    history = list_run_history(limit=50)
    match = next((item for item in history if item.get("run_id") == run_id), None)
    if not match:
        return {}, VINA_SCORE_COLUMN
    manifest_path = match.get("path")
    if not manifest_path:
        return {}, VINA_SCORE_COLUMN
    try:
        from pathlib import Path

        manifest = json.loads(Path(manifest_path).joinpath("manifest.json").read_text(encoding="utf-8"))
        return manifest_best_ligand_scores(manifest)
    except Exception:
        return {}, VINA_SCORE_COLUMN


def render_run_comparison_panel() -> None:
    if not get_tier_manager().is_feature_enabled(Feature.RUN_COMPARISON):
        render_upgrade_panel(
            "Run comparison",
            "Compare affinity deltas across two completed runs to track campaign progress.",
        )
        st.caption("Preview: side-by-side score deltas for shared ligands (Pro).")
        preview = pd.DataFrame(
            [
                {"Ligand": "compound_A", "Baseline_kcal_mol": -7.2, "Compare_kcal_mol": -8.1, "Delta_kcal_mol": -0.9},
                {"Ligand": "compound_B", "Baseline_kcal_mol": -6.5, "Compare_kcal_mol": -6.3, "Delta_kcal_mol": 0.2},
            ]
        )
        st.dataframe(preview, use_container_width=True, hide_index=True)
        return

    history = list_run_history(limit=20)
    run_ids = [item.get("run_id", "") for item in history if item.get("run_id")]
    if len(run_ids) < 2:
        st.caption("Need at least two completed runs to compare.")
        return

    c1, c2 = st.columns(2)
    with c1:
        run_a = st.selectbox(
            "Baseline run (older)",
            run_ids,
            index=min(1, len(run_ids) - 1),
            key="compare_run_a",
        )
    with c2:
        run_b = st.selectbox(
            "Comparison run (newer)",
            run_ids,
            index=0,
            key="compare_run_b",
        )

    history_by_id = {item.get("run_id"): item for item in history}
    sig_a = _run_engine_signature(history_by_id.get(run_a, {}))
    sig_b = _run_engine_signature(history_by_id.get(run_b, {}))
    _render_engine_mismatch_banner(sig_a, sig_b, run_a, run_b)

    scores_a, column_a = _scores_from_manifest(run_a)
    scores_b, column_b = _scores_from_manifest(run_b)
    if column_a != column_b:
        st.warning(
            f"`{run_a}` is scored as {score_label(column_a)} and `{run_b}` as "
            f"{score_label(column_b)}. These run in opposite directions, so no deltas are shown."
        )
        return
    shared = sorted(set(scores_a) & set(scores_b))
    if not shared:
        st.warning("No shared ligands between the selected runs.")
        return

    unit = "pK" if higher_is_better(column_a) else "kcal_mol"
    rows = []
    for ligand_id in shared:
        delta = scores_b[ligand_id] - scores_a[ligand_id]
        rows.append(
            {
                "Ligand": ligand_id,
                f"{run_a}_{unit}": scores_a[ligand_id],
                f"{run_b}_{unit}": scores_b[ligand_id],
                f"Delta_{unit}": round(delta, 3),
            }
        )
    # Biggest improvement first: a drop in kcal/mol, a rise in CNN affinity.
    table = pd.DataFrame(rows).sort_values(
        f"Delta_{unit}", ascending=not higher_is_better(column_a), kind="mergesort"
    )
    st.dataframe(table, use_container_width=True, hide_index=True)

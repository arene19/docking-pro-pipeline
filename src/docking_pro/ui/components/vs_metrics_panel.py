"""Virtual screening ROC / enrichment panel."""

from __future__ import annotations

import io

import pandas as pd
import streamlit as st

from docking_pro.shared.vs_metrics import (  # noqa: F401 — re-export for Streamlit / tests
    compute_vs_metrics_from_frame,
    scores_df_to_vs_template,
)


def render_vs_metrics_panel(scores_df: pd.DataFrame | None = None) -> None:
    """Upload actives/decoys labels and compute ROC-AUC + EF@1%."""
    st.markdown("**Virtual screening metrics**")
    st.caption("Upload a CSV with `ligand_id`, `score`, and `label` (1=active, 0=decoy).")

    uploaded = st.file_uploader("Actives/decoys CSV", type=["csv"], key="vs_metrics_csv")
    if uploaded is not None:
        labels_df = pd.read_csv(io.BytesIO(uploaded.getvalue()))
    elif scores_df is not None and not scores_df.empty:
        template = scores_df_to_vs_template(scores_df)
        if not template.empty:
            st.info(
                "Pre-filled scores from the current results scope. Add label (1=active, 0=decoy) "
                "in a CSV and upload it to compute ROC-AUC / EF@1%."
            )
            st.download_button(
                "Download scores template (add labels)",
                data=template.to_csv(index=False).encode("utf-8"),
                file_name="vs_metrics_template.csv",
                mime="text/csv",
                key="vs_metrics_template_dl",
            )
            with st.expander("Preview template", expanded=False):
                st.dataframe(template.head(50), use_container_width=True)
        else:
            st.warning(
                "No actives/decoys CSV uploaded — ROC-AUC and enrichment metrics require labeled decoys. "
                "Upload a CSV with ligand_id, score, and label (1=active, 0=decoy)."
            )
        return
    else:
        st.info("Upload a labeled CSV or run docking first.")
        return

    try:
        metrics = compute_vs_metrics_from_frame(labels_df)
    except ValueError as exc:
        st.error(str(exc))
        return

    auc = metrics["roc_auc"]
    ef1 = metrics["ef_1pct"]
    c1, c2 = st.columns(2)
    c1.metric("ROC-AUC", f"{auc:.3f}" if auc == auc else "N/A")
    c2.metric("EF @ 1%", f"{ef1:.2f}" if ef1 == ef1 else "N/A")

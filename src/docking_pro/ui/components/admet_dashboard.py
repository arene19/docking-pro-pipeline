"""ADMET traffic-light dashboard (Pro tier)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from docking_pro.export.limitations import ADMET_HEURISTIC_CAPTION, ADMET_TRIAGE_LABEL_NOTE
from docking_pro.export.report_export import build_export_dataframe, sort_export_dataframe
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.ui.components.upgrade_panel import render_upgrade_panel

def _traffic_label(value: bool | str | None, good: bool) -> str:
    return "Triage OK" if good else "Triage concern"


def render_admet_dashboard(df: pd.DataFrame | None = None) -> None:
    if not get_tier_manager().is_feature_enabled(Feature.ADMET_DASHBOARD):
        render_upgrade_panel(
            "ADMET dashboard",
            "Review Lipinski, QED, hERG/CYP heuristics, and developability flags for your hit list "
            "(early triage only — not experimental ADMET).",
        )
        return

    data = df if df is not None else build_export_dataframe()
    if data.empty:
        st.info("Run docking to populate ADMET metrics.")
        return

    st.markdown("**Developability dashboard**")
    st.info(ADMET_HEURISTIC_CAPTION)
    st.caption(ADMET_TRIAGE_LABEL_NOTE)
    show_flagged = st.checkbox("Show triage concerns only", value=False, key="admet_flagged_only")
    rows = sort_export_dataframe(data).head(24)
    for _, row in rows.iterrows():
        lipinski = row.get("Lipinski_Pass")
        qed = row.get("QED")
        qed_ok = pd.notna(qed) and float(qed) >= 0.5
        pains_ok = bool(row.get("PAINS_Pass", True))
        herg = str(row.get("heuristic_hERG_risk") or row.get("hERG_risk") or "unknown")
        cyp = str(row.get("heuristic_cyp_inhibition_risk") or row.get("cyp_inhibition_risk") or "unknown")
        log_s = row.get("heuristic_logS_estimate", row.get("logS_estimate"))
        medchem_flag = herg == "high" or cyp == "high" or (pd.notna(log_s) and float(log_s) < -4)
        flagged = not (bool(lipinski) and qed_ok and pains_ok) or medchem_flag
        if show_flagged and not flagged:
            continue
        status = _traffic_label(lipinski, bool(lipinski) and qed_ok and pains_ok and not medchem_flag)
        st.markdown(
            f"**{status}** · **{row.get('Ligand_ID')}** · "
            f"Lipinski={lipinski} · QED={qed} · MW={row.get('MW')} · LogP={row.get('LogP')} · "
            f"TPSA={row.get('TPSA')} · SA_Score={row.get('SA_Score')} · PAINS={row.get('PAINS_Pass')} · "
            f"hERG={herg} · CYP={cyp} · logS={log_s}"
        )

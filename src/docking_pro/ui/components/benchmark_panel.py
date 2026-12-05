"""Benchmark / enrichment pack wizard (Results tab)."""

from __future__ import annotations

import io
from typing import Any

import pandas as pd
import streamlit as st

from docking_pro.benchmark.demo_data import DEMO_BANNER
from docking_pro.benchmark.export import report_to_markdown, report_to_pdf_bytes
from docking_pro.benchmark.pipeline import (
    attach_redock,
    build_benchmark_report,
    build_demo_benchmark_report,
    template_from_scores,
)
from docking_pro.benchmark.report import BENCHMARK_DISCLAIMER, BenchmarkReport
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.ui.components.upgrade_panel import render_upgrade_panel

_SESSION_REPORT_KEY = "benchmark_panel_report"


def _fmt(value: float | None, digits: int = 3) -> str:
    if value is None:
        return "N/A"
    try:
        f = float(value)
    except (TypeError, ValueError):
        return "N/A"
    if f != f:  # NaN
        return "N/A"
    return f"{f:.{digits}f}"


def _show_report(report: BenchmarkReport) -> None:
    if report.is_demo:
        st.warning(DEMO_BANNER)

    ef_pct = int(round(float(report.ef_fraction) * 100))
    c1, c2, c3 = st.columns(3)
    c1.metric("ROC-AUC", _fmt(report.roc_auc))
    c2.metric("EF @ 1%", _fmt(report.ef_1pct, 2))
    c3.metric(f"EF @ {ef_pct}%", _fmt(report.ef_xpct, 2))

    st.caption(
        f"n={report.n_compounds} compounds "
        f"({report.n_actives} actives / {report.n_decoys} decoys) · source={report.source}"
    )

    if report.redock:
        rd = report.redock
        rmsd = rd.get("rmsd_angstrom")
        rmsd_txt = _fmt(float(rmsd), 2) if rmsd is not None else "n/a"
        st.info(
            f"Redock ({rd.get('target_name', 'n/a')}): "
            f"**{rd.get('status', 'n/a')}** · RMSD {rmsd_txt} Å"
        )

    st.caption(BENCHMARK_DISCLAIMER)
    st.caption(
        "Enrichment ≠ clinical validation. Docking scores are not calibrated "
        "Kd/IC50. See docs/SCIENTIFIC_LIMITATIONS.md."
    )

    md_bytes = report_to_markdown(report).encode("utf-8")
    pdf_bytes = report_to_pdf_bytes(report)
    d1, d2 = st.columns(2)
    with d1:
        st.download_button(
            "Download Markdown",
            data=md_bytes,
            file_name="benchmark_report.md",
            mime="text/markdown",
            key="benchmark_md_dl",
        )
    with d2:
        st.download_button(
            "Download PDF",
            data=pdf_bytes,
            file_name="benchmark_report.pdf",
            mime="application/pdf",
            key="benchmark_pdf_dl",
        )


def render_benchmark_panel(
    scores_df: pd.DataFrame | None = None,
    *,
    target_name: str | None = None,
    run_id: str | None = None,
) -> None:
    """Chemist-facing Benchmark wizard (Pro+) or Academic upgrade teaser."""
    st.markdown("**Benchmark / enrichment**")
    st.caption(
        "Does this docking setup recover known actives vs decoys? "
        "Enrichment metrics support demo trust and med-chem triage — "
        "not clinical validation. See docs/SCIENTIFIC_LIMITATIONS.md."
    )

    if not get_tier_manager().is_feature_enabled(Feature.BENCHMARK_PACK):
        st.caption(
            "Academic tier: enrichment reports (ROC-AUC, EF, optional redock "
            "summary, Markdown/PDF) are available on Pro."
        )
        render_upgrade_panel(
            "Benchmark / enrichment pack",
            "Generate ROC-AUC and enrichment-factor reports from labeled "
            "actives/decoys (or a built-in demo set), with optional redock "
            "summary and Markdown/PDF export.",
        )
        return

    input_mode = st.radio(
        "Choose input",
        (
            "Run built-in demo (demo data)",
            "Upload labeled CSV",
            "Download scores template (add labels)",
        ),
        key="benchmark_input_mode",
        horizontal=False,
    )

    include_redock = False
    if target_name:
        include_redock = st.checkbox(
            f"Include latest redock for target **{target_name}**",
            value=True,
            key="benchmark_include_redock",
        )

    labels_df: pd.DataFrame | None = None
    source: str = "demo"

    if input_mode == "Run built-in demo (demo data)":
        st.info(DEMO_BANNER)
        source = "demo"
    elif input_mode == "Upload labeled CSV":
        source = "labeled_csv"
        uploaded = st.file_uploader(
            "Labeled actives/decoys CSV (`ligand_id`, `score`, `label`)",
            type=["csv"],
            key="benchmark_labeled_csv",
        )
        if uploaded is not None:
            labels_df = pd.read_csv(io.BytesIO(uploaded.getvalue()))
    else:
        source = "screening_plus_labels"
        template = template_from_scores(scores_df) if scores_df is not None else pd.DataFrame()
        if template is not None and not template.empty:
            st.download_button(
                "Download scores template (add labels)",
                data=template.to_csv(index=False).encode("utf-8"),
                file_name="benchmark_scores_template.csv",
                mime="text/csv",
                key="benchmark_template_dl",
            )
            st.caption(
                "Fill the `label` column (1=active, 0=decoy), then upload the "
                "completed CSV below."
            )
            with st.expander("Preview template", expanded=False):
                st.dataframe(template.head(50), use_container_width=True)
        else:
            st.warning(
                "No scores in the current Results scope to build a template. "
                "Run docking first, or upload a labeled CSV instead."
            )
        uploaded = st.file_uploader(
            "Upload labeled template CSV",
            type=["csv"],
            key="benchmark_template_csv",
        )
        if uploaded is not None:
            labels_df = pd.read_csv(io.BytesIO(uploaded.getvalue()))

    if st.button("Generate enrichment report", key="benchmark_generate_btn"):
        try:
            report: BenchmarkReport
            if input_mode == "Run built-in demo (demo data)":
                report = build_demo_benchmark_report(
                    target_name=target_name if include_redock else None,
                    attach_redock_summary=bool(include_redock and target_name),
                )
                if run_id and not report.run_id:
                    report.run_id = run_id
            else:
                if labels_df is None or labels_df.empty:
                    st.error("Upload a labeled CSV before generating the report.")
                    return
                report = build_benchmark_report(
                    labels_df,
                    source=source,  # type: ignore[arg-type]
                    is_demo=False,
                    target_name=target_name,
                    run_id=run_id,
                )
                if include_redock and target_name:
                    attach_redock(report, target_name)
            st.session_state[_SESSION_REPORT_KEY] = report
            st.success("Enrichment report ready.")
        except PermissionError as exc:
            st.error(str(exc))
        except ValueError as exc:
            st.error(str(exc))
        except Exception as exc:  # noqa: BLE001 — surface to chemist
            st.error(f"Could not build benchmark report: {exc}")

    report_obj: Any = st.session_state.get(_SESSION_REPORT_KEY)
    if isinstance(report_obj, BenchmarkReport):
        _show_report(report_obj)

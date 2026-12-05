"""Export save actions for the desktop app."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from docking_pro.export.pdf_export import export_pdf_bytes
from docking_pro.export.report_export import build_export_dataframe, export_csv_bytes, export_excel_bytes
from docking_pro.export.timezone_utils import export_filename_stamp, resolve_export_timezone_name
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.paths import rel
from docking_pro.ui.components.client_timezone import ensure_client_timezone
from docking_pro.ui.components.help_text import HELP

_LARGE_EXPORT_ROW_THRESHOLD = 2000


def export_output_dir() -> Path:
    """Directory where CSV/Excel/PDF reports are written on Save."""
    target = rel("results", "exports")
    target.mkdir(parents=True, exist_ok=True)
    return target


def _large_export_cache_key(
    stamp: str,
    *,
    view_scope: str,
    selected_run_id: str | None,
    plip_cutoff_a: float = 4.0,
) -> str:
    run = selected_run_id or "latest"
    return f"_large_export_{view_scope}_{run}_{plip_cutoff_a:.1f}_{stamp}"


def _write_large_exports(
    df: pd.DataFrame,
    *,
    stamp: str,
    project_name: str | None,
    export_kwargs: dict,
) -> dict[str, Path]:
    out_dir = export_output_dir()
    timezone_name = export_kwargs.get("timezone_name")
    csv_path = out_dir / f"docking_pro_results_{stamp}.csv"
    excel_path = out_dir / f"docking_pro_results_{stamp}.xlsx"
    pdf_path = out_dir / f"docking_pro_report_{stamp}.pdf"

    csv_path.write_bytes(export_csv_bytes(df, timezone_name=timezone_name))
    excel_bytes = export_excel_bytes(df)
    if excel_bytes is None:
        raise RuntimeError("Excel export unavailable")
    excel_path.write_bytes(excel_bytes)
    pdf_path.write_bytes(export_pdf_bytes(project_name, **export_kwargs))
    return {"csv": csv_path, "excel": excel_path, "pdf": pdf_path}


def render_export_panel(
    project_name: str | None = None,
    export_df: pd.DataFrame | None = None,
    view_scope: str = "all",
    selected_run_id: str | None = None,
) -> None:
    """Render CSV/Excel/PDF save actions."""
    from docking_pro.licensing.rbac import Permission
    from docking_pro.ui.auth import can

    if not can(Permission.EXPORT_DATA):
        st.error("You don't have permission to export results (export_data required).")
        return

    try:
        df = export_df if export_df is not None else build_export_dataframe(
            view_scope=view_scope,
            selected_run_id=selected_run_id,
        )
    except Exception as exc:
        st.error(f"Could not prepare export data: {exc}")
        return

    if df.empty:
        st.warning("No results available to export yet.")
        return

    out_dir = export_output_dir()
    ensure_client_timezone()
    timezone_name = resolve_export_timezone_name()
    stamp = export_filename_stamp(timezone_name)

    plip_cutoff_a = st.selectbox(
        "PLIP distance cutoff (PDF)",
        options=[3.5, 4.0, 5.0, 6.0],
        index=1,
        format_func=lambda v: f"{v:.1f} Å" + (" (default)" if abs(v - 4.0) < 1e-6 else ""),
        help=(
            "Residues farther than this distance from the ligand are omitted from the PDF "
            "table counts and detail list. CSV/Excel still include the full unfiltered lists."
        ),
        key="export_plip_cutoff_a",
    )

    export_kwargs = {
        "view_scope": view_scope,
        "selected_run_id": selected_run_id,
        "timezone_name": timezone_name,
        "plip_cutoff_a": float(plip_cutoff_a),
    }

    is_large = len(df) > _LARGE_EXPORT_ROW_THRESHOLD
    cache_key = _large_export_cache_key(
        stamp,
        view_scope=view_scope,
        selected_run_id=selected_run_id,
        plip_cutoff_a=float(plip_cutoff_a),
    )
    cached_paths: dict[str, Path] | None = st.session_state.get(cache_key)

    if is_large:
        st.caption(
            f"Large result set ({len(df):,} rows) — prepare export files once, then download. "
            "This avoids rebuilding the export on every page refresh."
        )
        if cached_paths is None:
            if st.button("Prepare export files", key="export_prepare_large", use_container_width=True):
                with st.spinner(f"Building export files for {len(df):,} rows…"):
                    try:
                        st.session_state[cache_key] = _write_large_exports(
                            df,
                            stamp=stamp,
                            project_name=project_name,
                            export_kwargs=export_kwargs,
                        )
                    except Exception as exc:
                        st.error(f"Could not prepare export files: {exc}")
                    else:
                        st.success(f"Export files ready in `{out_dir}`.")
                        st.rerun()
        else:
            col1, col2, col3 = st.columns(3)
            with col1:
                st.download_button(
                    "Download CSV report",
                    data=cached_paths["csv"].read_bytes(),
                    file_name=cached_paths["csv"].name,
                    mime="text/csv",
                    key="export_download_csv_large",
                    use_container_width=True,
                    help=HELP["export_csv"],
                )
            with col2:
                st.download_button(
                    "Download Excel report",
                    data=cached_paths["excel"].read_bytes(),
                    file_name=cached_paths["excel"].name,
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="export_download_excel_large",
                    use_container_width=True,
                    help=HELP["export_excel"],
                )
            with col3:
                st.download_button(
                    "Download PDF report",
                    data=cached_paths["pdf"].read_bytes(),
                    file_name=cached_paths["pdf"].name,
                    mime="application/pdf",
                    key="export_download_pdf_large",
                    use_container_width=True,
                    help="One-page PDF with summary, top poses, ADMET flags, and PLIP contacts.",
                )
            st.caption(
                f"Prepared files: `{cached_paths['csv']}`, `{cached_paths['excel']}`, `{cached_paths['pdf']}`"
            )
    else:
        col1, col2, col3 = st.columns(3)
        with col1:
            csv_name = f"docking_pro_results_{stamp}.csv"
            csv_path = out_dir / csv_name
            if st.button(
                "Save CSV report",
                key="export_save_csv",
                use_container_width=True,
                help=HELP["export_csv"],
            ):
                csv_path.write_bytes(export_csv_bytes(df, timezone_name=timezone_name))
                st.success(f"CSV saved ({len(df)} rows): `{csv_path}`")
        with col2:
            excel_name = f"docking_pro_results_{stamp}.xlsx"
            excel_path = out_dir / excel_name
            if st.button(
                "Save Excel report",
                key="export_save_excel",
                use_container_width=True,
                help=HELP["export_excel"],
            ):
                try:
                    excel_bytes = export_excel_bytes(df)
                except Exception as exc:
                    st.error(f"Excel export unavailable: {exc}")
                else:
                    if excel_bytes is not None:
                        excel_path.write_bytes(excel_bytes)
                        st.success(f"Excel saved ({len(df)} rows): `{excel_path}`")
        with col3:
            pdf_name = f"docking_pro_report_{stamp}.pdf"
            pdf_path = out_dir / pdf_name
            if st.button(
                "Save PDF report",
                key="export_save_pdf",
                use_container_width=True,
                help="One-page PDF with summary, top poses, ADMET flags, and PLIP contacts.",
            ):
                try:
                    pdf_bytes = export_pdf_bytes(project_name, **export_kwargs)
                except Exception as exc:
                    st.error(f"PDF export unavailable: {exc}")
                else:
                    pdf_path.write_bytes(pdf_bytes)
                    st.success(f"PDF saved: `{pdf_path}`")

    st.caption(
        "Export includes docking scores, PLIP interaction residues, and SMILES."
        + (
            " Lipinski/QED and heuristic ADMET columns are included on Pro tier "
            "(early triage only — not experimental ADMET; see docs/SCIENTIFIC_LIMITATIONS.md)."
            if get_tier_manager().is_feature_enabled(Feature.ADMET_DASHBOARD)
            else " Lipinski/QED and heuristic ADMET columns require Pro tier."
        )
    )

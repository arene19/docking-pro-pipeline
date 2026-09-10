"""PLIP shared-pocket helpers (Streamlit-free)."""

from __future__ import annotations

import pandas as pd

from docking_pro.export.report_export import build_export_dataframe, sort_export_dataframe
from docking_pro.pipeline.analysis import parse_residue_tokens
from docking_pro.workflow.results_view import filter_dataframe_by_scope


def _scoped_plip_df(
    plip_df: pd.DataFrame,
    view_scope: str,
    selected_run_id: str | None,
) -> pd.DataFrame:
    return filter_dataframe_by_scope(plip_df, view_scope, selected_run_id)


def shared_pocket_residues(
    plip_df: pd.DataFrame,
    top_n: int = 5,
    *,
    view_scope: str = "all",
    selected_run_id: str | None = None,
) -> list[str]:
    """Residues contacted by the top-N binders by interaction score."""
    scoped_plip = _scoped_plip_df(plip_df, view_scope, selected_run_id)
    if scoped_plip.empty:
        return []
    export_df = build_export_dataframe(view_scope=view_scope, selected_run_id=selected_run_id)
    if export_df.empty:
        return []
    ranked = sort_export_dataframe(export_df).head(top_n)
    top_ligands = set(ranked["Ligand_ID"].astype(str))
    subset = scoped_plip[scoped_plip["Ligand"].astype(str).isin(top_ligands)]
    residues: set[str] = set()
    for column in subset.columns:
        if column.endswith("_Residues"):
            for cell in subset[column]:
                for residue in parse_residue_tokens(cell):
                    residues.add(residue)
    return sorted(residues)

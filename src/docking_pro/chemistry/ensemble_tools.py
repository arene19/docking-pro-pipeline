"""Collapse ensemble docking results to best score per ligand."""

from __future__ import annotations

import pandas as pd


def collapse_ensemble_screening_results(
    df: pd.DataFrame | None,
    *,
    scoring: str = "best",
    scoring_engine: str = "vina",
) -> pd.DataFrame:
    """Keep the best-scoring row per ligand across ensemble receptor frames."""
    if df is None or df.empty or "ligand_name" not in df.columns:
        return df if df is not None else pd.DataFrame()

    working = df.copy()
    engine = (scoring_engine or "vina").lower().strip()
    sort_col = "best_affinity"
    if engine == "gnina" and "best_cnn_affinity" in working.columns and working["best_cnn_affinity"].notna().any():
        sort_col = "best_cnn_affinity"
    elif "best_affinity" not in working.columns:
        return working

    spread_rows: list[dict] = []
    for ligand_name, group in working.groupby("ligand_name"):
        scores = pd.to_numeric(group[sort_col], errors="coerce").dropna()
        if scores.empty:
            continue
        spread_rows.append(
            {
                "ligand_name": ligand_name,
                "ensemble_score_spread": float(scores.max() - scores.min()),
                "ensemble_frames_docked": int(len(group)),
            }
        )
    spread_df = pd.DataFrame(spread_rows) if spread_rows else pd.DataFrame()

    method = (scoring or "best").lower().strip()
    if method == "worst":
        working = working.sort_values(sort_col, ascending=False)
    else:
        working = working.sort_values(sort_col)

    collapsed = working.drop_duplicates("ligand_name", keep="first").copy()
    if not spread_df.empty:
        collapsed = collapsed.merge(spread_df, on="ligand_name", how="left")
    return collapsed.reset_index(drop=True)

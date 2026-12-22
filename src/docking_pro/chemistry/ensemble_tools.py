"""Collapse ensemble docking results to best score per ligand."""

from __future__ import annotations

import pandas as pd

from docking_pro.shared.score_direction import primary_score_column, sort_best_first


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
    sort_col = primary_score_column(working, scoring_engine)
    if sort_col is None:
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

    # GNINA CNN affinity is higher-is-better, Vina kcal/mol lower-is-better.
    method = (scoring or "best").lower().strip()
    working = sort_best_first(
        working,
        score_column=sort_col,
        worst_first=method == "worst",
    )

    collapsed = working.drop_duplicates("ligand_name", keep="first").copy()
    if not spread_df.empty:
        collapsed = collapsed.merge(spread_df, on="ligand_name", how="left")
    return collapsed.reset_index(drop=True)

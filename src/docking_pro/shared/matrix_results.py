"""Multi-target matrix builders (Streamlit-free)."""

from __future__ import annotations

import glob
from pathlib import Path

import numpy as np
import pandas as pd

from docking_pro.paths import rel
from docking_pro.shared.score_direction import lower_is_better_key, primary_score_column


def _finite_affinities(values: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce")
    return numeric.mask(~np.isfinite(numeric))


def build_multi_target_long_table(view_scope: str = "all", selected_run_id: str | None = None) -> pd.DataFrame:
    """Return long-format ligand × target affinities from screening CSVs."""
    from docking_pro.workflow.results_view import filter_dataframe_by_scope

    frames: list[pd.DataFrame] = []
    pattern = rel("results", "docked_poses", "*", "*_screening_results.csv")
    for csv_path in glob.glob(str(pattern)):
        try:
            df = pd.read_csv(csv_path)
        except Exception:
            continue
        if df.empty or "ligand_name" not in df.columns:
            continue
        target = df.get("target_name")
        if target is None or target.isna().all():
            target = pd.Series([Path(csv_path).parent.name] * len(df))
        engine = ""
        if "scoring_engine" in df.columns:
            engine = str(df["scoring_engine"].dropna().astype(str).iloc[0]).lower() if df["scoring_engine"].notna().any() else ""
        score_col = primary_score_column(df, engine)
        if score_col is None:
            continue
        affinities = _finite_affinities(df[score_col])
        chunk = pd.DataFrame(
            {
                "Ligand": df["ligand_name"].astype(str),
                "Target": target.astype(str),
                "Best_Affinity_kcal_mol": affinities,
                # Ascending = best for either engine (CNN affinity negated).
                "_rank_key": lower_is_better_key(affinities, score_col).to_numpy(),
            }
        )
        if "run_id" in df.columns:
            chunk["run_id"] = df["run_id"]
        # N-014: carry engine fingerprint even when run_id is absent.
        if "scoring_engine" in df.columns:
            chunk["scoring_engine"] = df["scoring_engine"].astype(str)
        elif "Scoring_Engine" in df.columns:
            chunk["scoring_engine"] = df["Scoring_Engine"].astype(str)
        frames.append(chunk.dropna(subset=["Best_Affinity_kcal_mol"]))

    if not frames:
        return pd.DataFrame()

    merged = pd.concat(frames, ignore_index=True)
    merged = filter_dataframe_by_scope(merged, view_scope, selected_run_id)
    if merged.empty:
        return pd.DataFrame()
    return (
        merged.sort_values("_rank_key", kind="mergesort")
        .drop_duplicates(["Ligand", "Target"], keep="first")
        .drop(columns="_rank_key")
    )


def build_multi_target_matrix(view_scope: str = "all", selected_run_id: str | None = None) -> pd.DataFrame:
    """Pivot ligand × target best affinities from screening CSVs."""
    long_table = build_multi_target_long_table(view_scope, selected_run_id)
    if long_table.empty:
        return pd.DataFrame()
    matrix = long_table.pivot(index="Ligand", columns="Target", values="Best_Affinity_kcal_mol")
    return matrix.sort_index()

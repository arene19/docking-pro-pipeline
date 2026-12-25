"""Collapse ensemble docking results across receptor frames.

Ensemble docking scores one ligand against N receptor conformers and then has
to report one number. Taking the best of N is the optimistic choice: with
enough frames, noise alone finds a flattering one, and the reported score drifts
better as frames are added without the ligand binding any better. ``mean`` is
the default here for that reason; ``best`` and ``worst`` bracket it, and
``ensemble_score_spread`` is reported next to the headline score, not buried,
because the spread is what says whether the frames agreed at all.
"""

from __future__ import annotations

import pandas as pd

from docking_pro.shared.score_direction import primary_score_column, sort_best_first

#: Frame-aggregation modes, in order of optimism.
ENSEMBLE_AGGREGATIONS: tuple[str, ...] = ("best", "mean", "worst")

#: Mean, not best: best-of-N across receptor frames inflates the headline score.
DEFAULT_ENSEMBLE_AGGREGATION = "mean"

AGGREGATION_COLUMN = "ensemble_aggregation"
SPREAD_COLUMN = "ensemble_score_spread"
FRAMES_COLUMN = "ensemble_frames_docked"
FRAME_SCORE_COLUMN = "ensemble_frame_score"

ENSEMBLE_COLUMNS: tuple[str, ...] = (
    AGGREGATION_COLUMN,
    SPREAD_COLUMN,
    FRAMES_COLUMN,
    FRAME_SCORE_COLUMN,
)

_AGGREGATION_CAPTIONS: dict[str, str] = {
    "best": (
        "Ensemble score is the best-scoring receptor frame (best of N). Optimistic: "
        "the reported score improves as frames are added even when binding does not. "
        "Read ensemble_score_spread alongside it."
    ),
    "mean": (
        "Ensemble score is the mean across receptor frames; the retained pose is the "
        "frame nearest that mean (ensemble_frame_score). Read ensemble_score_spread "
        "alongside it."
    ),
    "worst": (
        "Ensemble score is the worst-scoring receptor frame (worst of N) — a "
        "conservative lower bound, not a prediction. Read ensemble_score_spread "
        "alongside it."
    ),
}


def normalize_ensemble_aggregation(scoring: str | None) -> str:
    """Return a supported frame-aggregation mode, raising on anything else."""
    mode = str(scoring or DEFAULT_ENSEMBLE_AGGREGATION).lower().strip()
    if not mode:
        return DEFAULT_ENSEMBLE_AGGREGATION
    if mode not in ENSEMBLE_AGGREGATIONS:
        raise ValueError(
            f"Unknown ensemble frame aggregation {scoring!r}; expected one of "
            f"{', '.join(ENSEMBLE_AGGREGATIONS)}"
        )
    return mode


def ensemble_aggregation_caption(scoring: str | None) -> str:
    """One-line description of what the ensemble headline score actually is."""
    return _AGGREGATION_CAPTIONS[normalize_ensemble_aggregation(scoring)]


def collapse_ensemble_screening_results(
    df: pd.DataFrame | None,
    *,
    scoring: str = DEFAULT_ENSEMBLE_AGGREGATION,
    scoring_engine: str = "vina",
) -> pd.DataFrame:
    """Reduce per-frame ensemble rows to one row per ligand.

    ``scoring`` picks the frame aggregation:

    ``best``
        The best-scoring frame's row and score (best of N — optimistic).
    ``worst``
        The worst-scoring frame's row and score (a conservative bound).
    ``mean``
        The arithmetic mean of the per-frame scores as the headline score, with
        the row of the frame nearest that mean retained, so the pose file still
        corresponds to a real docked frame. That frame's own score is kept in
        ``ensemble_frame_score``.

    Every mode reports ``ensemble_score_spread`` (max − min across frames),
    ``ensemble_frames_docked`` and ``ensemble_aggregation`` on the collapsed
    row, so the headline number is never shown without the frame disagreement
    behind it.
    """
    method = normalize_ensemble_aggregation(scoring)
    if df is None or df.empty or "ligand_name" not in df.columns:
        return df if df is not None else pd.DataFrame()

    working = df.copy()
    sort_col = primary_score_column(working, scoring_engine)
    if sort_col is None:
        return working

    # Direction (GNINA CNN affinity is higher-is-better, Vina/Vinardo kcal/mol
    # lower-is-better) is handled by sort_best_first; the mean and the spread
    # are direction-agnostic.
    summary_rows: list[dict] = []
    mean_pick_index: dict[str, object] = {}
    for ligand_name, group in working.groupby("ligand_name"):
        scores = pd.to_numeric(group[sort_col], errors="coerce").dropna()
        if scores.empty:
            continue
        mean_score = float(scores.mean())
        summary_rows.append(
            {
                "ligand_name": ligand_name,
                SPREAD_COLUMN: float(scores.max() - scores.min()),
                FRAMES_COLUMN: int(len(group)),
                "_ensemble_mean_score": mean_score,
            }
        )
        if method == "mean":
            # The frame nearest the mean, so the retained pose is a real dock.
            mean_pick_index[str(ligand_name)] = (scores - mean_score).abs().idxmin()
    summary_df = pd.DataFrame(summary_rows) if summary_rows else pd.DataFrame()

    if method == "mean":
        keep_index = list(mean_pick_index.values())
        collapsed = working.loc[keep_index].copy() if keep_index else working.iloc[0:0].copy()
    else:
        ordered = sort_best_first(
            working,
            score_column=sort_col,
            worst_first=method == "worst",
        )
        collapsed = ordered.drop_duplicates("ligand_name", keep="first").copy()

    # The retained frame's own score, before any aggregation replaces it.
    collapsed[FRAME_SCORE_COLUMN] = pd.to_numeric(collapsed[sort_col], errors="coerce")
    collapsed[AGGREGATION_COLUMN] = method

    if not summary_df.empty:
        collapsed = collapsed.merge(summary_df, on="ligand_name", how="left")
        if method == "mean":
            # Headline score is the mean itself; the pose row is only the nearest frame.
            means = pd.to_numeric(collapsed["_ensemble_mean_score"], errors="coerce")
            current = pd.to_numeric(collapsed[sort_col], errors="coerce")
            collapsed[sort_col] = current.where(means.isna(), means)
        collapsed = collapsed.drop(columns=["_ensemble_mean_score"], errors="ignore")

    collapsed = sort_best_first(collapsed, score_column=sort_col)
    return collapsed.reset_index(drop=True)

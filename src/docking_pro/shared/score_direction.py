"""Which docking score wins: one rule for every place that ranks results.

The two engines report scores that run in opposite directions:

- Vina affinity (``best_affinity``, kcal/mol): lower (more negative) is better.
- GNINA CNN affinity (``best_cnn_affinity``, a predicted pK): higher is better.

Every sort, collapse, "best of" and report that ranks ligands must go through
this module rather than repeating a sort direction, so the two conventions
cannot drift apart again (review cluster D2).

The scoring engine is an input, not a guess from the columns present: a Vina
run never ranks on a stray CNN column, and a GNINA run ranks on CNN affinity
only when it actually holds values (``cnn_scoring: none`` leaves it empty and
the run ranks on the Vina affinity GNINA still reports).
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

import pandas as pd

VINA_SCORE_COLUMN = "best_affinity"
CNN_SCORE_COLUMN = "best_cnn_affinity"

# Score columns where a larger number is the better result.
_HIGHER_IS_BETTER = frozenset({CNN_SCORE_COLUMN, "cnn_affinity"})


def normalize_engine(scoring_engine: Any) -> str:
    """Return the scoring engine as a lower-case name, defaulting to ``vina``."""
    engine = str(scoring_engine or "").lower().strip()
    return engine or "vina"


def _has_values(df: pd.DataFrame, column: str) -> bool:
    if column not in df.columns:
        return False
    return bool(pd.to_numeric(df[column], errors="coerce").notna().any())


def primary_score_column(df: pd.DataFrame | None, scoring_engine: Any) -> str | None:
    """Return the column a run's results are ranked on, or ``None`` if there is none.

    GNINA ranks on CNN affinity when the frame holds any; everything else ranks
    on the Vina affinity. A frame that only carries CNN affinity is ranked on
    it whatever the engine, since that is the only score there is.
    """
    if df is None:
        return None
    has_cnn = _has_values(df, CNN_SCORE_COLUMN)
    if normalize_engine(scoring_engine) == "gnina" and has_cnn:
        return CNN_SCORE_COLUMN
    if VINA_SCORE_COLUMN in df.columns:
        return VINA_SCORE_COLUMN
    if has_cnn:
        return CNN_SCORE_COLUMN
    return None


def higher_is_better(score_column: str | None) -> bool:
    """True when a larger value in ``score_column`` is the better result."""
    return str(score_column or "") in _HIGHER_IS_BETTER


def score_label(score_column: str | None) -> str:
    """Human-readable axis / report label for a score column."""
    if higher_is_better(score_column):
        return "CNN affinity (pK)"
    return "Docking score (kcal/mol)"


def score_unit(score_column: str | None) -> str:
    return "pK" if higher_is_better(score_column) else "kcal/mol"


def lower_is_better_key(values: Any, score_column: str | None) -> pd.Series:
    """Return ``values`` as numbers ordered so that ascending means best-first.

    Higher-is-better scores are negated. Use this to rank a frame that mixes
    score kinds row by row; prefer :func:`sort_best_first` for a single kind.
    """
    numbers = pd.to_numeric(pd.Series(values), errors="coerce")
    return -numbers if higher_is_better(score_column) else numbers


def best_score(values: Iterable[Any], score_column: str | None) -> float | None:
    """Return the best finite value of ``values`` for ``score_column``, or ``None``."""
    finite: list[float] = []
    for value in values:
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            finite.append(number)
    if not finite:
        return None
    return max(finite) if higher_is_better(score_column) else min(finite)


def is_improvement(delta: float, score_column: str | None) -> bool:
    """True when ``compare - baseline == delta`` is a better score."""
    return delta > 0 if higher_is_better(score_column) else delta < 0


def sort_best_first(
    df: pd.DataFrame,
    scoring_engine: Any = None,
    *,
    score_column: str | None = None,
    worst_first: bool = False,
    tiebreak: bool = True,
) -> pd.DataFrame:
    """Sort ``df`` so the best-scoring row comes first (or the worst, if asked).

    ``score_column`` overrides the engine's choice of column. When ranking on
    CNN affinity and ``tiebreak`` is set, ties are broken on the Vina affinity.
    Rows without a score always sort last, and the sort is stable, so equal
    scores keep their input order.
    """
    column = score_column or primary_score_column(df, scoring_engine)
    if df is None or column is None or column not in df.columns:
        return df
    columns = [column]
    if tiebreak and column != VINA_SCORE_COLUMN and VINA_SCORE_COLUMN in df.columns:
        columns.append(VINA_SCORE_COLUMN)
    ascending = [higher_is_better(col) == worst_first for col in columns]
    return df.sort_values(
        columns,
        ascending=ascending if len(columns) > 1 else ascending[0],
        na_position="last",
        kind="mergesort",
        key=lambda series: pd.to_numeric(series, errors="coerce"),
    )

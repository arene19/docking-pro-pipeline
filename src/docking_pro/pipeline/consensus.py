"""Rank-based consensus across docking scoring functions.

Why ranks and not scores
-----------------------
AutoDock Vina, Vinardo and the GNINA CNN report numbers on three different
scales: Vina and Vinardo are both kcal/mol-shaped but come from differently
re-weighted terms (Vinardo drops Vina's hydrophobic/H-bond pair of terms for a
single steric term set and re-fits the weights), and the CNN reports a
predicted pK that runs in the opposite direction. Averaging any two of them
produces a number that means nothing. **This module never averages scores.** It
converts each engine's scores to a rank within one target, then aggregates the
ranks, which are scale-free by construction.

Aggregators
-----------
``mean_rank`` (Borda count, the default)
    The mean of a ligand's per-engine ranks. Default because with the two or
    three engines this app can actually run, and with every engine scoring
    (nearly) every ligand, mean rank uses the whole ordering: a ligand that
    comes 4th and 6th is placed between one that comes 1st and 20th and one
    that comes 5th twice. It also makes :data:`RANK_DISAGREEMENT_COLUMN`
    directly readable, since the spread is in the same rank units as the
    consensus itself.

``reciprocal_rank`` (RRF, ``sum(1 / (k + rank))`` with ``k=60``)
    Deliberately saturating: it weights the head of each list heavily and
    compresses everything below it. That is the right behaviour when fusing
    long, heterogeneous retrieval lists, and it is more robust to one engine
    placing a ligand absurdly low. It is offered because a chemist who only
    cares about the top 20 may prefer it, but it is not the default, because it
    throws away the mid-list ordering used to pick the next 50 compounds.

What consensus does and does not buy you
----------------------------------------
Rank aggregation across scoring functions improves enrichment on average: it
suppresses the function-specific artefacts that put one ligand near the top for
one engine alone. It does **not** calibrate affinity — a consensus rank of 1 is
not a Kd, and the consensus of two bad rankings is still a bad ranking.
:data:`RANK_DISAGREEMENT_COLUMN` is the honest part of the output: a ligand the
engines rank 3rd and 3rd is a different proposition from one they rank 1st and
40th, even where both land near the top of the consensus.

Partial coverage
----------------
A ligand missing from one engine (failed prep, timeout) is aggregated over the
engines that did score it, and :data:`CONSENSUS_ENGINES_COLUMN` names them per
ligand, so partial coverage is visible rather than hidden. With
``missing="worst"`` a missing ligand instead takes one past the last rank of
that engine's list; that punishes a ligand for a docking failure, which is a
modelling choice, so it is not the default.

Single engine
-------------
With one contributing engine the consensus is that engine's own rank,
:data:`CONSENSUS_ENGINES_COLUMN` says so, and
:data:`RANK_DISAGREEMENT_COLUMN` is ``None`` rather than ``0`` — there is no
agreement to measure between one engine and itself, and reporting ``0`` would
read as perfect agreement.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pandas as pd

from docking_pro.shared.score_direction import (
    higher_is_better,
    normalize_engine,
    primary_score_column,
)

CONSENSUS_RANK_COLUMN = "Consensus_Rank"
CONSENSUS_ENGINES_COLUMN = "Consensus_Engines"
RANK_DISAGREEMENT_COLUMN = "Rank_Disagreement"
CONSENSUS_SCORE_COLUMN = "Consensus_Score"
CONSENSUS_METHOD_COLUMN = "Consensus_Method"

CONSENSUS_COLUMNS: tuple[str, ...] = (
    CONSENSUS_RANK_COLUMN,
    CONSENSUS_ENGINES_COLUMN,
    RANK_DISAGREEMENT_COLUMN,
    CONSENSUS_SCORE_COLUMN,
    CONSENSUS_METHOD_COLUMN,
)

MEAN_RANK = "mean_rank"
RECIPROCAL_RANK = "reciprocal_rank"
CONSENSUS_METHODS: tuple[str, ...] = (MEAN_RANK, RECIPROCAL_RANK)
DEFAULT_CONSENSUS_METHOD = MEAN_RANK

# The conventional RRF damping constant (Cormack et al. 2009). Large relative to
# a screening list's head, so the first few ranks are not absurdly dominant.
RRF_K = 60

#: Prefix for the per-engine rank columns added alongside the consensus.
ENGINE_RANK_PREFIX = "Rank_"


def engine_rank_column(engine: str) -> str:
    """Column name holding one engine's own rank (``Rank_vinardo``)."""
    return f"{ENGINE_RANK_PREFIX}{normalize_engine(engine)}"


def normalize_method(method: Any) -> str:
    """Return a supported aggregator name, raising on anything else."""
    name = str(method or DEFAULT_CONSENSUS_METHOD).lower().strip()
    if name not in CONSENSUS_METHODS:
        raise ValueError(
            f"Unknown consensus method {method!r}; expected one of {', '.join(CONSENSUS_METHODS)}"
        )
    return name


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def rank_scores(
    scores: Mapping[str, Any],
    *,
    higher_is_better: bool = False,
) -> dict[str, float]:
    """Rank ligands by one engine's scores: 1 is best, ties share the average rank.

    Non-finite and unparseable scores (a failed dock reports ``inf``) are left
    out rather than ranked last, so they do not pose as weak binders. Ties take
    the *average* of the positions they span (two ligands tied for 1st are both
    1.5), which keeps a mean-rank aggregate unbiased by tie structure.
    """
    usable: dict[str, float] = {}
    for ligand, value in scores.items():
        number = _finite(value)
        if number is not None:
            usable[str(ligand)] = number

    if not usable:
        return {}

    ordered = sorted(usable.items(), key=lambda item: (-item[1] if higher_is_better else item[1]))
    ranks: dict[str, float] = {}
    index = 0
    while index < len(ordered):
        stop = index
        while stop + 1 < len(ordered) and ordered[stop + 1][1] == ordered[index][1]:
            stop += 1
        # Positions index+1 .. stop+1 are tied; share their average.
        average = (index + 1 + stop + 1) / 2.0
        for ligand, _ in ordered[index : stop + 1]:
            ranks[ligand] = average
        index = stop + 1
    return ranks


def _aggregate_one(ranks: Sequence[float], method: str) -> float:
    if method == MEAN_RANK:
        return sum(ranks) / len(ranks)
    return sum(1.0 / (RRF_K + rank) for rank in ranks)


def _competition_ranks(values: Mapping[str, float], *, ascending: bool) -> dict[str, int]:
    """1-based ranks where ties share the lower rank (1, 1, 3)."""
    ordered = sorted(values.items(), key=lambda item: (item[1] if ascending else -item[1], str(item[0])))
    ranks: dict[str, int] = {}
    index = 0
    while index < len(ordered):
        stop = index
        while stop + 1 < len(ordered) and ordered[stop + 1][1] == ordered[index][1]:
            stop += 1
        for ligand, _ in ordered[index : stop + 1]:
            ranks[ligand] = index + 1
        index = stop + 1
    return ranks


def consensus_from_ranks(
    per_engine_ranks: Mapping[str, Mapping[str, Any]],
    *,
    method: str = DEFAULT_CONSENSUS_METHOD,
    missing: str = "omit",
) -> pd.DataFrame:
    """Aggregate per-engine ranks into a consensus table.

    ``per_engine_ranks`` maps engine name to ``{ligand: rank}``. Returns one row
    per ligand with :data:`CONSENSUS_COLUMNS` plus a ``Rank_<engine>`` column for
    every engine given. ``missing`` is ``"omit"`` (aggregate over the engines
    that ranked the ligand) or ``"worst"`` (a missing ligand takes one past the
    last rank of that engine's list).
    """
    aggregator = normalize_method(method)
    if missing not in {"omit", "worst"}:
        raise ValueError(f"Unknown missing-ligand policy {missing!r}; expected 'omit' or 'worst'")

    cleaned: dict[str, dict[str, float]] = {}
    for engine, ranks in per_engine_ranks.items():
        name = normalize_engine(engine)
        usable = {str(lig): value for lig, value in ranks.items() if _finite(value) is not None}
        usable = {lig: float(value) for lig, value in usable.items()}
        if usable:
            cleaned[name] = usable

    ligands: list[str] = []
    seen: set[str] = set()
    for ranks in cleaned.values():
        for ligand in ranks:
            if ligand not in seen:
                seen.add(ligand)
                ligands.append(ligand)

    if not ligands:
        return pd.DataFrame(
            columns=[
                "ligand_name",
                *CONSENSUS_COLUMNS,
                *(engine_rank_column(engine) for engine in per_engine_ranks),
            ]
        )

    worst_fill = {engine: max(ranks.values()) + 1 for engine, ranks in cleaned.items()}

    rows: list[dict[str, Any]] = []
    aggregate_values: dict[str, float] = {}
    for ligand in ligands:
        contributing: list[str] = []
        used: list[float] = []
        row: dict[str, Any] = {"ligand_name": ligand}
        for engine, ranks in cleaned.items():
            value = ranks.get(ligand)
            row[engine_rank_column(engine)] = value
            if value is not None:
                contributing.append(engine)
                used.append(value)
            elif missing == "worst":
                used.append(worst_fill[engine])
        if not used:  # pragma: no cover - ligand came from `cleaned`, so it has one
            continue
        aggregate = _aggregate_one(used, aggregator)
        aggregate_values[ligand] = aggregate
        # Disagreement is measured only across engines that actually scored the
        # ligand: an omitted engine is an unknown, not an agreement.
        spread = max(used) - min(used) if len(contributing) > 1 else None
        row[CONSENSUS_ENGINES_COLUMN] = ",".join(contributing)
        row[RANK_DISAGREEMENT_COLUMN] = float(spread) if spread is not None else None
        row[CONSENSUS_SCORE_COLUMN] = float(aggregate)
        row[CONSENSUS_METHOD_COLUMN] = aggregator
        rows.append(row)

    # mean_rank: smaller is better. reciprocal_rank: larger is better.
    final = _competition_ranks(aggregate_values, ascending=aggregator == MEAN_RANK)
    for row in rows:
        row[CONSENSUS_RANK_COLUMN] = int(final[row["ligand_name"]])

    frame = pd.DataFrame(rows)
    ordered_columns = [
        "ligand_name",
        CONSENSUS_RANK_COLUMN,
        CONSENSUS_ENGINES_COLUMN,
        RANK_DISAGREEMENT_COLUMN,
        CONSENSUS_SCORE_COLUMN,
        CONSENSUS_METHOD_COLUMN,
        *(engine_rank_column(engine) for engine in cleaned),
    ]
    return frame[[column for column in ordered_columns if column in frame.columns]].sort_values(
        CONSENSUS_RANK_COLUMN, kind="mergesort"
    ).reset_index(drop=True)


def consensus_from_scores(
    per_engine_scores: Mapping[str, Mapping[str, Any]],
    *,
    method: str = DEFAULT_CONSENSUS_METHOD,
    missing: str = "omit",
    higher_is_better_by_engine: Mapping[str, bool] | None = None,
) -> pd.DataFrame:
    """Rank each engine's scores, then aggregate them.

    Direction defaults to lower-is-better (Vina / Vinardo kcal/mol); pass
    ``higher_is_better_by_engine`` for an engine whose score runs the other way
    (GNINA CNN affinity). Scores are never compared between engines — each
    engine is ranked inside its own scale first.
    """
    directions = {
        normalize_engine(engine): bool(flag)
        for engine, flag in (higher_is_better_by_engine or {}).items()
    }
    per_engine_ranks = {
        normalize_engine(engine): rank_scores(
            scores,
            higher_is_better=directions.get(normalize_engine(engine), False),
        )
        for engine, scores in per_engine_scores.items()
    }
    return consensus_from_ranks(per_engine_ranks, method=method, missing=missing)


def _best_per_ligand(frame: pd.DataFrame, score_column: str, *, prefer_high: bool) -> dict[str, float]:
    scores: dict[str, float] = {}
    for _, row in frame.iterrows():
        ligand = str(row.get("ligand_name") or "")
        if not ligand:
            continue
        number = _finite(row.get(score_column))
        if number is None:
            continue
        current = scores.get(ligand)
        if current is None or (number > current if prefer_high else number < current):
            scores[ligand] = number
    return scores


def consensus_from_screening_frames(
    frames: Mapping[str, pd.DataFrame | None],
    *,
    method: str = DEFAULT_CONSENSUS_METHOD,
    missing: str = "omit",
) -> pd.DataFrame:
    """Consensus over one target's per-engine screening frames.

    ``frames`` maps engine name to that engine's collapsed screening frame (one
    row per ligand, already reduced across receptor frames and enumerants). The
    score column and its direction come from
    :mod:`docking_pro.shared.score_direction`, so a GNINA frame is ranked on CNN
    affinity and a Vina or Vinardo frame on ``best_affinity``, each inside its
    own scale. Rows whose ``success`` is false are dropped: a failed dock has no
    rank.
    """
    per_engine_scores: dict[str, dict[str, float]] = {}
    directions: dict[str, bool] = {}
    for engine, frame in frames.items():
        name = normalize_engine(engine)
        if frame is None or frame.empty or "ligand_name" not in frame.columns:
            continue
        working = frame
        if "success" in working.columns:
            working = working[working["success"].astype(bool)]
        if working.empty:
            continue
        score_column = primary_score_column(working, name)
        if score_column is None:
            continue
        prefer_high = higher_is_better(score_column)
        directions[name] = prefer_high
        scores = _best_per_ligand(working, score_column, prefer_high=prefer_high)
        if scores:
            per_engine_scores[name] = scores

    return consensus_from_scores(
        per_engine_scores,
        method=method,
        missing=missing,
        higher_is_better_by_engine=directions,
    )


def renumber_consensus_rank(df: pd.DataFrame | None) -> pd.DataFrame | None:
    """Renumber ``Consensus_Rank`` densely over the rows that survived a collapse.

    Consensus is computed over every docked variant, before the tautomer,
    protomer and stereoisomer collapses pick one row per parent ligand. The
    ordering those ranks express is still correct afterwards, but the numbers
    have gaps — a five-row table ending at rank 23 reads like a bug. The
    aggregate (:data:`CONSENSUS_SCORE_COLUMN`) is left untouched, because it
    still records how each engine ranked the variant that won; only the
    presentation rank is renumbered, so the order never changes.
    """
    if df is None or df.empty or CONSENSUS_SCORE_COLUMN not in df.columns:
        return df
    scores = pd.to_numeric(df[CONSENSUS_SCORE_COLUMN], errors="coerce")
    if scores.notna().sum() == 0:
        return df
    method = str(df[CONSENSUS_METHOD_COLUMN].dropna().iloc[0]) if (
        CONSENSUS_METHOD_COLUMN in df.columns and df[CONSENSUS_METHOD_COLUMN].notna().any()
    ) else DEFAULT_CONSENSUS_METHOD
    ascending = normalize_method(method) == MEAN_RANK
    values = {index: float(value) for index, value in scores.dropna().items()}
    ranks = _competition_ranks(
        {str(index): value for index, value in values.items()}, ascending=ascending
    )
    out = df.copy()
    out[CONSENSUS_RANK_COLUMN] = [
        ranks.get(str(index)) if index in values else None for index in out.index
    ]
    return out


def describe_consensus(engines: Iterable[str], method: str = DEFAULT_CONSENSUS_METHOD) -> str:
    """One-line, honest caption for a consensus column set."""
    names = [normalize_engine(engine) for engine in engines]
    aggregator = normalize_method(method)
    if len(names) < 2:
        only = names[0] if names else "none"
        return (
            f"Consensus_Rank is the {only} rank alone — only one scoring function "
            "contributed, so there is no cross-engine agreement to report."
        )
    return (
        f"Consensus_Rank aggregates the per-engine ranks of {', '.join(names)} by "
        f"{aggregator}; scores were never averaged. Rank_Disagreement is the spread "
        "of those per-engine ranks — read it next to the rank, not after it."
    )


@dataclass(frozen=True)
class ConsensusSettings:
    """What a run's ``docking_params`` asked of consensus scoring."""

    enabled: bool
    engines: tuple[str, ...]
    method: str
    missing: str
    #: The engine whose scores stay the row's headline score. Scores from the
    #: other engines are never merged into that row — only their ranks are.
    primary_engine: str

    @property
    def run_engines(self) -> tuple[str, ...]:
        """Engines this run must actually dock with, primary first."""
        if not self.enabled:
            return (self.primary_engine,)
        rest = tuple(engine for engine in self.engines if engine != self.primary_engine)
        return (self.primary_engine, *rest)

    def cost_multiplier(self) -> int:
        """How many times each ligand is docked relative to a single-engine run."""
        return max(1, len(self.run_engines))


DEFAULT_CONSENSUS_ENGINES: tuple[str, ...] = ("vina", "vinardo")


def resolve_consensus_settings(
    docking_params: Mapping[str, Any] | None,
    *,
    scoring_engine: str | None = None,
) -> ConsensusSettings:
    """Read consensus settings off a run's ``docking_params``.

    Consensus is opt-in (``consensus_scoring: false`` by default) because each
    extra engine re-docks every ligand: two engines is roughly twice the wall
    clock of one. :meth:`ConsensusSettings.cost_multiplier` is what the pre-run
    estimate multiplies by.
    """
    params = dict(docking_params or {})
    primary = normalize_engine(scoring_engine or params.get("scoring_engine"))
    enabled = bool(params.get("consensus_scoring", False))

    raw_engines = params.get("consensus_engines") or DEFAULT_CONSENSUS_ENGINES
    if isinstance(raw_engines, str):
        raw_engines = [part for part in raw_engines.replace(",", " ").split() if part]
    engines: list[str] = []
    for engine in [primary, *raw_engines]:
        name = normalize_engine(engine)
        if name not in engines:
            engines.append(name)

    method = normalize_method(params.get("consensus_method") or DEFAULT_CONSENSUS_METHOD)
    missing = str(params.get("consensus_missing") or "omit").lower().strip()
    if missing not in {"omit", "worst"}:
        raise ValueError(f"Unknown consensus_missing {missing!r}; expected 'omit' or 'worst'")

    if enabled and len(engines) < 2:
        raise ValueError(
            "consensus_scoring needs at least two scoring functions; "
            f"consensus_engines resolved to {engines!r}"
        )

    return ConsensusSettings(
        enabled=enabled,
        engines=tuple(engines),
        method=method,
        missing=missing,
        primary_engine=primary,
    )

"""Rank-based consensus across scoring functions.

Every expectation here is hand-computed in the test's own docstring, so a
change in the aggregation maths fails against arithmetic rather than against a
previously recorded output.
"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from docking_pro.pipeline.consensus import (
    CONSENSUS_ENGINES_COLUMN,
    CONSENSUS_RANK_COLUMN,
    CONSENSUS_SCORE_COLUMN,
    MEAN_RANK,
    RANK_DISAGREEMENT_COLUMN,
    RECIPROCAL_RANK,
    RRF_K,
    ConsensusSettings,
    consensus_from_ranks,
    consensus_from_scores,
    consensus_from_screening_frames,
    describe_consensus,
    engine_rank_column,
    normalize_method,
    rank_scores,
    resolve_consensus_settings,
)


def _row(frame: pd.DataFrame, ligand: str) -> pd.Series:
    return frame[frame["ligand_name"] == ligand].iloc[0]


# --------------------------------------------------------------------------
# rank_scores
# --------------------------------------------------------------------------


def test_rank_scores_lower_is_better() -> None:
    """Vina kcal/mol: -9.0 < -8.0 < -7.0, so ranks are 1, 2, 3."""
    ranks = rank_scores({"A": -9.0, "B": -8.0, "C": -7.0})
    assert ranks == {"A": 1.0, "B": 2.0, "C": 3.0}


def test_rank_scores_higher_is_better() -> None:
    """CNN affinity (pK): 7.1 > 6.0 > 5.2, so ranks are 1, 2, 3."""
    ranks = rank_scores({"A": 5.2, "B": 7.1, "C": 6.0}, higher_is_better=True)
    assert ranks == {"B": 1.0, "C": 2.0, "A": 3.0}


def test_rank_scores_ties_share_the_average_position() -> None:
    """A and B tie for positions 1 and 2, so both take (1+2)/2 = 1.5; C takes 3."""
    ranks = rank_scores({"A": -8.0, "B": -8.0, "C": -6.0})
    assert ranks == {"A": 1.5, "B": 1.5, "C": 3.0}


def test_rank_scores_three_way_tie() -> None:
    """A, B, C tie across positions 1-3, so each takes (1+3)/2 = 2.0."""
    ranks = rank_scores({"A": -7.0, "B": -7.0, "C": -7.0})
    assert ranks == {"A": 2.0, "B": 2.0, "C": 2.0}


def test_rank_scores_drops_failed_docks() -> None:
    """inf is a failed dock, not a very weak binder: it is not ranked last, it is absent."""
    ranks = rank_scores({"A": -8.0, "B": float("inf"), "C": None, "D": -7.0})
    assert ranks == {"A": 1.0, "D": 2.0}


# --------------------------------------------------------------------------
# consensus_from_ranks — mean rank (Borda)
# --------------------------------------------------------------------------


def test_mean_rank_consensus_hand_computed() -> None:
    """vina A=1 B=2 C=3; vinardo B=1 C=2 A=3.

    mean rank: A=(1+3)/2=2.0, B=(2+1)/2=1.5, C=(3+2)/2=2.5.
    Ordering by mean rank ascending: B(1.5) -> A(2.0) -> C(2.5),
    so Consensus_Rank is B=1, A=2, C=3.
    Rank_Disagreement (max-min): A=|3-1|=2, B=|2-1|=1, C=|3-2|=1.
    """
    table = consensus_from_ranks(
        {"vina": {"A": 1, "B": 2, "C": 3}, "vinardo": {"A": 3, "B": 1, "C": 2}}
    )
    assert _row(table, "B")[CONSENSUS_RANK_COLUMN] == 1
    assert _row(table, "A")[CONSENSUS_RANK_COLUMN] == 2
    assert _row(table, "C")[CONSENSUS_RANK_COLUMN] == 3
    assert _row(table, "A")[CONSENSUS_SCORE_COLUMN] == pytest.approx(2.0)
    assert _row(table, "B")[CONSENSUS_SCORE_COLUMN] == pytest.approx(1.5)
    assert _row(table, "C")[CONSENSUS_SCORE_COLUMN] == pytest.approx(2.5)
    assert _row(table, "A")[RANK_DISAGREEMENT_COLUMN] == pytest.approx(2.0)
    assert _row(table, "B")[RANK_DISAGREEMENT_COLUMN] == pytest.approx(1.0)
    assert _row(table, "C")[RANK_DISAGREEMENT_COLUMN] == pytest.approx(1.0)
    assert set(_row(table, "A")[CONSENSUS_ENGINES_COLUMN].split(",")) == {"vina", "vinardo"}


def test_mean_rank_consensus_ties_share_the_rank() -> None:
    """vina A=1 B=2; vinardo A=2 B=1. Both mean to 1.5, so both are Consensus_Rank 1."""
    table = consensus_from_ranks({"vina": {"A": 1, "B": 2}, "vinardo": {"A": 2, "B": 1}})
    assert _row(table, "A")[CONSENSUS_RANK_COLUMN] == 1
    assert _row(table, "B")[CONSENSUS_RANK_COLUMN] == 1
    assert _row(table, "A")[CONSENSUS_SCORE_COLUMN] == pytest.approx(1.5)


def test_rank_disagreement_is_zero_when_engines_agree() -> None:
    """Identical orderings: every ligand's per-engine ranks are equal, so spread is 0."""
    table = consensus_from_ranks(
        {"vina": {"A": 1, "B": 2, "C": 3}, "vinardo": {"A": 1, "B": 2, "C": 3}}
    )
    assert list(table[RANK_DISAGREEMENT_COLUMN]) == [0.0, 0.0, 0.0]
    assert list(table[CONSENSUS_RANK_COLUMN]) == [1, 2, 3]


def test_rank_disagreement_is_large_when_engines_are_reversed() -> None:
    """Fully reversed over 5 ligands: the extremes differ by 4 ranks, the middle by 0.

    vina A=1..E=5, vinardo A=5..E=1.
    Spread: A=|5-1|=4, B=|4-2|=2, C=0, D=2, E=4.
    Every mean rank is 3.0, so every ligand ties at Consensus_Rank 1 — which is
    the honest answer when two engines disagree completely.
    """
    forward = {name: index for index, name in enumerate("ABCDE", start=1)}
    reverse = {name: 6 - index for index, name in enumerate("ABCDE", start=1)}
    table = consensus_from_ranks({"vina": forward, "vinardo": reverse})
    assert _row(table, "A")[RANK_DISAGREEMENT_COLUMN] == pytest.approx(4.0)
    assert _row(table, "C")[RANK_DISAGREEMENT_COLUMN] == pytest.approx(0.0)
    assert _row(table, "E")[RANK_DISAGREEMENT_COLUMN] == pytest.approx(4.0)
    assert set(table[CONSENSUS_RANK_COLUMN]) == {1}


def test_ligand_missing_from_one_engine_is_aggregated_over_the_rest() -> None:
    """C is absent from vinardo.

    vina A=1 B=2 C=3; vinardo A=2 B=1 (C not docked).
    mean rank: A=1.5, B=1.5, C=3.0 (vina alone).
    Consensus_Rank: A and B tie at 1, C is 3.
    Consensus_Engines: A and B list both engines, C lists vina only.
    Rank_Disagreement for C is None — one engine cannot disagree with itself.
    """
    table = consensus_from_ranks(
        {"vina": {"A": 1, "B": 2, "C": 3}, "vinardo": {"A": 2, "B": 1}}
    )
    assert _row(table, "C")[CONSENSUS_ENGINES_COLUMN] == "vina"
    assert _row(table, "C")[CONSENSUS_SCORE_COLUMN] == pytest.approx(3.0)
    assert _row(table, "C")[CONSENSUS_RANK_COLUMN] == 3
    assert _row(table, "C")[RANK_DISAGREEMENT_COLUMN] is None or math.isnan(
        float(_row(table, "C")[RANK_DISAGREEMENT_COLUMN])
    )
    assert _row(table, "A")[CONSENSUS_RANK_COLUMN] == 1
    assert _row(table, "B")[CONSENSUS_RANK_COLUMN] == 1


def test_missing_worst_policy_penalises_the_absent_ligand() -> None:
    """With missing='worst', C's vinardo rank becomes max(2)+1 = 3.

    mean rank: A=(1+2)/2=1.5, B=(2+1)/2=1.5, C=(3+3)/2=3.0.
    C still ranks last, but now because it was punished, not because it was omitted —
    which is why 'omit' is the default.
    """
    table = consensus_from_ranks(
        {"vina": {"A": 1, "B": 2, "C": 3}, "vinardo": {"A": 2, "B": 1}},
        missing="worst",
    )
    assert _row(table, "C")[CONSENSUS_SCORE_COLUMN] == pytest.approx(3.0)
    # Consensus_Engines still reports only the engine that actually scored it.
    assert _row(table, "C")[CONSENSUS_ENGINES_COLUMN] == "vina"


def test_single_engine_consensus_is_that_engine_rank() -> None:
    """One engine: the consensus is its rank, it is named, and disagreement is unmeasurable."""
    table = consensus_from_ranks({"vina": {"A": 1, "B": 2, "C": 3}})
    assert list(table[CONSENSUS_RANK_COLUMN]) == [1, 2, 3]
    assert set(table[CONSENSUS_ENGINES_COLUMN]) == {"vina"}
    assert table[RANK_DISAGREEMENT_COLUMN].isna().all()
    assert list(table[engine_rank_column("vina")]) == [1.0, 2.0, 3.0]


def test_single_engine_is_never_described_as_a_consensus() -> None:
    assert "only one scoring function" in describe_consensus(["vina"])
    assert "aggregates the per-engine ranks" in describe_consensus(["vina", "vinardo"])


# --------------------------------------------------------------------------
# reciprocal rank
# --------------------------------------------------------------------------


def test_reciprocal_rank_consensus_hand_computed() -> None:
    """RRF with k=60: score = sum(1/(60+rank)), larger is better.

    vina A=1 B=2; vinardo A=2 B=1.
    A = 1/61 + 1/62, B = 1/62 + 1/61 — identical, so both tie at rank 1.
    """
    table = consensus_from_ranks(
        {"vina": {"A": 1, "B": 2}, "vinardo": {"A": 2, "B": 1}},
        method=RECIPROCAL_RANK,
    )
    expected = 1.0 / (RRF_K + 1) + 1.0 / (RRF_K + 2)
    assert _row(table, "A")[CONSENSUS_SCORE_COLUMN] == pytest.approx(expected)
    assert set(table[CONSENSUS_RANK_COLUMN]) == {1}


def test_reciprocal_rank_orders_by_descending_score() -> None:
    """vina A=1 B=2 C=3; vinardo A=1 B=2 C=3.

    A = 2/61 = 0.032787, B = 2/62 = 0.032258, C = 2/63 = 0.031746.
    Larger RRF score wins, so Consensus_Rank is A=1, B=2, C=3.
    """
    ranks = {"A": 1, "B": 2, "C": 3}
    table = consensus_from_ranks(
        {"vina": dict(ranks), "vinardo": dict(ranks)}, method=RECIPROCAL_RANK
    )
    assert list(table["ligand_name"]) == ["A", "B", "C"]
    assert list(table[CONSENSUS_RANK_COLUMN]) == [1, 2, 3]
    assert _row(table, "A")[CONSENSUS_SCORE_COLUMN] == pytest.approx(2.0 / 61)


def test_unknown_method_is_refused() -> None:
    with pytest.raises(ValueError, match="Unknown consensus method"):
        normalize_method("average_score")


# --------------------------------------------------------------------------
# consensus_from_scores / screening frames
# --------------------------------------------------------------------------


def test_scores_are_ranked_per_engine_never_averaged() -> None:
    """Vinardo scores here are ~2 kcal/mol apart from Vina's on the same ligands.

    vina   A=-9.0 B=-8.0 C=-7.0  -> ranks A=1 B=2 C=3
    vinardo A=-5.0 B=-6.5 C=-6.0 -> ranks B=1 C=2 A=3
    mean rank: A=2.0, B=1.5, C=2.5 -> B=1, A=2, C=3.
    An average of the raw scores would have put A first; the rank consensus does not.
    """
    table = consensus_from_scores(
        {
            "vina": {"A": -9.0, "B": -8.0, "C": -7.0},
            "vinardo": {"A": -5.0, "B": -6.5, "C": -6.0},
        }
    )
    assert _row(table, "B")[CONSENSUS_RANK_COLUMN] == 1
    assert _row(table, "A")[CONSENSUS_RANK_COLUMN] == 2
    assert _row(table, "C")[CONSENSUS_RANK_COLUMN] == 3


def test_consensus_from_screening_frames_uses_each_engine_own_direction() -> None:
    """A Vina frame ranks on best_affinity (low wins); a GNINA frame on CNN pK (high wins).

    vina   A=-9.0 B=-7.0 -> A=1, B=2
    gnina  A=6.0  B=8.0  -> B=1, A=2 (higher pK is better)
    mean rank: A=1.5, B=1.5 -> both Consensus_Rank 1, disagreement 1 each.
    """
    vina_frame = pd.DataFrame(
        [
            {"ligand_name": "A", "best_affinity": -9.0, "success": True},
            {"ligand_name": "B", "best_affinity": -7.0, "success": True},
        ]
    )
    gnina_frame = pd.DataFrame(
        [
            {"ligand_name": "A", "best_affinity": -9.0, "best_cnn_affinity": 6.0, "success": True},
            {"ligand_name": "B", "best_affinity": -7.0, "best_cnn_affinity": 8.0, "success": True},
        ]
    )
    table = consensus_from_screening_frames({"vina": vina_frame, "gnina": gnina_frame})
    assert set(table[CONSENSUS_RANK_COLUMN]) == {1}
    assert _row(table, "A")[RANK_DISAGREEMENT_COLUMN] == pytest.approx(1.0)
    assert _row(table, "A")[engine_rank_column("gnina")] == pytest.approx(2.0)


def test_failed_rows_are_not_ranked() -> None:
    """A ligand whose dock failed has no score, so it has no rank in any engine."""
    frame = pd.DataFrame(
        [
            {"ligand_name": "A", "best_affinity": -9.0, "success": True},
            {"ligand_name": "B", "best_affinity": float("inf"), "success": False},
        ]
    )
    table = consensus_from_screening_frames({"vina": frame})
    assert list(table["ligand_name"]) == ["A"]


def test_empty_frames_give_an_empty_table() -> None:
    assert consensus_from_screening_frames({"vina": pd.DataFrame()}).empty


# --------------------------------------------------------------------------
# settings resolution
# --------------------------------------------------------------------------


def test_consensus_is_off_by_default() -> None:
    settings = resolve_consensus_settings({"scoring_engine": "vina"})
    assert settings.enabled is False
    assert settings.run_engines == ("vina",)
    assert settings.cost_multiplier() == 1


def test_consensus_enabled_doubles_the_dock_cost() -> None:
    settings = resolve_consensus_settings(
        {"scoring_engine": "vina", "consensus_scoring": True}
    )
    assert settings.run_engines == ("vina", "vinardo")
    assert settings.cost_multiplier() == 2
    assert settings.method == MEAN_RANK


def test_primary_engine_leads_the_run_engines() -> None:
    settings = resolve_consensus_settings(
        {"scoring_engine": "vinardo", "consensus_scoring": True}
    )
    assert settings.run_engines[0] == "vinardo"
    assert set(settings.run_engines) == {"vina", "vinardo"}


def test_consensus_needs_two_engines() -> None:
    with pytest.raises(ValueError, match="at least two scoring functions"):
        resolve_consensus_settings(
            {"scoring_engine": "vina", "consensus_scoring": True, "consensus_engines": ["vina"]}
        )


def test_consensus_settings_is_immutable() -> None:
    settings = resolve_consensus_settings({"scoring_engine": "vina"})
    assert isinstance(settings, ConsensusSettings)
    with pytest.raises(Exception):
        settings.enabled = True  # type: ignore[misc]


# --------------------------------------------------------------------------
# renumbering after an enumerant collapse
# --------------------------------------------------------------------------


def test_renumber_consensus_rank_closes_gaps_without_reordering() -> None:
    """Ranks 1, 4, 7 survive a collapse; they become 1, 2, 3 in the same order.

    Consensus_Score is what encodes the ordering (mean rank 1.0 < 3.5 < 6.0),
    and it is deliberately left untouched — it still records how each engine
    ranked the variant that won its parent.
    """
    from docking_pro.pipeline.consensus import renumber_consensus_rank

    frame = pd.DataFrame(
        [
            {"ligand_name": "A", "Consensus_Rank": 1, "Consensus_Score": 1.0,
             "Consensus_Method": MEAN_RANK},
            {"ligand_name": "B", "Consensus_Rank": 4, "Consensus_Score": 3.5,
             "Consensus_Method": MEAN_RANK},
            {"ligand_name": "C", "Consensus_Rank": 7, "Consensus_Score": 6.0,
             "Consensus_Method": MEAN_RANK},
        ]
    )
    out = renumber_consensus_rank(frame)
    assert list(out["ligand_name"]) == ["A", "B", "C"]
    assert list(out[CONSENSUS_RANK_COLUMN]) == [1, 2, 3]
    assert list(out[CONSENSUS_SCORE_COLUMN]) == [1.0, 3.5, 6.0]


def test_renumber_consensus_rank_respects_the_rrf_direction() -> None:
    """RRF is larger-is-better, so the biggest score must come out rank 1."""
    from docking_pro.pipeline.consensus import renumber_consensus_rank

    frame = pd.DataFrame(
        [
            {"ligand_name": "A", "Consensus_Score": 0.0310, "Consensus_Method": RECIPROCAL_RANK},
            {"ligand_name": "B", "Consensus_Score": 0.0328, "Consensus_Method": RECIPROCAL_RANK},
        ]
    )
    out = renumber_consensus_rank(frame)
    assert _row(out, "B")[CONSENSUS_RANK_COLUMN] == 1
    assert _row(out, "A")[CONSENSUS_RANK_COLUMN] == 2


def test_renumber_is_a_no_op_without_consensus_columns() -> None:
    from docking_pro.pipeline.consensus import renumber_consensus_rank

    frame = pd.DataFrame([{"ligand_name": "A", "best_affinity": -8.0}])
    assert renumber_consensus_rank(frame).equals(frame)
    assert renumber_consensus_rank(None) is None

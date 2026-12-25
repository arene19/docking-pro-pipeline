"""Enrichment metrics against hand-computable fixtures, and degenerate inputs.

Every number asserted here can be worked out on paper from the fixture, so a
failure says the maths changed, not that a golden file drifted.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from docking_pro.chemistry.vs_metrics import (
    BEDROC_ALPHA,
    bedroc,
    bedroc_random_expectation,
    enrichment_factor,
    roc_auc,
)

# --------------------------------------------------------------------------
# ROC-AUC
# --------------------------------------------------------------------------


def test_perfect_ranking_scores_auc_one() -> None:
    """Every active below every decoy (lower score is better) → 1.0."""
    scores = np.array([-11.0, -10.0, -9.0, -5.0, -4.0, -3.0])
    labels = np.array([1, 1, 1, 0, 0, 0])
    assert roc_auc(scores, labels) == 1.0


def test_reversed_ranking_scores_auc_zero() -> None:
    scores = np.array([-11.0, -10.0, -9.0, -5.0, -4.0, -3.0])
    labels = np.array([0, 0, 0, 1, 1, 1])
    assert roc_auc(scores, labels) == 0.0


def test_random_ranking_is_about_a_half() -> None:
    rng = np.random.default_rng(20261226)
    scores = rng.normal(size=20000)
    labels = (rng.random(20000) < 0.05).astype(int)
    assert roc_auc(scores, labels) == pytest.approx(0.5, abs=0.02)


def test_auc_equals_hand_counted_pair_fraction() -> None:
    """2 actives, 3 decoys: count the active-beats-decoy pairs by hand.

    Ranked best-first: A(-9) D(-8) A(-7) D(-6) D(-5).
    The first active beats all 3 decoys; the second beats 2. 5 of 6 pairs.
    """
    scores = np.array([-9.0, -8.0, -7.0, -6.0, -5.0])
    labels = np.array([1, 0, 1, 0, 0])
    assert roc_auc(scores, labels) == pytest.approx(5.0 / 6.0)


def test_ties_count_as_half_a_pair() -> None:
    """One active tied with one decoy is exactly half a win, either way round."""
    assert roc_auc(np.array([-5.0, -5.0]), np.array([1, 0])) == 0.5
    assert roc_auc(np.array([-5.0, -5.0]), np.array([0, 1])) == 0.5


def test_tie_result_does_not_depend_on_input_order() -> None:
    """Shuffling the rows must not move the number — untied *or* tied."""
    scores = np.array([-9.0, -9.0, -9.0, -4.0, -4.0, -1.0])
    labels = np.array([1, 0, 1, 0, 1, 0])
    baseline = roc_auc(scores, labels)
    rng = np.random.default_rng(7)
    for _ in range(25):
        order = rng.permutation(len(scores))
        assert roc_auc(scores[order], labels[order]) == pytest.approx(baseline)


def test_all_tied_scores_is_exactly_chance() -> None:
    scores = np.zeros(10)
    labels = np.array([1] * 3 + [0] * 7)
    assert roc_auc(scores, labels) == 0.5


def test_auc_is_nan_when_a_class_is_missing() -> None:
    scores = np.array([-9.0, -8.0, -7.0])
    assert math.isnan(roc_auc(scores, np.array([1, 1, 1])))
    assert math.isnan(roc_auc(scores, np.array([0, 0, 0])))


def test_auc_is_nan_on_empty_and_single_compound_input() -> None:
    assert math.isnan(roc_auc(np.array([]), np.array([])))
    assert math.isnan(roc_auc(np.array([-7.0]), np.array([1])))


def test_mismatched_lengths_are_rejected_not_silently_truncated() -> None:
    with pytest.raises(ValueError, match="same length"):
        roc_auc(np.array([-1.0, -2.0, -3.0]), np.array([1, 0]))


# --------------------------------------------------------------------------
# Enrichment factor
# --------------------------------------------------------------------------


def test_ef_1pct_on_a_fixture_whose_actives_can_be_counted() -> None:
    """100 compounds, 10 actives, and the top 1 % is exactly one compound.

    Top 1 % of 100 is 1 compound. It is an active, so the hit rate in the cut
    is 1/1 and the background rate is 10/100 — EF@1% is 10.0, the ceiling for
    this composition.
    """
    scores = np.arange(100, dtype=float)  # already ranked best-first
    labels = np.zeros(100, dtype=int)
    labels[:10] = 1
    assert enrichment_factor(scores, labels, fraction=0.01) == pytest.approx(10.0)


def test_ef_1pct_is_zero_when_the_cut_holds_no_active() -> None:
    scores = np.arange(100, dtype=float)
    labels = np.zeros(100, dtype=int)
    labels[50:60] = 1
    assert enrichment_factor(scores, labels, fraction=0.01) == 0.0


def test_ef_counts_a_half_full_cut_correctly() -> None:
    """200 compounds, 20 actives; top 5 % is 10 compounds, 4 of them active.

    Hit rate 4/10 against a background of 20/200 = 0.1, so EF@5% is 4.0.
    """
    scores = np.arange(200, dtype=float)
    labels = np.zeros(200, dtype=int)
    labels[:4] = 1  # four actives at the very top
    labels[100:116] = 1  # the other sixteen far down
    assert int(labels.sum()) == 20
    assert enrichment_factor(scores, labels, fraction=0.05) == pytest.approx(4.0)


def test_ef_cut_rounds_up_and_is_never_empty() -> None:
    """A 1 % cut of 5 compounds is 1 compound, not 0 — no division by zero."""
    scores = np.array([-9.0, -8.0, -7.0, -6.0, -5.0])
    labels = np.array([1, 0, 0, 0, 0])
    assert enrichment_factor(scores, labels, fraction=0.01) == pytest.approx(5.0)


def test_ef_fraction_of_one_is_always_one() -> None:
    """Taking the whole list can only reproduce the background rate."""
    scores = np.array([-9.0, -8.0, -7.0, -6.0])
    labels = np.array([1, 0, 1, 0])
    assert enrichment_factor(scores, labels, fraction=1.0) == pytest.approx(1.0)


def test_ef_is_nan_without_actives_and_defined_without_decoys() -> None:
    scores = np.array([-9.0, -8.0, -7.0])
    assert math.isnan(enrichment_factor(scores, np.array([0, 0, 0])))
    # All actives: every cut is 100 % active and so is the background → 1.0.
    assert enrichment_factor(scores, np.array([1, 1, 1])) == pytest.approx(1.0)


def test_ef_is_nan_on_empty_input_and_defined_for_one_compound() -> None:
    assert math.isnan(enrichment_factor(np.array([]), np.array([])))
    assert enrichment_factor(np.array([-7.0]), np.array([1])) == pytest.approx(1.0)


# --------------------------------------------------------------------------
# BEDROC
# --------------------------------------------------------------------------


def test_bedroc_is_one_for_a_perfect_ranking() -> None:
    scores = np.arange(1000, dtype=float)
    labels = np.zeros(1000, dtype=int)
    labels[:50] = 1
    assert bedroc(scores, labels) == pytest.approx(1.0, abs=1e-6)


def test_bedroc_is_zero_for_a_reversed_ranking() -> None:
    scores = np.arange(1000, dtype=float)
    labels = np.zeros(1000, dtype=int)
    labels[-50:] = 1
    assert bedroc(scores, labels) == pytest.approx(0.0, abs=1e-6)


def test_bedroc_of_a_random_ranking_matches_its_closed_form_baseline() -> None:
    """The random baseline is NOT 0.5, and the published helper must say so."""
    rng = np.random.default_rng(31415)
    n, n_actives = 4000, 400
    labels = np.zeros(n, dtype=int)
    labels[:n_actives] = 1
    expected = bedroc_random_expectation(n, n_actives)
    assert expected == pytest.approx(0.1156, abs=0.002)
    assert expected < 0.5  # the trap this helper exists to stop

    observed = []
    for _ in range(40):
        scores = rng.normal(size=n)
        observed.append(bedroc(scores, labels))
    assert float(np.mean(observed)) == pytest.approx(expected, abs=0.02)


def test_bedroc_rewards_early_recognition_more_than_auc_does() -> None:
    """Same AUC-ish list, actives moved to the top: BEDROC must separate them."""
    n = 2000
    labels_early = np.zeros(n, dtype=int)
    labels_early[:20] = 1
    labels_late = np.zeros(n, dtype=int)
    labels_late[180:200] = 1
    scores = np.arange(n, dtype=float)

    assert bedroc(scores, labels_early) > bedroc(scores, labels_late) + 0.3
    # ROC-AUC barely notices the same change.
    assert roc_auc(scores, labels_early) - roc_auc(scores, labels_late) < 0.1


def test_bedroc_respects_ties_and_input_order() -> None:
    scores = np.array([-8.0, -8.0, -8.0, -4.0, -4.0, -1.0, -1.0, -1.0])
    labels = np.array([1, 0, 1, 0, 1, 0, 0, 0])
    baseline = bedroc(scores, labels)
    rng = np.random.default_rng(99)
    for _ in range(20):
        order = rng.permutation(len(scores))
        assert bedroc(scores[order], labels[order]) == pytest.approx(baseline)


def test_bedroc_is_nan_on_degenerate_inputs() -> None:
    scores = np.array([-9.0, -8.0, -7.0])
    assert math.isnan(bedroc(scores, np.array([1, 1, 1])))
    assert math.isnan(bedroc(scores, np.array([0, 0, 0])))
    assert math.isnan(bedroc(np.array([]), np.array([])))
    assert math.isnan(bedroc(np.array([-7.0]), np.array([1])))
    assert math.isnan(bedroc(scores, np.array([1, 0, 0]), alpha=0.0))


def test_bedroc_random_expectation_is_nan_on_degenerate_composition() -> None:
    assert math.isnan(bedroc_random_expectation(0, 0))
    assert math.isnan(bedroc_random_expectation(10, 0))
    assert math.isnan(bedroc_random_expectation(10, 10))
    assert math.isnan(bedroc_random_expectation(10, 2, alpha=0.0))


def test_bedroc_default_alpha_is_the_published_twenty() -> None:
    assert BEDROC_ALPHA == 20.0

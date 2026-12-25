"""Virtual screening enrichment metrics.

The single place this product computes ROC-AUC, enrichment factors and BEDROC.
Every caller — the Benchmark pack, the VS metrics panel and the screening-power
validation harness — goes through these functions so a published number and a
number on a customer's screen are produced by the same code.

Convention: **lower score is better** (docking scores are binding free energies
in kcal/mol), and ``label`` is 1 for an active, 0 for a decoy.

Degenerate inputs return ``nan`` rather than raising: a benchmark run must be
able to report "not computable on this target" next to the targets where it
was computable, instead of aborting the whole set.
"""

from __future__ import annotations

import math

import numpy as np


def _clean(scores: np.ndarray, labels: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    scores = np.asarray(scores, dtype=float).ravel()
    labels = np.asarray(labels, dtype=int).ravel()
    if scores.shape != labels.shape:
        raise ValueError(
            f"scores and labels must have the same length "
            f"({scores.size} vs {labels.size})"
        )
    return scores, labels


def _tie_corrected_ranks(scores: np.ndarray) -> np.ndarray:
    """1-based average ranks, best (lowest) score first, ties sharing a rank.

    Without this, two compounds with an identical score are ordered by
    ``argsort``'s internal pivot choice, so an active tied with a decoy could
    be credited or not depending on array order. Tied compounds get the mean
    of the positions they span.
    """
    order = np.argsort(scores, kind="stable")
    ordered = scores[order]
    ranks_sorted = np.empty(len(scores), dtype=float)
    index = 0
    while index < len(ordered):
        stop = index
        while stop + 1 < len(ordered) and ordered[stop + 1] == ordered[index]:
            stop += 1
        # positions index..stop (0-based) → mean 1-based rank
        ranks_sorted[index : stop + 1] = (index + stop) / 2.0 + 1.0
        index = stop + 1
    ranks = np.empty(len(scores), dtype=float)
    ranks[order] = ranks_sorted
    return ranks


def roc_auc(scores: np.ndarray, labels: np.ndarray) -> float:
    """ROC-AUC with tie correction (lower docking score = better).

    Equivalent to the probability that a randomly chosen active scores better
    than a randomly chosen decoy, counting a tie as half. Returns ``nan`` when
    one of the two classes is absent, because AUC is undefined there.
    """
    scores, labels = _clean(scores, labels)
    n_pos = int((labels == 1).sum())
    n_neg = int(len(labels) - n_pos)
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    ranks = _tie_corrected_ranks(scores)
    # Mann-Whitney U on tie-corrected ranks. Actives rank low (good), so the
    # statistic is built from the decoys' rank sum.
    rank_sum_pos = float(ranks[labels == 1].sum())
    u_pos = n_pos * n_neg + n_pos * (n_pos + 1) / 2.0 - rank_sum_pos
    return float(u_pos / (n_pos * n_neg))


def enrichment_factor(scores: np.ndarray, labels: np.ndarray, fraction: float = 0.01) -> float:
    """Enrichment factor at the top ``fraction`` of the ranked list.

    ``EF = (actives in the top fraction / size of the top fraction) /
    (all actives / all compounds)``. 1.0 is "no better than picking at
    random"; the ceiling is ``1 / fraction`` capped by how many actives fit in
    the cut. The cut size is ``ceil(n * fraction)`` and never below 1.

    Returns ``nan`` when there are no actives, or no compounds at all.
    """
    scores, labels = _clean(scores, labels)
    if len(scores) == 0:
        return float("nan")
    n_pos = int((labels == 1).sum())
    if n_pos == 0:
        return float("nan")
    cut = max(1, int(math.ceil(len(scores) * float(fraction))))
    cut = min(cut, len(scores))
    order = np.argsort(scores, kind="stable")
    top = labels[order[:cut]]
    return float((top.sum() / cut) / (n_pos / len(labels)))


#: Default BEDROC alpha. alpha=20 puts ~80 % of the score's weight in the top
#: 8 % of the ranked list, the value used by most published VS comparisons.
BEDROC_ALPHA = 20.0


def bedroc(scores: np.ndarray, labels: np.ndarray, alpha: float = BEDROC_ALPHA) -> float:
    """Boltzmann-enhanced discrimination of ROC (Truchon & Bayly, 2007).

    An early-recognition metric on [0, 1] where 1.0 is every active at the
    top. Unlike EF it has no cut-off to choose, and unlike ROC-AUC it weights
    the top of the list, which is the only part of a screen anyone looks at.

    **The random baseline is not 0.5.** A uniformly random ranking scores
    :func:`bedroc_random_expectation`, which depends on the active fraction and
    on ``alpha`` (0.116 for 10 % actives at alpha=20, 0.013 for 1 %). A BEDROC
    is meaningless without that baseline beside it, so report both.

    Returns ``nan`` when one class is absent, when every compound is an active,
    or when ``alpha`` is not positive — in each case the quantity is
    undefined rather than zero.

    Reference: Truchon, J.-F. & Bayly, C. I. *Evaluating virtual screening
    methods: good and bad metrics for the "early recognition" problem.*
    J. Chem. Inf. Model. 2007, 47, 488-508.
    """
    scores, labels = _clean(scores, labels)
    alpha = float(alpha)
    n = len(scores)
    n_pos = int((labels == 1).sum())
    if n == 0 or n_pos == 0 or n_pos == n or alpha <= 0.0:
        return float("nan")

    ratio = n_pos / n
    ranks = _tie_corrected_ranks(scores)[labels == 1]

    # Robust Initial Enhancement: the actives' exponentially weighted ranks
    # over the value expected from a uniformly distributed list.
    sum_exp = float(np.exp(-alpha * ranks / n).sum())
    denominator = (1.0 - math.exp(-alpha)) / (math.exp(alpha / n) - 1.0)
    if denominator == 0.0:
        return float("nan")
    rie = (sum_exp / n_pos) / (denominator / n)

    scale_denominator = math.cosh(alpha / 2.0) - math.cosh(alpha / 2.0 - alpha * ratio)
    if scale_denominator == 0.0:
        return float("nan")
    scaled = rie * ratio * math.sinh(alpha / 2.0) / scale_denominator
    offset_denominator = 1.0 - math.exp(alpha * (1.0 - ratio))
    if offset_denominator == 0.0:
        return float("nan")
    value = scaled + 1.0 / offset_denominator
    # Floating-point noise can push a perfect ranking a hair past 1.0.
    return float(min(1.0, max(0.0, value)))


def bedroc_random_expectation(
    n_compounds: int, n_actives: int, alpha: float = BEDROC_ALPHA
) -> float:
    """BEDROC of a uniformly random ranking, for the same list composition.

    :func:`bedroc` is normalised so that a random ranking has ``RIE == 1``;
    substituting that gives a closed form in the active fraction and ``alpha``.
    Publish it next to a measured BEDROC — the metric's floor moves with how
    many actives the list holds, so "0.3" means very different things at 1 %
    and at 10 % actives.
    """
    n = int(n_compounds)
    n_pos = int(n_actives)
    alpha = float(alpha)
    if n <= 0 or n_pos <= 0 or n_pos >= n or alpha <= 0.0:
        return float("nan")
    ratio = n_pos / n
    scale_denominator = math.cosh(alpha / 2.0) - math.cosh(alpha / 2.0 - alpha * ratio)
    offset_denominator = 1.0 - math.exp(alpha * (1.0 - ratio))
    if scale_denominator == 0.0 or offset_denominator == 0.0:
        return float("nan")
    value = ratio * math.sinh(alpha / 2.0) / scale_denominator + 1.0 / offset_denominator
    return float(min(1.0, max(0.0, value)))

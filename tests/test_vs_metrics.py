"""Tests for virtual screening metrics."""

from __future__ import annotations

import numpy as np

from docking_pro.chemistry.vs_metrics import enrichment_factor, roc_auc


def test_roc_auc_perfect_separation() -> None:
    scores = np.array([-9.0, -8.0, -2.0, -1.0])
    labels = np.array([1, 1, 0, 0])
    assert roc_auc(scores, labels) == 1.0


def test_enrichment_factor_top_one_percent() -> None:
    scores = np.array([-10.0, -9.0, -1.0, -1.0, -1.0])
    labels = np.array([1, 1, 0, 0, 0])
    ef = enrichment_factor(scores, labels, fraction=0.4)
    assert ef > 1.0

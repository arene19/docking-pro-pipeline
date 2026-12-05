"""Virtual screening enrichment metrics."""

from __future__ import annotations

import numpy as np


def roc_auc(scores: np.ndarray, labels: np.ndarray) -> float:
    """Compute ROC-AUC (lower docking score = better)."""
    scores = np.asarray(scores, dtype=float)
    labels = np.asarray(labels, dtype=int)
    order = np.argsort(scores)
    ranked_labels = labels[order]
    n_pos = int(labels.sum())
    n_neg = len(labels) - n_pos
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    tp = 0
    auc = 0.0
    for lab in ranked_labels:
        if lab == 1:
            tp += 1
        else:
            auc += tp
    return auc / (n_pos * n_neg)


def enrichment_factor(scores: np.ndarray, labels: np.ndarray, fraction: float = 0.01) -> float:
    """Enrichment factor at top fraction of ranked compounds."""
    scores = np.asarray(scores, dtype=float)
    labels = np.asarray(labels, dtype=int)
    n = max(1, int(np.ceil(len(scores) * fraction)))
    order = np.argsort(scores)
    top = labels[order[:n]]
    n_pos = int(labels.sum())
    if n_pos == 0:
        return float("nan")
    return (top.sum() / n) / (n_pos / len(labels))

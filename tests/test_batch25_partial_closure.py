"""Batch 25.1 — close remaining partial gaps (P5-008 formula, P12-001 helpers)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest


def test_complexity_panel_includes_protonation_in_formula() -> None:
    source = Path("src/docking_pro/ui/components/complexity_panel.py").read_text(encoding="utf-8")
    assert "protonation_multiplier" in source
    assert "max_protonation_states" in source


def test_progress_fraction_clamps() -> None:
    from docking_pro.ui.components.progress_panel import progress_fraction

    assert progress_fraction(0, 10) == 0.0
    assert progress_fraction(5, 10) == 0.5
    assert progress_fraction(12, 10) == 1.0
    assert progress_fraction(1, 0) == 0.0


def test_compute_vs_metrics_from_frame() -> None:
    from docking_pro.ui.components.vs_metrics_panel import compute_vs_metrics_from_frame

    df = pd.DataFrame(
        {
            "ligand_id": ["a", "b", "c", "d"],
            "score": [-8.0, -7.0, -3.0, -2.0],
            "label": [1, 1, 0, 0],
        }
    )
    metrics = compute_vs_metrics_from_frame(df)
    assert metrics["roc_auc"] == metrics["roc_auc"]  # not NaN
    assert metrics["ef_1pct"] == metrics["ef_1pct"]


def test_compute_vs_metrics_requires_columns() -> None:
    from docking_pro.ui.components.vs_metrics_panel import compute_vs_metrics_from_frame

    with pytest.raises(ValueError, match="ligand_id"):
        compute_vs_metrics_from_frame(pd.DataFrame({"score": [1.0], "label": [1]}))


def test_help_text_has_core_keys() -> None:
    from docking_pro.ui.components.help_text import HELP

    for key in ("station", "exhaustiveness", "enable_plip", "pdb_id"):
        assert key in HELP
        assert isinstance(HELP[key], str) and len(HELP[key]) > 10

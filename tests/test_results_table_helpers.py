"""Unit tests for results table display helpers (P12-001 / results_table.py)."""

from __future__ import annotations

import pandas as pd

from docking_pro.ui.components.results_table import (
    MAX_TABLE_ROWS,
    STYLE_ROW_LIMIT,
    results_table_column_keys,
    should_apply_row_style,
    slice_results_for_display,
)


def _rows(n: int) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Ligand_ID": [f"lig_{i}" for i in range(n)],
            "Docking_Score_kcal_mol": [-8.0 - (i * 0.01) for i in range(n)],
        }
    )


def test_slice_results_for_display_caps_when_not_show_all() -> None:
    df = _rows(MAX_TABLE_ROWS + 50)
    visible = slice_results_for_display(df, show_all=False)
    assert len(visible) == MAX_TABLE_ROWS
    assert list(visible["Ligand_ID"]) == list(df.head(MAX_TABLE_ROWS)["Ligand_ID"])


def test_slice_results_for_display_show_all_returns_full() -> None:
    df = _rows(MAX_TABLE_ROWS + 10)
    visible = slice_results_for_display(df, show_all=True)
    assert len(visible) == len(df)


def test_slice_results_for_display_under_cap_unchanged() -> None:
    df = _rows(10)
    assert slice_results_for_display(df, show_all=False) is df


def test_should_apply_row_style_respects_limit() -> None:
    assert should_apply_row_style(STYLE_ROW_LIMIT) is True
    assert should_apply_row_style(STYLE_ROW_LIMIT + 1) is False


def test_results_table_column_keys_selects_configured_columns() -> None:
    df = pd.DataFrame(
        [
            {
                "Ligand_ID": "a",
                "Docking_Score_kcal_mol": -7.0,
                "Scoring_Engine": "vina",
                "Target": "T1",
            }
        ]
    )
    assert results_table_column_keys(df) == ["Docking_Score_kcal_mol", "Scoring_Engine"]
    assert results_table_column_keys(pd.DataFrame([{"Ligand_ID": "a"}])) == []

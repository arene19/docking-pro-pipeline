"""Unit tests for results table filter helpers (P12-001 / results_filters.py)."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd

from docking_pro.ui.components.results_filters import apply_results_filters


def _sample_results_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Ligand_ID": "warfarin_S",
                "Target": "VKORC1",
                "Status": "success",
                "Docking_Score_kcal_mol": -8.5,
                "Heuristic_Binder_Band": "strong",
                "PAINS_Pass": True,
                "SA_Pass": True,
            },
            {
                "Ligand_ID": "aspirin",
                "Target": "VKORC1",
                "Status": "success",
                "Docking_Score_kcal_mol": -6.0,
                "Heuristic_Binder_Band": "medium",
                "PAINS_Pass": False,
                "SA_Pass": True,
            },
            {
                "Ligand_ID": "caffeine",
                "Target": "OtherTarget",
                "Status": "failed",
                "Docking_Score_kcal_mol": None,
                "Heuristic_Binder_Band": "weak",
                "PAINS_Pass": True,
                "SA_Pass": False,
            },
        ]
    )


def _mock_streamlit_defaults(mock_st, *, search: str = "", pains: bool = False, sa: bool = False) -> None:
    mock_st.multiselect.side_effect = lambda _label, options, default=None, **kwargs: default or list(options)

    def _text_input(_label="", value="", key=None, **kwargs):
        if key and "search" in key:
            return search
        return value

    mock_st.text_input.side_effect = _text_input

    def _checkbox(_label, value=False, key=None, **kwargs):
        if key and "pains" in key:
            return pains
        if key and "sa" in key:
            return sa
        return value

    mock_st.checkbox.side_effect = _checkbox


@patch("docking_pro.ui.components.results_filters.st")
def test_apply_results_filters_empty_dataframe_returns_unchanged(mock_st) -> None:
    empty = pd.DataFrame()
    result = apply_results_filters(empty)
    assert result.empty
    mock_st.multiselect.assert_not_called()


@patch("docking_pro.ui.components.results_filters.st")
def test_apply_results_filters_search_ligand_name(mock_st) -> None:
    _mock_streamlit_defaults(mock_st, search="warfarin")
    result = apply_results_filters(_sample_results_df())
    assert list(result["Ligand_ID"]) == ["warfarin_S"]


@patch("docking_pro.ui.components.results_filters.st")
def test_apply_results_filters_target_subset(mock_st) -> None:
    mock_st.multiselect.side_effect = [
        ["VKORC1"],
        ["strong", "medium", "weak"],
        ["success", "failed"],
    ]
    mock_st.text_input.return_value = ""
    mock_st.checkbox.return_value = False

    result = apply_results_filters(_sample_results_df())
    assert set(result["Target"]) == {"VKORC1"}
    assert len(result) == 2


@patch("docking_pro.ui.components.results_filters.st")
def test_apply_results_filters_hide_pains_alerts(mock_st) -> None:
    _mock_streamlit_defaults(mock_st, pains=True)
    result = apply_results_filters(_sample_results_df())
    assert list(result["Ligand_ID"]) == ["warfarin_S", "caffeine"]


@patch("docking_pro.ui.components.results_filters.st")
def test_apply_results_filters_require_sa_pass(mock_st) -> None:
    _mock_streamlit_defaults(mock_st, sa=True)
    result = apply_results_filters(_sample_results_df())
    assert list(result["Ligand_ID"]) == ["warfarin_S", "aspirin"]


@patch("docking_pro.ui.components.results_filters.st")
def test_apply_results_filters_sorts_by_docking_score(mock_st) -> None:
    _mock_streamlit_defaults(mock_st)
    result = apply_results_filters(_sample_results_df())
    numeric_scores = pd.to_numeric(result["Docking_Score_kcal_mol"], errors="coerce").dropna()
    assert list(numeric_scores) == sorted(numeric_scores)
    assert pd.isna(result["Docking_Score_kcal_mol"].iloc[-1])

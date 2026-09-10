"""Tests for the multi-run engine/tier mismatch disclosure in matrix_results.py
(deferred audit item #3)."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd

from docking_pro.ui.components.matrix_results import _render_engine_disclosure_if_mixed


def _history(run_id: str, scoring_engine: str = "vina", docking_mode: str = "standard") -> dict:
    return {
        "run_id": run_id,
        "inputs": {"docking_params": {"scoring_engine": scoring_engine, "docking_mode": docking_mode}},
    }


@patch("docking_pro.workflow.run_manager.list_run_history")
@patch("docking_pro.ui.components.matrix_results.st")
def test_no_warning_for_single_run(mock_st, mock_history) -> None:
    long_table = pd.DataFrame({"Ligand": ["a"], "Target": ["T1"], "run_id": ["run_1"]})
    _render_engine_disclosure_if_mixed(long_table)
    mock_st.warning.assert_not_called()
    mock_history.assert_not_called()


@patch("docking_pro.workflow.run_manager.list_run_history")
@patch("docking_pro.ui.components.matrix_results.st")
def test_no_warning_without_run_id_or_engine_column(mock_st, mock_history) -> None:
    long_table = pd.DataFrame({"Ligand": ["a"], "Target": ["T1"]})
    _render_engine_disclosure_if_mixed(long_table)
    mock_st.warning.assert_not_called()


@patch("docking_pro.workflow.run_manager.list_run_history")
@patch("docking_pro.ui.components.matrix_results.st")
def test_warns_when_runs_used_different_engines(mock_st, mock_history) -> None:
    mock_history.return_value = [
        _history("run_1", scoring_engine="vina"),
        _history("run_2", scoring_engine="gnina"),
    ]
    long_table = pd.DataFrame(
        {"Ligand": ["a", "b"], "Target": ["T1", "T1"], "run_id": ["run_1", "run_2"]}
    )
    _render_engine_disclosure_if_mixed(long_table)
    mock_st.warning.assert_called_once()
    text = mock_st.warning.call_args[0][0]
    assert "different scoring" in text


@patch("docking_pro.workflow.run_manager.list_run_history")
@patch("docking_pro.ui.components.matrix_results.st")
def test_no_warning_when_multiple_runs_share_engine(mock_st, mock_history) -> None:
    mock_history.return_value = [
        _history("run_1", scoring_engine="vina"),
        _history("run_2", scoring_engine="vina"),
    ]
    long_table = pd.DataFrame(
        {"Ligand": ["a", "b"], "Target": ["T1", "T1"], "run_id": ["run_1", "run_2"]}
    )
    _render_engine_disclosure_if_mixed(long_table)
    mock_st.warning.assert_not_called()



@patch("docking_pro.ui.components.matrix_results.st")
def test_warns_on_mixed_engines_without_run_id(mock_st) -> None:
    """N-014: mixed Scoring_Engine / scoring_engine must warn even without run_id."""
    long_table = pd.DataFrame(
        {
            "Ligand": ["a", "b"],
            "Target": ["T1", "T1"],
            "scoring_engine": ["vina", "gnina"],
        }
    )
    _render_engine_disclosure_if_mixed(long_table)
    mock_st.warning.assert_called_once()
    assert "different scoring" in mock_st.warning.call_args[0][0]


@patch("docking_pro.ui.components.matrix_results.st")
def test_no_warning_same_engine_without_run_id(mock_st) -> None:
    long_table = pd.DataFrame(
        {
            "Ligand": ["a", "b"],
            "Target": ["T1", "T1"],
            "scoring_engine": ["vina", "vina"],
        }
    )
    _render_engine_disclosure_if_mixed(long_table)
    mock_st.warning.assert_not_called()

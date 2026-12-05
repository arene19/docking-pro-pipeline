"""Unit tests for results view scope helpers (P12-001 / results_scope.py)."""

from __future__ import annotations

from unittest.mock import patch

from docking_pro.ui.components.results_scope import (
    render_results_scope_controls,
    resolve_scope_from_session,
)


@patch("docking_pro.ui.components.results_scope.latest_run_id")
@patch("docking_pro.ui.components.results_scope.st")
def test_resolve_scope_from_session_all_scope(mock_st, mock_latest) -> None:
    mock_st.session_state = {"results_view_scope": "all"}
    scope, run_id = resolve_scope_from_session()
    assert scope == "all"
    assert run_id is None
    mock_latest.assert_not_called()


@patch("docking_pro.ui.components.results_scope.latest_run_id", return_value="run_latest")
@patch("docking_pro.ui.components.results_scope.st")
def test_resolve_scope_from_session_latest_scope(mock_st, mock_latest) -> None:
    mock_st.session_state = {"results_view_scope": "latest"}
    scope, run_id = resolve_scope_from_session()
    assert scope == "latest"
    assert run_id == "run_latest"
    mock_latest.assert_called_once()


@patch("docking_pro.ui.components.results_scope.st")
def test_resolve_scope_from_session_selected_scope(mock_st) -> None:
    mock_st.session_state = {
        "results_view_scope": "selected",
        "results_selected_run": "run_pick",
    }
    scope, run_id = resolve_scope_from_session()
    assert scope == "selected"
    assert run_id == "run_pick"


@patch("docking_pro.ui.components.results_scope.latest_run_id", return_value="run_newest")
@patch("docking_pro.ui.components.results_scope.list_run_history")
@patch("docking_pro.ui.components.results_scope.get_tier_manager")
@patch("docking_pro.ui.components.results_scope.st")
def test_render_results_scope_controls_latest(mock_st, mock_tier, mock_history, mock_latest) -> None:
    mock_tier.return_value.is_feature_enabled.return_value = False
    mock_st.radio.return_value = "latest"
    mock_history.return_value = []

    scope, run_id = render_results_scope_controls()
    assert scope == "latest"
    assert run_id == "run_newest"
    mock_st.radio.assert_called_once()
    option_values = mock_st.radio.call_args.kwargs["options"]
    assert "selected" not in option_values


@patch("docking_pro.ui.components.results_scope.list_run_history")
@patch("docking_pro.ui.components.results_scope.get_tier_manager")
@patch("docking_pro.ui.components.results_scope.st")
def test_render_results_scope_controls_selected_run(mock_st, mock_tier, mock_history) -> None:
    mock_tier.return_value.is_feature_enabled.return_value = True
    mock_st.radio.return_value = "selected"
    mock_st.selectbox.return_value = "run_b"
    mock_history.return_value = [{"run_id": "run_a"}, {"run_id": "run_b"}]

    scope, run_id = render_results_scope_controls(key_prefix="tab2")
    assert scope == "selected"
    assert run_id == "run_b"
    mock_st.selectbox.assert_called_once()
    assert mock_st.selectbox.call_args.kwargs["key"] == "tab2_selected_run"


@patch("docking_pro.ui.components.results_scope.list_run_history", return_value=[])
@patch("docking_pro.ui.components.results_scope.get_tier_manager")
@patch("docking_pro.ui.components.results_scope.st")
def test_render_results_scope_controls_selected_without_history(mock_st, mock_tier, _history) -> None:
    mock_tier.return_value.is_feature_enabled.return_value = True
    mock_st.radio.return_value = "selected"

    scope, run_id = render_results_scope_controls()
    assert scope == "selected"
    assert run_id is None
    mock_st.caption.assert_called_once_with("No run history yet.")

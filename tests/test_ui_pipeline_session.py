"""Tests for Run-tab pipeline session finalization."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from docking_pro.ui import app as ui_app


class _FakeProc:
    def __init__(self, exit_code: int | None) -> None:
        self.pid = 4242
        self._exit_code = exit_code

    def poll(self) -> int | None:
        return self._exit_code


@patch("docking_pro.ui.app.st")
def test_finalize_pipeline_if_exited_clears_running_proc(mock_st) -> None:
    mock_st.session_state = {"pipeline_proc": _FakeProc(0)}
    with patch.object(ui_app, "_resolve_pipeline_handle", side_effect=lambda _sid: mock_st.session_state["pipeline_proc"]):
        exit_code = ui_app._finalize_pipeline_if_exited("station_a")
    assert exit_code == 0
    assert "pipeline_proc" not in mock_st.session_state
    assert mock_st.session_state["_pipeline_finished_code"] == 0
    assert mock_st.session_state["_keep_live_log_open"] is True


@patch("docking_pro.ui.app.st")
def test_finalize_pipeline_if_exited_leaves_running_proc(mock_st) -> None:
    proc = _FakeProc(None)
    mock_st.session_state = {"pipeline_proc": proc}
    with patch.object(ui_app, "_resolve_pipeline_handle", side_effect=lambda _sid: proc):
        exit_code = ui_app._finalize_pipeline_if_exited("station_a")
    assert exit_code is None
    assert mock_st.session_state["pipeline_proc"] is proc


@patch("docking_pro.ui.app.st")
def test_finalize_pipeline_if_exited_no_proc(mock_st) -> None:
    mock_st.session_state = {}
    with patch.object(ui_app, "_resolve_pipeline_handle", return_value=None):
        assert ui_app._finalize_pipeline_if_exited("station_a") is None

"""Unit tests for batch run panel helpers (P12-001 / batch_run.py)."""

from __future__ import annotations

from unittest.mock import patch

from docking_pro.ui.components.batch_run import (
    _batch_state_key,
    _cloud_job_key,
    _show_batch_paused_message,
)


def test_batch_state_key_scoped_to_station() -> None:
    assert _batch_state_key("Alpha", "queue") != _batch_state_key("Beta", "queue")
    assert _batch_state_key(None, "queue") != _batch_state_key("Alpha", "queue")


def test_cloud_job_key_scoped_to_station() -> None:
    assert _cloud_job_key("Alpha", "status") != _cloud_job_key("Beta", "status")
    assert _cloud_job_key(None, "status") != _cloud_job_key("Alpha", "status")


@patch("docking_pro.ui.components.batch_run.st")
def test_show_batch_paused_message_no_checkpoint(mock_st) -> None:
    _show_batch_paused_message(None)
    mock_st.warning.assert_not_called()


@patch("docking_pro.ui.components.batch_run.st")
def test_show_batch_paused_message_paused_status(mock_st) -> None:
    _show_batch_paused_message({"completed": 3, "total": 10, "status": "paused"})
    mock_st.warning.assert_called_once()
    assert "3/10" in mock_st.warning.call_args[0][0]
    assert "paused" in mock_st.warning.call_args[0][0].lower()


@patch("docking_pro.ui.components.batch_run.st")
def test_show_batch_paused_message_cancelled_status(mock_st) -> None:
    _show_batch_paused_message({"completed": 5, "total": 10, "status": "cancelled"})
    mock_st.warning.assert_called_once()
    assert "cancelled" in mock_st.warning.call_args[0][0].lower()

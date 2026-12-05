"""Unit tests for fragment-scoped rerun helper."""

from __future__ import annotations

from unittest.mock import MagicMock, patch


def test_fragment_rerun_uses_fragment_scope() -> None:
    from docking_pro.ui import fragment_utils

    mock_st = MagicMock()
    with patch.object(fragment_utils, "st", mock_st):
        fragment_utils.fragment_rerun()
    mock_st.rerun.assert_called_once_with(scope="fragment")


def test_fragment_rerun_falls_back_without_scope() -> None:
    from docking_pro.ui import fragment_utils

    mock_st = MagicMock()
    mock_st.rerun.side_effect = [TypeError("no scope"), None]
    with patch.object(fragment_utils, "st", mock_st):
        fragment_utils.fragment_rerun()
    assert mock_st.rerun.call_count == 2
    mock_st.rerun.assert_any_call(scope="fragment")
    mock_st.rerun.assert_any_call()

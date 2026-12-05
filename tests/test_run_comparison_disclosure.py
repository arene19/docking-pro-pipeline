"""Tests for run-comparison engine/tier mismatch disclosure (deferred audit item #3)."""

from __future__ import annotations

from unittest.mock import patch

from docking_pro.ui.components.run_comparison import (
    _render_engine_mismatch_banner,
    _run_engine_signature,
)


def test_run_engine_signature_defaults_when_missing() -> None:
    sig = _run_engine_signature({})
    assert sig == {"scoring_engine": "vina", "cnn_scoring": "", "docking_mode": "standard"}


def test_run_engine_signature_reads_docking_params() -> None:
    history_item = {
        "inputs": {
            "docking_params": {
                "scoring_engine": "gnina",
                "cnn_scoring": "rescore",
                "docking_mode": "covalent",
            }
        }
    }
    sig = _run_engine_signature(history_item)
    assert sig == {"scoring_engine": "gnina", "cnn_scoring": "rescore", "docking_mode": "covalent"}


@patch("docking_pro.ui.components.run_comparison.st")
def test_mismatch_banner_warns_on_different_engines(mock_st) -> None:
    sig_a = {"scoring_engine": "vina", "cnn_scoring": "", "docking_mode": "standard"}
    sig_b = {"scoring_engine": "gnina", "cnn_scoring": "rescore", "docking_mode": "standard"}
    _render_engine_mismatch_banner(sig_a, sig_b, "run_a", "run_b")
    mock_st.warning.assert_called_once()
    warning_text = mock_st.warning.call_args[0][0]
    assert "not directly comparable" in warning_text
    assert "vina" in warning_text and "gnina" in warning_text
    mock_st.caption.assert_not_called()


@patch("docking_pro.ui.components.run_comparison.st")
def test_mismatch_banner_warns_on_different_docking_mode(mock_st) -> None:
    sig_a = {"scoring_engine": "vina", "cnn_scoring": "", "docking_mode": "standard"}
    sig_b = {"scoring_engine": "vina", "cnn_scoring": "", "docking_mode": "covalent"}
    _render_engine_mismatch_banner(sig_a, sig_b, "run_a", "run_b")
    mock_st.warning.assert_called_once()
    assert "docking mode" in mock_st.warning.call_args[0][0]


@patch("docking_pro.ui.components.run_comparison.st")
def test_mismatch_banner_shows_info_caption_when_matching(mock_st) -> None:
    sig = {"scoring_engine": "vina", "cnn_scoring": "", "docking_mode": "standard"}
    _render_engine_mismatch_banner(dict(sig), dict(sig), "run_a", "run_b")
    mock_st.warning.assert_not_called()
    mock_st.caption.assert_called_once()

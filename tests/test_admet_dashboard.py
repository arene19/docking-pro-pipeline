"""Unit tests for ADMET dashboard helpers (P12-001 / admet_dashboard.py)."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd

from docking_pro.export.limitations import (
    ADMET_HEURISTIC_CAPTION,
    ADMET_TRIAGE_LABEL_NOTE,
)
from docking_pro.ui.components.admet_dashboard import (
    _traffic_label,
    render_admet_dashboard,
)


def test_traffic_label_returns_triage_labels() -> None:
    assert _traffic_label(True, True) == "Triage OK"
    assert _traffic_label(False, False) == "Triage concern"


def test_admet_heuristic_caption_documents_rule_based_limits() -> None:
    assert "not experimental ADMET" in ADMET_HEURISTIC_CAPTION
    assert "heuristic" in ADMET_HEURISTIC_CAPTION.lower()
    assert "Lipinski" in ADMET_HEURISTIC_CAPTION
    assert "SCIENTIFIC_LIMITATIONS" in ADMET_HEURISTIC_CAPTION
    assert "Triage OK" in ADMET_TRIAGE_LABEL_NOTE
    assert "not clinical" in ADMET_TRIAGE_LABEL_NOTE.lower()


@patch("docking_pro.ui.components.admet_dashboard.render_upgrade_panel")
@patch("docking_pro.ui.components.admet_dashboard.get_tier_manager")
def test_render_admet_dashboard_tier_gate(mock_tier, mock_upgrade) -> None:
    mock_tier.return_value.is_feature_enabled.return_value = False
    render_admet_dashboard()
    mock_upgrade.assert_called_once()
    assert "ADMET dashboard" in mock_upgrade.call_args[0][0]
    assert "not experimental ADMET" in mock_upgrade.call_args[0][1]


@patch("docking_pro.ui.components.admet_dashboard.st")
@patch("docking_pro.ui.components.admet_dashboard.get_tier_manager")
def test_render_admet_dashboard_empty_dataframe_shows_info(mock_tier, mock_st) -> None:
    mock_tier.return_value.is_feature_enabled.return_value = True
    render_admet_dashboard(pd.DataFrame())
    mock_st.info.assert_called_once_with("Run docking to populate ADMET metrics.")


@patch("docking_pro.ui.components.admet_dashboard.st")
@patch("docking_pro.ui.components.admet_dashboard.get_tier_manager")
def test_render_admet_dashboard_show_flagged_only_filters_rows(mock_tier, mock_st) -> None:
    mock_tier.return_value.is_feature_enabled.return_value = True
    mock_st.checkbox.return_value = True

    df = pd.DataFrame(
        [
            {
                "Ligand_ID": "clean_hit",
                "Docking_Score_kcal_mol": -9.0,
                "Lipinski_Pass": True,
                "QED": 0.7,
                "PAINS_Pass": True,
                "heuristic_hERG_risk": "low",
                "heuristic_cyp_inhibition_risk": "low",
                "heuristic_logS_estimate": -2.0,
            },
            {
                "Ligand_ID": "lipinski_fail",
                "Docking_Score_kcal_mol": -8.0,
                "Lipinski_Pass": False,
                "QED": 0.7,
                "PAINS_Pass": True,
                "heuristic_hERG_risk": "low",
                "heuristic_cyp_inhibition_risk": "low",
                "heuristic_logS_estimate": -2.0,
            },
        ]
    )
    render_admet_dashboard(df)

    rendered = " ".join(str(call.args[0]) for call in mock_st.markdown.call_args_list)
    assert "lipinski_fail" in rendered
    assert "clean_hit" not in rendered


@patch("docking_pro.ui.components.admet_dashboard.st")
@patch("docking_pro.ui.components.admet_dashboard.get_tier_manager")
def test_render_admet_dashboard_includes_heuristic_caption(mock_tier, mock_st) -> None:
    mock_tier.return_value.is_feature_enabled.return_value = True
    mock_st.checkbox.return_value = False

    df = pd.DataFrame(
        [
            {
                "Ligand_ID": "hit",
                "Docking_Score_kcal_mol": -8.0,
                "Lipinski_Pass": True,
                "QED": 0.6,
                "PAINS_Pass": True,
            }
        ]
    )
    render_admet_dashboard(df)

    mock_st.info.assert_called_once_with(ADMET_HEURISTIC_CAPTION)
    mock_st.caption.assert_called_once_with(ADMET_TRIAGE_LABEL_NOTE)

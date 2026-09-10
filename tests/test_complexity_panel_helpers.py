"""Unit tests for complexity panel helpers / wiring (P12-001 / complexity_panel.py)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from docking_pro.licensing.tier_manager import ProductTier, TierManager
from docking_pro.ui.components.complexity_panel import (
    ACADEMIC_WARN_THRESHOLD,
    PRO_ENTERPRISE_NOTIFY_THRESHOLD,
    TASK_COUNT_PROXY_CAPTION,
    exceeds_academic_warn_threshold,
    exceeds_large_workload_threshold,
    format_total_tasks_formula,
    render_pre_run_complexity_panel,
)
from docking_pro.workflow.complexity_estimate import ComplexityEstimate


def _estimate(**overrides) -> ComplexityEstimate:
    base = dict(
        active_ligands=10,
        active_targets=1,
        tautomer_multiplier=1,
        protonation_multiplier=2,
        receptor_conformations=1,
        total_tasks=20,
        per_target_frames={"TargetA": 1},
    )
    base.update(overrides)
    return ComplexityEstimate(**base)


def test_task_count_proxy_caption_discloses_limits() -> None:
    assert "Task-count proxy" in TASK_COUNT_PROXY_CAPTION
    assert "wall-clock" in TASK_COUNT_PROXY_CAPTION
    assert "protonation" in TASK_COUNT_PROXY_CAPTION.lower()
    assert "Still omits conformer generation" in TASK_COUNT_PROXY_CAPTION


def test_format_total_tasks_formula_includes_protonation() -> None:
    text = format_total_tasks_formula(_estimate(active_ligands=5, protonation_multiplier=2, total_tasks=10))
    assert "× 2" in text
    assert "**10**" in text
    assert "5" in text


def test_threshold_helpers() -> None:
    assert exceeds_academic_warn_threshold(ACADEMIC_WARN_THRESHOLD) is False
    assert exceeds_academic_warn_threshold(ACADEMIC_WARN_THRESHOLD + 1) is True
    assert exceeds_large_workload_threshold(PRO_ENTERPRISE_NOTIFY_THRESHOLD) is False
    assert exceeds_large_workload_threshold(PRO_ENTERPRISE_NOTIFY_THRESHOLD + 1) is True


@patch("docking_pro.ui.components.complexity_panel.st")
def test_render_panel_wires_proxy_caption_and_formula(mock_st) -> None:
    mock_st.columns.return_value = [MagicMock(), MagicMock(), MagicMock(), MagicMock()]
    mock_st.container.return_value.__enter__ = MagicMock(return_value=None)
    mock_st.container.return_value.__exit__ = MagicMock(return_value=False)

    estimate = _estimate(active_ligands=5, protonation_multiplier=2, total_tasks=10)
    render_pre_run_complexity_panel(estimate, tier_manager=TierManager(ProductTier.ACADEMIC))

    markdown_text = "\n".join(str(call.args[0]) for call in mock_st.markdown.call_args_list)
    caption_text = "\n".join(str(call.args[0]) for call in mock_st.caption.call_args_list)
    assert "Total Tasks Generated" in markdown_text
    assert "× 2" in markdown_text
    assert "Task-count proxy" in caption_text
    assert "Still omits conformer generation" in caption_text
    mock_st.warning.assert_not_called()


@patch("docking_pro.ui.components.complexity_panel.st")
def test_render_panel_academic_warn_above_threshold(mock_st) -> None:
    mock_st.columns.return_value = [MagicMock(), MagicMock(), MagicMock(), MagicMock()]
    mock_st.container.return_value.__enter__ = MagicMock(return_value=None)
    mock_st.container.return_value.__exit__ = MagicMock(return_value=False)

    estimate = _estimate(total_tasks=ACADEMIC_WARN_THRESHOLD + 1)
    render_pre_run_complexity_panel(estimate, tier_manager=TierManager(ProductTier.ACADEMIC))

    mock_st.warning.assert_called_once()
    assert "High local compute load" in mock_st.warning.call_args[0][0]


@patch("docking_pro.ui.components.complexity_panel.st")
def test_render_panel_pro_info_above_large_threshold(mock_st) -> None:
    mock_st.columns.return_value = [MagicMock(), MagicMock(), MagicMock(), MagicMock()]
    mock_st.container.return_value.__enter__ = MagicMock(return_value=None)
    mock_st.container.return_value.__exit__ = MagicMock(return_value=False)

    estimate = _estimate(total_tasks=PRO_ENTERPRISE_NOTIFY_THRESHOLD + 1)
    render_pre_run_complexity_panel(
        estimate,
        tier_manager=TierManager(ProductTier.PRO),
        n_cpu=8,
    )

    mock_st.info.assert_called_once()
    info_text = mock_st.info.call_args[0][0]
    assert "Large screening workload" in info_text
    assert "8 core" in info_text

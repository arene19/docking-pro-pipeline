"""H-08 regression: inline result previews must respect view_scope/run_id.

The cached ``*_affinities.png`` / ``*_interaction_heatmap.png`` files always
reflect the full additive campaign for a target. When the Results tab is
scoped to "latest" or "selected" run, the inline preview must not silently
show that campaign-wide (potentially stale/mismatched) image.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from docking_pro.ui.components import result_previews


@pytest.fixture
def scoped_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    pose_dir = rel("results", "docked_poses", "TargetA")
    pose_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {"ligand_name": "lig_run1", "best_affinity": -8.0, "success": True, "run_id": "run_1"},
            {"ligand_name": "lig_run2", "best_affinity": -9.5, "success": True, "run_id": "run_2"},
        ]
    ).to_csv(pose_dir / "TargetA_screening_results.csv", index=False)

    figures_dir = rel("figures")
    figures_dir.mkdir(parents=True)
    (figures_dir / "TargetA_affinities.png").write_bytes(b"PNG")
    yield
    clear_paths_cache()


def test_scoped_screening_df_filters_to_selected_run(scoped_workspace) -> None:
    df = result_previews._scoped_screening_df("TargetA", "selected", "run_1")
    assert list(df["ligand_name"]) == ["lig_run1"]


def test_scoped_screening_df_all_scope_returns_everything(scoped_workspace) -> None:
    df = result_previews._scoped_screening_df("TargetA", "all", None)
    assert sorted(df["ligand_name"]) == ["lig_run1", "lig_run2"]


def test_scoped_screening_df_missing_csv_returns_none(scoped_workspace) -> None:
    assert result_previews._scoped_screening_df("NoSuchTarget", "all", None) is None


def test_render_previews_all_scope_shows_cached_image(scoped_workspace) -> None:
    """With view_scope='all', the campaign-wide cached PNG is safe to show."""
    with patch.object(result_previews, "st") as mock_st:
        mock_st.columns.return_value = (MagicMock(), MagicMock())
        result_previews.render_inline_result_previews(
            "TargetA", station_id="s1", view_scope="all", selected_run_id=None
        )
    mock_st.image.assert_called_once()


def test_render_previews_selected_scope_does_not_show_stale_cached_image(scoped_workspace) -> None:
    """With a narrower scope, the mismatched campaign PNG must not be shown;
    a scoped chart should be rendered from the filtered rows instead."""
    with patch.object(result_previews, "st") as mock_st:
        mock_st.columns.return_value = (MagicMock(), MagicMock())
        result_previews.render_inline_result_previews(
            "TargetA", station_id="s1", view_scope="selected", selected_run_id="run_1"
        )
    mock_st.image.assert_not_called()
    mock_st.bar_chart.assert_called_once()
    chart_df = mock_st.bar_chart.call_args[0][0]
    assert list(chart_df.index) == ["lig_run1"]


def test_render_previews_latest_scope_no_matching_rows_shows_info_not_image(scoped_workspace) -> None:
    with patch.object(result_previews, "st") as mock_st:
        mock_st.columns.return_value = (MagicMock(), MagicMock())
        result_previews.render_inline_result_previews(
            "TargetA", station_id="s1", view_scope="selected", selected_run_id="run_missing"
        )
    mock_st.image.assert_not_called()
    mock_st.bar_chart.assert_not_called()
    assert mock_st.info.called


def test_render_previews_heatmap_pending_message_when_plip_enabled(scoped_workspace, monkeypatch) -> None:
    from docking_pro.licensing.tier_manager import ProductTier, TierManager

    with patch.object(
        result_previews,
        "get_tier_manager",
        return_value=TierManager(ProductTier.ENTERPRISE),
    ):
        with patch.object(result_previews, "st") as mock_st:
            mock_st.columns.return_value = (MagicMock(), MagicMock())
            result_previews.render_inline_result_previews(
                "TargetA", station_id="s1", view_scope="all", selected_run_id=None
            )
    info_messages = [str(c) for c in mock_st.info.call_args_list]
    assert any("Run PLIP interaction profiling" in msg for msg in info_messages)
    assert not any("Pro tier" in msg for msg in info_messages)

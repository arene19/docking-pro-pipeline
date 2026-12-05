"""Tests for affinity plots, PLIP heatmaps, and PLIP panel residue parsing."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from docking_pro.pipeline.analysis import (
    generate_interaction_heatmap,
    parse_residue_tokens,
    plot_binding_affinities,
)
from docking_pro.ui.components.matrix_results import build_multi_target_matrix
from docking_pro.ui.components.plip_panel import shared_pocket_residues


def test_parse_residue_tokens_handles_nan_float() -> None:
    assert parse_residue_tokens(float("nan")) == []
    assert parse_residue_tokens(None) == []
    assert parse_residue_tokens("SER160(2.8A), ASN217(3.1A)") == ["SER160", "ASN217"]


@patch("docking_pro.shared.plip.build_export_dataframe")
def test_shared_pocket_residues_handles_nan_floats(mock_export) -> None:
    mock_export.return_value = pd.DataFrame(
        {"Ligand_ID": ["aspirin"], "Docking_Score_kcal_mol": [-7.4]}
    )
    plip_df = pd.DataFrame(
        [
            {
                "Ligand": "aspirin",
                "H_Bond_Residues": "SER160(2.8A)",
                "Hydrophobic_Residues": float("nan"),
                "Pi_Stacking_Residues": None,
            }
        ]
    )
    residues = shared_pocket_residues(plip_df)
    assert residues == ["SER160"]


def test_plot_binding_affinities_single_ligand(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PlotTest")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    df = pd.DataFrame({"ligand_name": ["aspirin"], "best_affinity": [-7.43]})
    out = tmp_path / "workspaces" / "PlotTest" / "figures" / "VKORC1_affinities.png"
    plot_binding_affinities(df, target_name="VKORC1", output_path=out)
    assert out.is_file()
    assert out.stat().st_size > 0


def test_plot_binding_affinities_multi_ligand_vertical(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PlotTest2")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    df = pd.DataFrame(
        {
            "ligand_name": ["warfarin_S", "aspirin"],
            "best_affinity": [-8.1, -7.4],
        }
    )
    out = tmp_path / "workspaces" / "PlotTest2" / "figures" / "VKORC1_affinities.png"
    plot_binding_affinities(df, target_name="VKORC1", output_path=out)
    assert out.is_file()


@patch("matplotlib.pyplot.close")
@patch("matplotlib.pyplot.savefig")
@patch("matplotlib.pyplot.subplots")
def test_plot_binding_affinities_uses_signed_scores(mock_subplots, _mock_savefig, _mock_close) -> None:
    fig = MagicMock()
    ax = MagicMock()
    mock_subplots.return_value = (fig, ax)

    df = pd.DataFrame({"ligand_name": ["warfarin_S", "aspirin"], "best_affinity": [-8.06, -7.11]})
    plot_binding_affinities(df, target_name="VKORC1", output_path="/tmp/test_affinities.png")

    bar_args = ax.bar.call_args[0][1]
    assert list(bar_args) == [-8.06, -7.11]
    assert "Docking score" in ax.set_ylabel.call_args[0][0]
    assert "|ΔG|" not in ax.set_ylabel.call_args[0][0]
    ax.set_xlim.assert_called_once_with(-0.5, 1.5)


@patch("matplotlib.pyplot.close")
@patch("matplotlib.pyplot.savefig")
@patch("matplotlib.pyplot.subplots")
def test_plot_binding_affinities_single_ligand_pads_x_axis(mock_subplots, _mock_savefig, _mock_close) -> None:
    fig = MagicMock()
    ax = MagicMock()
    mock_subplots.return_value = (fig, ax)

    df = pd.DataFrame({"ligand_name": ["aspirin"], "best_affinity": [-4.937], "success": [True]})
    plot_binding_affinities(df, target_name="HIV_Protease", output_path="/tmp/single_affinities.png")

    ax.set_xlim.assert_called_once_with(-1.5, 1.5)


@patch("matplotlib.pyplot.close")
@patch("matplotlib.pyplot.savefig")
@patch("matplotlib.pyplot.subplots")
def test_plot_binding_affinities_skips_failed_inf_rows(mock_subplots, _mock_savefig, _mock_close) -> None:
    fig = MagicMock()
    ax = MagicMock()
    mock_subplots.return_value = (fig, ax)

    df = pd.DataFrame(
        {
            "ligand_name": ["aspirin", "aspirin"],
            "best_affinity": [float("inf"), -4.937],
            "success": [False, True],
        }
    )
    plot_binding_affinities(df, target_name="HIV_Protease", output_path="/tmp/filtered_affinities.png")

    bar_args = ax.bar.call_args[0][1]
    assert list(bar_args) == [-4.937]


def test_matrix_filters_non_finite_affinities(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MatrixFinite")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel
    from docking_pro.ui.components.matrix_results import build_multi_target_long_table

    get_project_root.cache_clear()
    clear_paths_cache()

    for target, affinity in [("HIV_Protease", -4.94), ("VKORC1_Human", float("inf"))]:
        csv_path = rel("results", "docked_poses", target, f"{target}_screening_results.csv")
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(
            {
                "ligand_name": ["aspirin"],
                "best_affinity": [affinity],
                "target_name": [target],
            }
        ).to_csv(csv_path, index=False)

    long_table = build_multi_target_long_table()
    assert len(long_table) == 1
    assert long_table.iloc[0]["Target"] == "HIV_Protease"
    assert long_table.iloc[0]["Best_Affinity_kcal_mol"] == pytest.approx(-4.94)


def test_single_target_matrix_is_long_table(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MatrixTest")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    target = "VKORC1"
    csv_path = rel("results", "docked_poses", target, f"{target}_screening_results.csv")
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "ligand_name": ["warfarin_S", "aspirin"],
            "best_affinity": [-8.06, -7.11],
            "target_name": [target, target],
        }
    ).to_csv(csv_path, index=False)

    matrix = build_multi_target_matrix()
    assert matrix.shape == (2, 1)
    assert list(matrix.columns) == [target]


def test_interaction_heatmap_discrete_scale(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "HeatmapTest")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    csv_path = rel("results", "interaction_profile.csv")
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    csv_path.write_text(
        "Receptor,Ligand,H_Bond_Residues,Hydrophobic_Residues\n"
        "VKORC1,aspirin,SER160(2.8A),PHE200(3.5A)\n"
        "VKORC1,aspirin,ASN217(3.1A),PHE200(3.5A)\n",
        encoding="utf-8",
    )
    plots_dir = rel("results", "plots")
    generate_interaction_heatmap(csv_path, output_dir=plots_dir, include_ligands=["aspirin"])
    output = plots_dir / "VKORC1_interaction_heatmap.png"
    assert output.is_file()
    assert output.stat().st_size > 0

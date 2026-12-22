"""Tests for publication figure axis labels (P12-002)."""

from __future__ import annotations

from unittest.mock import patch

import matplotlib.pyplot as plt
from matplotlib.figure import Figure
import pandas as pd
import pytest

from docking_pro.export.limitations import ADMET_HEURISTIC_CAPTION, SCORE_DISCLAIMER
from docking_pro.viz.publication_plots import (
    DOCKING_SCORE_AXIS_LABEL,
    filter_by_ligands,
    generate_admet_table_figure,
    generate_fingerprint_figure,
    generate_heatmap_figure,
    generate_stereoselectivity_figure,
    parse_ligand_selection,
)


def _capture_saved_figure():
    """Capture the figure each generator saves.

    This used to read `plt.gcf()`, which only worked because the figures were
    pyplot's process-global "current figure" - the thing 09#2 is about. The
    figure now arrives as `self` on `Figure.savefig`, so the harness no longer
    depends on global state. Every assertion below is unchanged.
    """
    captured: list = []

    def _savefig(self, *args, **kwargs):
        captured.append(self)

    return captured, _savefig


def test_parse_ligand_selection_splits_and_strips() -> None:
    assert parse_ligand_selection("a, b ,c") == {"a", "b", "c"}
    assert parse_ligand_selection("") == set()


def test_filter_by_ligands_matches_ligand_column() -> None:
    df = pd.DataFrame({"Ligand": ["a", "b", "c"], "TargetA": [-8.0, -7.0, -6.0]})
    filtered = filter_by_ligands(df, {"a", "c"}, ["Ligand", "Compound"])
    assert list(filtered["Ligand"]) == ["a", "c"]


def test_heatmap_figure_axis_labels(tmp_path) -> None:
    df = pd.DataFrame({"Ligand": ["warfarin_S", "aspirin"], "VKORC1": [-8.1, -7.2]})
    captured, savefig = _capture_saved_figure()

    with patch.object(Figure, "savefig", savefig):
        generate_heatmap_figure(df, tmp_path, "unit", primary_target="VKORC1")

    assert captured, "heatmap figure was not saved"
    fig = captured[0]
    ax = fig.axes[0]
    assert ax.get_xlabel() == "Biological Targets"
    assert ax.get_ylabel() == "Evaluated Compounds"
    assert ax.get_title() == "Molecular Docking Target Affinity Heatmap"
    colorbar = fig.axes[1] if len(fig.axes) > 1 else None
    assert colorbar is not None
    assert colorbar.get_ylabel() == DOCKING_SCORE_AXIS_LABEL
    assert "Binding Affinity" not in DOCKING_SCORE_AXIS_LABEL
    assert SCORE_DISCLAIMER.split(".")[0] in fig.texts[0].get_text()


def test_stereoselectivity_figure_axis_labels(tmp_path) -> None:
    df = pd.DataFrame(
        {
            "Ligand": ["warfarin_S", "warfarin_R"],
            "VKORC1": [-8.0, -7.0],
        }
    )
    captured, savefig = _capture_saved_figure()

    with patch.object(Figure, "savefig", savefig):
        generate_stereoselectivity_figure(df, tmp_path, "unit", "VKORC1")

    assert captured
    fig = captured[0]
    ax = fig.axes[0]
    assert ax.get_ylabel() == DOCKING_SCORE_AXIS_LABEL
    assert "Binding Affinity" not in ax.get_ylabel()
    assert "Stereoselective Binding Analysis" in ax.get_title()
    assert SCORE_DISCLAIMER.split(".")[0] in fig.texts[0].get_text()


def test_fingerprint_figure_axis_labels(tmp_path) -> None:
    df = pd.DataFrame(
        {
            "Ligand": ["aspirin"],
            "Receptor": ["VKORC1"],
            "H_Bond_Residues": "SER160",
            "Hydrophobic_Residues": "PHE227",
        }
    )
    captured, savefig = _capture_saved_figure()

    with patch.object(Figure, "savefig", savefig):
        generate_fingerprint_figure(df, tmp_path, "unit", target_receptor="VKORC1")

    assert captured
    ax = captured[0].axes[0]
    assert ax.get_xlabel() == "Active-Site Residues"
    assert ax.get_ylabel() == "Total Interaction Count"
    assert ax.get_title() == "Residue-Specific Interaction Fingerprint"


def test_admet_table_includes_heuristic_columns_and_caption(tmp_path) -> None:
    """P7-016: publication ADMET table shows heuristic_* fields + triage caption."""
    df = pd.DataFrame(
        [
            {
                "Name": "cmpd_a",
                "MW": 180.0,
                "LogP": 1.2,
                "QED": 0.7,
                "Lipinski": True,
                "heuristic_hERG_risk": "low",
                "heuristic_cyp_inhibition_risk": "medium",
                "heuristic_logS_estimate": -2.5,
            }
        ]
    )
    captured, savefig = _capture_saved_figure()
    with patch.object(Figure, "savefig", savefig):
        generate_admet_table_figure(df, tmp_path, "unit")

    assert captured
    fig = captured[0]
    assert any(ADMET_HEURISTIC_CAPTION[:40] in t.get_text() for t in fig.texts)
    table = fig.axes[0].tables[0]
    n_cols = max(col for (_r, col) in table.get_celld()) + 1
    col_labels = [table[(0, c)].get_text().get_text() for c in range(n_cols)]
    assert "hERG (heur.)" in col_labels
    assert "CYP (heur.)" in col_labels
    assert "logS (heur.)" in col_labels


def test_cnn_heatmap_and_ranks_write_pngs(tmp_path) -> None:
    from docking_pro.viz.publication_plots import (
        generate_cnn_affinity_heatmap,
        generate_cnn_ranks_by_target,
    )

    mat = pd.DataFrame(
        {
            "CA_IX": [6.10, 5.80, 5.20],
            "FXIa": [4.90, 5.50, 6.00],
        },
        index=["warfarin_R", "warfarin_S", "cmpd_a"],
    )
    heat = generate_cnn_affinity_heatmap(mat, tmp_path, "unit")
    ranks = generate_cnn_ranks_by_target(mat, tmp_path, "unit")
    assert heat is not None and heat.is_file()
    assert ranks is not None and ranks.is_file()


def test_cnn_heatmap_includes_rank_within_column_disclaimer(tmp_path) -> None:
    from docking_pro.viz.publication_plots import generate_cnn_affinity_heatmap

    mat = pd.DataFrame({"CA_IX": [6.1, 5.2]}, index=["warfarin_S", "warfarin_R"])
    captured, savefig = _capture_saved_figure()
    with patch.object(Figure, "savefig", savefig):
        generate_cnn_affinity_heatmap(mat, tmp_path, "unit")
    assert captured
    blob = " ".join(t.get_text() for t in captured[0].texts)
    assert "Rank within a column only" in blob


def test_load_cnn_matrix_from_screening_csv(tmp_path, monkeypatch) -> None:
    from docking_pro.viz.publication_plots import load_cnn_matrix

    poses = tmp_path / "results" / "docked_poses" / "CA_IX"
    poses.mkdir(parents=True)
    pd.DataFrame(
        {
            "ligand_name": ["warfarin_S", "warfarin_R"],
            "best_cnn_affinity": [6.1, 5.2],
        }
    ).to_csv(poses / "CA_IX_screening_results.csv", index=False)
    monkeypatch.setattr(
        "docking_pro.viz.publication_plots.rel",
        lambda *parts: tmp_path.joinpath(*parts),
    )
    mat = load_cnn_matrix()
    assert list(mat.columns) == ["CA_IX"]
    assert mat.loc["warfarin_S", "CA_IX"] == pytest.approx(6.1)


def test_plan_publication_figures_marks_cnn_and_plip(monkeypatch) -> None:
    from docking_pro.viz.publication_plots import plan_publication_figures

    mat = pd.DataFrame({"T1": [5.0]}, index=["lig"])
    monkeypatch.setattr(
        "docking_pro.viz.publication_plots.load_cnn_matrix",
        lambda selected=None: mat,
    )
    monkeypatch.setattr(
        "docking_pro.viz.publication_plots.load_docking_results",
        lambda receptors=None: pd.DataFrame({"Ligand": ["lig"], "T1": [-7.0]}),
    )
    monkeypatch.setattr(
        "docking_pro.viz.publication_plots.load_admet_results",
        lambda: pd.DataFrame(),
    )
    monkeypatch.setattr(
        "docking_pro.viz.publication_plots.load_interaction_results",
        lambda: pd.DataFrame(),
    )
    plan = {item["id"]: item for item in plan_publication_figures()}
    assert plan["cnn_heatmap"]["ready"] is True
    assert plan["cnn_ranks"]["ready"] is True
    assert plan["score_heatmap"]["ready"] is True
    assert plan["plip_fingerprint"]["ready"] is False
    assert "PLIP" in str(plan["plip_fingerprint"]["reason"])
    assert plan["admet"]["ready"] is False

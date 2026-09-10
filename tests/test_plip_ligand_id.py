"""Tests for canonical PLIP ligand IDs."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd

from docking_pro.pipeline.analysis import match_plip_rows, run_plip_analysis


def test_match_plip_rows_exact_and_legacy_prefix() -> None:
    plip_df = pd.DataFrame(
        [
            {"Ligand": "aspirin", "Receptor": "HIV_Protease", "Num_Total_Contacts": 2},
            {"Ligand": "aspirin_HIV_Protease", "Receptor": "HIV_Protease", "Num_Total_Contacts": 1},
            {"Ligand": "ibuprofen", "Receptor": "HIV_Protease", "Num_Total_Contacts": 0},
        ]
    )
    exact = match_plip_rows(plip_df, "aspirin", "HIV_Protease")
    assert len(exact) == 1
    assert exact.iloc[0]["Ligand"] == "aspirin"

    legacy = match_plip_rows(plip_df, "aspirin", "OtherTarget")
    assert legacy.empty

    fallback = match_plip_rows(
        plip_df[plip_df["Ligand"] == "aspirin_HIV_Protease"],
        "aspirin",
        "HIV_Protease",
    )
    assert len(fallback) == 1
    assert fallback.iloc[0]["Ligand"] == "aspirin_HIV_Protease"


def test_match_plip_rows_known_suffix_not_bare_prefix() -> None:
    plip_df = pd.DataFrame(
        [
            {"Ligand": "warfarin_S", "Receptor": "T1", "Num_Total_Contacts": 2},
            {"Ligand": "warfarin_extra", "Receptor": "T1", "Num_Total_Contacts": 9},
        ]
    )
    match = match_plip_rows(plip_df, "warfarin", "T1")
    assert len(match) == 1
    assert match.iloc[0]["Ligand"] == "warfarin_S"


@patch("docking_pro.pipeline.analysis._analyze_plip_complex")
def test_run_plip_analysis_uses_ligand_display_name(mock_analyze, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PlipTest")
    monkeypatch.setenv("_DOCKING_PRO_PLIP_WORKER", "1")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    station = tmp_path / "workspaces" / "PlipTest" / "results"
    station.mkdir(parents=True)
    docked = station / "aspirin_HIV_Protease_docked.pdbqt"
    docked.write_text("REMARK test\n", encoding="utf-8")
    receptor = tmp_path / "workspaces" / "PlipTest" / "proteins" / "protonated" / "rec.pdb"
    receptor.parent.mkdir(parents=True)
    receptor.write_text("REMARK receptor\n", encoding="utf-8")

    mock_analyze.return_value = {
        "Num_H_Bonds": 1,
        "H_Bond_Residues": "ASP29(2.8A)",
        "Num_Hydrophobic": 0,
        "Hydrophobic_Residues": "None",
        "Num_Pi_Stacking": 0,
        "Pi_Stacking_Residues": "None",
        "Num_Salt_Bridges": 0,
        "Salt_Bridge_Residues": "None",
        "Num_Halogen": 0,
        "Halogen_Residues": "None",
        "Num_Water_Bridges": 0,
        "Water_Bridge_Residues": "None",
        "Num_Metal": 0,
        "Metal_Residues": "None",
        "Num_Total_Contacts": 1,
        "Interaction_Score": 2.0,
    }

    result = run_plip_analysis(
        str(receptor),
        str(docked),
        target_display_name="HIV_Protease",
        ligand_display_name="aspirin",
    )
    assert result is not None
    assert result["Ligand"] == "aspirin"

    plip_csv = rel("results", "interaction_profile.csv")
    saved = pd.read_csv(plip_csv)
    assert saved.iloc[-1]["Ligand"] == "aspirin"

"""Regression tests for multi-target ligand detail selection (P6-002)."""

from __future__ import annotations

import pandas as pd

from docking_pro.ui.components.ligand_detail import _ligand_target_options, _row_for_ligand_target


def test_ligand_target_options_keeps_duplicate_ids_per_target() -> None:
    df = pd.DataFrame(
        [
            {
                "Ligand_ID": "aspirin",
                "Target": "TargetA",
                "Docking_Score_kcal_mol": -8.0,
                "SMILES": "SMILES_A",
            },
            {
                "Ligand_ID": "aspirin",
                "Target": "TargetB",
                "Docking_Score_kcal_mol": -6.0,
                "SMILES": "SMILES_B",
            },
        ]
    )
    assert _ligand_target_options(df) == [("aspirin", "TargetA"), ("aspirin", "TargetB")]


def test_row_for_ligand_target_selects_matching_target_row() -> None:
    df = pd.DataFrame(
        [
            {
                "Ligand_ID": "aspirin",
                "Target": "TargetA",
                "Docking_Score_kcal_mol": -8.0,
                "Key_Interactions_PLIP": "ASP29",
                "SMILES": "SMILES_A",
            },
            {
                "Ligand_ID": "aspirin",
                "Target": "TargetB",
                "Docking_Score_kcal_mol": -6.0,
                "Key_Interactions_PLIP": "SER160",
                "SMILES": "SMILES_B",
            },
        ]
    )
    row_a = _row_for_ligand_target(df, "aspirin", "TargetA")
    row_b = _row_for_ligand_target(df, "aspirin", "TargetB")
    assert row_a["Docking_Score_kcal_mol"] == -8.0
    assert row_a["Key_Interactions_PLIP"] == "ASP29"
    assert row_a["SMILES"] == "SMILES_A"
    assert row_b["Docking_Score_kcal_mol"] == -6.0
    assert row_b["Key_Interactions_PLIP"] == "SER160"
    assert row_b["SMILES"] == "SMILES_B"

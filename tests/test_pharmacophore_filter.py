"""Tests for pharmacophore H-bond filtering."""

from __future__ import annotations

import pandas as pd

from docking_pro.workflow.pharmacophore_filter import (
    filter_dataframe_by_required_hbonds,
    filter_screening_by_required_hbonds,
    is_valid_residue_token,
    row_passes_hbond_filter,
)


def test_row_passes_hbond_filter() -> None:
    row = pd.Series({"H_Bond_Residues": "ASP217(2.8A), SER220(3.1A)"})
    # PLIP never emits chain IDs, so a chain-qualified token like "A:217" must
    # match by resnum against PLIP's "ASP217"-style cells (P3-004).
    assert row_passes_hbond_filter(row, ["A:217"]) is True
    assert row_passes_hbond_filter(row, ["ASP217"]) is True
    assert row_passes_hbond_filter(row, ["ASP276"]) is False
    assert row_passes_hbond_filter(row, ["B:999"]) is False
    # Multiple required residues are AND (all must match), not OR.
    assert row_passes_hbond_filter(row, ["ASP217", "SER220"]) is True
    assert row_passes_hbond_filter(row, ["ASP217", "ASP276"]) is False


def test_is_valid_residue_token() -> None:
    assert is_valid_residue_token("A:217") is True
    assert is_valid_residue_token("ASP217") is True
    assert is_valid_residue_token("217A") is False
    assert is_valid_residue_token("ASP") is False
    assert is_valid_residue_token("") is False


def test_filter_dataframe_by_required_hbonds() -> None:
    df = pd.DataFrame(
        [
            {"Ligand_ID": "a", "H_Bond_Residues": "ASP217(2.8A)"},
            {"Ligand_ID": "b", "H_Bond_Residues": "None"},
        ]
    )
    filtered = filter_dataframe_by_required_hbonds(df, ["ASP217"])
    assert len(filtered) == 1
    assert filtered.iloc[0]["Ligand_ID"] == "a"


def test_filter_screening_by_required_hbonds() -> None:
    screening = pd.DataFrame(
        [
            {"ligand_name": "lig_a", "best_affinity": -8.0},
            {"ligand_name": "lig_b", "best_affinity": -7.0},
        ]
    )
    plip = pd.DataFrame(
        [
            {"Ligand": "lig_a", "Receptor": "Target1", "H_Bond_Residues": "ASP217(2.8A)"},
            {"Ligand": "lig_b", "Receptor": "Target1", "H_Bond_Residues": "None"},
        ]
    )
    filtered, skipped = filter_screening_by_required_hbonds(
        screening,
        target_name="Target1",
        required_residues=["ASP217"],
        plip_df=plip,
    )
    assert skipped == ["lig_b"]
    assert set(filtered["ligand_name"]) == {"lig_a"}


def test_filter_screening_by_required_hbonds_chain_resnum_token() -> None:
    """A:217-style tokens must match PLIP's ASP217-style output, not drop every ligand."""
    screening = pd.DataFrame(
        [
            {"ligand_name": "lig_a", "best_affinity": -8.0},
            {"ligand_name": "lig_b", "best_affinity": -7.0},
        ]
    )
    plip = pd.DataFrame(
        [
            {"Ligand": "lig_a", "Receptor": "Target1", "H_Bond_Residues": "ASP217(2.8A)"},
            {"Ligand": "lig_b", "Receptor": "Target1", "H_Bond_Residues": "None"},
        ]
    )
    filtered, skipped = filter_screening_by_required_hbonds(
        screening,
        target_name="Target1",
        required_residues=["A:217"],
        plip_df=plip,
    )
    assert skipped == ["lig_b"]
    assert set(filtered["ligand_name"]) == {"lig_a"}

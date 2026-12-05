"""Tests for batch CSV parsing."""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.batch.queue_runner import parse_ligand_csv


def test_parse_valid_csv(tmp_path: Path) -> None:
    csv_path = tmp_path / "good.csv"
    csv_path.write_text(
        "ligand_id,smiles\naspirin,CC(=O)Oc1ccccc1C(=O)O\nethanol,CCO\n",
        encoding="utf-8",
    )
    ligands, errors, warnings = parse_ligand_csv(csv_path)
    assert len(ligands) == 2
    assert "aspirin" in ligands
    assert "ethanol" in ligands
    assert not errors
    assert not warnings


def test_parse_alias_columns(tmp_path: Path) -> None:
    csv_path = tmp_path / "aliases.csv"
    csv_path.write_text("name,smiles\ncompound_a,CCO\n", encoding="utf-8")
    ligands, errors, warnings = parse_ligand_csv(csv_path)
    assert ligands == {"compound_a": "CCO"}
    assert not errors
    assert not warnings


def test_duplicate_ligand_id_is_error(tmp_path: Path) -> None:
    csv_path = tmp_path / "dup_id.csv"
    csv_path.write_text("ligand_id,smiles\na,CCO\na,CCO\n", encoding="utf-8")
    ligands, errors, warnings = parse_ligand_csv(csv_path)
    assert len(ligands) == 1
    assert any("duplicate ligand_id" in err.lower() for err in errors)
    assert not warnings


def test_duplicate_smiles_is_warning(tmp_path: Path) -> None:
    csv_path = tmp_path / "dup_smiles.csv"
    csv_path.write_text("ligand_id,smiles\na,CCO\nb,CCO\n", encoding="utf-8")
    ligands, errors, warnings = parse_ligand_csv(csv_path)
    assert len(ligands) == 2
    assert not errors
    assert len(warnings) == 1
    assert "a" in warnings[0] and "b" in warnings[0]


def test_missing_columns_raises(tmp_path: Path) -> None:
    csv_path = tmp_path / "bad.csv"
    csv_path.write_text("name,formula\na,CCO\n", encoding="utf-8")
    with pytest.raises(ValueError, match="ligand_id,smiles"):
        parse_ligand_csv(csv_path)

"""Tests for PDB validation."""

from pathlib import Path

from docking_pro.validation.pdb_validator import validate_pdb_file


def test_missing_pdb(tmp_path: Path):
    result = validate_pdb_file(tmp_path / "missing.pdb")
    assert not result.ok


def test_empty_pdb(tmp_path: Path):
    path = tmp_path / "empty.pdb"
    path.write_text("", encoding="utf-8")
    result = validate_pdb_file(path)
    assert not result.ok


def test_minimal_valid_pdb(tmp_path: Path):
    path = tmp_path / "mini.pdb"
    path.write_text(
        "\n".join(
            [
                "ATOM      1  N   ALA A   1      11.104   6.134  -6.504  1.00  0.00           N",
                "ATOM      2  CA  ALA A   1      11.639   6.086  -5.143  1.00  0.00           C",
                "END",
            ]
        ),
        encoding="utf-8",
    )
    result = validate_pdb_file(path)
    assert result.ok
    assert result.atom_count == 2

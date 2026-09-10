"""Tests for covalent ligand preparation."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from docking_pro.pipeline.covalent_prep import (
    build_conjugate_sdf,
    meeko_rec_residue,
    parse_covalent_residue_token,
    prepare_covalent_ligand_pdbqt,
    validate_covalent_residue,
)


def test_meeko_rec_residue_includes_chain() -> None:
    assert meeko_rec_residue("B", 797, "CYS") == "B:CYS:797"


def test_parse_covalent_residue_token() -> None:
    chain, resnum = parse_covalent_residue_token("A:797")
    assert chain == "A"
    assert resnum == 797


def test_parse_covalent_residue_token_invalid() -> None:
    with pytest.raises(ValueError, match="Invalid covalent residue"):
        parse_covalent_residue_token("ASP797")


def test_validate_covalent_residue_on_fixture() -> None:
    pdb = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    residue_type = validate_covalent_residue(pdb, "A:1")
    assert residue_type == "ALA"


def test_build_conjugate_sdf(tmp_path) -> None:
    out = tmp_path / "conj.sdf"
    path = build_conjugate_sdf("C=CC(=O)Nc1ccccc1", "acrylamide", out, residue_type="CYS")
    assert path.is_file()
    assert path.read_text(encoding="utf-8").strip()


def test_prepare_covalent_ligand_pdbqt_mock(tmp_path) -> None:
    conjugate = tmp_path / "lig.sdf"
    conjugate.write_text("placeholder", encoding="utf-8")
    receptor = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    output = tmp_path / "lig_covalent.pdbqt"

    def _fake_run(cmd, capture_output, text, env):  # noqa: ANN001
        output.write_text("REMARK mock covalent\n", encoding="utf-8")
        class _Result:
            returncode = 0
            stdout = ""
            stderr = ""

        return _Result()

    with patch("docking_pro.pipeline.covalent_prep.subprocess.run", side_effect=_fake_run):
        result = prepare_covalent_ligand_pdbqt(
            conjugate,
            receptor,
            ":CYS:797",
            "SCC",
            (3, 2),
            output,
        )
    assert result == output

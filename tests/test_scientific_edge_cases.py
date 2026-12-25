"""Scientific edge-case tests for ligand/receptor prep and ensemble scoring."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
from rdkit import Chem

from docking_pro.chemistry.ensemble_tools import collapse_ensemble_screening_results
from docking_pro.pipeline.analysis import _pdbqt_model_to_pdb
from docking_pro.pipeline.ligand_prep import generate_3d_conformers, prepare_ligand_library
from docking_pro.pipeline.protein_prep import clean_protein
from docking_pro.validation.pdb_validator import validate_pdb_file
from docking_pro.workflow.ensemble_io import extract_ensemble_zip


# ---------------------------------------------------------------------------
# 1. Disconnected ligand SMILES (salt / counter-ion)
# ---------------------------------------------------------------------------


def test_disconnected_smiles_uses_largest_organic_fragment() -> None:
    """Salt SMILES should desalt to the largest organic fragment."""
    smiles = "CC(=O)O.[Na]"
    df = prepare_ligand_library({"acetate_sodium": smiles})
    assert not df.empty
    assert df.iloc[0]["Name"] == "acetate_sodium"
    assert "." not in df.iloc[0]["SMILES"]
    mol = df.iloc[0]["Mol"]
    assert len(Chem.GetMolFrags(mol)) == 1


def test_disconnected_smiles_conformer_generation(tmp_path: Path) -> None:
    """3D embedding should succeed or raise a clear ValueError (not an uncaught crash)."""
    df = prepare_ligand_library({"acetate_sodium": "CC(=O)O.[Na]"})
    mol = df.iloc[0]["Mol"]
    try:
        path = generate_3d_conformers(mol, "acetate_sodium", output_dir=tmp_path, num_confs=1)
        assert Path(path).is_file()
    except ValueError as exc:
        assert "conformer" in str(exc).lower() or "embed" in str(exc).lower()


# ---------------------------------------------------------------------------
# 2. Extreme macrocycle / high rotatable-bond count
# ---------------------------------------------------------------------------


def _long_flexible_chain_smiles(n_carbons: int = 30) -> str:
    return "C" * n_carbons


def test_high_rotatable_bond_ligand_reports_complexity() -> None:
    """Very flexible chains should report >20 rotatable bonds in the library table."""
    smiles = _long_flexible_chain_smiles(30)
    df = prepare_ligand_library({"flex_chain": smiles})
    assert not df.empty
    assert int(df.iloc[0]["RotBonds"]) > 20


def test_high_rotatable_bond_conformer_embeds_or_raises_cleanly(tmp_path: Path) -> None:
    """Meeko/Vina prep path should embed or fail with an explicit ValueError."""
    smiles = _long_flexible_chain_smiles(30)
    df = prepare_ligand_library({"flex_chain": smiles})
    mol = df.iloc[0]["Mol"]
    try:
        generate_3d_conformers(mol, "flex_chain", output_dir=tmp_path, num_confs=1)
    except ValueError as exc:
        assert "conformer" in str(exc).lower() or "embed" in str(exc).lower()


# ---------------------------------------------------------------------------
# 3. Empty / malformed PDB
# ---------------------------------------------------------------------------


def test_empty_pdb_rejected_by_validator(tmp_path: Path) -> None:
    path = tmp_path / "empty.pdb"
    path.write_text("", encoding="utf-8")
    result = validate_pdb_file(path)
    assert not result.ok
    assert "empty" in result.message.lower()


def test_malformed_pdb_rejected_by_validator(tmp_path: Path) -> None:
    path = tmp_path / "garbage.pdb"
    path.write_text("NOT A VALID PDB\nHEADER FAKE\n", encoding="utf-8")
    result = validate_pdb_file(path)
    assert not result.ok
    assert "ATOM" in result.message or "parse" in result.message.lower()


def test_clean_protein_raises_on_missing_file(tmp_path: Path) -> None:
    with pytest.raises((FileNotFoundError, OSError)):
        clean_protein(tmp_path / "does_not_exist.pdb")


# ---------------------------------------------------------------------------
# 4. Alternative elements (Se, organometallics) in PDBQT→PDB mapping
# ---------------------------------------------------------------------------


def _write_pdbqt_with_element(path: Path, element: str) -> None:
    """Minimal single-model PDBQT with a custom element column."""
    line = f"ATOM      1  X   LIG A   1       0.000   0.000   0.000  0.00  0.00          {element:>2} 0\n"
    path.write_text(f"MODEL\n{line}ENDMDL\n", encoding="utf-8")


def _write_pdbqt_with_ad_type(path: Path, ad_type: str) -> None:
    """Minimal Vina-style PDBQT using an AutoDock atom type in the type column."""
    line = (
        f"ATOM      1  C   UNL     1       0.000   0.000   0.000  1.00  0.00"
        f"     0.000 {ad_type}\n"
    )
    path.write_text(f"MODEL        1\n{line}ENDMDL\n", encoding="utf-8")


@pytest.mark.parametrize("ad_type", ["A", "C", "OA", "NA", "HD"])
def test_plip_accepts_standard_autodock_atom_types(tmp_path: Path, ad_type: str) -> None:
    """Vina/Meeko PDBQT uses AutoDock types (A=aromatic C) — not literal elements."""
    from docking_pro.pipeline.analysis import _pdbqt_has_unsupported_elements

    pdbqt = tmp_path / "lig_docked.pdbqt"
    _write_pdbqt_with_ad_type(pdbqt, ad_type)
    assert _pdbqt_has_unsupported_elements(pdbqt) == []


@pytest.mark.parametrize("element", ["Se", "Fe"])
def test_plip_skips_unsupported_elements(tmp_path: Path, element: str) -> None:
    """Selenium and organometallic elements should skip PLIP rather than remap to carbon."""
    from docking_pro.pipeline.analysis import _pdbqt_has_unsupported_elements

    pdbqt = tmp_path / "lig_docked.pdbqt"
    _write_pdbqt_with_element(pdbqt, element)
    assert element.upper() in _pdbqt_has_unsupported_elements(pdbqt)


# ---------------------------------------------------------------------------
# 5. Ensemble zip / score collapse with unequal frame dimensions
# ---------------------------------------------------------------------------


def _minimal_pdb(chain_id: str = "A", start_resnum: int = 1) -> str:
    """Two-atom stub with configurable chain/residue numbering."""
    resnum = start_resnum
    return "\n".join(
        [
            f"ATOM      1  N   ALA {chain_id}{resnum:>4}      11.104   6.134  -6.504  1.00  0.00           N",
            f"ATOM      2  CA  ALA {chain_id}{resnum:>4}      11.639   6.086  -5.143  1.00  0.00           C",
            "END",
        ]
    )


def test_ensemble_zip_unequal_residue_numbering_extracts(tmp_path, monkeypatch) -> None:
    """ZIP frames with different residue offsets should both extract successfully."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("frame_a.pdb", _minimal_pdb("A", start_resnum=1))
        archive.writestr("frame_b.pdb", _minimal_pdb("A", start_resnum=50))
    members = extract_ensemble_zip(buffer.getvalue(), "TargetUnequal")
    assert len(members) == 2


def test_ensemble_collapse_handles_unequal_columns_and_missing_ligands() -> None:
    """Score reduction should pick best affinity per ligand despite schema mismatch."""
    df = pd.DataFrame(
        [
            {
                "ligand_name": "lig1",
                "best_affinity": -7.0,
                "ensemble_member": "frame_a",
                "frame_score": 0.9,
            },
            {
                "ligand_name": "lig1",
                "best_affinity": -8.5,
                "ensemble_member": "frame_b",
            },
            {
                "ligand_name": "lig2",
                "best_affinity": -6.0,
                "ensemble_member": "frame_a",
                "frame_score": 0.4,
            },
        ]
    )
    # ``scoring="best"`` is explicit now that the default is ``mean``: this test
    # is about ragged columns and a ligand missing from a frame, not the default.
    collapsed = collapse_ensemble_screening_results(df, scoring="best")
    assert len(collapsed) == 2
    lig1 = collapsed[collapsed["ligand_name"] == "lig1"].iloc[0]
    lig2 = collapsed[collapsed["ligand_name"] == "lig2"].iloc[0]
    assert lig1["best_affinity"] == -8.5
    assert lig2["best_affinity"] == -6.0
    assert lig1["ensemble_member"] == "frame_b"


@patch("docking_pro.pipeline.analysis._analyze_plip_complex")
def test_academic_plip_max_poses_limits_analysis(mock_analyze, monkeypatch, tmp_path) -> None:
    """Academic tier plip_max_poses=1 should analyze exactly one pose."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PlipLimit")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("_DOCKING_PRO_PLIP_WORKER", "1")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel
    from docking_pro.pipeline.analysis import run_plip_analysis

    get_project_root.cache_clear()
    clear_paths_cache()

    mock_analyze.return_value = {
        "Num_H_Bonds": 0,
        "H_Bond_Residues": "None",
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
        "Num_Total_Contacts": 0,
        "Interaction_Score": 0.0,
    }

    models = []
    for idx in range(3):
        models.append(f"MODEL\nATOM      1  C   LIG A   1       0.000   0.000   0.000  0.00  0.00           C 0\nENDMDL\n")
    docked = rel("results", "lig_docked.pdbqt")
    docked.parent.mkdir(parents=True, exist_ok=True)
    docked.write_text("".join(models), encoding="utf-8")
    receptor = rel("proteins", "protonated", "rec.pdb")
    receptor.parent.mkdir(parents=True, exist_ok=True)
    receptor.write_text("ATOM      1  N   ALA A   1      11.104   6.134  -6.504  1.00  0.00           N\nEND\n")

    result = run_plip_analysis(str(receptor), str(docked), max_poses=1)
    assert result is not None
    assert mock_analyze.call_count == 1
    assert result["Poses_Analyzed"] == 1

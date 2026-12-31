"""Ligand preparation: stereoisomer enumeration and the per-ligand prep record."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from rdkit import Chem

from docking_pro.chemistry.enantiomer_tools import (
    collapse_stereoisomer_screening_results,
    count_undefined_chiral_centers,
    expand_ligands_with_stereoisomers,
)
from docking_pro.pipeline.ligand_prep import generate_3d_conformers
from docking_pro.pipeline.orchestrator import _build_ligand_prep_summary
from docking_pro.pipeline.prep_policy import LigandPrepPolicy
from docking_pro.pipeline.run_defaults import DEFAULT_WORKFLOW

RACEMIC = "CC(N)C(=O)O"  # one undefined stereocenter
DEFINED = "C[C@H](N)C(=O)O"  # same molecule, configuration specified
ACHIRAL = "CCO"


# --------------------------------------------------------------------------
# Stereoisomer enumeration
# --------------------------------------------------------------------------


def test_counts_only_undefined_stereocenters() -> None:
    assert count_undefined_chiral_centers(RACEMIC) == 1
    assert count_undefined_chiral_centers(DEFINED) == 0
    assert count_undefined_chiral_centers(ACHIRAL) == 0


def test_expansion_only_touches_undefined_centers() -> None:
    expanded, base_map = expand_ligands_with_stereoisomers(
        {"racemic": RACEMIC, "defined": DEFINED, "achiral": ACHIRAL}
    )
    assert expanded["defined"] == DEFINED
    assert expanded["achiral"] == ACHIRAL
    assert base_map["defined"] == "defined"

    variants = {name: smi for name, smi in expanded.items() if base_map[name] == "racemic"}
    assert len(variants) == 2
    assert set(variants) == {"racemic_R", "racemic_S"}
    assert len({Chem.CanonSmiles(s) for s in variants.values()}) == 2


def test_expansion_respects_max_isomers() -> None:
    # Two undefined centers would give four isomers; cap it at two.
    expanded, base_map = expand_ligands_with_stereoisomers(
        {"two": "CC(N)C(O)C(=O)O"}, max_isomers=2
    )
    assert len([n for n in expanded if base_map[n] == "two"]) == 2


def test_expansion_passes_through_unparseable_smiles() -> None:
    expanded, base_map = expand_ligands_with_stereoisomers({"bad": "not-a-smiles"})
    assert expanded == {"bad": "not-a-smiles"}
    assert base_map == {"bad": "bad"}


def test_collapse_keeps_best_scoring_stereoisomer() -> None:
    df = pd.DataFrame(
        {
            "ligand_name": ["lig_R", "lig_S"],
            "best_affinity": [-7.1, -9.4],
        }
    )
    collapsed = collapse_stereoisomer_screening_results(
        df, {"lig_R": "lig", "lig_S": "lig"}
    )
    assert list(collapsed["ligand_name"]) == ["lig"]
    assert collapsed["best_affinity"].iloc[0] == pytest.approx(-9.4)


def test_stereo_enumeration_is_off_by_default() -> None:
    """It multiplies docking cost, so it must be opt-in."""
    assert DEFAULT_WORKFLOW["stereo_enum"] is False
    assert DEFAULT_WORKFLOW["stereo_only_undefined"] is True
    assert LigandPrepPolicy.from_config(DEFAULT_WORKFLOW, {}).stereoisomers is False


# --------------------------------------------------------------------------
# Embedding record
# --------------------------------------------------------------------------


def test_generate_3d_conformers_fills_embedding_record(tmp_path: Path) -> None:
    record: dict = {}
    mol = Chem.MolFromSmiles("CCO")
    generate_3d_conformers(mol, "ethanol", output_dir=tmp_path, num_confs=5, record=record)

    assert record["embedding"] == "ETKDGv3"
    assert record["forcefield"] == "MMFF94s"
    assert record["conformers_requested"] == 5
    assert record["conformers_embedded"] >= 1
    assert record["mmff_optimized"] is True
    assert isinstance(record["selected_conformer_energy_kcal_mol"], float)


# --------------------------------------------------------------------------
# Manifest block
# --------------------------------------------------------------------------


def test_ligand_prep_summary_resolves_variant_lineage(tmp_path: Path, monkeypatch) -> None:
    """A docked protomer of a stereoisomer must resolve back to the parent."""
    # Pro: ``stereoisomers`` is now the recorded outcome, so the policy only
    # says an expansion happened on a tier that licenses one. This test is
    # about lineage resolution, not licensing.
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    policy = LigandPrepPolicy.from_config({"stereo_enum": True}, {"num_conformers": 7})
    (tmp_path / "lig_R_prot_1.prep_tool").write_text("meeko", encoding="utf-8")

    summary = _build_ligand_prep_summary(
        policy=policy,
        docked_ligands={"lig_R_prot_1": "C[C@@H](N)C(=O)[O-]"},
        parent_smiles={"lig": RACEMIC},
        stereo_base_map={"lig_R": "lig", "lig_S": "lig"},
        tautomer_base_map={},
        embed_records={
            "lig_R_prot_1": {
                "conformers_requested": 7,
                "conformers_embedded": 7,
                "mmff_optimized": True,
                "selected_conformer_energy_kcal_mol": -12.5,
            }
        },
        pdbqt_dir=tmp_path,
        # This fixture runs no protonation step, so the honest outcome is
        # "not requested, nothing skipped". These are required rather than
        # defaulted on purpose: see
        # test_the_outcome_arguments_are_required_not_defaulted.
        protonation_requested=False,
        protonation_skipped=(),
        # TWO structures were offered to the (absent) protonation step --
        # ``lig_R`` and ``lig_S``, per ``stereo_base_map`` above -- of which only
        # ``lig_R_prot_1`` ended up docked. This is a count of what protonation
        # was handed, which is not the compound count (1) and not the docked
        # count (1) either; conflating the three is the defect #162 fixed.
        protonation_n_inputs=2,
    )

    assert summary["policy"]["stereoisomers"] is True
    assert summary["n_library_compounds"] == 1
    assert summary["n_docked_structures"] == 1

    entry = summary["ligands"][0]
    assert entry["name"] == "lig_R_prot_1"
    assert entry["parent"] == "lig"
    assert entry["variant_of"] == ["protomer", "stereoisomer"]
    assert entry["input_smiles"] == RACEMIC
    assert entry["pdbqt_tool"] == "meeko"
    assert entry["conformers_embedded"] == 7
    assert entry["selected_conformer_energy_kcal_mol"] == pytest.approx(-12.5)


def test_ligand_prep_summary_records_unprepared_ligand_honestly(tmp_path: Path) -> None:
    """No embedding record means zero conformers, not a silent default."""
    summary = _build_ligand_prep_summary(
        policy=LigandPrepPolicy(),
        docked_ligands={"lig": ACHIRAL},
        parent_smiles={"lig": ACHIRAL},
        stereo_base_map={},
        tautomer_base_map={},
        embed_records={},
        pdbqt_dir=tmp_path,
        # No protonation step in this fixture either; stated, not defaulted.
        protonation_requested=False,
        protonation_skipped=(),
        protonation_n_inputs=1,
    )
    entry = summary["ligands"][0]
    assert entry["conformers_embedded"] == 0
    assert entry["mmff_optimized"] is False
    assert entry["pdbqt_tool"] == "unknown"
    assert entry["variant_of"] == []

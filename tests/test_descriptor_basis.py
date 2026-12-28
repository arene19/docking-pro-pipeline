"""Which molecule the exported descriptors describe, and whether the row says so.

Every physicochemical descriptor and rule-based filter in ``admet_profile.csv``
was computed on whatever ``orchestrator`` had in ``flat_ligands`` at the time,
which is the output of ``expand_ligands_with_protonation`` -- on by default at
pH 7.4. So for every ionisable compound the exported LogP, HBD, HBA, MW, TPSA,
QED, SA_Score, PAINS_Alert, Lipinski_Pass and Egan_Pass described the ion, while
the captions named only the *estimator* ("RDKit's computed Crippen cLogP, not a
measured logD") and nothing named the molecule.

Measured on ``origin/main`` @ 09837dc for aspirin, parent vs pH-7.4 species:
LogP 1.31 / -0.025 (experimental ~1.2), HBD 1 / 0, MW 180.16 / 179.15,
QED 0.5501 / 0.4722, SA_Score 1.58 / 2.37, and Score_Derived_LipE 5.690 / 7.025
at a -7.0 kcal/mol score -- a shift of exactly the cLogP error.
"""

from __future__ import annotations

import pytest

from docking_pro.export.derived_columns import (
    EFFICIENCY_BASIS_COLUMN,
    LIPE_COLUMN,
    apply_derived_columns,
)
from docking_pro.pipeline.analysis import compute_admet_profile

#: Pinned as literals, not imported, so this module still collects against a
#: tree without the constants -- which is the tree the before/after run needs.
#: ``test_the_basis_constants_are_the_ones_pinned_here`` keeps them honest.
DESCRIPTOR_BASIS_PARENT = "parent compound as supplied"
DESCRIPTOR_BASIS_PREPARED = (
    "prepared species as docked - no parent SMILES was recorded for this run"
)

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
ASPIRIN_ANION = "CC(=O)Oc1ccccc1C(=O)[O-]"

#: What the published rules are defined on, so what the row must report.
PARENT_EXPECTED = {
    "LogP": 1.31,
    "HBD": 1,
    "HBA": 3,
    "MW": 180.16,
    "TPSA": 63.6,
    "QED": 0.5501,
    "SA_Score": 1.58,
}
#: What the same row held before this change.
PREPARED_EXPECTED = {
    "LogP": -0.025,
    "HBD": 0,
    "HBA": 4,
    "MW": 179.15,
    "TPSA": 66.43,
    "QED": 0.4722,
    "SA_Score": 2.37,
}


def _row(docked: dict[str, str], parent: dict[str, str] | None) -> dict:
    frame = compute_admet_profile(docked, parent_smiles=parent)
    assert len(frame) == 1
    return frame.iloc[0].to_dict()


# ---------------------------------------------------------------------------
# The basis itself
# ---------------------------------------------------------------------------


def test_descriptors_come_from_the_parent_the_user_supplied() -> None:
    row = _row({"aspirin": ASPIRIN_ANION}, {"aspirin": ASPIRIN})
    for key, expected in PARENT_EXPECTED.items():
        assert row[key] == pytest.approx(expected), key
        assert row[key] != pytest.approx(PREPARED_EXPECTED[key]), key


def test_the_row_reports_both_molecules_and_names_the_basis() -> None:
    """The docked species is disclosed, not dropped."""
    row = _row({"aspirin": ASPIRIN_ANION}, {"aspirin": ASPIRIN})
    assert row["SMILES"] == ASPIRIN
    assert row["Docked_SMILES"] == ASPIRIN_ANION
    assert row["Descriptor_Basis"] == DESCRIPTOR_BASIS_PARENT


@pytest.mark.parametrize(
    "name",
    ["aspirin_prot_2", "aspirin_iso1", "aspirin_prot_1_taut_2", "aspirin_R"],
)
def test_enumerant_names_resolve_to_their_parent(name: str) -> None:
    """``_prot_N``/``_taut_N``/``_iso N``/``_R`` peel back to the compound.

    Every descriptor here is topological, so the parent is the right molecule
    for a stereoisomer row too: MolWt, Crippen cLogP, the H-bond counts, TPSA,
    QED and the SA score are all stereochemistry-invariant.
    """
    row = _row({name: ASPIRIN_ANION}, {"aspirin": ASPIRIN})
    assert row["Descriptor_Basis"] == DESCRIPTOR_BASIS_PARENT
    assert row["LogP"] == pytest.approx(PARENT_EXPECTED["LogP"])


def test_no_parent_recorded_says_so_rather_than_going_silent() -> None:
    """A run that recorded no parent keeps today's numbers -- and admits it."""
    row = _row({"aspirin": ASPIRIN_ANION}, None)
    assert row["Descriptor_Basis"] == DESCRIPTOR_BASIS_PREPARED
    assert row["LogP"] == pytest.approx(PREPARED_EXPECTED["LogP"])
    assert row["SMILES"] == ASPIRIN_ANION


def test_a_parent_for_another_ligand_is_not_borrowed() -> None:
    row = _row({"aspirin": ASPIRIN_ANION}, {"ibuprofen": "CC(C)Cc1ccc(cc1)C(C)C(=O)O"})
    assert row["Descriptor_Basis"] == DESCRIPTOR_BASIS_PREPARED
    assert row["LogP"] == pytest.approx(PREPARED_EXPECTED["LogP"])


def test_an_unparseable_parent_falls_back_and_relabels() -> None:
    """Never the ion's numbers under a 'parent' label."""
    row = _row({"aspirin": ASPIRIN_ANION}, {"aspirin": "not a molecule"})
    assert row["Descriptor_Basis"] == DESCRIPTOR_BASIS_PREPARED
    assert row["LogP"] == pytest.approx(PREPARED_EXPECTED["LogP"])


def test_a_neutral_compound_is_unchanged_either_way() -> None:
    """The bias is ionisable-versus-neutral, which is why it tilts a ranking."""
    diazepam = "CN1c2ccc(Cl)cc2C(=NCC1=O)c1ccccc1"
    with_parent = _row({"diazepam": diazepam}, {"diazepam": diazepam})
    without = _row({"diazepam": diazepam}, None)
    assert with_parent["LogP"] == without["LogP"] == pytest.approx(3.154)


# ---------------------------------------------------------------------------
# What the ranking column does with it
# ---------------------------------------------------------------------------


def _lipe_record(row: dict) -> dict:
    record = {
        "Docking_Score_kcal_mol": -7.0,
        "Scoring_Engine": "vina",
        "SMILES": row["SMILES"],
        "MW": row["MW"],
        "LogP": row["LogP"],
        "Descriptor_Basis": row["Descriptor_Basis"],
    }
    apply_derived_columns(record)
    return record


def test_lipe_no_longer_carries_the_clogp_error() -> None:
    parent = _lipe_record(_row({"aspirin": ASPIRIN_ANION}, {"aspirin": ASPIRIN}))
    prepared = _lipe_record(_row({"aspirin": ASPIRIN_ANION}, None))
    assert parent[LIPE_COLUMN] == pytest.approx(5.690, abs=1e-3)
    assert prepared[LIPE_COLUMN] == pytest.approx(7.025, abs=1e-3)
    assert prepared[LIPE_COLUMN] - parent[LIPE_COLUMN] == pytest.approx(1.335, abs=1e-3)


def test_efficiency_basis_names_the_parent_molecule() -> None:
    record = _lipe_record(_row({"aspirin": ASPIRIN_ANION}, {"aspirin": ASPIRIN}))
    basis = record[EFFICIENCY_BASIS_COLUMN]
    assert "parent compound as supplied" in basis
    assert "not the pH-7.4 species that was docked" in basis


def test_efficiency_basis_names_the_docked_species_when_that_is_the_basis() -> None:
    record = _lipe_record(_row({"aspirin": ASPIRIN_ANION}, None))
    basis = record[EFFICIENCY_BASIS_COLUMN]
    assert "prepared species as docked" in basis
    assert "no parent SMILES was recorded" in basis


def test_efficiency_basis_reports_an_unrecorded_basis_as_unrecorded() -> None:
    """An ``admet_profile.csv`` written before ``Descriptor_Basis`` existed."""
    record = {
        "Docking_Score_kcal_mol": -7.0,
        "Scoring_Engine": "vina",
        "SMILES": ASPIRIN_ANION,
        "MW": 179.15,
        "LogP": -0.025,
    }
    apply_derived_columns(record)
    basis = record[EFFICIENCY_BASIS_COLUMN]
    assert "is not recorded for this row" in basis
    assert "parent compound as supplied" not in basis


def test_efficiency_basis_stays_quiet_about_a_molecule_with_no_descriptors() -> None:
    """Academic: no MW, no LogP. The column already says that; do not add noise."""
    record = {"Docking_Score_kcal_mol": -7.0, "Scoring_Engine": "vina", "SMILES": ASPIRIN}
    apply_derived_columns(record)
    basis = record[EFFICIENCY_BASIS_COLUMN]
    assert "no MW or LogP on this row" in basis
    assert "is not recorded for this row" not in basis


# ---------------------------------------------------------------------------
# The column and the gate that admitted the compound must agree
# ---------------------------------------------------------------------------


def test_the_sa_column_agrees_with_the_pre_dock_gate() -> None:
    """``filter_ligands_pre_dock`` scores the parent before expansion (P3-012).

    At ``pre_dock_max_sa = 2.0`` the gate admitted aspirin on the parent's 1.58
    while the column recomputed 2.37 on the anion and reported SA_Pass False --
    the same compound, in the same run, said to have both passed and failed one
    filter.
    """
    from docking_pro.workflow.pre_dock_filter import filter_ligands_pre_dock

    kept, skipped = filter_ligands_pre_dock(
        {"aspirin": ASPIRIN}, skip_pains=True, max_sa_score=2.0, skip_sa=False
    )
    assert list(kept) == ["aspirin"] and skipped == []

    row = compute_admet_profile(
        {"aspirin": ASPIRIN_ANION}, max_sa_score=2.0, parent_smiles={"aspirin": ASPIRIN}
    ).iloc[0]
    assert row["SA_Score"] == pytest.approx(1.58)
    assert bool(row["SA_Pass"]) is True


# ---------------------------------------------------------------------------
# The disclosure that travels with the export
# ---------------------------------------------------------------------------


def test_the_basis_constants_are_the_ones_pinned_here() -> None:
    from docking_pro.pipeline import analysis

    assert analysis.DESCRIPTOR_BASIS_PARENT == DESCRIPTOR_BASIS_PARENT
    assert analysis.DESCRIPTOR_BASIS_PREPARED == DESCRIPTOR_BASIS_PREPARED


def test_the_limitations_block_names_the_descriptor_molecule() -> None:
    from docking_pro.export.limitations import limitations_block

    text = " ".join(limitations_block().split())
    assert "computed on the parent compound as supplied" in text
    assert "protonated at pH 7.4 before docking by default" in text


def test_the_ranking_captions_name_the_molecule_not_just_the_estimator() -> None:
    from docking_pro.export.derived_columns import get_derived_column

    lipe = " ".join(get_derived_column(LIPE_COLUMN).caption.split())
    assert "computed on the parent compound as supplied" in lipe
    assert "not on the pH-7.4 species that was docked" in lipe
    basis = " ".join(get_derived_column(EFFICIENCY_BASIS_COLUMN).caption.split())
    assert "the molecule MW and LogP describe" in basis


@pytest.mark.parametrize("missing", [float("nan"), None, "", "  "])
def test_a_missing_basis_never_prints_as_a_value(missing) -> None:
    """``orchestrator`` concatenates a cached admet_profile.csv with new rows, so
    a row written before ``Descriptor_Basis`` existed arrives as pandas NaN --
    and ``str(nan)`` is the truthy string "nan"."""
    record = {
        "Docking_Score_kcal_mol": -7.0,
        "Scoring_Engine": "vina",
        "SMILES": ASPIRIN_ANION,
        "MW": 179.15,
        "LogP": -0.025,
        "Descriptor_Basis": missing,
    }
    apply_derived_columns(record)
    basis = record[EFFICIENCY_BASIS_COLUMN]
    assert "is not recorded for this row" in basis
    assert "nan" not in basis.lower()
    assert "describe None" not in basis


def test_a_concatenated_frame_mixing_old_and_new_rows_labels_each_row() -> None:
    import pandas as pd

    old = pd.DataFrame(
        [{"Name": "legacy", "SMILES": ASPIRIN_ANION, "MW": 179.15, "LogP": -0.025}]
    )
    new = compute_admet_profile(
        {"aspirin": ASPIRIN_ANION}, parent_smiles={"aspirin": ASPIRIN}
    )
    merged = pd.concat([old, new], ignore_index=True)
    notes = []
    for row in merged.to_dict("records"):
        record = dict(row, Docking_Score_kcal_mol=-7.0, Scoring_Engine="vina")
        apply_derived_columns(record)
        notes.append(record[EFFICIENCY_BASIS_COLUMN])
    assert "is not recorded for this row" in notes[0]
    assert "parent compound as supplied" in notes[1]
    assert not any("nan" in note.lower() for note in notes)

"""Methods-paragraph clauses that watched keys the pipeline never writes.

Covalent docking is selected by ``docking_params.docking_mode``; the clause
watched ``covalent_docking`` / ``covalent`` and so never described a covalent
run. ``receptor_protonation`` and ``flex_residues`` are written by nothing, so their
branches are gone. ``pharmacophore_residues`` stays: PR #111 keeps it so a run
configured with it is told no filter was applied.
"""

from __future__ import annotations

from docking_pro.export import methods_export
from docking_pro.export.methods_export import _ligand_prep_clause, _receptor_clause

COVALENT = "covalent docking restraints were applied"


def test_covalent_mode_is_described() -> None:
    text = _ligand_prep_clause({}, {"docking_mode": "covalent"}).lower()
    assert COVALENT in text


def test_covalent_mode_is_case_and_space_tolerant_like_the_pipeline() -> None:
    assert COVALENT in _ligand_prep_clause({}, {"docking_mode": " Covalent "}).lower()


def test_standard_mode_makes_no_covalent_claim() -> None:
    assert COVALENT not in _ligand_prep_clause({}, {"docking_mode": "standard"}).lower()
    assert _ligand_prep_clause({}, {}) == ""


def test_dead_keys_are_no_longer_read() -> None:
    src = open(methods_export.__file__, encoding="utf-8").read()
    for key in ('"receptor_protonation"', '"flex_residues"',
                '"covalent_docking"', 'get("covalent")'):
        assert key not in src, key


def test_receptor_protonation_still_keys_off_physiological_protonation() -> None:
    assert "protonation" in _receptor_clause({}, {"physiological_protonation": True}).lower()
    assert _receptor_clause({}, {}) == ""

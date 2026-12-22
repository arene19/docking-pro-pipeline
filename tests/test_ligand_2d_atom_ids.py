"""09#10: `ligand_2d` must not assume `RemoveHs` strips every hydrogen.

`Chem.RemoveHs` defaults to `removeIsotopes=False` and
`removeDefiningBondStereo=False`, so a deuterium - ordinary in a med-chem series -
survives. The old code built its id list from the heavy atoms of `mol` and then
read it positionally, so one surviving H shifted every id after it and the bond
loop indexed past the end of the list.

The ids matter because the same payload carries `ligand_atoms` for each contact
as indices into `pose.mol`: a shifted id highlights the wrong atom in the
interaction diagram, with no warning.
"""

from __future__ import annotations

import pytest

from docking_pro.viz.pose_interactions import ligand_2d

Chem = pytest.importorskip("rdkit.Chem", reason="RDKit is required for 2D depiction")


def _mol(smiles: str):
    mol = Chem.MolFromSmiles(smiles)
    assert mol is not None, smiles
    return Chem.AddHs(mol)


def _ids_are_consistent(mol, payload: dict) -> None:
    """Every id must name an atom of `mol` whose element matches."""
    for entry in payload["atoms"]:
        atom = mol.GetAtomWithIdx(entry["id"])
        assert atom.GetSymbol() == entry["element"], (
            f"atom id {entry['id']} is a {atom.GetSymbol()} in mol "
            f"but reported as {entry['element']}"
        )
    known = {entry["id"] for entry in payload["atoms"]}
    for bond in payload["bonds"]:
        assert bond["a"] in known and bond["b"] in known


def test_deuterium_does_not_raise_and_does_not_shift_ids() -> None:
    """A deuterium survives RemoveHs; the bond loop used to raise IndexError."""
    mol = _mol("[2H]c1ccccc1")
    payload = ligand_2d(mol)
    _ids_are_consistent(mol, payload)


def test_deuterium_keeps_its_own_real_index() -> None:
    mol = _mol("[2H]c1ccccc1")
    payload = ligand_2d(mol)

    deuteriums = [a.GetIdx() for a in mol.GetAtoms() if a.GetIsotope() == 2]
    assert deuteriums, "fixture lost its deuterium"
    reported = {entry["id"] for entry in payload["atoms"]}
    assert set(deuteriums) <= reported, "the surviving deuterium lost its real index"


@pytest.mark.parametrize(
    "smiles",
    [
        "CCO",  # nothing survives: the ordinary case
        "c1ccccc1",
        "[2H]c1ccccc1",  # isotope survives
        "[2H]C([2H])([2H])c1ccccc1O",  # a CD3, as in a deuterated analogue
        "CC(=O)Nc1ccc(O)cc1",
        "O=C(O)[C@@H](N)Cc1c[nH]c2ccccc12",
    ],
)
def test_every_reported_id_names_the_atom_it_claims(smiles: str) -> None:
    mol = _mol(smiles)
    payload = ligand_2d(mol)
    _ids_are_consistent(mol, payload)
    assert payload["atoms"], smiles
    assert payload["bonds"], smiles


def test_plain_molecule_still_reports_heavy_atoms_only() -> None:
    """The ordinary path is unchanged: no hydrogens in the depiction."""
    mol = _mol("CCO")
    payload = ligand_2d(mol)

    assert [entry["element"] for entry in payload["atoms"]] == ["C", "C", "O"]
    assert [entry["id"] for entry in payload["atoms"]] == [0, 1, 2]


def test_ids_are_unique() -> None:
    mol = _mol("[2H]C([2H])([2H])c1ccccc1O")
    payload = ligand_2d(mol)
    ids = [entry["id"] for entry in payload["atoms"]]
    assert len(ids) == len(set(ids))

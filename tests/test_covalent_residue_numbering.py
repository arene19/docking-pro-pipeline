"""The reactive residue the lab picked must be found in the PREPARED receptor (tier test 2.09).

The lab picks the residue on the structure it downloaded (``proteins/raw/<code>.pdb``) and the
dry run validates the token there. Docking runs against ``proteins/protonated/<target>.pdb``,
which PDBFixer writes through ``PDBFile.writeFile`` without ``keepIds``: residues come out
numbered 1..N, the crystal numbering and its gaps are gone. On 6WV3 the lab's ``A:277`` (CYS)
is ``A:272`` after preparation and ``A:277`` there is an ALA, so Meeko prep refused
("Warhead 'acrylamide' targets ('CYS',), not 'ALA'") and the whole target failed with
"Covalent docking requires prepared conjugate PDBQT paths".
"""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.pipeline.covalent_prep import resolve_covalent_residue_token

# (resname, resnum) down one chain. The gaps are what the renumbering swallows, and the chain
# is long enough that the picked number still EXISTS after renumbering, holding another
# residue -- which is the shape of the defect on 6WV3 (A:277 is CYS before, ALA after).
AUTHOR_CHAIN = [
    ("LYS", 3), ("GLY", 4), ("ALA", 5), ("CYS", 8), ("ALA", 9),
    ("CYS", 12), ("SER", 13), ("GLY", 14), ("ALA", 15), ("LEU", 16),
]


def _atom(serial: int, name: str, resname: str, chain: str, resnum: int, xyz, element="C") -> str:
    """One ATOM record in the fixed PDB columns (resName 18-20, chainID 22, resSeq 23-26)."""
    x, y, z = xyz
    record = (
        f"ATOM  {serial:>5d} {name:<4s} {resname:>3s} {chain}{resnum:>4d}    "
        f"{x:>8.3f}{y:>8.3f}{z:>8.3f}  1.00  0.00          {element:>2s}"
    )
    assert record[17:20].strip() == resname and record[21] == chain, record  # columns, not luck
    assert record[22:26].strip() == str(resnum), record
    return record + "\n"


def _write_pdb(path: Path, residues, *, spacing: float = 3.8, shift=(0.0, 0.0, 0.0)) -> Path:
    """One CA (plus a CB) per residue, laid out along x so each has its own place."""
    lines = []
    serial = 1
    for index, (resname, resnum) in enumerate(residues):
        base = (index * spacing + shift[0], shift[1], shift[2])
        lines.append(_atom(serial, "CA", resname, "A", resnum, base))
        serial += 1
        lines.append(_atom(serial, "CB", resname, "A", resnum, (base[0], base[1] + 1.5, base[2])))
        serial += 1
    lines.append("TER\nEND\n")
    path.write_text("".join(lines), encoding="utf-8")
    return path


@pytest.fixture
def receptors(tmp_path):
    author = _write_pdb(tmp_path / "raw.pdb", AUTHOR_CHAIN)
    # What preparation writes: same residues, same coordinates, numbered 1..N.
    prepared = _write_pdb(
        tmp_path / "protonated.pdb",
        [(name, i + 1) for i, (name, _num) in enumerate(AUTHOR_CHAIN)],
    )
    return author, prepared


def test_the_fixture_reproduces_the_defect(receptors) -> None:
    """Guard the tests below: without the renumbering there would be nothing to resolve."""
    from docking_pro.pipeline.covalent_prep import detect_residue_type

    author, prepared = receptors
    assert detect_residue_type(author, "A", 8) == "CYS"
    # The number still exists after renumbering and holds someone else, as on 6WV3.
    assert detect_residue_type(prepared, "A", 8) == "GLY"


def test_the_picked_residue_is_found_in_the_prepared_receptor(receptors) -> None:
    author, prepared = receptors
    token, residue_type = resolve_covalent_residue_token(
        "A:8", receptor_pdb=prepared, author_pdb=author, expected_type="CYS"
    )
    assert (token, residue_type) == ("A:4", "CYS")  # 4th residue of the chain


def test_the_second_cysteine_maps_to_its_own_place_not_the_first(receptors) -> None:
    """A mutation that changed only the ORDER would still have to fail this."""
    author, prepared = receptors
    assert resolve_covalent_residue_token("A:12", receptor_pdb=prepared, author_pdb=author) == (
        "A:6",
        "CYS",
    )


def test_a_prepared_receptor_that_kept_the_numbering_is_left_alone(tmp_path) -> None:
    author = _write_pdb(tmp_path / "raw.pdb", AUTHOR_CHAIN)
    prepared = _write_pdb(tmp_path / "protonated.pdb", AUTHOR_CHAIN)
    assert resolve_covalent_residue_token("A:8", receptor_pdb=prepared, author_pdb=author) == (
        "A:8",
        "CYS",
    )


def test_without_an_author_file_it_behaves_as_before(receptors) -> None:
    """The old single-file validation, for callers that have only the prepared receptor."""
    _author, prepared = receptors
    assert resolve_covalent_residue_token("A:4", receptor_pdb=prepared) == ("A:4", "CYS")
    with pytest.raises(ValueError, match="is CYS, expected ALA"):
        resolve_covalent_residue_token("A:4", receptor_pdb=prepared, expected_type="ALA")


def test_the_saved_residue_type_is_checked_against_the_file_the_lab_sees(receptors) -> None:
    author, prepared = receptors
    with pytest.raises(ValueError, match="is CYS, expected SER"):
        resolve_covalent_residue_token(
            "A:8", receptor_pdb=prepared, author_pdb=author, expected_type="SER"
        )


def test_it_refuses_rather_than_tether_to_a_residue_somewhere_else(tmp_path) -> None:
    author = _write_pdb(tmp_path / "raw.pdb", AUTHOR_CHAIN)
    # A prepared file whose residues sit 20 A away: same names, not the same residues.
    prepared = _write_pdb(
        tmp_path / "protonated.pdb",
        [(name, i + 1) for i, (name, _n) in enumerate(AUTHOR_CHAIN)],
        shift=(20.0, 0.0, 0.0),
    )
    with pytest.raises(ValueError) as excinfo:
        resolve_covalent_residue_token("A:8", receptor_pdb=prepared, author_pdb=author)
    message = str(excinfo.value)
    assert "A:8" in message and "CYS" in message
    assert "away" in message and "Setup screen" in message


def test_it_refuses_when_the_prepared_receptor_has_no_such_residue_type(tmp_path) -> None:
    author = _write_pdb(tmp_path / "raw.pdb", AUTHOR_CHAIN)
    prepared = _write_pdb(tmp_path / "protonated.pdb", [("ALA", i + 1) for i in range(len(AUTHOR_CHAIN))])
    with pytest.raises(ValueError, match="no CYS at all"):
        resolve_covalent_residue_token("A:8", receptor_pdb=prepared, author_pdb=author)


def test_a_missing_author_file_falls_back_to_the_prepared_receptor(receptors) -> None:
    _author, prepared = receptors
    token, residue_type = resolve_covalent_residue_token(
        "A:4", receptor_pdb=prepared, author_pdb=prepared.parent / "not-here.pdb"
    )
    assert (token, residue_type) == ("A:4", "CYS")

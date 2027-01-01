"""The pose-validity reader and Meeko's macrocycle ring-closure atoms.

Meeko keeps a macrocycle flexible by cutting one ring bond and adding glue at the cut: the
two atoms at the cut are typed ``CG0`` (a REAL carbon of the ligand) and each gets a partner
typed ``G0`` (a DUMMY: it is not an atom of the molecule and sits 0.001-0.039 A from the
``CG0`` it belongs with).  ``pose_mol_from_pdbqt`` used to turn every atom type RDKit does not
know into a carbon, which is right for ``CG0`` and wrong for ``G0``: the dummies became
phantom carbons, the pose no longer matched the ligand's SMILES, and a sound pose was
reported unreadable (2XYS, 3GNW) or, when it did match, as having bad bond angles (2IWX).

The committed inputs are the held-out docked poses PR #338 diagnosed
(``docs/validation/2026-12-31-heldout-rmsd-blank-cause/inputs/``); the SMILES are the ones
the benchmark stored.  No PoseBusters is needed: every assertion here holds for both checkers.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import pytest

from docking_pro.pipeline.rmsd_verdict import GLUE_ATOM_TYPE_PATTERN
from docking_pro.pipeline.pose_validity import (
    check_pose_from_pdbqt,
    pose_mol_from_pdbqt,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
INPUTS = REPO_ROOT / "docs" / "validation" / "2026-12-31-heldout-rmsd-blank-cause" / "inputs"
ARM = REPO_ROOT / "docs" / "validation" / "2026-12-30-heldout-58" / "heldout58-arm.json"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "pose_validity"

#: Complexes whose every docked mode carries 2 x CG0 + 2 x G0 and whose ring IS closed in the
#: pose, so the only thing between them and a readable pose was the phantom carbons.
CLOSED = {"2XYS": 4, "3GNW": 9, "2IWX": 9}
PROBE_SMILES = "c1ccc(cc1)C(=O)N[C@@H](C)CCCCOc1ccccc1"


@lru_cache(maxsize=None)
def _smiles(pdb_id: str) -> str:
    runs = json.loads(ARM.read_text(encoding="utf-8"))["runs"]
    return next(r["native_smiles"] for r in runs if r["pdb_id"] == pdb_id)


def _pose(pdb_id: str) -> Path:
    return INPUTS / f"{pdb_id}_docked.pdbqt"


def _types(path: Path) -> list[str]:
    return [
        line.split()[-1]
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith(("ATOM", "HETATM"))
    ]


def _heavy_atoms(smiles: str) -> int:
    from rdkit import Chem

    return Chem.MolFromSmiles(smiles).GetNumHeavyAtoms()


# ---------------------------------------------------------------------------
# The committed held-out poses
# ---------------------------------------------------------------------------


def test_the_inputs_really_carry_two_dummies_and_two_real_glue_carbons_per_mode() -> None:
    """Precondition: without it the tests below say nothing about glue."""
    for pdb_id, modes in CLOSED.items():
        types = _types(_pose(pdb_id))
        assert types.count("G0") == 2 * modes, pdb_id
        assert types.count("CG0") == 2 * modes, pdb_id


@pytest.mark.parametrize("pdb_id", sorted(CLOSED))
def test_a_glue_pose_is_read_as_the_ligand_and_nothing_else(pdb_id: str) -> None:
    """Every mode has exactly the ligand's heavy atoms: the dummies are not read as carbons."""
    expected = _heavy_atoms(_smiles(pdb_id))
    for mode in range(CLOSED[pdb_id]):
        mol, reason = pose_mol_from_pdbqt(_pose(pdb_id), _smiles(pdb_id), model_index=mode)
        assert mol is not None, f"{pdb_id} mode {mode + 1}: {reason}"
        assert mol.GetNumHeavyAtoms() == expected, f"{pdb_id} mode {mode + 1}"


@pytest.mark.parametrize("pdb_id", ["2XYS", "3GNW"])
def test_a_sound_glue_pose_is_no_longer_marked_unreadable(pdb_id: str) -> None:
    for mode in range(CLOSED[pdb_id]):
        result = check_pose_from_pdbqt(
            _pose(pdb_id),
            reference_smiles=_smiles(pdb_id),
            model_index=mode,
            compute_strain=False,
        )
        assert result.checks.get("pose_parsed") is True, (
            f"{pdb_id} mode {mode + 1}: {result.notes}"
        )


def test_a_glue_pose_that_parses_is_not_failed_for_bond_angles() -> None:
    """2IWX parsed before (the phantoms happened to fit) but carried 2 impossible angles."""
    for mode in range(CLOSED["2IWX"]):
        result = check_pose_from_pdbqt(
            _pose("2IWX"),
            reference_smiles=_smiles("2IWX"),
            model_index=mode,
            compute_strain=False,
        )
        assert result.checks.get("pose_parsed") is True, f"mode {mode + 1}: {result.notes}"
        assert "bond_angles" not in result.failures, f"mode {mode + 1}: {result.notes}"


def test_an_open_ring_is_still_reported_unreadable() -> None:
    """3SU3 has a SECOND cause the glue fix must not paper over.

    Its prepared ligand is a closed ring but all 9 docked poses are open (the two CG0 carbons
    are 18.7-20.8 A apart), so the pose has one bond fewer than the ligand.  That failure is
    TRUE, and dropping the dummies must leave it standing.
    """
    for mode in range(9):
        mol, reason = pose_mol_from_pdbqt(_pose("3SU3"), _smiles("3SU3"), model_index=mode)
        assert mol is None, f"3SU3 mode {mode + 1} read: an open ring must not match"
        assert reason.startswith("pose atoms do not match the docked ligand's SMILES"), reason


# ---------------------------------------------------------------------------
# A synthetic pose: one change at a time, against the same pose without it
# ---------------------------------------------------------------------------


def _line(serial: int, name: str, xyz: tuple[float, float, float], atom_type: str) -> str:
    x, y, z = xyz
    return (
        f"ATOM  {serial:5d} {name:<4} UNL A   1    {x:8.3f}{y:8.3f}{z:8.3f}"
        f"{1.0:6.2f}{0.0:6.2f}    {0.0:6.3f} {atom_type:<2}"
    )


def _valid_pose_lines() -> list[str]:
    return (FIXTURES / "valid_pose.pdbqt").read_text(encoding="utf-8").splitlines()


def _first_atom_xyz(lines: list[str]) -> tuple[float, float, float]:
    first = next(line for line in lines if line.startswith("ATOM"))
    return float(first[30:38]), float(first[38:46]), float(first[46:54])


def _write(tmp_path: Path, lines: list[str], name: str = "pose.pdbqt") -> Path:
    path = tmp_path / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _verdict(path: Path) -> dict:
    return check_pose_from_pdbqt(
        path, reference_smiles=PROBE_SMILES, compute_strain=False
    ).as_dict()


def test_the_control_pose_reads(tmp_path: Path) -> None:
    """If the unmodified fixture did not read, none of the comparisons below would mean anything."""
    assert _verdict(_write(tmp_path, _valid_pose_lines()))["checks"]["pose_parsed"] is True


@pytest.mark.parametrize("dummy_type", ["G0", "G1", "G9"])
def test_a_dummy_does_not_change_the_verdict(tmp_path: Path, dummy_type: str) -> None:
    lines = _valid_pose_lines()
    x, y, z = _first_atom_xyz(lines)
    at = next(i for i, line in enumerate(lines) if line.startswith("ATOM")) + 1
    glued = lines[:at] + [_line(99, "G", (x + 0.02, y, z), dummy_type)] + lines[at:]
    assert _verdict(_write(tmp_path, glued, "glued.pdbqt")) == _verdict(
        _write(tmp_path, lines)
    )


@pytest.mark.parametrize("real_type", ["CG0", "CG3"])
def test_a_real_glue_carbon_is_still_a_carbon(tmp_path: Path, real_type: str) -> None:
    """``CG0`` is an atom of the ligand: dropping it would leave the pose one atom short."""
    lines = _valid_pose_lines()
    retyped = list(lines)
    at = next(i for i, line in enumerate(lines) if line.startswith("ATOM"))
    assert lines[at].rstrip().endswith(" A"), "fixture changed: atom 1 is no longer aromatic"
    retyped[at] = lines[at].rstrip()[:-1] + real_type
    assert retyped[at].split()[-1] == real_type
    assert _verdict(_write(tmp_path, retyped, "retyped.pdbqt")) == _verdict(
        _write(tmp_path, lines)
    )


def test_only_the_dummy_half_of_the_glue_types_is_dropped() -> None:
    """Ties this reader to ``rmsd_verdict``'s idea of which types are glue, one way."""
    from docking_pro.pipeline import pose_validity

    dummy = pose_validity._GLUE_DUMMY_TYPE
    for digit in "0123456789":
        assert GLUE_ATOM_TYPE_PATTERN.match(f"G{digit}") and dummy.match(f"G{digit}")
        assert GLUE_ATOM_TYPE_PATTERN.match(f"CG{digit}") and not dummy.match(f"CG{digit}")
    for not_glue in ("C", "A", "N", "NA", "OA", "HD", "Cl", "GG0", "G10", "G", "GA", "CG"):
        assert not dummy.match(not_glue), not_glue


def test_a_pose_with_no_glue_gets_no_rewritten_copy(tmp_path: Path) -> None:
    """A glue-free pose goes to the converter as it always did: no extra file, same path."""
    work = tmp_path / "work"
    mol, reason = pose_mol_from_pdbqt(
        FIXTURES / "valid_pose.pdbqt", PROBE_SMILES, workdir=work
    )
    assert mol is not None, reason
    assert sorted(p.name for p in work.iterdir()) == ["valid_pose_model0.pdb"]


@pytest.mark.parametrize(
    "error", [PermissionError("denied"), UnicodeDecodeError("utf-8", b"\xe9", 0, 1, "bad byte")]
)
def test_a_pose_the_glue_scan_cannot_read_is_left_to_the_converter(monkeypatch, error) -> None:
    """The scan is an addition in front of the converter, so it must not add a way to fail.

    Only the scan's own ``open`` is refused here; the converter's still works, so the pose is
    read exactly as it was before the scan existed.
    """
    from docking_pro.pipeline import pose_validity

    def refuse(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(pose_validity, "open", refuse, raising=False)
    mol, reason = pose_mol_from_pdbqt(FIXTURES / "valid_pose.pdbqt", PROBE_SMILES)
    assert mol is not None, reason


def test_the_glue_fix_does_not_touch_the_rmsd_metric() -> None:
    """The published 34/58 was measured with this exact function; its source must not move.

    ``57aaeae3016f`` is the hash the held-out arm recorded (``heldout58-arm.json``) and
    PR #338's ``reproduce.py`` checks.  This passes before the fix and must after it.
    """
    from docking_pro.validation.pose_levers import rmsd_metric_identity

    assert rmsd_metric_identity()["source_sha256_12"] == "57aaeae3016f"

"""Pose-validity checks, tested with poses that are actually bad.

A validity suite that only feeds it good poses proves nothing: every check
would pass if the implementation were ``return True``.  So the fixtures in
``tests/fixtures/pose_validity/`` are hand-constructed invalid poses, one per
check, and each test asserts both that the pose is rejected *and* that
``Pose_Validity_Failures`` names the right check — a checker that rejects
everything is no more useful than one that accepts everything.

``tests/fixtures/pose_validity/build_fixtures.py`` records how each one was
constructed and why the perturbation touches only the check it is aimed at.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import pytest

from docking_pro.export.derived_columns import (
    DERIVED_COLUMNS_BY_NAME,
    apply_derived_columns,
)
from docking_pro.pipeline.pose_validity import (
    CHECK_LABELS,
    CHECK_NAMES,
    GRID_BOX_TOLERANCE_ANGSTROM,
    POSE_INVALID_EXPLANATION,
    POSE_INVALID_FIGURE_GLYPH,
    POSE_INVALID_MARKER,
    POSE_STRAIN_COLUMN,
    POSE_VALID_COLUMN,
    POSE_VALIDITY_CHECKS_COLUMN,
    POSE_VALIDITY_FAILURES_COLUMN,
    PoseValidity,
    annotate_screening_frame,
    atoms_outside_box,
    check_pose_from_pdbqt,
    decode_checks,
    encode_checks,
    failures_by_ligand,
    figure_caption_line,
    flexible_residue_atoms,
    load_receptor_atoms,
    merge_flexible_side_chains,
    posebusters_available,
    pose_marker_lines,
    pose_mol_from_pdbqt,
    receptor_clash_contacts,
    summarize_frame,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "pose_validity"

#: The molecule every geometry fixture is built from.
PROBE_SMILES = "c1ccc(cc1)C(=O)N[C@@H](C)CCCCOc1ccccc1"

#: Huperzine A, as the 1GPK deposit's coordinates actually are.
#:
#: Note the stereo descriptors: this is the MIRROR IMAGE of the RCSB
#: chemical-component descriptor for HUP. That is not a typo and not a fudge to
#: make a test pass — the deposited 1GPK coordinates really are the enantiomer
#: of the component definition (deposit: InChI .../t10-,15+/m1/s1; component:
#: .../m0/s1), which Open Babel perceives the same way from the same file. The
#: stereochemistry check found it on the first real structure it was pointed
#: at, and ``test_crystal_pose_against_the_component_descriptor_flags_only_stereo``
#: below pins that down. A real run docks the ligand it was given, so the
#: reference here is the one that matches the coordinates.
HUP_SMILES = r"C/C=C/1\[C@H]2CC3=C([C@@]1(CC(=C2)C)N)C=CC(=O)N3"

#: The CCD descriptor, kept for the test that it disagrees with the deposit.
HUP_SMILES_COMPONENT_DICTIONARY = r"C/C=C/1\[C@@H]2CC3=C([C@]1(CC(=C2)C)N)C=CC(=O)N3"

#: A box centred on the origin, which is where the geometry fixtures sit.
ORIGIN_BOX_CENTER = (0.0, 0.0, 0.0)
ORIGIN_BOX_SIZE = (20.0, 20.0, 20.0)

pytestmark = pytest.mark.skipif(
    not posebusters_available(),
    reason="PoseBusters is not installed in this environment (it is in the app image)",
)


def _check(fixture: str, **kwargs):
    """Run the checker over a fixture, with the probe defaults filled in."""
    kwargs.setdefault("reference_smiles", PROBE_SMILES)
    kwargs.setdefault("receptor_path", FIXTURES / "clash_receptor.pdb")
    kwargs.setdefault("box_center", ORIGIN_BOX_CENTER)
    kwargs.setdefault("box_size", ORIGIN_BOX_SIZE)
    return check_pose_from_pdbqt(FIXTURES / fixture, **kwargs)


def _failures_column(result: PoseValidity) -> str:
    """What ``Pose_Validity_Failures`` would hold for this result."""
    record = {POSE_VALIDITY_CHECKS_COLUMN: encode_checks(result.checks)}
    apply_derived_columns(record)
    return str(record[POSE_VALIDITY_FAILURES_COLUMN])


# ---------------------------------------------------------------------------
# The control: a clean pose must pass, or nothing below means anything.
# ---------------------------------------------------------------------------


def test_a_clean_conformer_passes_every_check() -> None:
    result = _check("valid_pose.pdbqt")
    assert result.valid is True, f"{result.failures} / {result.notes}"
    assert result.failures == ()
    assert result.skipped == ()
    assert result.checker == "posebusters"
    assert _failures_column(result) == ""


# ---------------------------------------------------------------------------
# One invalid fixture per check. Each asserts the failure AND its name.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fixture", "expected_check", "kwargs"),
    [
        ("invalid_self_clash.pdbqt", "internal_clash", {}),
        ("invalid_broken_bond.pdbqt", "bond_lengths", {}),
        ("invalid_nonplanar_aromatic.pdbqt", "aromatic_ring_flatness", {}),
        ("invalid_inverted_stereocentre.pdbqt", "stereochemistry", {}),
        ("invalid_receptor_overlap.pdbqt", "receptor_clash", {}),
        ("invalid_outside_grid_box.pdbqt", "inside_grid_box", {}),
    ],
    ids=[
        "self-clashing conformer",
        "broken bond length",
        "non-planar aromatic ring",
        "inverted stereocentre",
        "ligand overlapping the receptor",
        "ligand outside the grid box",
    ],
)
def test_each_invalid_pose_is_caught_and_named(
    fixture: str, expected_check: str, kwargs: dict
) -> None:
    """The pose is rejected, and the right check is the one that failed.

    ``failures == (expected,)`` rather than ``expected in failures``: each
    fixture is constructed to break exactly one thing, so a second failure
    would mean the perturbation leaked (or that a check is over-eager), and
    both are worth failing the suite over.
    """
    result = _check(fixture, **kwargs)
    assert result.valid is False, f"expected {fixture} to be rejected; notes={result.notes}"
    assert result.failures == (expected_check,), (
        f"{fixture}: expected only {expected_check!r} to fail, got {result.failures}. "
        f"notes={result.notes}"
    )
    assert CHECK_LABELS[expected_check] in _failures_column(result)


def test_an_unreadable_pose_fails_rather_than_passes() -> None:
    """A pose file that is not there is a failure, not an absence of one."""
    result = check_pose_from_pdbqt(
        FIXTURES / "does_not_exist.pdbqt", reference_smiles=PROBE_SMILES
    )
    assert result.valid is False
    assert result.failures == ("pose_parsed",)


def test_a_pose_with_no_reference_smiles_is_unchecked_not_invalid() -> None:
    """No SMILES means nothing could be checked — which is not a failure.

    The distinction matters more than it looks: marking every pose of a ligand
    whose SMILES the run did not record as "physically implausible" would put a
    red banner on correct poses, and a user who saw that once would learn to
    ignore the banner.
    """
    result = check_pose_from_pdbqt(FIXTURES / "valid_pose.pdbqt", reference_smiles=None)
    assert result.valid is None
    assert result.failures == ()
    record = {POSE_VALIDITY_CHECKS_COLUMN: encode_checks(result.checks)}
    apply_derived_columns(record)
    assert record[POSE_VALID_COLUMN] is None, "unchecked must be blank, never False or True"


# ---------------------------------------------------------------------------
# A real crystal pose. A checker that rejects these is broken.
# ---------------------------------------------------------------------------


def _crystal_box() -> tuple[tuple[float, ...], tuple[float, ...]]:
    lines = (FIXTURES / "1gpk_grid_box.txt").read_text(encoding="utf-8").splitlines()
    center = tuple(float(v) for v in lines[0].split()[1:4])
    size = tuple(float(v) for v in lines[1].split()[1:4])
    return center, size


def test_a_real_crystal_pose_passes_every_check() -> None:
    """1GPK's deposited huperzine A, in 1GPK's own pocket, passes.

    1GPK is one of the 20 complexes in the shipped redocking benchmark set
    (``casf2013_core_subset20.json``), the pose is the crystallographic
    conformer as deposited, and the receptor is that entry's real pocket. If a
    physical-validity checker rejects a crystal structure, the checker is
    wrong — so this is the test that keeps the thresholds honest.
    """
    center, size = _crystal_box()
    result = check_pose_from_pdbqt(
        FIXTURES / "1gpk_crystal_pose.pdbqt",
        reference_smiles=HUP_SMILES,
        receptor_path=FIXTURES / "1gpk_pocket.pdb",
        box_center=center,
        box_size=size,
    )
    assert result.valid is True, f"{result.failures} / {result.notes}"
    assert result.skipped == ()


def test_crystal_pose_against_the_component_descriptor_flags_only_stereo() -> None:
    """The same deposited pose, checked against the RCSB component SMILES.

    Everything geometric still passes — it is the same coordinates — and only
    ``stereochemistry`` fails, because 1GPK's deposited HUP really is the
    enantiomer of the HUP chemical-component definition. This is the
    stereochemistry check working on a real structure rather than on a
    synthetic epimer, and it is a standing reminder that taking a ligand's
    SMILES from the component dictionary rather than from the deposited
    coordinates can mean docking the wrong enantiomer.
    """
    center, size = _crystal_box()
    result = check_pose_from_pdbqt(
        FIXTURES / "1gpk_crystal_pose.pdbqt",
        reference_smiles=HUP_SMILES_COMPONENT_DICTIONARY,
        receptor_path=FIXTURES / "1gpk_pocket.pdb",
        box_center=center,
        box_size=size,
    )
    assert result.failures == ("stereochemistry",), result.notes


# ---------------------------------------------------------------------------
# Metal awareness. Without it, correct metalloprotein poses are rejected.
# ---------------------------------------------------------------------------


def test_metal_coordination_is_not_a_clash() -> None:
    """A carboxylate oxygen 2.05 A from a zinc is chemistry, not an overlap.

    And the naive comparison is run in the same test, on the same pose, so the
    assertion is not merely "it passes" but "it passes *because* of the metal
    exemption": 2.05 A is well inside 0.75 x (1.39 + 1.52) = 2.18 A, so a
    clash check that did not know about metals would reject it.
    """
    aware = check_pose_from_pdbqt(
        FIXTURES / "metal_coordinating_pose.pdbqt",
        reference_smiles="CC(=O)[O-]",
        receptor_path=FIXTURES / "zinc_receptor.pdb",
        metal_aware=True,
    )
    naive = check_pose_from_pdbqt(
        FIXTURES / "metal_coordinating_pose.pdbqt",
        reference_smiles="CC(=O)[O-]",
        receptor_path=FIXTURES / "zinc_receptor.pdb",
        metal_aware=False,
    )
    assert aware.checks["receptor_clash"] is True, aware.notes
    assert naive.checks["receptor_clash"] is False, (
        "the fixture must be inside the naive clash limit, or the metal-aware "
        "pass proves nothing"
    )
    assert any("coordination" in note for note in aware.notes)


def test_a_metal_at_an_impossible_distance_is_still_a_clash() -> None:
    """The exemption has a floor: a ligand atom inside a metal is an overlap.

    Built directly rather than from a fixture, because the point is the
    boundary, not a pose: nothing in a real structure sits 1.0 A from a zinc.
    """
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles("CC(=O)[O-]"))
    AllChem.EmbedMolecule(mol, randomSeed=11)
    mol = Chem.RemoveHs(mol)
    conformer = mol.GetConformer()
    oxygen = next(a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == "O")
    position = conformer.GetAtomPosition(oxygen)
    # Translate so that oxygen sits 1.0 A from the zinc at the origin.
    for index in range(mol.GetNumAtoms()):
        point = conformer.GetAtomPosition(index)
        conformer.SetAtomPosition(
            index, (point.x - position.x + 1.0, point.y - position.y, point.z - position.z)
        )

    atoms = load_receptor_atoms(FIXTURES / "zinc_receptor.pdb")
    contacts = receptor_clash_contacts(mol, atoms, metal_aware=True)
    assert any(c.verdict == "clash" for c in contacts), (
        "a ligand oxygen 1.0 A from a zinc must still be a clash"
    )


def test_the_zinc_fixture_really_contains_a_metal() -> None:
    """Guards the fixture itself: a receptor with no Zn would pass vacuously."""
    atoms = load_receptor_atoms(FIXTURES / "zinc_receptor.pdb")
    assert any(atom.is_metal for atom in atoms)
    assert any(atom.element == "ZN" for atom in atoms)


# ---------------------------------------------------------------------------
# Flexible side-chain docking, which is the Run page's DEFAULT.
#
# Vina's flexible output carries the receptor side-chains it was allowed to
# move, in BEGIN_RES/END_RES blocks after the ligand. Nothing here fed the
# checker such a file until F11, so every pose a professor's first run
# produced was reported PHYSICALLY IMPLAUSIBLE: the "ligand" handed to
# PoseBusters was the ligand plus two detached side-chains, which it
# correctly rejected as not all connected. The pose below is unmodified
# output from a real Academic install, committed with the review that found
# it, so these tests run against the artefact rather than a reconstruction.
# ---------------------------------------------------------------------------

#: The real flexible pose: VKORC1_Human/aspirin, Vina, ASN A 217 and TYR A 276
#: movable. Read from where the review committed it; a copy here would drift.
FLEXIBLE_POSE = (
    REPO_ROOT / "docs" / "reviews" / "a5-pose-validity-repro" / "aspirin_flexible_docked.pdbqt"
)

#: What that run docked. Aspirin: 13 heavy atoms.
ASPIRIN_SMILES = "CC(=O)Oc1ccccc1C(=O)O"
ASPIRIN_HEAVY_ATOMS = 13

#: The same two residues with their side-chains in an input rotamer that
#: overlaps the ligand — see ``build_fixtures.build_flexible_receptor``.
FLEXIBLE_RECEPTOR = FIXTURES / "flexible_input_rotamer_receptor.pdb"

#: A search box for that pose. The run's own box was not committed with the
#: artefact, so this is the ligand's centroid (measured off model 1: the
#: ligand spans 4.9, 3.4 and 4.8 A on x, y and z) with a generous 20 A side —
#: generous on purpose, so that nothing below depends on a tight box.
#: ``test_the_moved_side_chains_would_have_broken_the_box_check_too`` guards
#: the ligand against it, so a changed artefact fails loudly here.
FLEXIBLE_BOX_CENTER = (-7.9, 24.1, 59.0)
FLEXIBLE_BOX_SIZE = (20.0, 20.0, 20.0)


def _flexible_pose_atom_counts() -> tuple[int, int]:
    """Heavy atoms of model 1, as ``(ligand, inside BEGIN_RES blocks)``.

    Counted off the file here rather than taken from the parser under test,
    so the expected ligand size is independent of the code that produces it.
    """
    ligand = flexible = 0
    in_block = False
    for line in FLEXIBLE_POSE.read_text(encoding="utf-8").splitlines():
        if line.startswith("ENDMDL"):
            break
        if line.startswith("BEGIN_RES"):
            in_block = True
            continue
        if line.startswith("END_RES"):
            in_block = False
            continue
        if not line.startswith(("ATOM", "HETATM")):
            continue
        if line[76:].strip().split()[0].upper() in {"H", "HD", "HS"}:
            continue
        if in_block:
            flexible += 1
        else:
            ligand += 1
    return ligand, flexible


def test_the_flexible_fixture_really_is_a_flexible_pose() -> None:
    """Guards the artefact: a rigid pose here would make every test below vacuous."""
    text = FLEXIBLE_POSE.read_text(encoding="utf-8")
    assert "BEGIN_RES ASN A 217" in text
    assert "BEGIN_RES TYR A 276" in text

    moved = flexible_residue_atoms(FLEXIBLE_POSE)
    assert {(a.resname, a.chain, a.resnum) for a in moved} == {
        ("ASN", "A", "217"),
        ("TYR", "A", "276"),
    }
    ligand_atoms, flexible_atoms = _flexible_pose_atom_counts()
    assert ligand_atoms == ASPIRIN_HEAVY_ATOMS
    assert len(moved) == flexible_atoms > 0

    # And the other side of the control: a rigid pose has none of this.
    assert flexible_residue_atoms(FIXTURES / "valid_pose.pdbqt") == []


def test_a_flexible_pose_is_read_as_the_ligand_alone() -> None:
    """The ligand is the ligand; the moved side-chains are not part of it.

    The mechanism, asserted directly: keeping the BEGIN_RES blocks gives a
    molecule in three pieces — the ligand and the two side-chains — and
    ``all_atoms_connected`` is what PoseBusters fails it on. Dropping them
    gives one connected ligand of the right size.
    """
    from rdkit import Chem

    from docking_pro.pipeline.analysis import _pdbqt_model_to_pdb

    mol, reason = pose_mol_from_pdbqt(FLEXIBLE_POSE, ASPIRIN_SMILES)
    assert mol is not None, reason
    assert mol.GetNumAtoms() == ASPIRIN_HEAVY_ATOMS

    with TemporaryDirectory() as tmp:
        both = Path(tmp) / "with_side_chains.pdb"
        ligand_only = Path(tmp) / "ligand_only.pdb"
        assert _pdbqt_model_to_pdb(FLEXIBLE_POSE, both, drop_flexible_residues=False)
        assert _pdbqt_model_to_pdb(FLEXIBLE_POSE, ligand_only, drop_flexible_residues=True)
        kept = Chem.MolFromPDBFile(str(both), removeHs=False, sanitize=False)
        dropped = Chem.MolFromPDBFile(str(ligand_only), removeHs=False, sanitize=False)

    assert len(Chem.GetMolFrags(kept)) == 3, (
        "the control must really be disconnected, or the fix proves nothing"
    )
    assert len(Chem.GetMolFrags(dropped)) == 1


def _only_skips(column: str) -> bool:
    """True when ``Pose_Validity_Failures`` reports skipped checks and no failure.

    A skipped check is named in that column too ("not checked: ..."), and it
    is not a failure: this pose is checked without a receptor or a box, so
    three checks have nothing to run against. Asserting the column is empty
    would be asserting the wrong thing.
    """
    return all(
        part.strip().startswith("not checked:") for part in column.split(";") if part.strip()
    )


def _ran(result: PoseValidity) -> set[str]:
    """The checks that actually produced a verdict — not the ones skipped.

    A pass and a skip are different claims, and a verdict that flips to valid
    while the expensive checks stay unrun is worse than the loud failure it
    replaced. So the tests below assert the EXACT set that ran, not the
    top-level verdict and not membership.
    """
    return {name for name, value in result.checks.items() if value is not None}


def test_a_real_flexible_pose_passes_every_geometry_check() -> None:
    """F11, as a professor meets it: the Run page's defaults on a sound pose."""
    result = check_pose_from_pdbqt(FLEXIBLE_POSE, reference_smiles=ASPIRIN_SMILES)
    assert result.valid is True, f"{result.failures} / {result.notes}"
    assert result.failures == ()
    assert result.checker == "posebusters"
    assert result.checks["pose_parsed"] is True
    # Every geometry check ran and passed; nothing was skipped silently.
    assert result.checks["bond_lengths"] is True
    assert result.checks["internal_clash"] is True
    assert result.checks["aromatic_ring_flatness"] is True
    assert _only_skips(_failures_column(result)), _failures_column(result)


def test_a_flexible_pose_reaches_every_check_a_rigid_one_does() -> None:
    """Given the same inputs, the flexible path must run the same checks.

    This is the acceptance criterion, not the verdict. Before the fix the
    flexible pose stopped at ``pose_parsed`` and ``receptor_clash`` and
    ``inside_grid_box`` were never evaluated at all — a rigid run reached and
    passed both. A fix that flipped the verdict to valid while leaving those
    two unrun would be reporting a pass the product never earned, and it
    would satisfy a test that only looked at ``result.valid``.

    ``stereochemistry`` is the one check that does not run here, and for a
    chemical reason rather than a plumbing one: aspirin has no stereocentre,
    so there is nothing to compare. The test asserts that reason, not just
    the absence.
    """
    result = check_pose_from_pdbqt(
        FLEXIBLE_POSE,
        reference_smiles=ASPIRIN_SMILES,
        receptor_path=FLEXIBLE_RECEPTOR,
        box_center=FLEXIBLE_BOX_CENTER,
        box_size=FLEXIBLE_BOX_SIZE,
    )
    assert _ran(result) == set(CHECK_NAMES) - {"stereochemistry"}, result.checks
    # Named individually, because these two are the ones the defect hid.
    assert result.checks["receptor_clash"] is True, result.notes
    assert result.checks["inside_grid_box"] is True, result.notes
    assert result.checks["stereochemistry"] is None
    assert any("no stereochemistry to compare" in note for note in result.notes)
    assert result.valid is True, f"{result.failures} / {result.notes}"

    # The control, so "9 of 10 ran" is not merely what this checker always
    # does: a rigid pose whose ligand HAS a stereocentre runs all ten.
    rigid = _check("valid_pose.pdbqt")
    assert _ran(rigid) == set(CHECK_NAMES), rigid.checks


def test_the_moved_side_chains_would_have_broken_the_box_check_too() -> None:
    """Connectivity was the first wrong answer the side-chains caused, not the only one.

    ``inside_grid_box`` is evaluated over the ligand's atoms. The moved
    side-chains reach about 8 A further than the ligand does, so inside a
    focused pocket box they sit outside it — and had ``pose_parsed`` not
    failed first, they would have been reported as the ligand leaving the
    search box. Measured here both ways so the claim is bounded: it depends
    on the box, and a generous box hides it.

    This is why the atoms are split rather than the connectivity check
    relaxed; relaxing it would have left this behind.
    """
    mol, reason = pose_mol_from_pdbqt(FLEXIBLE_POSE, ASPIRIN_SMILES)
    assert mol is not None, reason
    moved = flexible_residue_atoms(FLEXIBLE_POSE)

    for size, side_chains_outside in ((12.0, True), (20.0, False)):
        box = (size, size, size)
        assert atoms_outside_box(mol, FLEXIBLE_BOX_CENTER, box) == [], (
            f"the ligand itself must be inside a {size} A box, or this says nothing"
        )
        half = size / 2 + GRID_BOX_TOLERANCE_ANGSTROM
        outside = [
            atom
            for atom in moved
            if max(
                abs(atom.x - FLEXIBLE_BOX_CENTER[0]),
                abs(atom.y - FLEXIBLE_BOX_CENTER[1]),
                abs(atom.z - FLEXIBLE_BOX_CENTER[2]),
            )
            > half
        ]
        assert bool(outside) is side_chains_outside, (
            f"box {size} A: {len(outside)} moved side-chain atom(s) outside"
        )


def test_the_docked_rotamer_replaces_the_input_one_for_the_clash_check() -> None:
    """A side-chain Vina moved is receptor, and it is the DOCKED one that counts.

    Both halves run here on the same pose and the same receptor, so the
    assertion is not "it passes" but "it passes *because* the input rotamer
    was replaced": that rotamer overlaps the ligand by construction, so a
    clash check given the receptor file as-is must reject this pose.
    """
    mol, reason = pose_mol_from_pdbqt(FLEXIBLE_POSE, ASPIRIN_SMILES)
    assert mol is not None, reason

    as_input = load_receptor_atoms(FLEXIBLE_RECEPTOR)
    naive = [c for c in receptor_clash_contacts(mol, as_input) if c.verdict == "clash"]
    assert naive, (
        "the fixture receptor must overlap the ligand in its input rotamer, "
        "or the substitution below proves nothing"
    )

    result = check_pose_from_pdbqt(
        FLEXIBLE_POSE,
        reference_smiles=ASPIRIN_SMILES,
        receptor_path=FLEXIBLE_RECEPTOR,
    )
    assert result.checks["receptor_clash"] is True, result.notes
    assert result.valid is True, f"{result.failures} / {result.notes}"
    assert any("ASN A217" in note and "TYR A276" in note for note in result.notes)
    # It RAN, rather than being skipped into a green-looking blank.
    assert "receptor_clash" in _ran(result)

    merged, note = merge_flexible_side_chains(
        as_input, flexible_residue_atoms(FLEXIBLE_POSE)
    )
    assert note is not None
    # The backbone does not move and the BEGIN_RES block does not carry it,
    # so dropping the whole residue would lose real receptor atoms.
    assert {a.name for a in merged if a.resnum == "217" and a.name in {"N", "C", "O"}} == {
        "N",
        "C",
        "O",
    }
    # One rotamer, not two: every moved atom replaced its own original.
    assert len(merged) == len(as_input)


def test_moved_side_chains_do_not_stand_in_for_a_receptor() -> None:
    """Two side-chains are not a receptor, and must not answer for one.

    With no receptor file the clash check stays unrun, as it is for a rigid
    pose. Reporting "no clash with the receptor" after looking at fourteen of
    its atoms would be the most expensive kind of green.
    """
    result = check_pose_from_pdbqt(FLEXIBLE_POSE, reference_smiles=ASPIRIN_SMILES)
    assert result.checks["receptor_clash"] is None
    assert any("no receptor structure available" in note for note in result.notes)


def test_a_rigid_pose_is_unaffected_by_the_flexible_split() -> None:
    """The fix must not move the rigid case, which is the other default."""
    result = _check("valid_pose.pdbqt")
    assert result.valid is True, f"{result.failures} / {result.notes}"
    assert not any("flexible side-chain" in note for note in result.notes)


def test_a_flexible_pose_reaches_the_frame_columns_as_valid(tmp_path: Path) -> None:
    """The verdict the CSV and the browser read, from the pose file itself.

    ``Pose_Valid`` and ``Pose_Validity_Failures`` are what the Results table,
    the CSV export and the PDF all render, and they are derived from the
    check map this frame carries — so this is the whole chain from the docked
    file to the three surfaces, not the checker's return value again.
    """
    frame = pd.DataFrame(
        [
            {
                "ligand_name": "aspirin",
                "docked_pdbqt": str(FLEXIBLE_POSE),
                "receptor_pdb": str(FLEXIBLE_RECEPTOR),
                "SMILES": ASPIRIN_SMILES,
            }
        ]
    )
    annotate_screening_frame(
        frame, box_center=FLEXIBLE_BOX_CENTER, box_size=FLEXIBLE_BOX_SIZE
    )

    encoded = str(frame[POSE_VALIDITY_CHECKS_COLUMN].iloc[0])
    record = {POSE_VALIDITY_CHECKS_COLUMN: encoded}
    apply_derived_columns(record)
    assert record[POSE_VALID_COLUMN] is True
    assert _only_skips(str(record[POSE_VALIDITY_FAILURES_COLUMN] or "")), record
    # The two the defect hid reach the column the CSV and the browser read,
    # as passes rather than as skips.
    assert decode_checks(encoded)["receptor_clash"] is True, encoded
    assert decode_checks(encoded)["inside_grid_box"] is True, encoded

    assert failures_by_ligand(frame) == {}
    summary = summarize_frame(frame)
    assert (summary.checked, summary.failing) == (1, 0)
    assert "pass the physical-validity checks" in (summary.sentence() or "")
    assert figure_caption_line(failures_by_ligand(frame)) is None


def test_the_pdf_does_not_mark_a_flexible_pose(tmp_path: Path, monkeypatch) -> None:
    """The PDF a professor shows colleagues. Built from the real pose file.

    The paired test above (``..._names_the_failing_pose``) is the control
    that this assertion can fail: the same report prints the marker when the
    verdict says so.
    """
    pypdf = pytest.importorskip("pypdf")
    from docking_pro.export import pdf_export

    frame = pd.DataFrame(
        [
            {
                "ligand_name": "aspirin",
                "Ligand_ID": "aspirin",
                "Target": "VKORC1_Human",
                "Docking_Score_kcal_mol": -6.9,
                "Scoring_Engine": "vina",
                "docked_pdbqt": str(FLEXIBLE_POSE),
                "receptor_pdb": str(FLEXIBLE_RECEPTOR),
                "SMILES": ASPIRIN_SMILES,
            }
        ]
    )
    annotate_screening_frame(frame)
    assert frame[POSE_VALIDITY_CHECKS_COLUMN].iloc[0], "the row must have been checked"

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    monkeypatch.setattr(
        "docking_pro.export.pdf_export.build_export_dataframe", lambda **_: frame
    )
    out = tmp_path / "report.pdf"
    out.write_bytes(pdf_export.build_pdf_report("Flexible pose validity"))

    text = re.sub(
        r"\s+", " ", "".join(p.extract_text() or "" for p in pypdf.PdfReader(str(out)).pages)
    )
    assert POSE_INVALID_MARKER not in text
    assert "aspirin*" not in text
    assert "fail physical validity" not in text


# ---------------------------------------------------------------------------
# Strain: reported, heuristic, and never part of the verdict.
# ---------------------------------------------------------------------------


def test_a_strained_conformer_scores_higher_strain_than_its_relaxed_form() -> None:
    relaxed = _check("valid_pose.pdbqt")
    strained = _check("strained_pose.pdbqt")
    assert relaxed.strain_kcal_mol is not None
    assert strained.strain_kcal_mol is not None
    assert strained.strain_kcal_mol > relaxed.strain_kcal_mol, (
        f"eclipsed torsions should strain the conformer: "
        f"{strained.strain_kcal_mol} vs {relaxed.strain_kcal_mol}"
    )


def test_strain_does_not_decide_the_verdict() -> None:
    """The strained fixture is strained *and* valid.

    Strain is a force-field heuristic, so it flags a pose for inspection rather
    than failing it. If a future change ever folded strain into ``Pose_Valid``
    this test is what catches it.
    """
    strained = _check("strained_pose.pdbqt")
    assert strained.strain_kcal_mol is not None and strained.strain_kcal_mol > 10
    assert strained.valid is True, strained.failures


def test_the_strain_column_is_captioned_as_a_heuristic() -> None:
    column = DERIVED_COLUMNS_BY_NAME[POSE_STRAIN_COLUMN]
    assert "HEURISTIC" in column.caption
    assert "not a measurement" in column.caption
    assert "NOT part of the Pose_Valid verdict" in column.caption


# ---------------------------------------------------------------------------
# The derived columns.
# ---------------------------------------------------------------------------


def test_the_registry_derives_the_verdict_from_the_check_map() -> None:
    record = {
        POSE_VALIDITY_CHECKS_COLUMN: "pose_parsed=pass;internal_clash=fail;receptor_clash=skip",
    }
    apply_derived_columns(record)
    assert record[POSE_VALID_COLUMN] is False
    assert CHECK_LABELS["internal_clash"] in record[POSE_VALIDITY_FAILURES_COLUMN]
    assert "not checked" in record[POSE_VALIDITY_FAILURES_COLUMN]


def test_a_row_with_no_check_map_leaves_every_pose_column_blank() -> None:
    record: dict = {"Docking_Score_kcal_mol": -8.1, "Scoring_Engine": "vina", "SMILES": "CCO"}
    apply_derived_columns(record)
    assert record[POSE_VALID_COLUMN] is None
    assert record[POSE_VALIDITY_FAILURES_COLUMN] is None
    assert record[POSE_STRAIN_COLUMN] is None


def test_the_pose_columns_sit_at_the_agreed_anchor() -> None:
    """Directly after ligand efficiency, which is where the anchor says."""
    from docking_pro.export.derived_columns import (
        LIGAND_EFFICIENCY_COLUMN,
        derived_column_names,
    )

    names = derived_column_names()
    assert names.index(POSE_VALID_COLUMN) == names.index(LIGAND_EFFICIENCY_COLUMN) + 1
    assert names.index(POSE_VALIDITY_FAILURES_COLUMN) == names.index(POSE_VALID_COLUMN) + 1
    assert names.index(POSE_STRAIN_COLUMN) == names.index(POSE_VALIDITY_FAILURES_COLUMN) + 1


def test_the_encoding_round_trips() -> None:
    checks = {"pose_parsed": True, "internal_clash": False, "receptor_clash": None}
    assert decode_checks(encode_checks(checks)) == checks


@pytest.mark.parametrize("value", [None, "", "nan", float("nan"), "garbage", "unknown=pass"])
def test_a_malformed_check_cell_decodes_to_nothing_rather_than_raising(value) -> None:
    """A derived column must never be able to fail an export."""
    assert decode_checks(value) == {}


# ---------------------------------------------------------------------------
# Frame-level annotation and the run summary.
# ---------------------------------------------------------------------------


def test_annotating_a_screening_frame_marks_the_bad_row(tmp_path: Path) -> None:
    frame = pd.DataFrame(
        [
            {
                "ligand_name": "clean",
                "docked_pdbqt": str(FIXTURES / "valid_pose.pdbqt"),
                "receptor_pdb": str(FIXTURES / "clash_receptor.pdb"),
            },
            {
                "ligand_name": "clashing",
                "docked_pdbqt": str(FIXTURES / "invalid_self_clash.pdbqt"),
                "receptor_pdb": str(FIXTURES / "clash_receptor.pdb"),
            },
            {
                "ligand_name": "missing-pose",
                "docked_pdbqt": str(tmp_path / "nope.pdbqt"),
                "receptor_pdb": str(FIXTURES / "clash_receptor.pdb"),
            },
        ]
    )
    annotate_screening_frame(
        frame,
        smiles_by_ligand={"clean": PROBE_SMILES, "clashing": PROBE_SMILES},
        box_center=ORIGIN_BOX_CENTER,
        box_size=ORIGIN_BOX_SIZE,
    )
    assert POSE_VALIDITY_CHECKS_COLUMN in frame.columns

    flagged = failures_by_ligand(frame)
    assert set(flagged) == {"clashing"}
    assert flagged["clashing"] == ("internal_clash",)

    summary = summarize_frame(frame)
    assert summary.checked == 2
    assert summary.failing == 1
    assert summary.passing == 1
    assert summary.unchecked == 1
    assert "1 of 2 top poses fail physical validity" in (summary.sentence() or "")

    # Nothing was dropped or reordered: mark, do not hide.
    assert list(frame["ligand_name"]) == ["clean", "clashing", "missing-pose"]


def test_a_clean_run_still_gets_a_sentence() -> None:
    """Silence would be ambiguous: all fine, or nothing checked?"""
    frame = pd.DataFrame(
        [{POSE_VALIDITY_CHECKS_COLUMN: "pose_parsed=pass;internal_clash=pass"}]
    )
    sentence = summarize_frame(frame).sentence()
    assert sentence is not None
    assert "pass the physical-validity checks" in sentence


def test_an_unchecked_run_gets_no_sentence_rather_than_a_reassuring_one() -> None:
    assert summarize_frame(pd.DataFrame([{"ligand_name": "x"}])).sentence() is None


# ---------------------------------------------------------------------------
# The marker text, in every output that renders a pose.
# ---------------------------------------------------------------------------


def test_the_marker_block_names_the_marker_and_the_failed_checks() -> None:
    lines = "\n".join(pose_marker_lines(("internal_clash", "receptor_clash")))
    assert POSE_INVALID_MARKER in lines
    assert CHECK_LABELS["internal_clash"] in lines
    assert CHECK_LABELS["receptor_clash"] in lines
    assert POSE_INVALID_EXPLANATION in lines


def test_the_chimerax_script_marks_a_failing_pose(tmp_path: Path) -> None:
    """The marker reaches the rendered scene, not only a comment in the file."""
    from docking_pro.viz.chimerax_export import generate_universal_cxc

    script = tmp_path / "flagged.cxc"
    generate_universal_cxc(
        receptor_pdb_rel="receptor.pdb",
        docked_pose_rel="ligand.pdb",
        output_cxc_path=script,
        pose_validity_failures=["internal_clash"],
    )
    text = script.read_text(encoding="utf-8")
    assert POSE_INVALID_MARKER in text
    assert CHECK_LABELS["internal_clash"] in text
    # 2dlabels, so the marker survives into any image rendered from the session.
    assert f'2dlabels text "{POSE_INVALID_MARKER}"' in text
    # And the ligand is red rather than magenta, so the colour says it too.
    assert "color #2 red" in text
    assert "color #2 magenta" not in text


def test_the_chimerax_script_is_unmarked_for_a_valid_pose(tmp_path: Path) -> None:
    from docking_pro.viz.chimerax_export import generate_universal_cxc

    script = tmp_path / "clean.cxc"
    generate_universal_cxc(
        receptor_pdb_rel="receptor.pdb",
        docked_pose_rel="ligand.pdb",
        output_cxc_path=script,
    )
    text = script.read_text(encoding="utf-8")
    assert POSE_INVALID_MARKER not in text
    assert "color #2 magenta" in text


def test_the_figure_caption_names_the_flagged_compounds() -> None:
    caption = figure_caption_line({"BadPose": ("internal_clash",)})
    assert caption is not None
    assert POSE_INVALID_MARKER in caption
    assert "BadPose*" in caption
    assert CHECK_LABELS["internal_clash"] in caption
    assert POSE_INVALID_EXPLANATION in caption


def test_a_clean_figure_gets_no_pose_validity_caption() -> None:
    assert figure_caption_line({}) is None


def test_the_rendered_affinity_figure_carries_the_marker(tmp_path: Path, monkeypatch) -> None:
    """The real figure, not the caption builder: what a reader actually sees.

    A caption string that is correct and never drawn would satisfy the builder
    test above and still put an implausible pose into a slide deck unmarked,
    which is the outcome this whole feature exists to prevent. So the figure is
    rendered and inspected: the glyph must be on the tick label (it survives a
    crop of the caption), the bar must be hatched (it survives a greyscale
    print), and the caption must be a text artist on the figure.
    """
    from matplotlib.figure import Figure

    from docking_pro.pipeline.analysis import plot_binding_affinities

    frame = pd.DataFrame(
        [
            {
                "ligand_name": "GoodPose",
                "best_affinity": -9.4,
                POSE_VALIDITY_CHECKS_COLUMN: "pose_parsed=pass;internal_clash=pass",
            },
            {
                "ligand_name": "BadPose",
                "best_affinity": -9.9,
                POSE_VALIDITY_CHECKS_COLUMN: "pose_parsed=pass;internal_clash=fail",
            },
        ]
    )

    captured: dict[str, object] = {}
    # Hooks Figure.savefig and reads the figure that is saving itself, not
    # plt.gcf(). plot_binding_affinities builds an unregistered Figure so that a
    # concurrent job cannot save into its axes, which means pyplot has no current
    # figure to hand back here and the old hook never fired at all.
    real_savefig = Figure.savefig

    def capture(figure, *args, **kwargs):
        axes = figure.axes[0]
        captured["labels"] = [label.get_text() for label in axes.get_xticklabels()]
        captured["texts"] = [text.get_text() for text in figure.texts]
        captured["hatches"] = {
            patch.get_x(): patch.get_hatch() for patch in axes.patches
        }
        return real_savefig(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", capture)
    out = tmp_path / "affinity.png"
    plot_binding_affinities(frame, target_name="T1", output_path=out)

    assert out.is_file(), "the figure was not written at all"
    labels = captured["labels"]
    assert f"BadPose{POSE_INVALID_FIGURE_GLYPH}" in labels
    assert "GoodPose" in labels, "a passing compound must not be glyphed"
    assert f"GoodPose{POSE_INVALID_FIGURE_GLYPH}" not in labels

    caption = " ".join(str(text) for text in captured["texts"])
    assert POSE_INVALID_MARKER in caption
    assert "BadPose" in caption
    assert CHECK_LABELS["internal_clash"] in caption

    # Exactly one bar is hatched: the failing one, and not its neighbour.
    hatched = [hatch for hatch in captured["hatches"].values() if hatch]
    assert len(hatched) == 1, f"expected one hatched bar, got {captured['hatches']}"


def test_a_clean_affinity_figure_is_not_marked(tmp_path: Path, monkeypatch) -> None:
    """The counterpart: nothing is glyphed, hatched or captioned on a clean run.

    Without this, a figure that marked every compound would pass the test above.
    """
    from matplotlib.figure import Figure

    from docking_pro.pipeline.analysis import plot_binding_affinities

    frame = pd.DataFrame(
        [
            {
                "ligand_name": "GoodPose",
                "best_affinity": -9.4,
                POSE_VALIDITY_CHECKS_COLUMN: "pose_parsed=pass;internal_clash=pass",
            },
            {
                "ligand_name": "AlsoGood",
                "best_affinity": -8.1,
                POSE_VALIDITY_CHECKS_COLUMN: "pose_parsed=pass;internal_clash=pass",
            },
        ]
    )

    captured: dict[str, object] = {}
    # See the sibling above: the figure is unregistered, so plt.gcf() is not it.
    real_savefig = Figure.savefig

    def capture(figure, *args, **kwargs):
        captured["labels"] = [
            label.get_text() for label in figure.axes[0].get_xticklabels()
        ]
        captured["texts"] = [text.get_text() for text in figure.texts]
        captured["hatches"] = [patch.get_hatch() for patch in figure.axes[0].patches]
        return real_savefig(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", capture)
    plot_binding_affinities(frame, target_name="T1", output_path=tmp_path / "clean.png")

    assert captured["labels"] == ["GoodPose", "AlsoGood"]
    assert POSE_INVALID_MARKER not in " ".join(str(t) for t in captured["texts"])
    assert not any(captured["hatches"])


def test_the_pdf_report_names_the_failing_pose(tmp_path: Path, monkeypatch) -> None:
    """Assert the marker text in the generated PDF, not the column value."""
    pypdf = pytest.importorskip("pypdf")
    from docking_pro.export import pdf_export

    frame = pd.DataFrame(
        [
            {
                "Ligand_ID": "GoodLigand",
                "Target": "T1",
                "Docking_Score_kcal_mol": -9.4,
                "Scoring_Engine": "vina",
                POSE_VALIDITY_CHECKS_COLUMN: "pose_parsed=pass;internal_clash=pass",
            },
            {
                "Ligand_ID": "BadLigand",
                "Target": "T1",
                "Docking_Score_kcal_mol": -9.9,
                "Scoring_Engine": "vina",
                POSE_VALIDITY_CHECKS_COLUMN: "pose_parsed=pass;internal_clash=fail",
            },
        ]
    )
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    monkeypatch.setattr(
        "docking_pro.export.pdf_export.build_export_dataframe", lambda **_: frame
    )
    out = tmp_path / "report.pdf"
    out.write_bytes(pdf_export.build_pdf_report("Pose validity test"))

    text = "".join(page.extract_text() or "" for page in pypdf.PdfReader(str(out)).pages)
    normalised = re.sub(r"\s+", " ", text)
    assert POSE_INVALID_MARKER in normalised
    assert "BadLigand" in normalised
    assert CHECK_LABELS["internal_clash"] in normalised
    assert "1 of 2 top poses fail physical validity" in normalised
    # The failing row is still in the hit table, marked rather than removed.
    assert "BadLigand*" in normalised


# ---------------------------------------------------------------------------
# The browser's copy of the check set.
# ---------------------------------------------------------------------------


def test_the_typescript_mirror_lists_the_same_checks() -> None:
    """``web/src/poseValidity.ts`` is the browser's copy; keep it honest.

    The badge, the viewer banner and the overview card all label checks from
    that file, so a check added here but not there would render as its raw
    machine name in the UI.
    """
    source = (REPO_ROOT / "web" / "src" / "poseValidity.ts").read_text(encoding="utf-8")
    block = source[source.index("POSE_CHECK_LABELS") : source.index("export const POSE_CHECK_NAMES")]
    mirrored = dict(re.findall(r"^\s{2}(\w+):\s*\"((?:[^\"\\]|\\.)*)\",$", block, re.MULTILINE))
    assert list(mirrored) == list(CHECK_NAMES), (
        f"TS mirror lists {list(mirrored)}, Python lists {list(CHECK_NAMES)}"
    )
    for name, label in mirrored.items():
        assert json.loads(f'"{label}"') == CHECK_LABELS[name]


def test_the_typescript_mirror_carries_the_marker_text() -> None:
    source = (REPO_ROOT / "web" / "src" / "poseValidity.ts").read_text(encoding="utf-8")
    assert POSE_INVALID_MARKER in source
    assert POSE_INVALID_EXPLANATION in source

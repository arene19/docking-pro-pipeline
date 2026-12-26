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

import pandas as pd
import pytest

from docking_pro.export.derived_columns import (
    DERIVED_COLUMNS_BY_NAME,
    apply_derived_columns,
)
from docking_pro.pipeline.pose_validity import (
    CHECK_LABELS,
    CHECK_NAMES,
    POSE_INVALID_EXPLANATION,
    POSE_INVALID_FIGURE_GLYPH,
    POSE_INVALID_MARKER,
    POSE_STRAIN_COLUMN,
    POSE_VALID_COLUMN,
    POSE_VALIDITY_CHECKS_COLUMN,
    POSE_VALIDITY_FAILURES_COLUMN,
    PoseValidity,
    annotate_screening_frame,
    check_pose_from_pdbqt,
    decode_checks,
    encode_checks,
    failures_by_ligand,
    figure_caption_line,
    load_receptor_atoms,
    posebusters_available,
    pose_marker_lines,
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
    import matplotlib.pyplot as plt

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
    real_savefig = plt.savefig

    def capture(*args, **kwargs):
        figure = plt.gcf()
        axes = figure.axes[0]
        captured["labels"] = [label.get_text() for label in axes.get_xticklabels()]
        captured["texts"] = [text.get_text() for text in figure.texts]
        captured["hatches"] = {
            patch.get_x(): patch.get_hatch() for patch in axes.patches
        }
        return real_savefig(*args, **kwargs)

    monkeypatch.setattr(plt, "savefig", capture)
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
    import matplotlib.pyplot as plt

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
    real_savefig = plt.savefig

    def capture(*args, **kwargs):
        figure = plt.gcf()
        captured["labels"] = [
            label.get_text() for label in figure.axes[0].get_xticklabels()
        ]
        captured["texts"] = [text.get_text() for text in figure.texts]
        captured["hatches"] = [patch.get_hatch() for patch in figure.axes[0].patches]
        return real_savefig(*args, **kwargs)

    monkeypatch.setattr(plt, "savefig", capture)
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

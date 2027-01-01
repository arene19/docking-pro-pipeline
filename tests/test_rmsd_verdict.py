"""The wording a reference ligand gets when it has no RMSD.

No machine needed.  These are the sentences every surface prints, so they are
asserted over the **whole product of the facts the call sites can hand in**,
not over a hand-picked list.  That matters: an earlier version of this file
listed seven fact tuples and asserted they were distinct, and three defects
survived it because the list never paired an unreadable pose with a missing
crystal ligand, and never questioned whether a listed sentence was *true*.
"""

from __future__ import annotations

import itertools
from unittest.mock import patch

import pytest

from docking_pro.pipeline import rmsd_verdict as rv

#: Every combination of evidenced facts a caller can produce. The product is
#: the instrument: a situation nobody thought of is still in it.
FACT_SPACE = [
    dict(
        crystal_ligand_named=named,
        crystal_structure_present=present,
        pose_present=pose,
        pose_parsed=parsed,
        pose_check_possible=checkable,
        pose_reread_parsed=reread,
        template=template,
        recorded_note="pose atoms do not match the docked ligand's SMILES "
        "(ValueError: No matching found)",
        resname="DGX",
    )
    for named, present, pose, parsed, checkable, reread, template in itertools.product(
        (True, False),
        (True, False),
        (True, False),
        (True, False, None),
        (True, False),
        (True, False, None),
        rv.TEMPLATE_STATES,
    )
]


def _sentences() -> list[tuple[dict, str]]:
    return [(facts, rv.rmsd_unavailable_reason(**facts)) for facts in FACT_SPACE]


def test_the_fact_space_is_big_enough_to_be_an_instrument() -> None:
    """A control on the product itself: a shrunken one would pass everything."""
    assert len(FACT_SPACE) == 2 * 2 * 2 * 3 * 2 * 3 * len(rv.TEMPLATE_STATES) == 576


def test_no_reference_pose_is_claimed_only_when_there_is_none() -> None:
    """The defect this module was rewritten for.

    A first version keyed "no reference pose to compare against" to whether a
    *bond-order template* resolved.  ``_resolve_native_template`` also returns
    ``None`` when the receptor omits the chain or resnum, without looking
    anything up, and the comparison still runs with ``ref_smiles=None`` — so
    the sentence told a reader there was nothing to compare against while the
    crystal ligand was named, on disk, and measured against.
    """
    for facts, sentence in _sentences():
        nothing_to_compare = not facts["crystal_ligand_named"] or not (
            facts["crystal_structure_present"]
        )
        assert (rv.NO_REFERENCE_POSE_REASON in sentence) is nothing_to_compare, (
            f"{facts} -> {sentence}"
        )


def test_an_unresolved_template_never_reads_as_a_missing_reference() -> None:
    """Named directly, because it is the exact sentence that was wrong."""
    for template in ("unresolved", "not_looked_up", "unknown"):
        sentence = rv.rmsd_unavailable_reason(
            pose_parsed=True, resname="DGX", template=template
        )
        assert rv.NO_REFERENCE_POSE_REASON not in sentence, sentence
        assert "DGX" in sentence


def test_nothing_ever_claims_the_crystal_ligand_was_readable() -> None:
    """The second retracted claim, asserted as an absence over the whole space.

    Measured on a 3-atom crystal ligand: ``calculate_docking_rmsd`` returns
    ``None`` for a resname, chain or resnum selecting no residue (control:
    0.100 A when one is selected), while ``pose_mol_from_pdbqt`` reads the same
    pose back without complaint.  So a recorded ``pose_parsed: True`` is no
    evidence about the crystal side, and no sentence may imply it is.
    """
    forbidden = ("both readable", "were both", "both structures")
    for facts, sentence in _sentences():
        lowered = sentence.lower()
        for phrase in forbidden:
            assert phrase not in lowered, f"{facts} -> {sentence}"


def test_findings_that_hold_together_are_reported_together() -> None:
    """An unreadable pose on a receptor naming no crystal ligand is two findings.

    The first version short-circuited on ``pose_parsed is False``, so this read
    exactly like an unreadable pose with a perfectly good reference.
    """
    both = rv.rmsd_unavailable_reason(
        pose_parsed=False,
        crystal_ligand_named=False,
        recorded_note="pose has no heavy atoms",
        resname="DGX",
    )
    assert rv.NO_REFERENCE_POSE_REASON in both
    assert rv.POSE_UNREADABLE_REASON in both
    assert "pose has no heavy atoms" in both

    pose_only = rv.rmsd_unavailable_reason(
        pose_parsed=False, recorded_note="pose has no heavy atoms", resname="DGX"
    )
    assert both != pose_only, "two different situations share one sentence"
    assert rv.NO_REFERENCE_POSE_REASON not in pose_only


def test_each_marker_appears_exactly_when_its_fact_holds() -> None:
    """Membership answers "did anything come back"; this answers "only that"."""
    for facts, sentence in _sentences():
        assert (rv.POSE_MISSING_REASON in sentence) is (not facts["pose_present"]), (
            f"{facts} -> {sentence}"
        )
        pose_unreadable = (
            facts["pose_present"]
            and facts["pose_parsed"] is False
            and facts["pose_reread_parsed"] is not True
        )
        assert (rv.POSE_UNREADABLE_REASON in sentence) is pose_unreadable, (
            f"{facts} -> {sentence}"
        )
        disagreed = (
            facts["pose_present"]
            and facts["pose_parsed"] is False
            and facts["pose_reread_parsed"] is True
        )
        assert (sentence == rv.POSE_VERDICT_DISAGREEMENT_REASON) is (
            disagreed and facts["crystal_ligand_named"] and facts["crystal_structure_present"]
        ), f"{facts} -> {sentence}"
        settled = (
            not facts["crystal_ligand_named"]
            or not facts["crystal_structure_present"]
            or not facts["pose_present"]
            or facts["pose_parsed"] is False
        )

        # The "could not be matched up" wording is for a comparison that ran.
        matched = "could not be matched up" in sentence
        assert matched is not settled, f"{facts} -> {sentence}"


def test_a_stale_verdict_the_live_read_contradicts_is_reported_as_a_disagreement() -> None:
    """Neither verdict is asserted when the two disagree.

    The stored ``pose_parsed`` and a fresh read of the same file can differ.
    Building the reason from the stored verdict while quoting the live read's
    note would assert the pose could not be read back in a run whose only live
    read succeeded — the stale-artefact mistake, one layer down.
    """
    disagreement = rv.rmsd_unavailable_reason(
        pose_parsed=False, pose_reread_parsed=True, resname="DGX"
    )
    assert disagreement == rv.POSE_VERDICT_DISAGREEMENT_REASON
    assert rv.POSE_UNREADABLE_REASON not in disagreement

    agreeing = rv.rmsd_unavailable_reason(
        pose_parsed=False,
        pose_reread_parsed=False,
        recorded_note="pose has no heavy atoms",
        resname="DGX",
    )
    assert rv.POSE_UNREADABLE_REASON in agreeing
    assert "pose has no heavy atoms" in agreeing
    assert agreeing != disagreement


def test_an_unchecked_pose_is_never_reported_as_a_broken_one() -> None:
    """``pose_parsed`` of ``None`` is "nothing was recorded", not "it failed"."""
    unchecked = rv.rmsd_unavailable_reason(pose_parsed=None, resname="DGX")
    broken = rv.rmsd_unavailable_reason(
        pose_parsed=False, recorded_note="pose has no heavy atoms", resname="DGX"
    )
    assert rv.POSE_UNREADABLE_REASON not in unchecked
    assert unchecked != broken
    assert "no pose-validity verdict" in unchecked

    no_smiles = rv.rmsd_unavailable_reason(
        pose_parsed=None, pose_check_possible=False, resname="DGX"
    )
    assert no_smiles != unchecked, (
        "a pose nobody could check and one nobody did check are different reports"
    )
    assert "no SMILES stored" in no_smiles


def test_every_sentence_says_something() -> None:
    """No combination may fall through to an empty or bare reason."""
    for facts, sentence in _sentences():
        assert len(sentence) > 30, f"{facts} -> {sentence!r}"
        assert not sentence.endswith(("—", ";", ":")), f"{facts} -> {sentence!r}"


def test_an_unknown_template_state_is_refused() -> None:
    """A typo'd state must fail loudly, not silently drop a clause."""
    with pytest.raises(ValueError, match="template must be one of"):
        rv.rmsd_unavailable_reason(pose_parsed=True, template="resolvedd")


def test_every_line_this_module_writes_starts_with_the_same_prefix() -> None:
    """One grep finds the run warning and the summary line alike."""
    reason = rv.rmsd_unavailable_reason(pose_parsed=True, resname="DGX")
    warning = rv.rmsd_unavailable_warning(
        target_name="CDK2", ligand_name="CDK2_ref", reason=reason
    )
    assert warning.startswith(rv.RMSD_NOT_COMPUTED_PREFIX)
    assert "CDK2_ref" in warning and "CDK2" in warning and reason in warning
    assert rv.RMSD_NOT_COMPUTED_PREFIX in rv.rmsd_summary_suffix(reason)


@pytest.mark.parametrize("smiles", ["", None])
def test_pose_read_back_declines_to_judge_a_pose_with_no_template(smiles) -> None:
    """No docked SMILES means no verdict on the pose, not a failing one.

    ``pose_mol_from_pdbqt`` answers ``(None, "no reference SMILES for this
    ligand...")`` there, and reading that as "the pose could not be read back"
    would report a sound pose as broken — the same conflation
    ``check_pose_from_pdbqt`` avoids by leaving every check unrun.
    """
    with patch("docking_pro.pipeline.pose_validity.pose_mol_from_pdbqt") as reader:
        parsed, note = rv.pose_read_back("pose.pdbqt", smiles)
    assert (parsed, note) == (None, None)
    assert not reader.called, "the reader was asked a question it cannot answer"


def test_pose_read_back_reports_the_readers_own_sentence() -> None:
    """Both directions: a readable pose and an unreadable one with its note."""
    with patch(
        "docking_pro.pipeline.pose_validity.pose_mol_from_pdbqt",
        return_value=(object(), ""),
    ):
        assert rv.pose_read_back("pose.pdbqt", "CCO") == (True, None)

    with patch(
        "docking_pro.pipeline.pose_validity.pose_mol_from_pdbqt",
        return_value=(None, "pose has no heavy atoms"),
    ):
        assert rv.pose_read_back("pose.pdbqt", "CCO") == (False, "pose has no heavy atoms")


# ---------------------------------------------------------------------------
# Macrocycle ring-closure pseudo-atoms: the one cause that can be named
# ---------------------------------------------------------------------------

_POSE_HEAD = """MODEL 1
HETATM    1  C1  LIG A   1       1.100   0.000   0.000  1.00  0.00     0.000 C
HETATM    2  O1  LIG A   1       3.100   0.000   0.000  1.00  0.00     0.000 O
"""
_GLUE_LINE = (
    "HETATM    4  G1  LIG A   1       4.100   0.000   0.000  1.00  0.00     0.000 CG0\n"
)


def test_glue_atoms_are_read_off_the_file_both_ways(tmp_path) -> None:
    """The probe must be shown able to find them AND to report none.

    A detector that always answers "none" would quietly remove the only cause
    this module can name, and nothing else would notice.
    """
    clean = tmp_path / "clean.pdbqt"
    clean.write_text(_POSE_HEAD + "ENDMDL\n", encoding="utf-8")
    glued = tmp_path / "glued.pdbqt"
    glued.write_text(_POSE_HEAD + _GLUE_LINE + "ENDMDL\n", encoding="utf-8")

    assert rv.pose_glue_atom_types(clean) == []
    assert rv.pose_glue_atom_types(glued) == ["CG0"]
    assert rv.pose_glue_atom_types(tmp_path / "does-not-exist.pdbqt") == []

    # The pattern covers both families Meeko emits, and nothing else.
    for atom_type in ("G0", "G9", "CG0", "CG9"):
        assert rv.GLUE_ATOM_TYPE_PATTERN.match(atom_type), atom_type
    for atom_type in ("C", "CL", "GG0", "G10", "CG", "NA+"):
        assert not rv.GLUE_ATOM_TYPE_PATTERN.match(atom_type), atom_type


def test_a_pose_with_glue_atoms_names_them_instead_of_shrugging(tmp_path) -> None:
    """Measured, not guessed: one glue atom defeats the RMSD reader.

    Control: the same pose without it measures 0.100 A against a 3-atom crystal
    ligand. ``CG0`` and ``G0`` are each fatal on their own, by different RDKit
    messages. The ``pose_parsed=True`` passed in below is this test's chosen
    input, not a general fact about glued poses — on three of the four held-out
    complexes the stored validity record says ``False`` (read before the validity
    reader stopped reading ``G0`` dummies as carbons). The wording may not lean
    on it either way. See ``docs/validation/2026-12-31-heldout-rmsd-blank-cause/``.
    """
    with_glue = rv.rmsd_unavailable_reason(
        pose_parsed=True, resname="M1S", template="resolved", pose_glue_atoms=["CG0", "G1"]
    )
    assert "ring-closure pseudo-atoms (CG0, G1)" in with_glue
    assert rv.WHICH_SIDE_UNRECORDED_CHECKED not in with_glue, (
        "a named cause must replace the shrug, not sit beside it: " + with_glue
    )

    without = rv.rmsd_unavailable_reason(
        pose_parsed=True, resname="M1S", template="resolved", pose_glue_atoms=[]
    )
    assert rv.WHICH_SIDE_UNRECORDED_CHECKED in without
    assert "ring-closure" not in without
    assert with_glue != without


def test_glue_atoms_do_not_override_a_settled_finding(tmp_path) -> None:
    """They explain a comparison that ran, not one that never happened."""
    settled = rv.rmsd_unavailable_reason(
        pose_parsed=None,
        resname="M1S",
        pose_present=False,
        pose_glue_atoms=["CG0"],
    )
    assert settled == rv.POSE_MISSING_REASON
    assert "ring-closure" not in settled


def test_glue_atoms_are_named_beside_an_unreadable_pose() -> None:
    """Two true things about one file, so both are said.

    The validity reader reads ``CG`` as a carbon and leaves the ``G`` dummies
    out, so its verdict has its own route and this clause does not claim to
    explain it — nor to be unrelated to it; a verdict STORED before that was so
    is sometimes the same underlying cause arriving by that route. The clause
    says only what the RMSD
    comparison's own reader cannot take. See
    ``docs/validation/2026-12-31-heldout-rmsd-blank-cause/``. The
    setup checklist reaches exactly this combination: it re-reads the pose
    live, and a pose that fails that read can still carry glue atoms.
    """
    both = rv.rmsd_unavailable_reason(
        pose_parsed=False,
        resname="M1S",
        recorded_note="pose atoms do not match the docked ligand's SMILES",
        pose_glue_atoms=["CG0"],
    )
    assert rv.POSE_UNREADABLE_REASON in both, both
    assert "ring-closure pseudo-atoms (CG0)" in both, both
    assert "pose atoms do not match" in both, both

    # Control: the same facts without the glue atoms say one thing, not two.
    one = rv.rmsd_unavailable_reason(
        pose_parsed=False,
        resname="M1S",
        recorded_note="pose atoms do not match the docked ligand's SMILES",
        pose_glue_atoms=[],
    )
    assert "ring-closure" not in one, one
    assert both != one

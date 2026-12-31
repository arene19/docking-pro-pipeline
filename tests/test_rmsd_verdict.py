"""The wording a reference ligand gets when it has no RMSD.

No machine needed: these are the sentences every surface prints, so they are
asserted as an exact set rather than by membership. A probe that only checks
"some reason came back" cannot see two situations collapsing into one, which
is the whole defect this module exists to prevent.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from docking_pro.pipeline import rmsd_verdict as rv

#: Every situation the classifier is asked about, and the facts it is given.
SITUATIONS: dict[str, dict] = {
    "unreadable_pose": dict(
        pose_parsed=False,
        reference_resolved=True,
        recorded_note="pose atoms do not match the docked ligand's SMILES "
        "(ValueError: No matching found)",
    ),
    "no_crystal_chemistry": dict(
        pose_parsed=True,
        reference_resolved=False,
        reference_detail=rv.NO_NATIVE_CHEMISTRY_DETAIL.format(resname="DGX"),
    ),
    "no_crystal_ligand_named": dict(
        pose_parsed=True,
        reference_resolved=False,
        reference_detail=rv.NO_NATIVE_RESNAME_DETAIL,
    ),
    "no_crystal_structure": dict(
        pose_parsed=True,
        reference_resolved=False,
        reference_detail=rv.NO_NATIVE_STRUCTURE_DETAIL,
    ),
    "no_docked_pose": dict(pose_parsed=None, reference_resolved=True, pose_present=False),
    "unmeasurable": dict(pose_parsed=True, reference_resolved=True),
    "unmeasurable_unchecked": dict(pose_parsed=None, reference_resolved=True),
}


def test_no_two_situations_get_the_same_sentence() -> None:
    """Different situations, different sentences — the exact set, not membership.

    A reader who is told "no RMSD" learns nothing; one told the crystal
    ligand's chemistry would not resolve learns that the tool worked and there
    was nothing to compare with, which is the opposite conclusion from a pose
    that could not be read back.
    """
    sentences = {name: rv.rmsd_unavailable_reason(**facts) for name, facts in SITUATIONS.items()}
    collisions = {s for s in sentences.values() if list(sentences.values()).count(s) > 1}
    assert not collisions, f"two situations share a sentence: {collisions}"
    assert len(sentences) == 7, "a situation was added without a wording decision"


def test_each_situation_names_the_thing_that_was_missing() -> None:
    """The sentence has to say which, not merely that something went wrong."""
    reason = rv.rmsd_unavailable_reason(**SITUATIONS["unreadable_pose"])
    assert rv.POSE_UNREADABLE_REASON in reason
    assert "ValueError: No matching found" in reason, (
        "the validity check's own note is quoted, not reworded: " + reason
    )

    reason = rv.rmsd_unavailable_reason(**SITUATIONS["no_crystal_chemistry"])
    assert rv.NO_REFERENCE_POSE_REASON in reason
    assert "DGX" in reason, "which crystal ligand could not be resolved: " + reason

    assert rv.POSE_MISSING_REASON == rv.rmsd_unavailable_reason(
        **SITUATIONS["no_docked_pose"]
    )
    assert rv.UNMEASURABLE_REASON == rv.rmsd_unavailable_reason(**SITUATIONS["unmeasurable"])


def test_an_unchecked_pose_is_not_called_readable() -> None:
    """``pose_parsed`` of ``None`` is "not checked", never "read back fine".

    The two differ in whether anything is known about the pose at all, and the
    sentence for a checked one asserts that both structures were readable —
    a claim a run with no validity verdict has no evidence for.
    """
    checked = rv.rmsd_unavailable_reason(pose_parsed=True, reference_resolved=True)
    unchecked = rv.rmsd_unavailable_reason(pose_parsed=None, reference_resolved=True)
    assert checked != unchecked
    assert "both readable" in checked
    assert "both readable" not in unchecked
    assert "did not run" in unchecked


def test_an_unreadable_pose_without_a_note_still_says_which_situation() -> None:
    """A missing note must not silently downgrade the reason to another one."""
    reason = rv.rmsd_unavailable_reason(
        pose_parsed=False, reference_resolved=True, recorded_note="   "
    )
    assert reason == rv.POSE_UNREADABLE_REASON


def test_every_line_this_module_writes_starts_with_the_same_prefix() -> None:
    """One grep finds the run warning and the summary line alike."""
    reason = rv.rmsd_unavailable_reason(**SITUATIONS["unmeasurable"])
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

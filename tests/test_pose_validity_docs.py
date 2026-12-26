"""The pose-validity claims in code and in the docs must say the same thing.

Separate from ``tests/test_pose_validity.py`` on purpose: that module skips
wholesale when PoseBusters is absent, which is right for the behaviour tests
(there is nothing to check) and wrong for these — a docs/code divergence is
just as real in a checkout without the dependency, and a test that silently
stops running is how the two drift apart.

The specific trap this exists for: ``LIMITATIONS_BULLETS`` is append-at-the-end
and every PR in this wave collides there, so it gets resolved by hand, while
``docs/SCIENTIFIC_LIMITATIONS.md`` auto-merges. Resolving one by hand while the
other merges itself is the easy way to leave the pair out of step.
"""

from __future__ import annotations

from pathlib import Path

from docking_pro.export.limitations import LIMITATIONS_BULLETS
from docking_pro.pipeline.pose_validity import (
    POSE_INVALID_MARKER,
    POSE_STRAIN_COLUMN,
    POSE_VALID_COLUMN,
    POSE_VALIDITY_FAILURES_COLUMN,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _squashed(text: str) -> str:
    """Collapse whitespace, so a reflowed line is still the same sentence."""
    return " ".join(text.split())


def _bullets() -> str:
    return _squashed(" ".join(LIMITATIONS_BULLETS))


def _doc(name: str) -> str:
    return _squashed((REPO_ROOT / "docs" / name).read_text(encoding="utf-8"))


def test_the_bullets_carry_the_three_pose_columns() -> None:
    blob = _bullets()
    for column in (POSE_VALID_COLUMN, POSE_VALIDITY_FAILURES_COLUMN, POSE_STRAIN_COLUMN):
        assert column in blob, f"{column} is not in LIMITATIONS_BULLETS"


def test_the_bullets_say_a_valid_pose_can_still_be_the_wrong_pose() -> None:
    """The single most important caveat: passing is a floor, not a result."""
    blob = _bullets().lower()
    assert "not whether it is the right pose" in blob
    assert "wrong binding mode" in blob


def test_the_bullets_say_blank_is_not_a_pass() -> None:
    """An unchecked pose must never read as a valid one, on any surface."""
    assert "blank is not a pass" in _bullets().lower()


def test_the_bullets_say_a_failing_pose_is_marked_not_removed() -> None:
    blob = _bullets().lower()
    assert "marked, never removed or reordered" in blob


def test_the_bullets_call_strain_a_heuristic_and_keep_it_out_of_the_verdict() -> None:
    blob = _bullets()
    assert "heuristic force-field estimate" in blob
    assert f"NOT part of the {POSE_VALID_COLUMN} verdict" in blob


def test_the_bullets_say_prep_still_removes_metals_by_default() -> None:
    """The checks being metal-aware does not make the receptor right."""
    blob = _bullets()
    assert "removes metals and cofactors BY DEFAULT" in blob
    assert "keep metals and cofactors" in blob.lower()


def test_the_doc_makes_the_same_four_claims() -> None:
    """Each bullet above has its counterpart in SCIENTIFIC_LIMITATIONS.md."""
    doc = _doc("SCIENTIFIC_LIMITATIONS.md")
    assert "## Pose physical validity" in (REPO_ROOT / "docs" / "SCIENTIFIC_LIMITATIONS.md").read_text(
        encoding="utf-8"
    )
    assert "A physically valid pose can still be the wrong pose" in doc
    assert "Blank is not a pass" in doc
    assert "A failing pose is marked, never hidden" in doc
    assert "not comparable between ligands of different size" in doc
    assert "metal-aware" in doc
    assert "removes metals and cofactors by default" in doc.lower()


def test_the_doc_names_posebusters_and_the_decision_record() -> None:
    """Citing the checker is part of the claim; so is saying what is ours."""
    doc = _doc("SCIENTIFIC_LIMITATIONS.md")
    assert "PoseBusters" in doc
    assert "docs/decisions/POSE_VALIDITY_POSEBUSTERS.md" in doc
    assert (REPO_ROOT / "docs" / "decisions" / "POSE_VALIDITY_POSEBUSTERS.md").is_file()


def test_the_checklist_says_what_to_do_about_a_failure() -> None:
    """VALIDATION_CHECKLIST.md is the trust-it / re-prep-it / assay-it guide."""
    doc = _doc("VALIDATION_CHECKLIST.md")
    assert POSE_VALID_COLUMN in doc
    assert "keep metals and cofactors" in doc.lower()


def test_the_guide_explains_the_marker_a_user_will_see() -> None:
    """The marker text is a contract with the reader, not an internal string."""
    assert POSE_INVALID_MARKER in _doc("GUIDE.md")


def test_the_readme_states_the_tier() -> None:
    """Pose validity ships on every tier, so it carries no Feature gate."""
    readme = _squashed((REPO_ROOT / "README.md").read_text(encoding="utf-8"))
    assert "Pose physical validity (all tiers)" in readme

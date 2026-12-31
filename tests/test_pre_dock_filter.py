"""Tests for pre-dock PAINS / SA filtering."""

from __future__ import annotations

from docking_pro.chemistry.reference_ligands import WARFARIN_S_SMILES
from docking_pro.workflow.pre_dock_filter import filter_ligands_pre_dock

WARFARIN_S = WARFARIN_S_SMILES
ASPIRIN = "CC(=O)OC1=CC=CC=C1C(=O)O"


def test_warfarin_demo_bypasses_pains_filter() -> None:
    ligands = {"warfarin_S": WARFARIN_S, "aspirin": ASPIRIN}
    passed, skips = filter_ligands_pre_dock(ligands, skip_pains=True)
    assert "warfarin_S" in passed
    assert "aspirin" in passed
    assert not any("warfarin_S" in msg for msg in skips)


def test_skip_sa_disables_sa_gate() -> None:
    # Absurdly low threshold would reject everything if SA filter were on.
    ligands = {"aspirin": ASPIRIN}
    blocked, skips = filter_ligands_pre_dock(
        ligands, skip_pains=False, max_sa_score=0.01, skip_sa=False
    )
    assert "aspirin" not in blocked
    assert skips
    passed, no_skips = filter_ligands_pre_dock(
        ligands, skip_pains=False, max_sa_score=0.01, skip_sa=True
    )
    assert "aspirin" in passed
    assert not any("SA score" in msg for msg in no_skips)


# ---------------------------------------------------------------------------
# exempt: the judgement gates only (owner decision, 2026-12-31)
# ---------------------------------------------------------------------------

# Tetrodotoxin. The real SA scorer puts it at 7.14, over the 6.0 default;
# measured, not guessed, and asserted below so a scorer change cannot leave
# this test quietly testing nothing.
_SA_OVER_THRESHOLD = (
    "OC[C@]12[C@@H](O)[C@H](O)[C@@]3(O)[C@@H](O)[C@H]4O[C@](O)(N=C(N)N4)"
    "[C@@H]1[C@@H]3O2"
)


def test_sa_exempt_lifts_the_sa_gate_for_the_named_ligand() -> None:
    """A reference ligand is not judged on how hard it would be to make."""
    ligands = {"ordinary": "CCO", "probe_ref": _SA_OVER_THRESHOLD}

    passed, messages = filter_ligands_pre_dock(ligands)
    assert sorted(passed) == ["ordinary"], passed
    assert any("SA score 7.14 exceeds max 6.0" in m for m in messages), (
        "precondition: the SA gate must reject it unexempted, or this test "
        f"proves nothing: {messages}"
    )

    passed, messages = filter_ligands_pre_dock(ligands, sa_exempt={"probe_ref"})
    assert sorted(passed) == ["ordinary", "probe_ref"], passed
    assert messages == [], messages


def test_sa_exempt_does_not_lift_the_parse_check() -> None:
    """Nothing can dock a molecule RDKit cannot read, reference or not.

    The exemption is scoped to the two gates that ask whether a molecule is
    worth pursuing. Widening it to the parse check would turn an unreadable
    SMILES into a silent pass and then a failure much later, with the reason
    lost -- which is the whole class of defect #336, #337 and #341 closed.
    """
    passed, messages = filter_ligands_pre_dock(
        {"broken_ref": "not-a-smiles"}, sa_exempt={"broken_ref"}
    )
    assert passed == {}, passed
    assert messages == ["broken_ref: invalid SMILES"], messages


def test_sa_exempt_defaults_to_nothing() -> None:
    """Every existing caller keeps the behaviour it had."""
    ligands = {"probe_ref": _SA_OVER_THRESHOLD}
    assert filter_ligands_pre_dock(ligands) == filter_ligands_pre_dock(ligands, sa_exempt=())
    assert filter_ligands_pre_dock(ligands)[0] == {}


# Catechol: RDKit's PAINS catalog flags it as catechol_A(92). Not in
# PAINS_BYPASS_LIGAND_IDS, so it exercises the gate rather than the bypass list.
_PAINS_FLAGGED = "Oc1ccccc1O"


def test_sa_exempt_does_not_lift_the_pains_gate() -> None:
    """The SA gate only. PAINS still applies to a reference ligand.

    The owner's decision names synthetic accessibility. PAINS asks a different
    question -- whether the molecule interferes with assays -- and whether a
    crystal ligand should be judged on it has not been decided, so this pins
    what the code does today rather than quietly widening it. The consequence
    is live, not hypothetical: a co-crystal ligand containing a catechol is
    still dropped, and #341's warning is what says so. Reported to the owner;
    if they widen the decision, this test is the one to change.
    """
    ligands = {"catechol_ref": _PAINS_FLAGGED}

    for exempt in ((), {"catechol_ref"}):
        passed, messages = filter_ligands_pre_dock(
            ligands, skip_sa=True, sa_exempt=exempt
        )
        assert passed == {}, (exempt, passed)
        assert messages == ["catechol_ref: PAINS alert — catechol_A(92)"], (
            f"sa_exempt={exempt!r} changed the PAINS verdict: {messages}"
        )

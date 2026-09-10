"""Tests for pre-dock PAINS / SA filtering."""

from __future__ import annotations

from docking_pro.chemistry.reference_ligands import WARFARIN_S_SMILES
from docking_pro.workflow.pre_dock_filter import filter_ligands_pre_dock

WARFARIN_S = WARFARIN_S_SMILES
ASPIRIN = "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"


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

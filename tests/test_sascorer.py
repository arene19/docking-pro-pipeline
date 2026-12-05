"""Parametrized tests for synthetic accessibility scoring (P12-003 / P2-016)."""

from __future__ import annotations

import pytest

from docking_pro.chemistry.sascorer import calculate_sa_score

# Easy-to-synthesize building blocks (expected SA ~1–3).
EASY_SMILES = [
    "CCO",
    "CC(=O)O",
    "c1ccccc1",
]

# Complex peptide-like scaffold (observed SA ~6 in CI).
HARD_SMILES = [
    "CC(C)C[C@H](NC(=O)[C@H](CC1=CC=CC=C1)NC(=O)[C@H](CC(C)C)NC(=O)[C@H](CC2=CC=CC=C2)NC(=O)OC(C)(C)C)C(=O)N[C@@H](CCCNC(=N)N)C(=O)N[C@@H](CC(C)C)C(=O)N[C@@H](CC3=CC=C(O)C=C3)C(=O)N[C@@H](CO)C(=O)N[C@@H](CC(=O)O)C(=O)N[C@@H](CC4=CC=CC=C4)C(=O)O",
]

INVALID_SMILES = [
    "",
    "   ",
    "not_a_smiles",
    "C1C",  # unclosed ring
    "XxYyZz",
]


@pytest.mark.parametrize("smiles", EASY_SMILES)
def test_calculate_sa_score_easy_molecules(smiles: str) -> None:
    score = calculate_sa_score(smiles)
    assert score is not None
    assert 1.0 <= score <= 10.0
    assert score <= 4.0, f"expected easy synthesis for {smiles!r}, got {score}"


@pytest.mark.parametrize("smiles", HARD_SMILES)
def test_calculate_sa_score_hard_molecules(smiles: str) -> None:
    score = calculate_sa_score(smiles)
    assert score is not None
    assert 1.0 <= score <= 10.0
    assert score >= 5.0, f"expected harder synthesis for {smiles!r}, got {score}"


def test_calculate_sa_score_hard_exceeds_easy_examples() -> None:
    easy_scores = [calculate_sa_score(s) for s in EASY_SMILES]
    hard_score = calculate_sa_score(HARD_SMILES[0])
    assert hard_score is not None
    assert max(easy_scores) is not None
    assert hard_score > max(easy_scores)


@pytest.mark.parametrize("smiles", INVALID_SMILES)
def test_calculate_sa_score_invalid_returns_none(smiles: str) -> None:
    assert calculate_sa_score(smiles) is None

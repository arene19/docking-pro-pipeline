"""Tests for Dimorphite-DL protonation integration."""

from __future__ import annotations

import sys
from unittest.mock import patch

import pandas as pd
import pytest

from docking_pro.chemistry.protonation import (
    apply_dimorphite,
    apply_dimorphite_dominant,
    collapse_protonation_screening_results,
    dominant_state_at_ph,
    expand_ligands_with_protonation,
)
from docking_pro.pipeline.docking_engine import clear_run_warnings, consume_run_warnings

WARFARIN_NEUTRAL_OH = "CC(=O)C[C@@H](C1=CC=CC=C1)C2=C(O)C3=CC=CC=C3OC2=O"
WARFARIN_ENOLATE = "CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O"
ASPIRIN = "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"


def test_apply_dimorphite_returns_smiles_for_aspirin() -> None:
    pytest.importorskip("dimorphite_dl")
    states = apply_dimorphite(ASPIRIN, pH=7.4, max_states=2)
    assert states
    assert all(isinstance(s, str) and s for s in states)


def test_dominant_state_at_ph_prefers_deprotonated_for_acidic_sites() -> None:
    assert dominant_state_at_ph(7.07, 7.4) == "deprotonated"
    assert dominant_state_at_ph(3.5, 7.4) == "deprotonated"


def test_dominant_state_at_ph_prefers_protonated_for_basic_sites() -> None:
    assert dominant_state_at_ph(9.0, 7.4) == "protonated"


def test_apply_dimorphite_dominant_warfarin_enolate_at_ph_74() -> None:
    pytest.importorskip("dimorphite_dl")
    dominant = apply_dimorphite_dominant(WARFARIN_NEUTRAL_OH, pH=7.4)
    assert "[O-]" in dominant
    assert "c(O)" not in dominant.replace("[O-]", "")


def test_apply_dimorphite_dominant_only_returns_single_state() -> None:
    pytest.importorskip("dimorphite_dl")
    states = apply_dimorphite(WARFARIN_NEUTRAL_OH, pH=7.4, max_states=2, dominant_only=True)
    assert len(states) == 1
    assert "[O-]" in states[0]


def test_expand_ligands_dominant_only_keeps_original_name() -> None:
    pytest.importorskip("dimorphite_dl")
    expanded = expand_ligands_with_protonation(
        {"warfarin_S": WARFARIN_NEUTRAL_OH},
        pH=7.4,
        max_states=2,
        dominant_only=True,
    )
    assert set(expanded) == {"warfarin_S"}
    assert "[O-]" in expanded["warfarin_S"]


def test_expand_ligands_without_dominant_only_can_split_protomers() -> None:
    pytest.importorskip("dimorphite_dl")
    expanded = expand_ligands_with_protonation(
        {"warfarin_S": WARFARIN_NEUTRAL_OH},
        pH=7.4,
        max_states=2,
        dominant_only=False,
    )
    assert len(expanded) >= 2
    assert any(key.endswith("_prot_1") or key.endswith("_prot_2") for key in expanded)


def test_apply_dimorphite_dominant_aspirin_carboxylate() -> None:
    pytest.importorskip("dimorphite_dl")
    dominant = apply_dimorphite_dominant(ASPIRIN, pH=7.4)
    assert "[O-]" in dominant


def test_collapse_protonation_prefers_best_cnn_affinity() -> None:
    """With GNINA the highest CNN affinity (pK) wins, even against a better Vina score (D2)."""
    df = pd.DataFrame(
        [
            {"ligand_name": "lig_prot_1", "best_affinity": -9.5, "best_cnn_affinity": 6.0},
            {"ligand_name": "lig_prot_2", "best_affinity": -8.0, "best_cnn_affinity": 7.5},
        ]
    )
    collapsed = collapse_protonation_screening_results(df, scoring_engine="gnina")
    assert len(collapsed) == 1
    assert collapsed.iloc[0]["ligand_name"] == "lig"
    assert collapsed.iloc[0]["best_cnn_affinity"] == 7.5


def test_collapse_protonation_raises_without_score_columns() -> None:
    df = pd.DataFrame([{"ligand_name": "lig_prot_1", "success": True}])
    with pytest.raises(ValueError):
        collapse_protonation_screening_results(df)


def test_collapse_protonation_cnn_only_sorts_before_dedup() -> None:
    """P2-001: GNINA-only rows must sort on best_cnn_affinity, not keep input order.

    CNN affinity is a pK: the higher value is the better protomer (D2).
    """
    df = pd.DataFrame(
        [
            {"ligand_name": "lig_prot_1", "best_cnn_affinity": 6.0},
            {"ligand_name": "lig_prot_2", "best_cnn_affinity": 7.5},
        ]
    )
    collapsed = collapse_protonation_screening_results(df)
    assert len(collapsed) == 1
    assert collapsed.iloc[0]["ligand_name"] == "lig"
    assert collapsed.iloc[0]["best_cnn_affinity"] == 7.5


def _fake_dimorphite_module(variants: list[str]):
    module = type(sys)("dimorphite_dl")
    module.protonate_smiles = lambda *args, **kwargs: variants
    return module


def test_apply_dimorphite_warns_when_no_variants_returned() -> None:
    """Silent fallback to un-protonated SMILES must surface as a run warning."""
    clear_run_warnings()
    with patch.dict("sys.modules", {"dimorphite_dl": _fake_dimorphite_module([])}):
        states = apply_dimorphite("CCO", pH=7.4, max_states=2)

    assert states == ["CCO"]
    warnings = consume_run_warnings()
    assert any("no protonation states" in w and "CCO" in w for w in warnings)


def test_apply_dimorphite_warns_on_max_states_truncation() -> None:
    """Discarding extra plausible protonation states must surface as a run warning."""
    clear_run_warnings()
    with patch.dict(
        "sys.modules", {"dimorphite_dl": _fake_dimorphite_module(["CCO", "CC[O-]", "CC[OH2+]"])}
    ):
        with patch(
            "docking_pro.chemistry.protonation.apply_dimorphite_dominant",
            return_value="CC[O-]",
        ):
            states = apply_dimorphite("CCO", pH=7.4, max_states=2)

    assert states[0] == "CC[O-]"
    assert len(states) == 2
    assert "CC[O-]" in states
    warnings = consume_run_warnings()
    assert any("preferring the dominant protomer" in w and "CC[O-]" in w for w in warnings)

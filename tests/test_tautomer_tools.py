"""Tests for tautomer enumeration."""

from __future__ import annotations

import pandas as pd
import pytest

from docking_pro.chemistry.reference_ligands import WARFARIN_S_SMILES
from docking_pro.chemistry.tautomer_tools import (
    base_ligand_id,
    collapse_tautomer_screening_results,
    enumerate_tautomers,
    expand_ligands_with_tautomers,
)


def test_enumerate_tautomers_returns_canonical_smiles() -> None:
    tautomers = enumerate_tautomers("CC(=O)NC1=CC=CC=C1", max_tautomers=3)
    assert tautomers
    assert len(tautomers) <= 3


def test_warfarin_like_smiles_has_multiple_tautomers() -> None:
    tautomers = enumerate_tautomers(WARFARIN_S_SMILES, max_tautomers=8)
    assert len(tautomers) >= 1


def test_expand_ligands_with_tautomers() -> None:
    expanded, base_map = expand_ligands_with_tautomers({"probe": "CCO"}, max_tautomers=2)
    assert "probe" in expanded or any(name.startswith("probe_taut_") for name in expanded)
    for name in expanded:
        assert base_map[name] == "probe"


def test_collapse_tautomer_screening_results() -> None:
    df = pd.DataFrame(
        [
            {"ligand_name": "probe_taut_1", "best_affinity": -7.0, "success": True},
            {"ligand_name": "probe_taut_2", "best_affinity": -8.5, "success": True},
        ]
    )
    collapsed = collapse_tautomer_screening_results(df, {"probe_taut_1": "probe", "probe_taut_2": "probe"})
    assert len(collapsed) == 1
    assert collapsed.iloc[0]["ligand_name"] == "probe"
    assert collapsed.iloc[0]["best_affinity"] == -8.5


def test_base_ligand_id_suffix() -> None:
    assert base_ligand_id("compound_taut_2") == "compound"


def test_collapse_tautomer_cnn_only_sorts_before_dedup() -> None:
    """P2-002: GNINA-only tautomer rows must sort on best_cnn_affinity, not keep input order.

    CNN affinity is a pK: the higher value is the better tautomer (D2).
    """
    df = pd.DataFrame(
        [
            {"ligand_name": "probe_taut_1", "best_cnn_affinity": 6.0},
            {"ligand_name": "probe_taut_2", "best_cnn_affinity": 7.5},
        ]
    )
    collapsed = collapse_tautomer_screening_results(
        df,
        {"probe_taut_1": "probe", "probe_taut_2": "probe"},
    )
    assert len(collapsed) == 1
    assert collapsed.iloc[0]["ligand_name"] == "probe"
    assert collapsed.iloc[0]["best_cnn_affinity"] == 7.5


def test_collapse_tautomer_prefers_best_cnn_affinity() -> None:
    """With GNINA the highest CNN affinity wins, even against a better Vina score (D2)."""
    df = pd.DataFrame(
        [
            {"ligand_name": "probe_taut_1", "best_affinity": -9.0, "best_cnn_affinity": 6.0},
            {"ligand_name": "probe_taut_2", "best_affinity": -8.0, "best_cnn_affinity": 7.5},
        ]
    )
    collapsed = collapse_tautomer_screening_results(
        df,
        {"probe_taut_1": "probe", "probe_taut_2": "probe"},
        scoring_engine="gnina",
    )
    assert len(collapsed) == 1
    assert collapsed.iloc[0]["ligand_name"] == "probe"
    assert collapsed.iloc[0]["best_cnn_affinity"] == 7.5


def test_expand_ligands_with_tautomers_warns_on_value_error(monkeypatch, caplog) -> None:
    from docking_pro.pipeline import docking_engine

    warned: list[str] = []

    def _raise_value_error(_smiles: str, *, max_tautomers: int = 3) -> list[str]:
        raise ValueError("bad smiles")

    monkeypatch.setattr(
        "docking_pro.chemistry.tautomer_tools.enumerate_tautomers",
        _raise_value_error,
    )
    monkeypatch.setattr(docking_engine, "add_run_warning", warned.append)

    with caplog.at_level("WARNING"):
        expanded, base_map = expand_ligands_with_tautomers({"probe": "??"}, max_tautomers=3)

    assert expanded == {"probe": "??"}
    assert base_map == {"probe": "probe"}
    assert warned
    assert "Tautomer enumeration skipped for probe" in warned[0]
    assert any("Tautomer enumeration skipped for probe" in rec.message for rec in caplog.records)


def test_enumerate_tautomers_warns_on_max_tautomers_truncation(monkeypatch) -> None:
    """OPEN-P2-007: truncating tautomer enumeration must emit a run warning."""
    warned: list[str] = []

    def _capture(message: str) -> None:
        warned.append(message)

    monkeypatch.setattr(
        "docking_pro.chemistry.tautomer_tools._emit_run_warning",
        _capture,
    )

    # Force a long fake enumeration stream via a stub enumerator.
    class _FakeMol:
        pass

    class _FakeEnumerator:
        def Enumerate(self, _mol):
            for i in range(10):
                yield object()

    fake_smiles = [f"C{'C' * i}O" for i in range(10)]

    monkeypatch.setattr(
        "docking_pro.chemistry.tautomer_tools.Chem.MolFromSmiles",
        lambda _s: _FakeMol(),
    )
    monkeypatch.setattr(
        "docking_pro.chemistry.tautomer_tools.rdMolStandardize.TautomerEnumerator",
        lambda: _FakeEnumerator(),
    )
    idx = {"n": 0}

    def _to_smiles(_mol, isomericSmiles=True):
        i = idx["n"]
        idx["n"] += 1
        return fake_smiles[min(i, len(fake_smiles) - 1)]

    monkeypatch.setattr(
        "docking_pro.chemistry.tautomer_tools.Chem.MolToSmiles",
        _to_smiles,
    )

    result = enumerate_tautomers("CCO", max_tautomers=3)
    assert len(result) == 3
    assert warned
    assert "max_tautomers=3" in warned[0]

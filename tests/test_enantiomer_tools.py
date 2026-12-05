"""Tests for enantiomer pair generation."""

from __future__ import annotations

import pytest

from docking_pro.chemistry.enantiomer_tools import (
    canonicalize_ligand_smiles,
    enumerate_stereoisomers,
    enumerate_undefined_stereoisomers,
    generate_rs_enantiomer_pair,
)
from docking_pro.chemistry.reference_ligands import WARFARIN_S_SMILES


def test_canonicalize_smiles():
    result = canonicalize_ligand_smiles("CCO")
    assert result == "CCO"


def test_generate_rs_pair():
    pair = generate_rs_enantiomer_pair("warfarin", WARFARIN_S_SMILES)
    assert pair.r_name.endswith("_R")
    assert pair.s_name.endswith("_S")
    assert pair.r_smiles
    assert pair.s_smiles


def test_enumerate_undefined_stereoisomers_uses_cip_not_index() -> None:
    """BETA-SCI-004: two isomers must be labeled by CIP, not enumeration order."""
    entries = enumerate_undefined_stereoisomers("halo", "FC(Cl)Br", max_isomers=4)
    assert len(entries) == 2
    names = {name for name, _ in entries}
    assert names == {"halo_R", "halo_S"}
    by_name = dict(entries)
    from rdkit import Chem

    from docking_pro.chemistry.enantiomer_tools import _primary_cip

    assert _primary_cip(Chem.MolFromSmiles(by_name["halo_R"])) == "R"
    assert _primary_cip(Chem.MolFromSmiles(by_name["halo_S"])) == "S"


def test_enumerate_undefined_stereoisomers_cip_ignores_enum_order(monkeypatch) -> None:
    """Even when S is enumerated first, CIP still assigns _R/_S correctly."""
    from rdkit import Chem
    from docking_pro.chemistry import enantiomer_tools as et

    s_mol = Chem.MolFromSmiles("F[C@@H](Cl)Br")
    r_mol = Chem.MolFromSmiles("F[C@H](Cl)Br")
    Chem.AssignStereochemistry(s_mol, cleanIt=True, force=True)
    Chem.AssignStereochemistry(r_mol, cleanIt=True, force=True)
    monkeypatch.setattr(et, "EnumerateStereoisomers", lambda *_a, **_k: [s_mol, r_mol])
    entries = et.enumerate_undefined_stereoisomers("halo", "FC(Cl)Br", max_isomers=4)
    by_name = dict(entries)
    assert et._primary_cip(Chem.MolFromSmiles(by_name["halo_R"])) == "R"
    assert et._primary_cip(Chem.MolFromSmiles(by_name["halo_S"])) == "S"


def test_enumerate_undefined_stereoisomers_falls_back_to_iso_without_cip(monkeypatch) -> None:
    """When CIP cannot be assigned for a 2-isomer set, use iso1/iso2 — never false R/S."""
    from docking_pro.chemistry import enantiomer_tools as et

    monkeypatch.setattr(et, "_primary_cip", lambda _mol: None)
    monkeypatch.setattr(et, "_cip_suffix", lambda _mol: "")
    entries = et.enumerate_undefined_stereoisomers("x", "FC(Cl)Br", max_isomers=4)
    names = {name for name, _ in entries}
    assert names == {"x_iso1", "x_iso2"}


def test_enumerate_assigned_ephedrine_all_four_isomers() -> None:
    entries = enumerate_stereoisomers("ephedrine", "C[C@H](O)[C@H](C)N", max_isomers=16)
    suffixes = {name.split("_", 1)[1] for name, _smi in entries}
    assert len(entries) == 4
    assert suffixes == {"SR", "RR", "SS", "RS"} or all(len(s) == 2 and set(s) <= {"R", "S"} for s in suffixes)



def test_generate_rs_pair_warns_on_undefined_multicenter_stereo() -> None:
    pair = generate_rs_enantiomer_pair("mixed", "FC(Cl)C(Br)I")
    assert pair.r_smiles
    assert pair.s_smiles
    assert pair.r_smiles != pair.s_smiles
    assert any("unspecified" in w.lower() or "2^" in w for w in pair.warnings)


def test_generate_rs_pair_warns_on_single_undefined_center() -> None:
    pair = generate_rs_enantiomer_pair("halomethane", "FC(Cl)Br")
    assert pair.r_name.endswith("_R")
    assert pair.s_name.endswith("_S")
    assert pair.r_smiles != pair.s_smiles
    assert any("unspecified" in w.lower() or "stereoisomer" in w.lower() for w in pair.warnings)

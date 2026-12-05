"""Parent ligand peel / enumerant helpers (BETA-SCI-012 / SCI-013)."""

from __future__ import annotations

from docking_pro.export.ligand_provenance import (
    is_enumerant_of,
    resolve_enum_type,
    resolve_parent_ligand_id,
)


def test_resolve_parent_peels_stacked_prot_taut() -> None:
    assert resolve_parent_ligand_id("lig_prot_1_taut_2") == "lig"
    assert resolve_parent_ligand_id("lig_taut_1_prot_2") == "lig"


def test_resolve_parent_peels_stereo_and_iso() -> None:
    assert resolve_parent_ligand_id("warfarin_S") == "warfarin"
    assert resolve_parent_ligand_id("compound_iso2") == "compound"


def test_is_enumerant_rejects_bare_prefix() -> None:
    assert is_enumerant_of("warfarin", "warfarin_prot_1")
    assert is_enumerant_of("warfarin", "warfarin_S")
    assert not is_enumerant_of("warfarin", "warfarin_extra")
    assert not is_enumerant_of("warfarin", "warfarinX")


def test_enum_type_classification() -> None:
    assert resolve_enum_type("a_taut_1") == "tautomer"
    assert resolve_enum_type("a_prot_1") == "protomer"
    assert resolve_enum_type("a_R") == "stereoisomer"
    assert resolve_enum_type("a") == "original"

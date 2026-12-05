"""Tests for covalent warhead presets."""

from __future__ import annotations

import pytest

from docking_pro.chemistry.warhead_presets import (
    build_conjugate_smiles,
    get_warhead_preset,
    list_warhead_presets,
    resolve_tether_options,
    validate_warhead_name,
)


def test_get_acrylamide_preset() -> None:
    preset = get_warhead_preset("acrylamide")
    assert preset is not None
    assert preset.target_residue_types == ("CYS",)


def test_build_acrylamide_cys_conjugate() -> None:
    smiles = build_conjugate_smiles("C=CC(=O)Nc1ccccc1", "acrylamide", residue_type="CYS")
    assert "S" in smiles
    assert len(smiles) > 10


def test_build_conjugate_rejects_missing_warhead() -> None:
    with pytest.raises(ValueError, match="does not contain warhead"):
        build_conjugate_smiles("CCO", "acrylamide", residue_type="CYS")


def test_validate_warhead_name() -> None:
    assert validate_warhead_name("acrylamide")
    assert validate_warhead_name("custom")
    assert not validate_warhead_name("unknown")


def test_resolve_tether_options_from_preset() -> None:
    smarts, indices = resolve_tether_options("acrylamide")
    assert smarts == "SCC"
    assert indices == (3, 2)


# --- P2-014: tightened acrylamide SMARTS must reject non-terminal/substituted
# alpha,beta-unsaturated amides that are not genuine covalent-warhead acrylamides. ---


def test_acrylamide_rejects_substituted_terminal_carbon() -> None:
    """Crotonamide-style (methyl-substituted terminal alkene carbon) must not match."""
    with pytest.raises(ValueError, match="does not contain warhead"):
        build_conjugate_smiles("CC=CC(=O)Nc1ccccc1", "acrylamide", residue_type="CYS")


def test_acrylamide_rejects_cinnamide_style() -> None:
    """Cinnamide (aryl-substituted terminal alkene carbon) must not match."""
    with pytest.raises(ValueError, match="does not contain warhead"):
        build_conjugate_smiles("c1ccccc1C=CC(=O)Nc1ccccc1", "acrylamide", residue_type="CYS")


def test_acrylamide_accepts_genuine_terminal_warhead() -> None:
    smiles = build_conjugate_smiles("C=CC(=O)NCc1ccccc1", "acrylamide", residue_type="CYS")
    assert "S" in smiles


# --- P2-013: multiple distinct reaction products must not be silently collapsed. ---


def test_build_conjugate_symmetric_bis_warhead_is_unambiguous() -> None:
    """Reacting either site of a symmetric bis-acrylamide gives one canonical product."""
    smiles = build_conjugate_smiles(
        "C=CC(=O)Nc1ccc(NC(=O)C=C)cc1", "acrylamide", residue_type="CYS"
    )
    assert "S" in smiles


def test_build_conjugate_asymmetric_bis_warhead_raises_ambiguous() -> None:
    """Reacting different sites of an asymmetric bis-acrylamide gives distinct products."""
    with pytest.raises(ValueError, match="distinct conjugate products"):
        build_conjugate_smiles(
            "C=CC(=O)Nc1ccc(Cl)c(NC(=O)C=C)c1", "acrylamide", residue_type="CYS"
        )


# --- P2-015: chloroacetamide preset, custom tether overrides, non-CYS rejection. ---


def test_get_chloroacetamide_preset() -> None:
    preset = get_warhead_preset("chloroacetamide")
    assert preset is not None
    assert preset.target_residue_types == ("CYS",)


def test_build_chloroacetamide_cys_conjugate() -> None:
    smiles = build_conjugate_smiles("ClCC(=O)Nc1ccccc1", "chloroacetamide", residue_type="CYS")
    assert "S" in smiles
    assert "Cl" not in smiles


def test_build_conjugate_rejects_non_cys_residue() -> None:
    with pytest.raises(ValueError, match="targets"):
        build_conjugate_smiles("C=CC(=O)Nc1ccccc1", "acrylamide", residue_type="SER")


def test_resolve_tether_options_custom_override() -> None:
    smarts, indices = resolve_tether_options(
        "acrylamide", {"tether_smarts": "SCCC", "tether_smarts_indices": (4, 3)}
    )
    assert smarts == "SCCC"
    assert indices == (4, 3)


def test_resolve_tether_options_custom_warhead_requires_override() -> None:
    with pytest.raises(ValueError, match="Custom warhead requires"):
        resolve_tether_options("custom")


def test_list_warhead_presets_includes_both_presets() -> None:
    names = {preset.name for preset in list_warhead_presets()}
    assert names == {"acrylamide", "chloroacetamide"}

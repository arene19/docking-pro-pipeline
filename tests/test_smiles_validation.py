"""Tests for SMILES validation."""

from docking_pro.validation.smiles_validator import validate_smiles


def test_valid_smiles():
    result = validate_smiles("CCO")
    assert result.ok
    assert result.canonical_smiles == "CCO"


def test_invalid_smiles():
    result = validate_smiles("C(C")
    assert not result.ok
    assert "parentheses" in result.message.lower()


def test_empty_smiles():
    result = validate_smiles("   ")
    assert not result.ok

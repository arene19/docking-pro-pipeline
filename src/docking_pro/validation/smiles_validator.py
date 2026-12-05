"""SMILES validation with user-friendly error messages."""

from __future__ import annotations

from dataclasses import dataclass

from rdkit import Chem

from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

# Fixed user-facing copy (P5-011) — never interpolate library exception text.
SMILES_SANITIZE_FAILED = (
    "SMILES failed chemical sanitization. Check valence, aromaticity, and charged atoms."
)


@dataclass
class ValidationResult:
    """Outcome of an input validation check."""

    ok: bool
    message: str = ""
    canonical_smiles: str | None = None


def validate_smiles(smiles: str) -> ValidationResult:
    """Validate a SMILES string and return a friendly error if invalid."""
    text = (smiles or "").strip()
    if not text:
        return ValidationResult(False, "SMILES cannot be empty. Paste a structure such as CCO or upload a CSV.")

    if text.count("(") != text.count(")"):
        return ValidationResult(
            False,
            "Unbalanced parentheses in SMILES. Check that every '(' has a matching ')'.",
        )
    if text.count("[") != text.count("]"):
        return ValidationResult(
            False,
            "Unbalanced square brackets in SMILES. Check charged or isotope atoms like [N+].",
        )

    mol = Chem.MolFromSmiles(text, sanitize=False)
    if mol is None:
        return ValidationResult(
            False,
            "RDKit could not parse this SMILES. Verify atom symbols, bond orders, and stereochemistry tags.",
        )

    try:
        Chem.SanitizeMol(mol)
    except Exception as exc:
        logger.warning("SMILES sanitization failed: %s", exc)
        return ValidationResult(False, SMILES_SANITIZE_FAILED)

    return ValidationResult(True, "Valid SMILES", Chem.MolToSmiles(mol))

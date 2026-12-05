"""PDB file validation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from Bio.PDB import PDBParser

from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

MAX_PDB_BYTES = 50 * 1024 * 1024

# Fixed user-facing copy (P5-011) — never interpolate library exception text.
PDB_PARSE_FAILED = (
    "PDB structure could not be parsed. Upload a standard PDB with ATOM/HETATM records."
)


@dataclass
class ValidationResult:
    ok: bool
    message: str = ""
    atom_count: int = 0
    chain_ids: list[str] | None = None


def validate_pdb_file(path: str | Path, max_bytes: int = MAX_PDB_BYTES) -> ValidationResult:
    """Validate an uploaded or on-disk PDB file."""
    pdb_path = Path(path)
    if not pdb_path.exists():
        return ValidationResult(False, f"PDB file not found: {pdb_path.name}")

    size = pdb_path.stat().st_size
    if size == 0:
        return ValidationResult(False, "The uploaded PDB file is empty.")
    if size > max_bytes:
        return ValidationResult(False, f"PDB file is too large ({size // (1024 * 1024)} MB). Limit is 50 MB.")

    atom_lines = 0
    with open(pdb_path, encoding="utf-8", errors="ignore") as handle:
        for line in handle:
            if line.startswith(("ATOM", "HETATM")):
                atom_lines += 1

    if atom_lines == 0:
        return ValidationResult(
            False,
            "No ATOM/HETATM records found. Upload a standard PDB file, not mmCIF or a text export.",
        )

    try:
        parser = PDBParser(QUIET=True)
        structure = parser.get_structure(pdb_path.stem, str(pdb_path))
        chains = sorted({chain.id for model in structure for chain in model})
    except Exception as exc:
        logger.warning("PDB parse failed for %s: %s", pdb_path.name, exc)
        return ValidationResult(False, PDB_PARSE_FAILED)

    if not chains:
        return ValidationResult(False, "No protein chains detected in this PDB file.")

    return ValidationResult(True, "Valid PDB file", atom_count=atom_lines, chain_ids=chains)

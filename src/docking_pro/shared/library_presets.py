"""Library screening preset merge helper (Streamlit-free)."""

from __future__ import annotations

from typing import Any


def merge_preset_into_library(
    ligands: dict[str, Any],
    preset_rows: list[dict[str, Any]],
) -> tuple[dict[str, Any], int, int]:
    """Merge preset rows into station library ligands; skip existing IDs.

    Each new entry is ``{smiles, active: True}`` (same shape as CSV import).
    Existing IDs are left unchanged (no overwrite).

    Returns:
        ``(merged_ligands, n_added, n_skipped)``
    """
    merged = dict(ligands)
    added = 0
    skipped = 0
    for row in preset_rows:
        ligand_id = str(row["ligand_id"]).strip()
        smiles = str(row["smiles"]).strip()
        if not ligand_id or not smiles:
            continue
        if ligand_id in merged:
            skipped += 1
            continue
        merged[ligand_id] = {"smiles": smiles, "active": True}
        added += 1
    return merged, added, skipped

"""Detect duplicate canonical SMILES in the ligand library."""

from __future__ import annotations

from typing import Any

from docking_pro.pipeline.config_utils import active_ligand_names, canonicalize_smiles, get_smiles, is_active


def find_duplicate_smiles(ligands: dict[str, Any], *, active_only: bool = True) -> list[tuple[str, str, list[str]]]:
    """
    Return groups of ligands sharing the same canonical SMILES.

    Each item is (canonical_smiles, example_name, [all_names]).
    """
    groups: dict[str, list[str]] = {}
    names = active_ligand_names(ligands) if active_only else list((ligands or {}).keys())

    for name in names:
        entry = (ligands or {}).get(name)
        if active_only and not is_active(entry):
            continue
        smi = get_smiles(entry)
        if not smi:
            continue
        canon = canonicalize_smiles(str(smi))
        if not canon:
            continue
        groups.setdefault(canon, []).append(name)

    duplicates: list[tuple[str, str, list[str]]] = []
    for canon, ligand_names in groups.items():
        if len(ligand_names) > 1:
            duplicates.append((canon, ligand_names[0], sorted(ligand_names)))
    return duplicates


def dedupe_ligands_by_canonical_smiles(ligands: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """Keep the first ligand name per canonical SMILES; return deduped map and skip messages."""
    seen: dict[str, str] = {}
    deduped: dict[str, str] = {}
    messages: list[str] = []

    for name, smiles in ligands.items():
        canon = canonicalize_smiles(str(smiles))
        if not canon:
            deduped[name] = smiles
            continue
        keeper = seen.get(canon)
        if keeper is not None:
            messages.append(f"Duplicate canonical SMILES skipped: {name} (same as {keeper})")
            continue
        seen[canon] = name
        deduped[name] = smiles

    return deduped, messages

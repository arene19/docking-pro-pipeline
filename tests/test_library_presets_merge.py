"""Unit tests for Library screening preset merge / dedupe helper."""

from __future__ import annotations

from docking_pro.ui.components.library_presets_panel import merge_preset_into_library


def test_merge_preset_adds_new_ligands() -> None:
    existing = {"keep_me": {"smiles": "C", "active": True}}
    rows = [
        {"ligand_id": "PRESET_FRAG_001", "smiles": "CCO"},
        {"ligand_id": "PRESET_FRAG_002", "smiles": "CCC"},
    ]
    merged, added, skipped = merge_preset_into_library(existing, rows)
    assert added == 2
    assert skipped == 0
    assert merged["keep_me"]["smiles"] == "C"
    assert merged["PRESET_FRAG_001"] == {"smiles": "CCO", "active": True}
    assert merged["PRESET_FRAG_002"] == {"smiles": "CCC", "active": True}
    # Caller dict unchanged
    assert "PRESET_FRAG_001" not in existing


def test_merge_preset_skips_duplicate_ids_without_overwrite() -> None:
    existing = {
        "PRESET_FRAG_001": {"smiles": "OLD", "active": False},
        "other": {"smiles": "N", "active": True},
    }
    rows = [
        {"ligand_id": "PRESET_FRAG_001", "smiles": "NEW"},
        {"ligand_id": "PRESET_FRAG_002", "smiles": "CCO"},
    ]
    merged, added, skipped = merge_preset_into_library(existing, rows)
    assert added == 1
    assert skipped == 1
    assert merged["PRESET_FRAG_001"] == {"smiles": "OLD", "active": False}
    assert merged["PRESET_FRAG_002"] == {"smiles": "CCO", "active": True}


def test_merge_preset_all_duplicates_reports_zero_added() -> None:
    existing = {"PRESET_DRUG_001": {"smiles": "C", "active": True}}
    rows = [{"ligand_id": "PRESET_DRUG_001", "smiles": "CCO"}]
    merged, added, skipped = merge_preset_into_library(existing, rows)
    assert added == 0
    assert skipped == 1
    assert merged["PRESET_DRUG_001"]["smiles"] == "C"

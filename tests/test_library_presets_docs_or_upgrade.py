"""Lightweight checks that Library presets upgrade/docs/env wiring is present."""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.licensing.tier_manager import Feature, TierManager
from docking_pro.ui.components.upgrade_panel import TIER_COMPARISON_ROWS

ROOT = Path(__file__).resolve().parents[1]


def test_upgrade_panel_includes_library_presets_row() -> None:
    featured = {row[4] for row in TIER_COMPARISON_ROWS if row[4] is not None}
    assert Feature.LIBRARY_PRESETS in featured
    labels = {row[0] for row in TIER_COMPARISON_ROWS}
    assert "Library screening presets" in labels
    row = next(r for r in TIER_COMPARISON_ROWS if r[4] is Feature.LIBRARY_PRESETS)
    assert row[1] == "Teaser" and row[2] == "✓" and row[3] == "✓"


def test_library_presets_enabled_for_pro_and_enterprise(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    assert TierManager.from_env().is_feature_enabled(Feature.LIBRARY_PRESETS) is True

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    assert TierManager.from_env().is_feature_enabled(Feature.LIBRARY_PRESETS) is True


def test_library_presets_disabled_for_academic(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    assert TierManager.from_env().is_feature_enabled(Feature.LIBRARY_PRESETS) is False


def test_library_presets_doc_has_ui_paths_and_non_claims() -> None:
    text = (ROOT / "docs" / "LIBRARY_PRESETS.md").read_text(encoding="utf-8")
    assert "Ligands → Load screening preset" in text
    assert "Fragment-like demo" in text
    assert "Drug-like mini set" in text
    assert "Diversity POC set" in text
    assert "SCIENTIFIC_LIMITATIONS.md" in text
    assert "not** validated screening" in text.lower() or "not validated screening" in text.lower()
    assert "DUD-E" in text
    assert "(Chat 3)" not in text


def test_customer_install_points_at_library_presets_docs() -> None:
    text = (ROOT / "CUSTOMER_INSTALL.md").read_text(encoding="utf-8")
    assert "docs/LIBRARY_PRESETS.md" in text


def test_env_templates_note_library_presets() -> None:
    for name in (".env.customer.pro", ".env.customer.enterprise"):
        if not (ROOT / name).is_file():
            # Gitignored, so no worktree has it, nor the container leg that mounts
            # one. Only a run in the main checkout covers this; no routine leg does.
            pytest.skip(f"{name} not present (gitignored local template)")
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "Feature.LIBRARY_PRESETS" in text
        assert "docs/LIBRARY_PRESETS.md" in text


def test_pack_init_reexports_helpers() -> None:
    from docking_pro import library_presets

    assert hasattr(library_presets, "DISCLAIMER")
    assert hasattr(library_presets, "LibraryPresetMeta")
    assert hasattr(library_presets, "get_preset")
    assert hasattr(library_presets, "list_presets")
    assert hasattr(library_presets, "load_preset_ligands")
    assert hasattr(library_presets, "load_preset_ligands_df")
    assert "list_presets" in library_presets.__all__
    assert "load_preset_ligands" in library_presets.__all__

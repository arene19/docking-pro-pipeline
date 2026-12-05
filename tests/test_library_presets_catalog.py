"""Catalog + loader tests for Library screening presets."""

from __future__ import annotations

import pytest

from docking_pro.library_presets import (
    DISCLAIMER,
    LibraryPresetMeta,
    get_preset,
    list_presets,
    load_preset_ligands,
    load_preset_ligands_df,
)
from docking_pro.library_presets.catalog import preset_csv_path


EXPECTED = {
    "fragment_like_demo": ("PRESET_FRAG_", 24),
    "drug_like_mini": ("PRESET_DRUG_", 24),
    "diversity_poc": ("PRESET_DIV_", 24),
}


def test_list_presets_returns_three_demo_metas() -> None:
    presets = list_presets()
    assert len(presets) == 3
    assert all(isinstance(p, LibraryPresetMeta) for p in presets)
    assert all(p.is_demo is True for p in presets)
    assert all(p.disclaimer == DISCLAIMER for p in presets)
    assert {p.id for p in presets} == set(EXPECTED)


@pytest.mark.parametrize("preset_id", list(EXPECTED))
def test_n_ligands_matches_csv_row_count(preset_id: str) -> None:
    meta = get_preset(preset_id)
    prefix, n = EXPECTED[preset_id]
    assert meta.id_prefix == prefix
    assert meta.n_ligands == n
    # Header + n data rows
    lines = preset_csv_path(preset_id).read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) - 1 == meta.n_ligands


@pytest.mark.parametrize("preset_id", list(EXPECTED))
def test_load_preset_ligands_count_prefix_and_smiles(monkeypatch, preset_id: str) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    prefix, n = EXPECTED[preset_id]
    rows = load_preset_ligands(preset_id)
    assert len(rows) == n
    for row in rows:
        assert set(row) == {"ligand_id", "smiles"}
        assert row["ligand_id"].startswith(prefix)
        assert row["smiles"].strip()


def test_load_preset_ligands_df_columns(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    df = load_preset_ligands_df("fragment_like_demo")
    assert list(df.columns) == ["ligand_id", "smiles"]
    assert len(df) == 24


def test_load_preset_ligands_permission_error_when_feature_off(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    with pytest.raises(PermissionError, match="LIBRARY_PRESETS"):
        load_preset_ligands("fragment_like_demo")


def test_unknown_preset_id_raises_key_error(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    with pytest.raises(KeyError, match="Unknown library preset"):
        get_preset("not_a_real_preset")
    with pytest.raises(KeyError, match="Unknown library preset"):
        load_preset_ligands("not_a_real_preset")

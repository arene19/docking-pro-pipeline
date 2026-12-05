"""Tests for custom receptor path resolution."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from docking_pro.paths import set_active_station
from docking_pro.pipeline.receptor_paths import (
    resolve_custom_receptor_pdb,
    resolve_protonated_receptor,
)
from docking_pro.workspace.manager import create_station, delete_station


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("ReceptorPathTest")
    set_active_station(station_id)
    yield station_id, tmp_path
    set_active_station(None)
    delete_station(station_id)


def test_resolve_custom_path_from_config(station):
    station_id, tmp_path = station
    custom = tmp_path / "workspaces" / station_id / "proteins" / "custom" / "MyTarget.pdb"
    custom.parent.mkdir(parents=True, exist_ok=True)
    custom.write_text("REMARK test", encoding="utf-8")

    resolved = resolve_custom_receptor_pdb("MyTarget", {"custom_pdb_path": str(custom)})
    assert resolved == custom


def test_resolve_canonical_target_filename(station):
    station_id, tmp_path = station
    custom = tmp_path / "workspaces" / station_id / "proteins" / "custom" / "VKORC1_Human.pdb"
    custom.parent.mkdir(parents=True, exist_ok=True)
    custom.write_text("REMARK test", encoding="utf-8")

    resolved = resolve_custom_receptor_pdb("VKORC1_Human", {})
    assert resolved == custom


def test_rcsb_fetch_ignores_leftover_custom_pdb(station):
    """A fetch names the RCSB file; a leftover custom PDB must not win pocket detection."""
    station_id, tmp_path = station
    custom = tmp_path / "workspaces" / station_id / "proteins" / "custom" / "MyTarget.pdb"
    custom.parent.mkdir(parents=True, exist_ok=True)
    custom.write_text("REMARK stale custom", encoding="utf-8")

    resolved = resolve_custom_receptor_pdb(
        "MyTarget",
        {"pdb_id": "1HSG", "source": "rcsb", "custom_pdb_path": str(custom)},
    )
    assert resolved is None


def test_does_not_pick_unrelated_custom_pdb(station):
    station_id, tmp_path = station
    custom_dir = tmp_path / "workspaces" / station_id / "proteins" / "custom"
    custom_dir.mkdir(parents=True, exist_ok=True)
    (custom_dir / "OtherTarget.pdb").write_text("REMARK other", encoding="utf-8")

    resolved = resolve_custom_receptor_pdb("VKORC1_Human", {})
    assert resolved is None


def test_resolve_protonated_receptor_uses_deterministic_config_path(station):
    """Tie-break 1: the exact path receptor prep writes for the configured chains wins."""
    station_id, tmp_path = station
    protonated_dir = tmp_path / "workspaces" / station_id / "proteins" / "protonated"
    protonated_dir.mkdir(parents=True, exist_ok=True)
    expected = protonated_dir / "MyTarget_chainB_protonated.pdb"
    expected.write_text("REMARK expected", encoding="utf-8")
    # A decoy with a different (stale/unrelated) chain selection must lose.
    (protonated_dir / "MyTarget_chainA_protonated.pdb").write_text("REMARK decoy", encoding="utf-8")

    resolved = resolve_protonated_receptor("MyTarget", {"chain_mode": "single", "chains": ["B"]})
    assert resolved == expected


def test_resolve_protonated_receptor_falls_back_to_custom_pdb(station):
    """Tie-break 2: custom upload used when no protonated file exists yet for this config."""
    station_id, tmp_path = station
    custom_dir = tmp_path / "workspaces" / station_id / "proteins" / "custom"
    custom_dir.mkdir(parents=True, exist_ok=True)
    custom = custom_dir / "MyTarget.pdb"
    custom.write_text("REMARK custom", encoding="utf-8")

    resolved = resolve_protonated_receptor("MyTarget", {"chain_mode": "single", "chains": ["A"]})
    assert resolved == custom


def test_resolve_protonated_receptor_glob_fallback_prefers_most_recent(station):
    """Tie-break 3: without config, the most recently modified variant wins (not lexicographic)."""
    station_id, tmp_path = station
    protonated_dir = tmp_path / "workspaces" / station_id / "proteins" / "protonated"
    protonated_dir.mkdir(parents=True, exist_ok=True)

    older = protonated_dir / "MyTarget_chainZ_protonated.pdb"
    older.write_text("REMARK older", encoding="utf-8")
    os.utime(older, (1_000_000, 1_000_000))

    newer = protonated_dir / "MyTarget_chainA_protonated.pdb"
    newer.write_text("REMARK newer", encoding="utf-8")
    os.utime(newer, (2_000_000, 2_000_000))

    resolved = resolve_protonated_receptor("MyTarget")
    assert resolved == newer


def test_resolve_protonated_receptor_legacy_fallback(station):
    """Tie-break 3/4: pre-multi-chain legacy filename resolves with no config present."""
    station_id, tmp_path = station
    protonated_dir = tmp_path / "workspaces" / station_id / "proteins" / "protonated"
    protonated_dir.mkdir(parents=True, exist_ok=True)
    legacy = protonated_dir / "MyTarget_chainA_protonated.pdb"
    legacy.write_text("REMARK legacy", encoding="utf-8")

    resolved = resolve_protonated_receptor("MyTarget")
    assert resolved == legacy


def test_resolve_protonated_receptor_missing_returns_none(station):
    resolved = resolve_protonated_receptor("NoSuchTarget")
    assert resolved is None

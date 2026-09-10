"""Tests for station-scoped cache manager."""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.paths import rel, set_active_station
from docking_pro.workflow.cache_manager import (
    archive_previous_results,
    clear_ligand_cache,
    find_archivable_results,
    find_ligand_cache_files,
)
from docking_pro.workspace.manager import create_station, delete_station


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"))
    station_id = create_station(f"CacheTest_{tmp_path.name}")
    set_active_station(station_id)
    yield station_id
    set_active_station(None)
    delete_station(station_id)


def test_find_ligand_cache_files(station):
    sdf = rel("results", "ligands", "test_lig.sdf")
    meta = rel("results", "ligands", ".cache", "test_lig.meta")
    sdf.parent.mkdir(parents=True, exist_ok=True)
    meta.parent.mkdir(parents=True, exist_ok=True)
    sdf.write_text("dummy")
    meta.write_text("fingerprint", encoding="utf-8")
    entries = find_ligand_cache_files("test_lig")
    assert any("test_lig" in e["path"] for e in entries)
    assert any(e["category"] == "Ligand cache meta" for e in entries)


def test_archive_moves_summary(station):
    summary = rel("results", "docking_summary_report.txt")
    summary.parent.mkdir(parents=True, exist_ok=True)
    summary.write_text("test summary")
    name, archive_dir, manifest = archive_previous_results()
    assert manifest
    assert not summary.exists()
    assert (archive_dir / "results" / "docking_summary_report.txt").exists()


def test_clear_ligand_cache_deletes_sdf(station):
    sdf = rel("results", "ligands", "clear_me.sdf")
    sdf.parent.mkdir(parents=True, exist_ok=True)
    sdf.write_text("dummy")
    manifest, errors = clear_ligand_cache("clear_me")
    assert not errors
    assert not sdf.exists()

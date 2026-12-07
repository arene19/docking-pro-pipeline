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
    sweep_ligand_meta_files,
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


def test_sweep_removes_orphan_ligand_meta_and_reports_leftovers(station, monkeypatch):
    cache = rel("results", "ligands", ".cache")
    cache.mkdir(parents=True, exist_ok=True)
    keep = cache / "keep_me.meta"
    orphan = cache / "gone_ligand.meta"
    keep.write_text("keep", encoding="utf-8")
    orphan.write_text("orphan", encoding="utf-8")

    manifest, errors, leftover = sweep_ligand_meta_files(
        library_names={"keep_me"},
        clear_names=set(),
    )
    assert not errors
    assert not leftover
    assert keep.is_file()
    assert not orphan.is_file()
    assert any("gone_ligand.meta" in item["path"] for item in manifest)

    # A meta that cannot be removed is reported instead of looking like an empty cache.
    # File modes can't simulate this portably (POSIX unlink only needs write access
    # to the directory, and root ignores modes), so make unlink fail directly.
    blocked = cache / "blocked.meta"
    blocked.write_text("stuck", encoding="utf-8")
    real_unlink = Path.unlink

    def failing_unlink(self, *args, **kwargs):
        if self.name == "blocked.meta":
            raise PermissionError(13, "Permission denied", str(self))
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", failing_unlink)
    manifest2, errors2, still = sweep_ligand_meta_files(
        library_names=set(),
        clear_names=set(),
    )
    monkeypatch.setattr(Path, "unlink", real_unlink)

    assert blocked.is_file()
    assert still == [str(blocked)]
    assert len(errors2) == 1 and "blocked.meta" in errors2[0]
    assert not any("blocked.meta" in item["path"] for item in manifest2)


def test_clear_ligand_cache_deletes_sdf(station):
    sdf = rel("results", "ligands", "clear_me.sdf")
    sdf.parent.mkdir(parents=True, exist_ok=True)
    sdf.write_text("dummy")
    manifest, errors = clear_ligand_cache("clear_me")
    assert not errors
    assert not sdf.exists()

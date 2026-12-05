"""Tests for pipeline dry-run validation."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from docking_pro.paths import set_active_station
from docking_pro.pipeline.dry_run import validate_pipeline_config
from docking_pro.workspace.manager import create_station, delete_station


@pytest.fixture
def demo_station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"))
    station_id = create_station("DryRunTest")
    set_active_station(station_id)
    yield station_id, tmp_path
    set_active_station(None)
    delete_station(station_id)


def test_dry_run_valid_demo_config(demo_station, monkeypatch):
    station_id, tmp_path = demo_station
    from docking_pro.workspace.manager import load_station_config

    config = load_station_config(station_id)
    assert config
    for receptor in (config.get("receptors") or {}).values():
        receptor["flexible_residues"] = []

    raw_dir = tmp_path / "workspaces" / station_id / "proteins" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    fixture_pdb = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    (raw_dir / "6WV3.pdb").write_text(fixture_pdb.read_text(encoding="utf-8"))

    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert result.ok, result.errors
    assert len(result.messages) >= 1


def test_dry_run_warns_when_pdb_missing_offline(demo_station) -> None:
    station_id, _tmp_path = demo_station
    from docking_pro.workspace.manager import load_station_config

    config = load_station_config(station_id)
    for receptor in (config.get("receptors") or {}).values():
        receptor["flexible_residues"] = []

    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert not result.ok
    assert any("air-gapped" in message.lower() for message in result.messages)


def test_dry_run_fails_without_ligands():
    config = {"project_name": "Empty", "receptors": {}, "ligands": {}}
    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert not result.ok
    assert any("ligand" in e.lower() for e in result.errors)

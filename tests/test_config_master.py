"""Tests for master config helpers."""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.paths import set_active_station
from docking_pro.pipeline.config_utils import (
    build_active_config,
    load_master_config,
    save_config,
    save_master_config,
)
from docking_pro.workspace.manager import create_station, delete_station


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"))
    station_id = create_station("ConfigTest")
    set_active_station(station_id)
    yield station_id
    set_active_station(None)
    delete_station(station_id)
    get_project_root.cache_clear()
    clear_paths_cache()


def test_build_active_config_filters_inactive(station):
    master = load_master_config(station)
    active = build_active_config(master)
    assert "ibuprofen" not in active.get("ligands", {})
    assert "warfarin_S" in active.get("ligands", {})


def test_save_master_writes_both_files(station, tmp_path):
    from docking_pro.paths import station_root

    master = load_master_config(station)
    master["project_name"] = "Updated Project"
    save_master_config(master, station)
    master_path = station_root(station) / "config_master.yaml"
    active_path = station_root(station) / "config.yaml"
    assert master_path.exists()
    assert active_path.exists()


def test_build_active_config_accepts_legacy_flat_ligands() -> None:
    active = build_active_config(
        {
            "receptors": {},
            "ligands": {"legacy": "CCO", "blank": ""},
        }
    )
    assert active["ligands"] == {"legacy": {"smiles": "CCO", "active": True}}


def test_save_config_preserves_existing_file_when_serialization_fails(tmp_path, monkeypatch) -> None:
    path = tmp_path / "config.yaml"
    path.write_text("project_name: existing\n", encoding="utf-8")

    def fail_dump(*_args, **_kwargs):
        raise RuntimeError("serialize failed")

    monkeypatch.setattr("docking_pro.pipeline.config_utils.yaml.dump", fail_dump)
    with pytest.raises(RuntimeError, match="serialize failed"):
        save_config(path, {"project_name": "replacement"})

    assert path.read_text(encoding="utf-8") == "project_name: existing\n"

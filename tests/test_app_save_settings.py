"""Tests that library-only save does not clobber run settings."""

from __future__ import annotations

import pytest
import yaml

from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station
from docking_pro.pipeline.config_utils import load_master_config, save_library_config, save_master_config
from docking_pro.workspace.manager import create_station, delete_station


@pytest.fixture
def save_settings_station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("SaveSettingsTest")
    set_active_station(station_id)
    master = {
        "project_name": "Baseline",
        "docking_params": {"exhaustiveness": 16, "num_modes": 9},
        "workflow": {"results_policy": "additive"},
        "receptors": {"T1": {"active": True, "pdb_id": "6WV3", "chain": "A"}},
        "ligands": {"L1": {"active": True, "smiles": "CCO"}},
    }
    save_master_config(master, station_id)
    yield station_id, master
    set_active_station(None)
    delete_station(station_id)


def test_library_save_preserves_run_settings_on_disk(save_settings_station) -> None:
    station_id, master = save_settings_station
    session = dict(master)
    session["docking_params"] = {**session["docking_params"], "exhaustiveness": 32}
    session["receptors"] = {
        **session["receptors"],
        "T2": {"active": False, "pdb_id": "1ABC", "chain": "A"},
    }

    save_library_config(session, station_id)

    disk = load_master_config(station_id)
    assert disk["docking_params"]["exhaustiveness"] == 16
    assert "T2" in disk["receptors"]


def test_run_settings_save_updates_exhaustiveness(save_settings_station) -> None:
    station_id, master = save_settings_station
    updated = dict(master)
    updated["docking_params"] = {**updated["docking_params"], "exhaustiveness": 24}
    save_master_config(updated, station_id)

    disk = load_master_config(station_id)
    assert disk["docking_params"]["exhaustiveness"] == 24

    from docking_pro.paths import station_root

    raw = yaml.safe_load((station_root(station_id) / "config_master.yaml").read_text(encoding="utf-8"))
    assert raw["docking_params"]["exhaustiveness"] == 24

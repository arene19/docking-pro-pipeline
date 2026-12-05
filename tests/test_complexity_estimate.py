"""Tests for pre-run computational complexity estimation."""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.paths import clear_paths_cache
from docking_pro.workflow.complexity_estimate import estimate_run_complexity


@pytest.fixture(autouse=True)
def _reset_paths_cache() -> None:
    clear_paths_cache()
    yield
    clear_paths_cache()


def _base_config(**overrides) -> dict:
    config = {
        "ligands": {
            "lig1": {"smiles": "CCO", "active": True},
            "lig2": {"smiles": "CCN", "active": True},
            "lig3": {"smiles": "CCC", "active": True},
            "lig4": {"smiles": "CCCC", "active": True},
            "lig5": {"smiles": "CCCCC", "active": True},
        },
        "receptors": {
            "TargetA": {"pdb_id": "6WV3", "active": True},
        },
        "workflow": {},
    }
    config.update(overrides)
    return config


def test_baseline_single_target(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    estimate = estimate_run_complexity(_base_config())
    assert estimate.active_ligands == 5
    assert estimate.protonation_multiplier == 2  # physiological_protonation default on
    assert estimate.tautomer_multiplier == 1
    assert estimate.receptor_conformations == 1
    assert estimate.total_tasks == 10
    assert estimate.per_target_frames == {"TargetA": 1}


def test_tautomer_multiplier_pro_tier(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    config = _base_config(workflow={"tautomer_enum": True, "max_tautomers": 3})
    estimate = estimate_run_complexity(config, tautomer_enum=True)
    assert estimate.tautomer_multiplier == 3
    assert estimate.protonation_multiplier == 2
    assert estimate.total_tasks == 30


def test_academic_ignores_tautomer_toggle(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    config = _base_config(workflow={"tautomer_enum": True, "max_tautomers": 3})
    estimate = estimate_run_complexity(config, tautomer_enum=True)
    assert estimate.tautomer_multiplier == 1
    assert estimate.total_tasks == 10


def test_protonation_dominant_only_is_one(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    config = _base_config(
        workflow={"physiological_protonation": True, "protonation_dominant_only": True}
    )
    estimate = estimate_run_complexity(config)
    assert estimate.protonation_multiplier == 1
    assert estimate.total_tasks == 5


def test_protonation_disabled_is_one(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    config = _base_config(workflow={"physiological_protonation": False})
    estimate = estimate_run_complexity(config)
    assert estimate.protonation_multiplier == 1
    assert estimate.total_tasks == 5


def test_ensemble_target_frame_count(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "test_station")
    clear_paths_cache()
    frames_dir = tmp_path / "workspaces" / "test_station" / "proteins" / "ensemble" / "TargetA"
    frames_dir.mkdir(parents=True)
    frame_paths = []
    for idx in range(4):
        frame = frames_dir / f"frame_{idx:03d}.pdb"
        frame.write_text("END\n", encoding="utf-8")
        frame_paths.append(str(frame.relative_to(tmp_path / "workspaces" / "test_station")))

    config = _base_config(
        receptors={
            "TargetA": {
                "pdb_id": "6WV3",
                "active": True,
                "ensemble_enabled": True,
                "ensemble_members": frame_paths,
            }
        }
    )
    estimate = estimate_run_complexity(config)
    assert estimate.receptor_conformations == 4
    assert estimate.total_tasks == 40
    assert estimate.per_target_frames["TargetA"] == 4


def test_multi_target_mixed_ensemble(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "test_station")
    clear_paths_cache()
    frames_dir = tmp_path / "workspaces" / "test_station" / "proteins" / "ensemble" / "TargetA"
    frames_dir.mkdir(parents=True)
    frame_paths = []
    for idx in range(5):
        frame = frames_dir / f"frame_{idx:03d}.pdb"
        frame.write_text("END\n", encoding="utf-8")
        frame_paths.append(str(frame.relative_to(tmp_path / "workspaces" / "test_station")))

    ligands = {f"lig{i}": {"smiles": "C" * (i + 1), "active": True} for i in range(10)}
    config = {
        "ligands": ligands,
        "receptors": {
            "TargetA": {
                "pdb_id": "6WV3",
                "active": True,
                "ensemble_enabled": True,
                "ensemble_members": frame_paths,
            },
            "TargetB": {"pdb_id": "1ABC", "active": True},
        },
        "workflow": {"tautomer_enum": True, "max_tautomers": 2},
    }
    estimate = estimate_run_complexity(config, tautomer_enum=True)
    assert estimate.active_ligands == 10
    assert estimate.active_targets == 2
    assert estimate.tautomer_multiplier == 2
    assert estimate.protonation_multiplier == 2
    assert estimate.receptor_conformations == 6
    assert estimate.total_tasks == 240
    assert estimate.per_target_frames == {"TargetA": 5, "TargetB": 1}


def test_missing_ensemble_files_falls_back_to_config_count(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    config = _base_config(
        receptors={
            "TargetA": {
                "pdb_id": "6WV3",
                "active": True,
                "ensemble_enabled": True,
                "ensemble_members": ["missing/a.pdb", "missing/b.pdb", "missing/c.pdb"],
            }
        }
    )
    estimate = estimate_run_complexity(config)
    assert estimate.receptor_conformations == 3
    assert estimate.total_tasks == 30


def test_inactive_ligands_excluded(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    config = _base_config(
        ligands={
            "lig1": {"smiles": "CCO", "active": True},
            "lig2": {"smiles": "CCN", "active": False},
        },
        workflow={"physiological_protonation": False},
    )
    estimate = estimate_run_complexity(config)
    assert estimate.active_ligands == 1
    assert estimate.total_tasks == 1
"""Tests for energy_range pose filtering and mocked Vina kwargs (P1-011)."""
from __future__ import annotations

import types
from pathlib import Path

from docking_pro.pipeline.docking_engine import (
    DockingResult,
    _flex_cache_key,
    _run_vina_screening_batch_impl,
    filter_poses_by_energy_range,
    run_vina_docking,
)


def test_filter_poses_by_energy_range():
    affinities = [-9.0, -8.5, -6.0, -5.0]
    filtered = filter_poses_by_energy_range(affinities, 3.0)
    assert filtered == [-9.0, -8.5, -6.0]


def test_filter_poses_disabled_when_zero():
    affinities = [-9.0, -5.0]
    assert filter_poses_by_energy_range(affinities, 0) == affinities


def test_flex_cache_key_changes_when_receptor_content_changes(tmp_path):
    receptor = tmp_path / "rec.pdb"
    receptor.write_text("ATOM 1\n", encoding="utf-8")
    key_a = _flex_cache_key(str(receptor), ["A:1"])
    receptor.write_text("ATOM 2\n", encoding="utf-8")
    key_b = _flex_cache_key(str(receptor), ["A:1"])
    assert key_a != key_b


def test_single_vina_maps_force_even_voxels(monkeypatch, tmp_path):
    monkeypatch.setenv("_DOCKING_PRO_VINA_WORKER", "1")
    map_calls: list[dict] = []

    class _FakeVina:
        def __init__(self, *args, **kwargs):
            pass

        def set_receptor(self, **kwargs):
            return None

        def set_ligand_from_file(self, _ligand):
            return None

        def compute_vina_maps(self, **kwargs):
            map_calls.append(kwargs)

        def dock(self, **kwargs):
            return None

        def energies(self, **kwargs):
            return [[-7.1, 0, 0, 0, 0, 0]]

        def write_poses(self, output_path, **kwargs):
            Path(output_path).write_text("MODEL 1\nENDMDL\n", encoding="utf-8")

    monkeypatch.setitem(__import__("sys").modules, "vina", types.SimpleNamespace(Vina=_FakeVina))
    receptor = tmp_path / "rec.pdbqt"
    ligand = tmp_path / "lig.pdbqt"
    out = tmp_path / "out.pdbqt"
    receptor.write_text("REMARK receptor\n", encoding="utf-8")
    ligand.write_text("REMARK ligand\n", encoding="utf-8")

    result = run_vina_docking(
        receptor_pdbqt=str(receptor),
        ligand_pdbqt=str(ligand),
        output_pdbqt=str(out),
        box_params={"center": [0.0, 0.0, 0.0], "size": [20.0, 20.0, 20.0]},
        target_name="TargetA",
        receptor_pdb="",
    )

    assert result.success
    assert map_calls
    assert map_calls[0].get("force_even_voxels") is True


def _fake_vina_factory(map_calls: list[dict], dock_calls: list[dict], write_calls: list[dict]):
    class _FakeVina:
        def __init__(self, *args, **kwargs):
            self._init_kwargs = kwargs

        def set_receptor(self, **kwargs):
            return None

        def set_ligand_from_file(self, _ligand):
            return None

        def compute_vina_maps(self, **kwargs):
            map_calls.append(kwargs)

        def load_maps(self, _prefix):
            return None

        def write_maps(self, _prefix):
            return None

        def dock(self, **kwargs):
            dock_calls.append(kwargs)

        def energies(self, **kwargs):
            return [[-7.1, 0, 0, 0, 0, 0], [-6.5, 0, 0, 0, 0, 0]]

        def write_poses(self, output_path, **kwargs):
            write_calls.append({"path": output_path, **kwargs})
            Path(output_path).write_text("MODEL 1\nENDMDL\n", encoding="utf-8")

    return _FakeVina


def test_vina_single_ligand_forwards_map_and_dock_kwargs(monkeypatch, tmp_path):
    monkeypatch.setenv("_DOCKING_PRO_VINA_WORKER", "1")
    map_calls: list[dict] = []
    dock_calls: list[dict] = []
    write_calls: list[dict] = []

    monkeypatch.setitem(
        __import__("sys").modules,
        "vina",
        types.SimpleNamespace(Vina=_fake_vina_factory(map_calls, dock_calls, write_calls)),
    )
    monkeypatch.setattr(
        "docking_pro.pipeline.docking_engine.prepare_flexible_receptor",
        lambda *_args, **_kwargs: (str(tmp_path / "rec.pdbqt"), None),
    )

    receptor = tmp_path / "rec.pdbqt"
    ligand = tmp_path / "lig.pdbqt"
    out = tmp_path / "out.pdbqt"
    receptor.write_text("REMARK receptor\n", encoding="utf-8")
    ligand.write_text("REMARK ligand\n", encoding="utf-8")
    box = {"center": [1.0, 2.0, 3.0], "size": [22.0, 24.0, 26.0]}

    result = run_vina_docking(
        receptor_pdbqt=str(receptor),
        ligand_pdbqt=str(ligand),
        output_pdbqt=str(out),
        box_params=box,
        exhaustiveness=16,
        seed=99,
        target_name="TargetA",
        num_modes=5,
        min_rmsd=2.0,
        energy_range=3.0,
    )

    assert result.success
    assert map_calls[0]["center"] == [1.0, 2.0, 3.0]
    assert map_calls[0]["box_size"] == [22.0, 24.0, 26.0]
    assert map_calls[0]["force_even_voxels"] is True
    assert dock_calls[0]["exhaustiveness"] == 16
    assert dock_calls[0]["n_poses"] == 5
    assert dock_calls[0]["min_rmsd"] == 2.0
    assert write_calls[0]["n_poses"] >= 1


def test_vina_screening_batch_compute_maps_kwargs(monkeypatch, tmp_path):
    monkeypatch.setenv("_DOCKING_PRO_VINA_WORKER", "1")
    map_calls: list[dict] = []
    dock_calls: list[dict] = []
    write_calls: list[dict] = []

    monkeypatch.setitem(
        __import__("sys").modules,
        "vina",
        types.SimpleNamespace(Vina=_fake_vina_factory(map_calls, dock_calls, write_calls)),
    )
    monkeypatch.setattr(
        "docking_pro.pipeline.docking_engine.prepare_flexible_receptor",
        lambda *_args, **_kwargs: (str(tmp_path / "rec.pdbqt"), None),
    )
    monkeypatch.setattr(
        "docking_pro.pipeline.docking_engine.rel",
        lambda *parts: tmp_path.joinpath(*parts),
    )
    monkeypatch.setattr(
        "docking_pro.pipeline.docking_engine._dock_with_timeout",
        lambda *_args, **_kwargs: DockingResult(
            ligand_name="lig_a",
            target_name="TargetA",
            best_affinity=-7.0,
            all_affinities=[-7.0],
            success=True,
        ),
    )

    receptor = tmp_path / "rec.pdbqt"
    receptor.write_text("REMARK receptor\n", encoding="utf-8")
    lig_a = tmp_path / "lig_a.pdbqt"
    lig_b = tmp_path / "lig_b.pdbqt"
    lig_a.write_text("REMARK ligand a\n", encoding="utf-8")
    lig_b.write_text("REMARK ligand b\n", encoding="utf-8")

    payload = {
        "receptor_pdbqt": str(receptor),
        "target_name": "TargetA",
        "box_params": {"center": [0.0, 0.0, 0.0], "size": [20.0, 20.0, 20.0]},
        "exhaustiveness": 24,
        "num_modes": 7,
        "min_rmsd": 1.5,
        "energy_range": 3.0,
        "seed": 77,
        "ligand_jobs": [
            {"ligand_name": "lig_a", "ligand_pdbqt": str(lig_a), "output_pdbqt": str(tmp_path / "out_a.pdbqt")},
            {"ligand_name": "lig_b", "ligand_pdbqt": str(lig_b), "output_pdbqt": str(tmp_path / "out_b.pdbqt")},
        ],
    }

    results = _run_vina_screening_batch_impl(payload)
    assert len(results) == 2
    assert map_calls, "batch path should precompute reusable maps"
    assert map_calls[0]["center"] == [0.0, 0.0, 0.0]
    assert map_calls[0]["box_size"] == [20.0, 20.0, 20.0]
    assert map_calls[0]["force_even_voxels"] is True

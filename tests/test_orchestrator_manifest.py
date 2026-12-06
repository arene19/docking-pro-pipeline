"""Tests for run manifest status computation."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from docking_pro.pipeline.orchestrator import _manifest_status


def test_manifest_status_failed_when_error_and_no_results():
    assert _manifest_status({}, "target failed", {"lig_a": "C"}) == "failed"


def test_manifest_status_completed_with_errors():
    df = pd.DataFrame({"ligand_name": ["lig_a"], "best_affinity": [-8.0]})
    assert _manifest_status({"TargetA": df}, "partial target error", {"lig_a": "C"}) == "completed_with_errors"


def test_manifest_status_completed():
    df = pd.DataFrame({"ligand_name": ["lig_a"], "best_affinity": [-8.0]})
    assert _manifest_status({"TargetA": df}, None, {"lig_a": "C"}) == "completed"


def test_manifest_status_failed_when_no_rows():
    assert _manifest_status({}, None, {"lig_a": "C"}) == "failed"


def test_build_run_manifest_stores_scoring_engine(tmp_path) -> None:
    from docking_pro.workflow.run_manager import build_run_manifest

    run_dir = tmp_path / "run_gnina_test"
    run_dir.mkdir()
    config = {
        "project_name": "Test",
        "ligands": {"lig_a": {"active": True}},
        "receptors": {"TargetA": {"active": True}},
        "docking_params": {"scoring_engine": "gnina", "cnn_scoring": "rescore"},
    }
    manifest = build_run_manifest(run_dir, config)
    assert manifest["inputs"]["docking_params"]["scoring_engine"] == "gnina"
    assert manifest["inputs"]["docking_params"]["cnn_scoring"] == "rescore"


# ---------------------------------------------------------------------------
# P3-001 / P3-007: exclusive run lock, acquired at entry and always released
# P3-009: run_id collision avoidance
# ---------------------------------------------------------------------------

@pytest.fixture
def _lock_test_root(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(None)
    yield tmp_path
    set_active_station(None)
    clear_paths_cache()


def test_run_pipeline_refuses_when_lock_held(_lock_test_root) -> None:
    """P3-001: run_pipeline() must acquire the exclusive lock at entry and refuse
    (fail fast, no heavy work performed) if another run already holds it."""
    from unittest.mock import patch

    from docking_pro.pipeline import orchestrator as orch
    from docking_pro.pipeline.run_lock import PipelineLockError

    with patch.object(
        orch, "acquire_lock", side_effect=PipelineLockError({"pid": 4242, "station_id": None})
    ):
        with patch.object(orch, "setup_runtime_directories") as mock_setup:
            with pytest.raises(PipelineLockError):
                orch.run_pipeline(config_path="does-not-matter.yaml")
        # Directories were prepared, but nothing else ran because the lock refused entry.
        mock_setup.assert_called_once()


def test_run_pipeline_refuses_when_live_lock_held_by_other_pid(
    _lock_test_root, monkeypatch
) -> None:
    """P3-001: integration — a real held lock must block run_pipeline before body work."""
    import os
    from unittest.mock import patch

    from docking_pro.pipeline import orchestrator as orch
    from docking_pro.pipeline.run_lock import (
        PipelineLockError,
        acquire_lock,
        read_lock,
        release_lock,
    )

    other_pid = os.getpid() + 50_000
    monkeypatch.setattr(
        "docking_pro.pipeline.run_lock.is_process_alive",
        lambda pid: int(pid) in {os.getpid(), other_pid},
    )
    acquire_lock(other_pid, None, run_id="blocking_run")

    body_calls: list[int] = []

    def _track_body(**_kwargs):
        body_calls.append(1)
        return {}

    try:
        with patch.object(orch, "_run_pipeline_locked", side_effect=_track_body):
            with pytest.raises(PipelineLockError):
                orch.run_pipeline(config_path="does-not-matter.yaml")
        assert body_calls == []
        assert read_lock()["pid"] == other_pid
    finally:
        release_lock(other_pid)


def test_run_pipeline_releases_lock_on_success_and_failure(_lock_test_root) -> None:
    """The lock must never be left behind, whether run_pipeline succeeds or raises."""
    from unittest.mock import patch

    from docking_pro.pipeline import orchestrator as orch
    from docking_pro.pipeline.run_lock import read_lock

    with patch.object(orch, "_run_pipeline_locked", return_value={}) as mock_body:
        result = orch.run_pipeline(config_path="does-not-matter.yaml")
    assert result == {}
    mock_body.assert_called_once()
    assert read_lock() is None

    with patch.object(orch, "_run_pipeline_locked", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError, match="boom"):
            orch.run_pipeline(config_path="does-not-matter.yaml")
    assert read_lock() is None


def test_create_run_folder_avoids_collision_on_same_timestamp(_lock_test_root, monkeypatch) -> None:
    """P3-009: two runs requested within the same second must not collide."""
    from docking_pro.workflow import run_manager
    from docking_pro.workflow.run_manager import create_run_folder

    class _FixedDatetime(run_manager.datetime):
        @classmethod
        def now(cls, tz=None):
            return run_manager.datetime(2030, 1, 1, 12, 0, 0, tzinfo=tz)

    monkeypatch.setattr(run_manager, "datetime", _FixedDatetime)

    config = {"project_name": "Test", "ligands": {}, "receptors": {}}
    run_dir_1 = create_run_folder("Test", config)
    run_dir_2 = create_run_folder("Test", config)

    assert run_dir_1 != run_dir_2
    assert run_dir_1.is_dir()
    assert run_dir_2.is_dir()
    assert run_dir_2.name.startswith(run_dir_1.name)


# ---------------------------------------------------------------------------
# P3-002: pre_dock_skips UnboundLocalError when skip_pre_dock_filter=True
# ---------------------------------------------------------------------------

@pytest.fixture()
def _skip_filter_station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, rel, set_active_station
    from docking_pro.workspace.manager import create_station, delete_station

    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("SkipFilterP3002")
    set_active_station(station_id)

    config_path = rel("config.yaml")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        "project_name: SkipFilterP3002\n"
        "workflow:\n"
        "  physiological_protonation: false\n"
        "  allow_desalt: false\n"
        "  pre_dock_filter_pains: false\n"
        "docking_params:\n  exhaustiveness: 8\n  num_modes: 9\n  num_conformers: 5\n"
        "receptors:\n"
        "  Target:\n"
        "    active: true\n"
        "    pdb_id: '6WV3'\n"
        "    chain: A\n"
        "    box_center: [0.0, 0.0, 0.0]\n"
        "    box_size: [20.0, 20.0, 20.0]\n"
        "ligands:\n"
        "  lig_a:\n    active: true\n    smiles: 'C'\n",
        encoding="utf-8",
    )
    yield config_path
    set_active_station(None)
    delete_station(station_id)


def test_run_pipeline_skip_pre_dock_filter_no_unbound_local(
    _skip_filter_station, monkeypatch
) -> None:
    """P3-002: run_pipeline with skip_pre_dock_filter=True must not raise UnboundLocalError."""
    from docking_pro.pipeline import orchestrator as orch

    fake_pdb = _skip_filter_station.parent / "fake.pdb"
    fake_pdb.write_text(
        "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.00           C\n",
        encoding="utf-8",
    )

    def _mock_summary(*_a, output_path: Path, **_k) -> None:
        output_path.touch()

    monkeypatch.setattr(orch, "prepare_ligand_library",
                        lambda *_a, **_k: pd.DataFrame({"Name": ["lig_a"], "Mol": [None]}))
    monkeypatch.setattr(orch, "apply_results_policy_before_run", lambda *_a, **_k: None)
    monkeypatch.setattr(orch, "generate_3d_conformers", lambda *_a, **_k: None)
    monkeypatch.setattr(orch, "batch_convert_ligands", lambda *_a, **_k: None)
    monkeypatch.setattr(orch, "download_pdb", lambda *_a, **_k: None)
    from docking_pro.pipeline.protein_prep import ReceptorPrepResult

    monkeypatch.setattr(orch, "_prepare_receptor_conformer",
                        lambda *_a, **_k: (str(fake_pdb), fake_pdb, fake_pdb, ReceptorPrepResult(str(fake_pdb), "meeko")))
    monkeypatch.setattr(orch, "resolve_docking_box",
                        lambda *_a, **_k: {
                            "center_x": 0.0, "center_y": 0.0, "center_z": 0.0,
                            "size_x": 20.0, "size_y": 20.0, "size_z": 20.0,
                            "exhaustiveness": 8, "num_modes": 9,
                        })
    monkeypatch.setattr(orch, "virtual_screening", lambda *_a, **_k: pd.DataFrame())
    monkeypatch.setattr(orch, "generate_summary_report", _mock_summary)
    monkeypatch.setattr(orch, "plot_binding_affinities", lambda *_a, **_k: None)
    monkeypatch.setattr(orch, "archive_run_outputs", lambda *_a, **_k: [])

    # Must not raise UnboundLocalError: local variable 'pre_dock_skips' referenced before assignment
    orch.run_pipeline(
        config_path=_skip_filter_station,
        enable_flexible=False,
        skip_pre_dock_filter=True,
    )


# ---------------------------------------------------------------------------
# Science-provenance blocks: what was done to the protein, the ligands, and
# how the binding site was chosen. These are what makes a run auditable.
# ---------------------------------------------------------------------------


def _provenance_config() -> dict:
    return {
        "project_name": "Provenance",
        "ligands": {"lig_a": {"active": True}},
        "receptors": {"TargetA": {"active": True}},
        "docking_params": {"scoring_engine": "vina"},
    }


def test_manifest_records_receptor_preparation(tmp_path) -> None:
    from docking_pro.workflow.run_manager import build_run_manifest

    run_dir = tmp_path / "run_prep"
    run_dir.mkdir()
    receptor_prep = {
        "TargetA": {
            "tool": "meeko",
            "heterogens_stripped": ["ZN"],
            "preparation": {
                "ph": 6.5,
                "policy": {"waters": "remove", "ions": "remove", "cofactors": "keep"},
                "waters_removed": 112,
                "missing_residues_modelled": ["A:3 residue(s) after 128"],
            },
        }
    }
    manifest = build_run_manifest(run_dir, _provenance_config(), receptor_prep=receptor_prep)
    recorded = manifest["receptor_prep"]["TargetA"]["preparation"]
    assert recorded["ph"] == 6.5
    assert recorded["policy"]["cofactors"] == "keep"
    assert recorded["waters_removed"] == 112
    assert recorded["missing_residues_modelled"] == ["A:3 residue(s) after 128"]


def test_manifest_records_ligand_preparation(tmp_path) -> None:
    from docking_pro.workflow.run_manager import build_run_manifest

    run_dir = tmp_path / "run_lig"
    run_dir.mkdir()
    ligand_prep = {
        "policy": {"ph": 7.4, "stereoisomers": True, "embedding": "ETKDGv3"},
        "n_library_compounds": 1,
        "n_docked_structures": 2,
        "ligands": [
            {"name": "lig_a_R", "parent": "lig_a", "variant_of": ["stereoisomer"]},
            {"name": "lig_a_S", "parent": "lig_a", "variant_of": ["stereoisomer"]},
        ],
    }
    manifest = build_run_manifest(run_dir, _provenance_config(), ligand_prep=ligand_prep)
    assert manifest["ligand_prep"]["policy"]["embedding"] == "ETKDGv3"
    assert manifest["ligand_prep"]["n_docked_structures"] == 2
    assert {entry["parent"] for entry in manifest["ligand_prep"]["ligands"]} == {"lig_a"}


def test_manifest_records_binding_site_and_flags_a_guess(tmp_path) -> None:
    from docking_pro.workflow.run_manager import build_run_manifest

    run_dir = tmp_path / "run_site"
    run_dir.mkdir()
    binding_site = {
        "TargetA": {
            "source": "detected_pocket",
            "guessed": True,
            "pocket_method": "fpocket",
            "pocket_id": 1,
        }
    }
    manifest = build_run_manifest(run_dir, _provenance_config(), binding_site=binding_site)
    assert manifest["binding_site"]["TargetA"]["source"] == "detected_pocket"
    assert manifest["binding_site"]["TargetA"]["guessed"] is True


def test_provenance_blocks_are_absent_rather_than_empty(tmp_path) -> None:
    """A manifest must not imply provenance it does not have."""
    from docking_pro.workflow.run_manager import build_run_manifest

    run_dir = tmp_path / "run_bare"
    run_dir.mkdir()
    manifest = build_run_manifest(run_dir, _provenance_config())
    assert "receptor_prep" not in manifest
    assert "ligand_prep" not in manifest
    assert "binding_site" not in manifest

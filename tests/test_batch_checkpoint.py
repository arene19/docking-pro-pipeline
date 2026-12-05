"""Tests for batch queue checkpoint resume."""

from __future__ import annotations

import json

from pathlib import Path

import pytest

from docking_pro.batch.queue_runner import load_batch_checkpoint, run_batch_queue, save_batch_checkpoint
from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station
from docking_pro.workspace.manager import create_station, delete_station


@pytest.fixture
def batch_station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("BatchCheckpoint")
    set_active_station(station_id)
    yield tmp_path
    set_active_station(None)
    delete_station(station_id)


def test_save_and_load_batch_checkpoint(batch_station) -> None:
    payload = {
        "receptor_name": "VKORC1",
        "total": 2,
        "completed": 1,
        "results": [{"ligand_id": "a", "status": "success"}],
    }
    save_batch_checkpoint(payload)
    loaded = load_batch_checkpoint()
    assert loaded is not None
    assert loaded["receptor_name"] == "VKORC1"
    assert loaded["completed"] == 1


def test_checkpoint_fraction_ignores_ligands_still_remaining() -> None:
    from docking_pro.batch.queue_runner import checkpoint_finished_count

    checkpoint = {
        "total": 10,
        "completed": 10,
        "remaining_ligands": {f"lig_{i}": "CCO" for i in range(10)},
        "results": [{"ligand_id": f"lig_{i}", "status": "failed"} for i in range(10)],
        "status": "paused",
    }
    assert checkpoint_finished_count(checkpoint) == 0
    checkpoint["completed_ids"] = ["lig_0"]
    checkpoint["remaining_ligands"] = {f"lig_{i}": "CCO" for i in range(1, 10)}
    assert checkpoint_finished_count(checkpoint) == 1


def test_batch_queue_keeps_dock_cancel_and_drops_stale_csv(batch_station, monkeypatch) -> None:
    from docking_pro.paths import rel
    from docking_pro.pipeline.cancel import (
        PipelineCancelledError,
        batch_cancel_scope,
        clear_cancel,
        is_cancelled,
        request_batch_cancel,
        request_cancel,
    )
    from docking_pro.pipeline.dry_run import DryRunResult

    rel("config", "default.yaml").parent.mkdir(parents=True, exist_ok=True)
    if not rel("config", "default.yaml").is_file():
        rel("config", "default.yaml").write_text(
            "project_name: Batch\nworkflow:\n  pre_dock_filter_pains: false\n"
            "docking_params:\n  num_conformers: 1\nreceptors: {}\nligands: {}\n",
            encoding="utf-8",
        )
    stale = rel("results", "batch_results.csv")
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("ligand_id,status\nold,success\n", encoding="utf-8")

    def fake_pipeline(**kwargs):
        request_batch_cancel()
        raise PipelineCancelledError("Docking run cancelled by user")

    monkeypatch.setattr("docking_pro.batch.queue_runner.run_pipeline", fake_pipeline)
    monkeypatch.setattr(
        "docking_pro.batch.queue_runner.validate_pipeline_config",
        lambda *a, **k: DryRunResult(messages=["ok"]),
    )
    request_cancel()
    with pytest.raises(PipelineCancelledError, match="Batch queue cancelled by user"):
        run_batch_queue(
            {"a": "CCO"},
            receptor_name="T1",
            receptor_info={"pdb_id": "6WV3", "chain": "A", "active": True},
            enable_plip=False,
            workflow={"pre_dock_filter_pains": False},
            skip_pre_dock_filter=True,
        )
    assert is_cancelled()
    assert not stale.is_file()
    clear_cancel()
    with batch_cancel_scope():
        clear_cancel()


def test_load_batch_checkpoint_returns_none_when_missing(batch_station) -> None:
    assert load_batch_checkpoint() is None


def test_load_batch_checkpoint_handles_corrupt_json(batch_station) -> None:
    from docking_pro.paths import rel

    path = rel("results", "batch_checkpoint.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not valid json", encoding="utf-8")
    assert load_batch_checkpoint() is None


def test_run_batch_queue_resume_skips_completed(batch_station, monkeypatch) -> None:
    from docking_pro.paths import rel
    from docking_pro.pipeline.dry_run import DryRunResult

    rel("config", "default.yaml").parent.mkdir(parents=True, exist_ok=True)
    if not rel("config", "default.yaml").is_file():
        rel("config", "default.yaml").write_text(
            "project_name: Batch\nworkflow:\n  pre_dock_filter_pains: false\n"
            "docking_params:\n  num_conformers: 1\nreceptors: {}\nligands: {}\n",
            encoding="utf-8",
        )

    calls: list[str] = []

    def fake_pipeline(**kwargs) -> dict:
        calls.append(str(kwargs.get("config_path")))
        return {}

    monkeypatch.setattr("docking_pro.batch.queue_runner.run_pipeline", fake_pipeline)
    monkeypatch.setattr(
        "docking_pro.batch.queue_runner.validate_pipeline_config",
        lambda *a, **k: DryRunResult(messages=["ok"]),
    )

    save_batch_checkpoint(
        {
            "receptor_name": "T1",
            "total": 2,
            "completed": 1,
            "completed_ids": ["a"],
            "pending_ligands": {"a": "CCO", "b": "CCN"},
            "remaining_ligands": {"b": "CCN"},
            "results": [{"ligand_id": "a", "smiles": "CCO", "status": "success"}],
        }
    )

    ligands = {"a": "CCO", "b": "CCN"}
    receptor_info = {"pdb_id": "6WV3", "chain": "A", "active": True}
    df = run_batch_queue(
        ligands,
        receptor_name="T1",
        receptor_info=receptor_info,
        enable_plip=False,
        workflow={"pre_dock_filter_pains": False},
        resume=True,
    )
    # One batched pipeline call for remaining ligand(s).
    assert len(calls) == 1
    assert len(df) == 2


def test_run_batch_queue_batches_multiple_ligands(batch_station, monkeypatch) -> None:
    """Pending ligands should share one run_pipeline call per chunk (BETA-PERF-001)."""
    from docking_pro.paths import rel
    from docking_pro.pipeline.dry_run import DryRunResult

    rel("config", "default.yaml").parent.mkdir(parents=True, exist_ok=True)
    if not rel("config", "default.yaml").is_file():
        rel("config", "default.yaml").write_text(
            "project_name: Batch\nworkflow:\n  pre_dock_filter_pains: false\n"
            "docking_params:\n  num_conformers: 1\nreceptors: {}\nligands: {}\n",
            encoding="utf-8",
        )

    calls: list[str] = []

    def fake_pipeline(**kwargs) -> dict:
        config_path = str(kwargs.get("config_path"))
        calls.append(config_path)
        text = Path(config_path).read_text(encoding="utf-8")
        # Multi-ligand config should include both ligands.
        assert "lig_a" in text and "lig_b" in text
        return {}

    monkeypatch.setattr("docking_pro.batch.queue_runner.run_pipeline", fake_pipeline)
    monkeypatch.setattr(
        "docking_pro.batch.queue_runner.validate_pipeline_config",
        lambda *a, **k: DryRunResult(messages=["ok"]),
    )

    ligands = {"lig_a": "CCO", "lig_b": "CCN", "lig_c": "CCC"}
    receptor_info = {"pdb_id": "6WV3", "chain": "A", "active": True}
    df = run_batch_queue(
        ligands,
        receptor_name="T1",
        receptor_info=receptor_info,
        enable_plip=False,
        workflow={"pre_dock_filter_pains": False},
        chunk_size=50,
    )
    assert len(calls) == 1
    assert len(df) == 3


def test_run_batch_queue_resume_retries_failed_ligand(batch_station, monkeypatch) -> None:
    from docking_pro.paths import rel
    from docking_pro.pipeline.dry_run import DryRunResult

    rel("config", "default.yaml").parent.mkdir(parents=True, exist_ok=True)
    if not rel("config", "default.yaml").is_file():
        rel("config", "default.yaml").write_text(
            "project_name: Batch\nworkflow:\n  pre_dock_filter_pains: false\n"
            "docking_params:\n  num_conformers: 1\nreceptors: {}\nligands: {}\n",
            encoding="utf-8",
        )

    calls: list[str] = []

    def fake_pipeline(**kwargs) -> dict:
        config_path = str(kwargs.get("config_path", ""))
        calls.append(config_path)
        if "CCN" in Path(config_path).read_text(encoding="utf-8") and len(calls) == 1:
            raise RuntimeError("simulated failure")
        return {}

    monkeypatch.setattr("docking_pro.batch.queue_runner.run_pipeline", fake_pipeline)
    monkeypatch.setattr(
        "docking_pro.batch.queue_runner.validate_pipeline_config",
        lambda *a, **k: DryRunResult(messages=["ok"]),
    )

    save_batch_checkpoint(
        {
            "receptor_name": "T1",
            "total": 2,
            "completed": 2,
            "pending_ligands": {"a": "CCO", "b": "CCN"},
            "remaining_ligands": {},
            "results": [
                {"ligand_id": "a", "smiles": "CCO", "status": "success"},
                {"ligand_id": "b", "smiles": "CCN", "status": "failed", "error": "simulated failure"},
            ],
        }
    )

    ligands = {"a": "CCO", "b": "CCN"}
    receptor_info = {"pdb_id": "6WV3", "chain": "A", "active": True}
    df = run_batch_queue(
        ligands,
        receptor_name="T1",
        receptor_info=receptor_info,
        enable_plip=False,
        workflow={"pre_dock_filter_pains": False},
        resume=True,
    )
    assert len(calls) == 1
    assert "b" in df["ligand_id"].values

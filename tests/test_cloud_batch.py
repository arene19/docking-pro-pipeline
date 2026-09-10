"""Tests for Enterprise cloud batch multi-machine fixes."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from docking_pro.cloud import job_submitter
from docking_pro.paths import get_project_root, set_active_station


def test_slurm_script_contains_project_root_and_station_env(tmp_path, monkeypatch) -> None:
    project_root = tmp_path / "project"
    project_root.mkdir()
    (project_root / "config").mkdir()
    (project_root / "config" / "default.yaml").write_text("project_name: test\n", encoding="utf-8")
    station_dir = project_root / "workspaces" / "StationA"
    (station_dir / "results" / "cloud_batch").mkdir(parents=True)

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(project_root))
    monkeypatch.setenv("DOCKING_PRO_CLOUD_OUT", str(station_dir / "results" / "cloud_batch"))
    get_project_root.cache_clear()
    set_active_station("StationA")

    config = {"project_name": "Root Batch", "docking_params": {}, "workflow": {}}
    ligands = {"lig_a": "CCO"}

    with patch.object(job_submitter.shutil, "which", return_value=None):
        result = job_submitter.submit_batch(
            config,
            ligands,
            backend="slurm",
            receptor_name="VKORC1_Human",
            receptor_info={"pdb_id": "6WV3"},
        )

    assert result["station_id"] == "StationA"
    script_path = project_root / "workspaces" / "StationA" / "results" / "cloud_batch" / result["job_id"] / f"{result['job_id']}.sbatch"
    script = script_path.read_text(encoding="utf-8")
    assert f'export DOCKING_PRO_ROOT={project_root.resolve()}' in script.replace('"', "")
    assert "export DOCKING_PRO_STATION=StationA" in script
    assert f'cd {project_root.resolve()}' in script.replace('"', "")
    assert str((script_path.parent / "batch_config.yaml").resolve()) in script
    assert str((script_path.parent / "ligands.csv").resolve()) in script
    assert "job_dir.parent.parent.parent" not in script


def test_submit_batch_metadata_includes_station_id(tmp_path, monkeypatch) -> None:
    project_root = tmp_path / "project"
    project_root.mkdir()
    (project_root / "config").mkdir()
    (project_root / "config" / "default.yaml").write_text("project_name: test\n", encoding="utf-8")
    station_dir = project_root / "workspaces" / "BatchStation"
    (station_dir / "results" / "cloud_batch").mkdir(parents=True)

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(project_root))
    monkeypatch.setenv("DOCKING_PRO_CLOUD_OUT", str(station_dir / "results" / "cloud_batch"))
    get_project_root.cache_clear()
    set_active_station("BatchStation")

    with patch.object(job_submitter.shutil, "which", return_value=None):
        result = job_submitter.submit_batch(
            {"project_name": "Meta"},
            {"lig_a": "CCO"},
            backend="slurm",
            receptor_name="TargetA",
        )

    metadata_path = project_root / "workspaces" / "BatchStation" / "results" / "cloud_jobs" / f"{result['job_id']}.json"
    assert metadata_path.is_file()
    metadata = metadata_path.read_text(encoding="utf-8")
    assert '"station_id": "BatchStation"' in metadata


def test_poll_cloud_job_passes_station_context_to_slurm() -> None:
    submission = {
        "backend": "slurm",
        "slurm_id": "42",
        "station_id": "StationA",
        "receptor_name": "TargetA",
        "job_dir": "/tmp/job",
    }
    with patch.object(
        job_submitter,
        "poll_slurm_job",
        return_value={"status": "running"},
    ) as poll_mock:
        status = job_submitter.poll_cloud_job(submission)
    assert status["status"] == "running"
    poll_mock.assert_called_once_with(
        "42",
        station_id="StationA",
        receptor_name="TargetA",
        job_dir="/tmp/job",
    )

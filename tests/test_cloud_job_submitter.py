"""Tests for Slurm batch submission hooks."""

from __future__ import annotations

import os
import subprocess

from _bash import require_posix_bash
from unittest.mock import patch

import pytest

from docking_pro.cloud import job_submitter


def test_slurm_script_includes_ligand_count_and_config(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_CLOUD_OUT", str(tmp_path))

    config = {
        "project_name": "Test Batch",
        "docking_params": {"exhaustiveness": 8},
        "workflow": {"pre_dock_filter_pains": True},
    }
    ligands = {"lig_a": "CCO", "lig_b": "CC(=O)O"}

    with patch.object(job_submitter.shutil, "which", return_value=None):
        result = job_submitter.submit_batch(
            config,
            ligands,
            backend="slurm",
            receptor_name="VKORC1_Human",
            receptor_info={"pdb_id": "6WV3"},
        )

    assert result["status"] == "submitted_stub"
    script_path = tmp_path / result["job_id"] / f"{result['job_id']}.sbatch"
    assert script_path.is_file()
    script = script_path.read_text(encoding="utf-8")
    assert "queue_runner" in script
    assert "VKORC1_Human" in script
    assert "Ligands: 2" in script
    assert str(tmp_path / result["job_id"] / "batch_config.yaml") in script


def test_submit_batch_requires_enterprise(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    with pytest.raises(PermissionError):
        job_submitter.submit_batch({}, {"a": "CCO"}, receptor_name="target")


def test_slurm_script_follows_run_plip_checkbox(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_CLOUD_OUT", str(tmp_path))
    ligands = {"lig_a": "CCO"}
    config = {"project_name": "PLIP", "docking_params": {}, "workflow": {}}
    with patch.object(job_submitter.shutil, "which", return_value=None):
        off = job_submitter.submit_batch(
            config,
            ligands,
            backend="slurm",
            receptor_name="TargetA",
            enable_plip=False,
        )
        off_script = (tmp_path / off["job_id"] / f"{off['job_id']}.sbatch").read_text(encoding="utf-8")
        on = job_submitter.submit_batch(
            config,
            {"lig_a": "CCO", "lig_b": "CCN"},
            backend="slurm",
            receptor_name="TargetA",
            enable_plip=True,
        )
    on_script = (tmp_path / on["job_id"] / f"{on['job_id']}.sbatch").read_text(encoding="utf-8")
    assert "--no-plip" in off_script
    assert "--no-plip" not in on_script


def test_poll_stub_and_missing_ids_are_failures() -> None:
    stub = job_submitter.poll_cloud_job(
        {
            "status": "submitted_stub",
            "backend": "slurm",
            "message": "Slurm not available in this environment.",
        }
    )
    assert stub["status"] == "failed"
    assert "Slurm not available" in stub["message"]
    missing = job_submitter.poll_slurm_job("")
    assert missing == {"status": "failed", "message": "Missing Slurm job ID"}


def test_poll_slurm_job_without_tools() -> None:
    with patch.object(job_submitter.shutil, "which", return_value=None):
        status = job_submitter.poll_slurm_job("12345")
    assert status["status"] == "unknown"


def test_slurm_script_escapes_project_name_command_injection(tmp_path, monkeypatch) -> None:
    """P8-06: project_name/receptor_name interpolated into the script's `echo`
    lines must be shell-escaped so a value like `$(id)` or a backtick command
    substitution is printed literally instead of executed when the script runs
    under `set -euo pipefail`."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_CLOUD_OUT", str(tmp_path))

    # Each payload closes the surrounding double-quoted echo argument early
    # (via an embedded `"`) and appends a new shell command. Unescaped
    # f-string interpolation into `echo "...{value}..."` would let this
    # break out of the string and execute as a real command.
    malicious_project_name = '" ; touch /tmp/pwned_project ; echo "'
    malicious_receptor_name = '" ; touch /tmp/pwned_receptor ; echo "'

    config = {"project_name": malicious_project_name}
    ligands = {"lig_a": "CCO"}

    with patch.object(job_submitter.shutil, "which", return_value=None):
        result = job_submitter.submit_batch(
            config,
            ligands,
            backend="slurm",
            receptor_name=malicious_receptor_name,
        )

    script_path = tmp_path / result["job_id"] / f"{result['job_id']}.sbatch"
    script = script_path.read_text(encoding="utf-8")
    echo_lines = [line for line in script.splitlines() if line.strip().startswith("echo ")]
    assert echo_lines, "expected at least one echo line in the generated Slurm script"

    # Actually execute just the echo lines under bash to prove the payload
    # never runs: if either sentinel file were created, injection succeeded.
    pwned_project = tmp_path / "pwned_project"
    pwned_receptor = tmp_path / "pwned_receptor"
    injected_script = "\n".join(
        line.replace("/tmp/pwned_project", str(pwned_project)).replace(
            "/tmp/pwned_receptor", str(pwned_receptor)
        )
        for line in echo_lines
    )
    # require_posix_bash() skips when there is none; capture_output keeps the
    # child's pipes drained (R-001 fix idea 4) and timeout bounds it either way.
    subprocess.run(
        [require_posix_bash(), "-c", injected_script],
        check=True,
        capture_output=True,
        timeout=120,
    )

    assert not pwned_project.exists(), "command substitution in project_name executed unintended commands"
    assert not pwned_receptor.exists(), "command substitution in receptor_name executed unintended commands"



def test_sync_cloud_batch_results_overwrites_stale_csv(tmp_path, monkeypatch) -> None:
    """N-015: existing station batch_results.csv must not block sync from job_dir."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()
    results = rel("results")
    results.mkdir(parents=True)
    stale = results / "batch_results.csv"
    stale.write_text("ligand,score\nstale,-1.0\n", encoding="utf-8")

    job_dir = tmp_path / "cloud_job"
    job_dir.mkdir()
    (job_dir / "batch_results.csv").write_text("ligand,score\nfresh,-9.0\n", encoding="utf-8")

    out = job_submitter.sync_cloud_batch_results("T1", job_dir=job_dir)
    assert out is not None
    assert "fresh" in out.read_text(encoding="utf-8")
    assert "stale" not in out.read_text(encoding="utf-8")

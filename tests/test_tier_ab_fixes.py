"""Tests for DP-011/023/024 and Tier A/B fixes."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from docking_pro.pipeline.config_utils import (
    MasterConfigSaveBlockedError,
    read_dry_run_passed,
    save_library_config,
    save_master_config,
    set_station_load_failed,
    write_dry_run_passed,
)
from docking_pro.pipeline.run_defaults import PipelineRunOptions, effective_enable_plip
from docking_pro.workspace.manager import create_station, delete_station


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    station_id = create_station("SaveGuardTest")
    yield station_id, tmp_path
    from docking_pro.paths import set_active_station

    set_active_station(None)
    delete_station(station_id)


def test_save_blocked_when_station_load_failed(station):
    station_id, _ = station
    set_station_load_failed(station_id, True)
    with pytest.raises(MasterConfigSaveBlockedError):
        save_master_config({"project_name": "x", "ligands": {}, "receptors": {}}, station_id)
    with pytest.raises(MasterConfigSaveBlockedError):
        save_library_config({"ligands": {"a": {"smiles": "C", "active": True}}}, station_id)


def test_dry_run_passed_persists_per_station(station):
    station_id, _ = station
    assert not read_dry_run_passed(station_id)
    write_dry_run_passed(station_id, True)
    assert read_dry_run_passed(station_id)
    write_dry_run_passed(station_id, False)
    assert not read_dry_run_passed(station_id)


def test_effective_enable_plip_for_hbond_enforcement(monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    assert effective_enable_plip(False, True, "ASP217")
    assert not effective_enable_plip(False, False, "ASP217")


def test_effective_enable_plip_gated_on_academic(monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    assert not effective_enable_plip(True, False, None)
    assert not effective_enable_plip(False, True, "ASP217")


def test_academic_tier_keeps_stale_admet_on_run(monkeypatch, tmp_path) -> None:
    """Revised 2026-12-28: this asserted the profile was deleted (see F5).

    ``run_pipeline`` unlinked ``results/admet_profile.csv`` on a tier without the
    ADMET dashboard, so the first run after a Pro licence lapsed destroyed a
    profile the customer had paid to produce. The run still writes no ADMET rows
    and nothing reads the file while the feature is off — export, the REST routes
    and the UI all gate on ``ADMET_DASHBOARD`` — so the profile survives the run
    and comes back on renewal. Companion preservation tests:
    ``tests/test_tier_artifact_preservation.py``.
    """
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_STATION", "AdmetClearTest")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    admet = rel("results", "admet_profile.csv")
    admet.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{"Name": "warfarin_S", "SMILES": "C", "MW": 300}]).to_csv(admet, index=False)
    sdf = rel("results", "ligands", "warfarin_S.sdf")
    pdbqt = rel("pdbqt_ligands", "warfarin_S.pdbqt")
    sdf.parent.mkdir(parents=True, exist_ok=True)
    pdbqt.parent.mkdir(parents=True, exist_ok=True)
    sdf.write_text("stub", encoding="utf-8")
    pdbqt.write_text("stub", encoding="utf-8")
    runs = rel("runs", "run_admet")
    runs.mkdir(parents=True, exist_ok=True)

    config_path = rel("config.yaml")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        "project_name: AdmetClearTest\n"
        "workflow:\n  physiological_protonation: false\n  pre_dock_filter_pains: false\n"
        "docking_params:\n  exhaustiveness: 8\n  num_modes: 9\n  num_conformers: 5\n"
        "receptors:\n  VKORC1_Human:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
        "ligands:\n  warfarin_S:\n    active: true\n    smiles: CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O\n",
        encoding="utf-8",
    )

    from docking_pro.pipeline import orchestrator as orch
    from rdkit import Chem

    mol = Chem.MolFromSmiles("CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O")
    monkeypatch.setattr(
        orch,
        "prepare_ligand_library",
        lambda smiles_dict: pd.DataFrame({"Name": ["warfarin_S"], "Mol": [mol]}),
    )
    monkeypatch.setattr(orch, "generate_3d_conformers", lambda *a, **k: None)

    admet_before = admet.read_bytes()

    def assert_admet_survived(*_a, **_k):
        assert admet.is_file(), "run_pipeline deleted the lab's ADMET profile"
        assert admet.read_bytes() == admet_before
        raise RuntimeError("stop")

    monkeypatch.setattr(orch, "batch_convert_ligands", assert_admet_survived)
    monkeypatch.setattr(orch, "apply_results_policy_before_run", lambda *a, **k: None)
    monkeypatch.setattr(orch, "create_run_folder", lambda *a, **k: runs)

    try:
        orch.run_pipeline(config_path=config_path, enable_flexible=False)
    except RuntimeError as exc:
        assert str(exc) == "stop"

    assert admet.is_file()
    assert admet.read_bytes() == admet_before
    get_project_root.cache_clear()
    clear_paths_cache()


def test_orchestrator_rejects_ensemble_over_tier_frame_limit(monkeypatch, tmp_path, caplog) -> None:
    """P4-010: orchestrator enforces max_ensemble_frames at runtime, not only in dry-run."""
    import logging

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_STATION", "EnsembleLimitTest")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()
    caplog.set_level(logging.ERROR, logger="docking_pro.pipeline.orchestrator")

    config_path = rel("config.yaml")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        "project_name: EnsembleLimitTest\n"
        "workflow:\n  physiological_protonation: false\n  pre_dock_filter_pains: false\n"
        "docking_params:\n  exhaustiveness: 8\n  num_modes: 9\n  num_conformers: 5\n"
        "receptors:\n  VKORC1_Human:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
        "    ensemble_enabled: true\n"
        "    ensemble_members:\n"
        + "".join(f"      - frame_{i}.pdb\n" for i in range(21))
        + "ligands:\n  warfarin_S:\n    active: true\n    smiles: CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O\n",
        encoding="utf-8",
    )
    runs = rel("runs", "run_ensemble_limit")
    runs.mkdir(parents=True, exist_ok=True)
    sdf = rel("results", "ligands", "warfarin_S.sdf")
    pdbqt = rel("pdbqt_ligands", "warfarin_S.pdbqt")
    sdf.parent.mkdir(parents=True, exist_ok=True)
    pdbqt.parent.mkdir(parents=True, exist_ok=True)
    sdf.write_text("stub", encoding="utf-8")
    pdbqt.write_text("stub", encoding="utf-8")

    from docking_pro.pipeline import orchestrator as orch
    from rdkit import Chem

    mol = Chem.MolFromSmiles("CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O")
    monkeypatch.setattr(
        orch,
        "prepare_ligand_library",
        lambda smiles_dict: pd.DataFrame({"Name": ["warfarin_S"], "Mol": [mol]}),
    )
    monkeypatch.setattr(orch, "generate_3d_conformers", lambda *a, **k: None)
    monkeypatch.setattr(orch, "batch_convert_ligands", lambda *a, **k: None)
    monkeypatch.setattr(orch, "apply_results_policy_before_run", lambda *a, **k: None)
    monkeypatch.setattr(orch, "create_run_folder", lambda *a, **k: runs)
    monkeypatch.setattr(orch, "finalize_run_manifest", lambda *a, **k: None)
    monkeypatch.setattr(orch, "archive_run_outputs", lambda *a, **k: [])
    monkeypatch.setattr(orch, "begin_run_tracking", lambda *a, **k: "2026-01-01T00:00:00Z")
    monkeypatch.setattr(orch, "_upsert_run_status", lambda *a, **k: None)
    monkeypatch.setattr(
        orch,
        "list_configured_ensemble_members",
        lambda _info: [Path(f"/tmp/frame_{i}.pdb") for i in range(21)],
    )

    outcome: dict[str, object] = {}
    results = orch.run_pipeline(config_path=config_path, enable_flexible=False, outcome=outcome)

    assert "VKORC1_Human" not in results
    assert any("tier limit is 20" in record.message for record in caplog.records)
    assert outcome.get("error") and "tier limit is 20" in str(outcome["error"])

    get_project_root.cache_clear()
    clear_paths_cache()


def test_pipeline_run_options_as_kwargs():
    opts = PipelineRunOptions(enable_plip=True, skip_pre_dock_filter=True)
    kwargs = opts.as_kwargs()
    assert kwargs["enable_plip"] is True
    assert kwargs["skip_pre_dock_filter"] is True


@pytest.fixture
def api_client(monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-key")
    from docking_pro.api import server

    server._reset_job_runtime()
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    return TestClient(server.create_app(), headers={"X-API-Key": "test-key"})


@patch("docking_pro.api.server.validate_pipeline_config")
def test_api_dry_run_endpoint(mock_validate, api_client, tmp_path, monkeypatch):
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.pipeline.dry_run import DryRunResult

    mock_validate.return_value = DryRunResult(messages=["ok"])
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    clear_paths_cache()
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")

    response = api_client.post(
        "/jobs/dry-run",
        json={
            "ligands": {"aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"},
            "receptor_name": "VKORC1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert "ok" in body
    assert "errors" in body


@patch("docking_pro.api.server._ensure_worker")
def test_api_job_recovery_requeues_queued_job(_mock_worker, tmp_path, monkeypatch):
    import queue as queue_mod

    from docking_pro.paths import clear_paths_cache, get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    clear_paths_cache()
    monkeypatch.delenv("DOCKING_PRO_API_SYNC", raising=False)
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")

    from docking_pro.api import server
    from docking_pro.api.job_store import clear_jobs, upsert_job

    clear_jobs()
    server._jobs.clear()
    server._recovery_done = False
    server._job_queue = queue_mod.Queue()
    upsert_job(
        "recover01",
        {
            "job_id": "recover01",
            "status": "running",
            "request": {
                "ligands": {"aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"},
                "receptor_name": "VKORC1",
                "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
                "enable_plip": False,
            },
        },
    )
    server._recover_pending_jobs()
    item = server._job_queue.get_nowait()
    assert item[0] == "recover01"

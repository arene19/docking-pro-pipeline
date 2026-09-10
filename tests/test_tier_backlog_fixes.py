"""Tests for Tier 1/2 backlog fixes."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from docking_pro.api.job_store import clear_jobs, get_job, load_jobs, upsert_job
from docking_pro.ui.components.library_tables import master_to_receptor_df, receptor_df_to_master


def test_receptor_rename_preserves_hidden_fields():
    previous = {
        "VKORC1": {
            "active": True,
            "pdb_id": "6WV3",
            "chain": "A",
            "force_center": [1.0, 2.0, 3.0],
            "selected_pocket": 2,
            "ensemble_members": ["frame_a.pdb"],
        }
    }
    original_df = master_to_receptor_df(previous)
    renamed_df = original_df.copy()
    renamed_df.loc[0, "Target Name"] = "VKORC1_Human"
    updated = receptor_df_to_master(renamed_df, previous, original_df=original_df)
    assert "VKORC1_Human" in updated
    entry = updated["VKORC1_Human"]
    assert entry["force_center"] == [1.0, 2.0, 3.0]
    assert entry["selected_pocket"] == 2
    assert entry["ensemble_members"] == ["frame_a.pdb"]


def test_receptor_df_to_master_none_padding_defaults_to_six():
    df = master_to_receptor_df(
        {
            "HIV_Protease": {
                "active": True,
                "pdb_id": "1HSG",
                "chain": "A",
                "native_ligand_resname": "MK1",
                "padding": 6.0,
            }
        }
    )
    df.loc[0, "Padding (Å)"] = None
    updated = receptor_df_to_master(df, original_df=df)
    assert updated["HIV_Protease"]["padding"] == 6.0


def test_receptor_df_to_master_none_cells_not_saved_as_literal_none():
    df = master_to_receptor_df({"Bad": {"active": True, "pdb_id": "1HSG", "chain": "A", "padding": 6.0}})
    df.loc[0, "Target Name"] = "HIV_Protease"
    df.loc[0, "PDB ID"] = None
    df.loc[0, "Native Ligand Res"] = None
    updated = receptor_df_to_master(df, original_df=df)
    entry = updated["HIV_Protease"]
    assert entry["pdb_id"] == ""
    assert entry["native_ligand_resname"] == ""


def test_sanitize_receptor_registry_drops_none_key():
    from docking_pro.ui.components.library_tables import _sanitize_receptor_registry

    cleaned = _sanitize_receptor_registry({"None": {"pdb_id": "1HSG"}, "HIV_Protease": {"pdb_id": "1HSG"}})
    assert "None" not in cleaned
    assert "HIV_Protease" in cleaned


def test_api_job_store_persists(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_jobs()
    upsert_job("job123", {"job_id": "job123", "status": "queued"})
    reloaded = load_jobs()
    assert "job123" in reloaded
    assert get_job("job123")["status"] == "queued"
    clear_jobs()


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


@patch("docking_pro.api.server._execute_job")
def test_api_job_survives_runtime_reset(mock_execute, api_client, tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.api import server

    get_project_root.cache_clear()
    clear_paths_cache()
    server._reset_job_runtime()
    response = api_client.post(
        "/jobs",
        json={
            "ligands": {"aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"},
            "receptor_name": "VKORC1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
            "run_validation": False,
        },
    )
    job_id = response.json()["job_id"]
    server._jobs.clear()
    status = api_client.get(f"/jobs/{job_id}")
    assert status.status_code == 200
    assert status.json()["job_id"] == job_id
    server._reset_job_runtime()

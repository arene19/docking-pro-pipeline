"""Batch + cloud routes for React UI (Prompt 4)."""

from __future__ import annotations

import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


@pytest.fixture()
def enterprise_client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


HEADERS = {"X-API-Key": "test-workspace-key"}


def _make_station(client: TestClient, name: str = "Batch Station") -> str:
    created = client.post("/stations", json={"name": name, "description": "t"}, headers=HEADERS)
    assert created.status_code == 201, created.text
    return created.json()["id"]


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_batch_capabilities_pro(client) -> None:
    station_id = _make_station(client)
    caps = client.get(f"/stations/{station_id}/batch/capabilities", headers=HEADERS)
    assert caps.status_code == 200, caps.text
    body = caps.json()
    assert body["features"]["local_batch"] is True
    assert body["features"]["cloud_batch"] is False
    assert "local" in body["cloud_backends"]


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_batch_checkpoint_empty_and_clear(client) -> None:
    station_id = _make_station(client, "Ckpt Station")
    ck = client.get(f"/stations/{station_id}/batch/checkpoint", headers=HEADERS)
    assert ck.status_code == 200, ck.text
    assert ck.json()["checkpoint"] is None

    cleared = client.delete(f"/stations/{station_id}/batch/checkpoint", headers=HEADERS)
    assert cleared.status_code == 200
    assert cleared.json()["ok"] is True


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_batch_csv_parse(client) -> None:
    station_id = _make_station(client, "CSV Station")
    csv_bytes = b"ligand_id,smiles\nligA,CCO\nligB,CCN\n"
    res = client.post(
        f"/stations/{station_id}/batch/csv/parse",
        headers=HEADERS,
        files={"file": ("batch.csv", io.BytesIO(csv_bytes), "text/csv")},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["count"] == 2
    assert "ligA" in body["ligands"]
    assert "ligB" in body["ligands"]


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_cloud_batch_requires_enterprise(client) -> None:
    station_id = _make_station(client, "Cloud Deny")
    res = client.get(f"/stations/{station_id}/cloud/jobs", headers=HEADERS)
    assert res.status_code == 403


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_cloud_jobs_list_enterprise(enterprise_client) -> None:
    station_id = _make_station(enterprise_client, "Cloud OK")
    caps = enterprise_client.get(
        f"/stations/{station_id}/batch/capabilities", headers=HEADERS
    )
    assert caps.status_code == 200
    assert caps.json()["features"]["cloud_batch"] is True

    jobs = enterprise_client.get(f"/stations/{station_id}/cloud/jobs", headers=HEADERS)
    assert jobs.status_code == 200, jobs.text
    assert jobs.json()["jobs"] == []

"""Results / Export API routes for React UI (Prompt 3)."""

from __future__ import annotations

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


def _make_station(client: TestClient, name: str = "Results Export") -> str:
    created = client.post("/stations", json={"name": name, "description": "t"}, headers=HEADERS)
    assert created.status_code == 201, created.text
    return created.json()["id"]


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_results_capabilities_and_empty_tables(client) -> None:
    station_id = _make_station(client)
    caps = client.get(f"/stations/{station_id}/results/capabilities", headers=HEADERS)
    assert caps.status_code == 200, caps.text
    body = caps.json()
    assert body["features"]["admet"] is True
    assert body["features"]["plip"] is True
    assert body["features"]["run_compare"] is True
    assert body["features"]["structure_viewer"] is True

    export = client.get(f"/stations/{station_id}/results/export", headers=HEADERS)
    assert export.status_code == 200, export.text
    assert export.json()["total"] == 0

    plip = client.get(f"/stations/{station_id}/results/plip", headers=HEADERS)
    assert plip.status_code == 200
    assert plip.json()["total"] == 0

    admet = client.get(f"/stations/{station_id}/results/admet", headers=HEADERS)
    assert admet.status_code == 200
    assert admet.json()["total"] == 0

    poses = client.get(f"/stations/{station_id}/poses", headers=HEADERS)
    assert poses.status_code == 200
    assert poses.json()["targets"] == []


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_methods_and_report_exports_empty(client) -> None:
    station_id = _make_station(client, "Methods Station")
    methods = client.get(f"/stations/{station_id}/exports/methods.txt", headers=HEADERS)
    assert methods.status_code == 200, methods.text
    assert "text" in methods.json()
    assert methods.json()["text"]

    dl = client.get(f"/stations/{station_id}/exports/methods.txt/download", headers=HEADERS)
    assert dl.status_code == 200
    assert "text/plain" in dl.headers.get("content-type", "")

    csv = client.get(f"/stations/{station_id}/exports/report.csv", headers=HEADERS)
    assert csv.status_code == 200
    assert "text/csv" in csv.headers.get("content-type", "")

    xlsx = client.get(f"/stations/{station_id}/exports/report.xlsx", headers=HEADERS)
    assert xlsx.status_code == 200

    pdf = client.get(f"/stations/{station_id}/exports/report.pdf", headers=HEADERS)
    assert pdf.status_code == 200
    assert "pdf" in pdf.headers.get("content-type", "")


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_run_compare_requires_two_runs(client) -> None:
    station_id = _make_station(client, "Compare Station")
    res = client.get(
        f"/stations/{station_id}/runs/compare",
        headers=HEADERS,
        params={"run_a": "run_a", "run_b": "run_b"},
    )
    assert res.status_code == 200
    assert res.json()["rows"] == []


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_station_zip_ok_on_pro(client) -> None:
    station_id = _make_station(client, "Zip Pro")
    ok = client.get(f"/stations/{station_id}/export.zip", headers=HEADERS)
    assert ok.status_code == 200, ok.text
    assert ok.headers.get("content-type", "").startswith("application/zip")


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_station_zip_ok_on_enterprise(enterprise_client) -> None:
    ent_id = _make_station(enterprise_client, "Zip Ent")
    ok = enterprise_client.get(f"/stations/{ent_id}/export.zip", headers=HEADERS)
    assert ok.status_code == 200, ok.text
    assert ok.headers.get("content-type", "").startswith("application/zip")

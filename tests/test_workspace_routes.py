"""Workspace API routes for React UI."""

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
    # Mount workspace router alone — avoids importing full pipeline/rdkit via create_app.
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


def test_ui_mode_endpoint(client) -> None:
    res = client.get("/ui/mode")
    assert res.status_code == 200
    assert res.json()["ui"] == "react"


def test_client_is_local_customer_docker_bridge(monkeypatch) -> None:
    from docking_pro.api.workspace_routes import _client_is_local

    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    assert _client_is_local("127.0.0.1") is True
    assert _client_is_local("172.17.0.1") is False
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    assert _client_is_local("172.17.0.1") is True
    assert _client_is_local("192.168.65.1") is True


def test_client_config_loopback_includes_local_key(client) -> None:
    res = client.get("/ui/client-config")
    assert res.status_code == 200
    body = res.json()
    assert body["ui"] == "react"
    assert body["tier"] == "pro"
    assert body.get("version")
    assert isinstance(body["version"], str)
    assert body["api_key_required"] is True
    assert body.get("local_api_key") == "test-workspace-key"
    assert body.get("sso_enabled") is False
    assert body.get("sso_providers") == []


def test_desktop_exchange_requires_sso(client) -> None:
    res = client.post("/ui/desktop-exchange", json={"desktop_auth_code": "nope"})
    assert res.status_code == 403



def test_stations_list_create(client) -> None:
    headers = {"X-API-Key": "test-workspace-key"}
    created = client.post(
        "/stations", json={"name": "React Station", "description": "t"}, headers=headers
    )
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]
    listed = client.get("/stations", headers=headers)
    assert listed.status_code == 200
    assert any(s["id"] == station_id for s in listed.json()["stations"])
    detail = client.get(f"/stations/{station_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["id"] == station_id


def test_onboarding_resolve_accepts_json_body(client) -> None:
    """Regression: nested OnboardingResolveBody was treated as a query param (422)."""
    headers = {"X-API-Key": "test-workspace-key"}
    created = client.post(
        "/stations", json={"name": "Onboard Empty", "description": ""}, headers=headers
    )
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]
    res = client.post(
        f"/stations/{station_id}/onboarding/resolve",
        headers=headers,
        json={"mode": "empty"},
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"ok": True, "mode": "empty"}


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_stations_config_and_results(client) -> None:
    headers = {"X-API-Key": "test-workspace-key"}
    created = client.post(
        "/stations", json={"name": "React Config", "description": "t"}, headers=headers
    )
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]

    cfg = client.get(f"/stations/{station_id}/config", headers=headers)
    assert cfg.status_code == 200
    master = cfg.json()["master"]
    assert "ligands" in master

    put = client.put(
        f"/stations/{station_id}/config",
        headers=headers,
        json={
            "ligands": {"ASPIRIN": {"smiles": "CC(=O)OC1=CC=CC=C1C(=O)O", "active": True}},
            "receptors": {"TARGET_A": {"pdb_id": "1OYT", "active": True}},
        },
    )
    assert put.status_code == 200, put.text
    assert "ASPIRIN" in put.json()["master"]["ligands"]

    scr = client.get(f"/stations/{station_id}/results/screening", headers=headers)
    assert scr.status_code == 200
    assert scr.json()["total"] == 0

    runs = client.get(f"/stations/{station_id}/runs", headers=headers)
    assert runs.status_code == 200
    assert runs.json()["runs"] == []


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_setup_capabilities_and_grid_patch(client) -> None:
    headers = {"X-API-Key": "test-workspace-key"}
    created = client.post(
        "/stations", json={"name": "Setup Caps", "description": "t"}, headers=headers
    )
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]

    put = client.put(
        f"/stations/{station_id}/config",
        headers=headers,
        json={"receptors": {"TARGET_A": {"pdb_id": "1OYT", "active": True, "padding": 6}}},
    )
    assert put.status_code == 200, put.text

    caps = client.get(f"/stations/{station_id}/setup/capabilities", headers=headers)
    assert caps.status_code == 200
    body = caps.json()
    assert "fpocket" in body["pocket_engines"]
    assert body["features"]["p2rank"] is True
    assert body["features"]["library_presets"] is True

    grid = client.patch(
        f"/stations/{station_id}/receptors/TARGET_A/grid",
        headers=headers,
        json={
            "force_center": [1.0, 2.0, 3.0],
            "force_size": [18.0, 18.0, 18.0],
            "use_forced_grid": True,
        },
    )
    assert grid.status_code == 200, grid.text
    receptor = grid.json()["receptor"]
    assert receptor["force_center"] == [1.0, 2.0, 3.0]
    assert receptor["force_size"] == [18.0, 18.0, 18.0]

    cleared = client.patch(
        f"/stations/{station_id}/receptors/TARGET_A/grid",
        headers=headers,
        json={"clear": True},
    )
    assert cleared.status_code == 200
    assert "force_center" not in cleared.json()["receptor"]


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for ligand chemistry",
)
def test_library_presets_and_stereo_tautomer(client) -> None:
    headers = {"X-API-Key": "test-workspace-key"}
    created = client.post(
        "/stations", json={"name": "Ligand Tools", "description": "t"}, headers=headers
    )
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]

    listed = client.get(f"/stations/{station_id}/library-presets", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["enabled"] is True
    assert len(listed.json()["presets"]) >= 1
    preset_id = listed.json()["presets"][0]["id"]

    applied = client.post(
        f"/stations/{station_id}/library-presets/{preset_id}/apply",
        headers=headers,
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["added"] > 0

    stereo = client.post(
        f"/stations/{station_id}/ligands/chemistry/stereoisomers",
        headers=headers,
        json={"base_name": "demo", "smiles": "C(O)C(N)C(=O)O", "max_isomers": 4, "persist": True},
    )
    assert stereo.status_code == 200, stereo.text
    assert stereo.json()["added"] >= 1

    taut = client.post(
        f"/stations/{station_id}/ligands/chemistry/tautomers/preview",
        headers=headers,
        json={"base_name": "war", "smiles": "CC(=O)CC(C1=CC=CC=C1)C1=C(O)C2=CC=CC=C2OC1=O", "max_tautomers": 3},
    )
    assert taut.status_code == 200, taut.text
    rows = taut.json()["rows"]
    assert rows
    applied_taut = client.post(
        f"/stations/{station_id}/ligands/chemistry/tautomers/apply",
        headers=headers,
        json={"rows": rows},
    )
    assert applied_taut.status_code == 200
    assert applied_taut.json()["added"] == len(rows)


def test_cache_clear_and_archive_preview(client) -> None:
    headers = {"X-API-Key": "test-workspace-key"}
    created = client.post(
        "/stations", json={"name": "Cache Fresh", "description": "t"}, headers=headers
    )
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]

    put = client.put(
        f"/stations/{station_id}/config",
        headers=headers,
        json={"ligands": {"ASPIRIN": {"smiles": "CC(=O)OC1=CC=CC=C1C(=O)O", "active": True}}},
    )
    assert put.status_code == 200

    cleared = client.post(
        f"/stations/{station_id}/ligands/cache/clear",
        headers=headers,
        json={"ligand_ids": ["ASPIRIN"], "clear_input": True, "clear_docked": True, "clear_csv_rows": True},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["ligand_count"] == 1

    preview = client.get(f"/stations/{station_id}/archive/preview", headers=headers)
    assert preview.status_code == 200
    assert "files" in preview.json()

    fresh = client.post(f"/stations/{station_id}/archive/start-fresh", headers=headers)
    assert fresh.status_code == 200
    assert "archive_name" in fresh.json()


def test_station_run_notes_includes_warnings_and_prep(client, tmp_path, monkeypatch) -> None:
    import json

    headers = {"X-API-Key": "test-workspace-key"}
    created = client.post(
        "/stations", json={"name": "Run Notes", "description": "t"}, headers=headers
    )
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]

    put = client.put(
        f"/stations/{station_id}/config",
        headers=headers,
        json={"receptors": {"VKORC1_Human": {"pdb_id": "6WV3", "active": True, "require_cofactors": False}}},
    )
    assert put.status_code == 200, put.text

    run_id = "run_notes_flex"
    run_dir = tmp_path / "workspaces" / station_id / "runs" / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "status": "completed",
                "warnings": [
                    "Flexible side-chains were configured for VKORC1_Human but prep failed "
                    "(boom). Docking used a rigid receptor — scores may be weaker than "
                    "flexible validation runs."
                ],
                "receptor_prep": {
                    "VKORC1_Human": {"tool": "meeko", "heterogens_stripped": ["HEM"]},
                },
            }
        ),
        encoding="utf-8",
    )

    notes = client.get(f"/stations/{station_id}/runs/{run_id}/notes", headers=headers)
    assert notes.status_code == 200, notes.text
    body = notes.json()
    assert body["run_id"] == run_id
    assert any("VKORC1_Human" in w and "rigid receptor" in w for w in body["warnings"])
    assert any("VKORC1_Human" in line for line in body["caveat_lines"])
    assert body["receptor_prep"]
    assert body["receptor_prep"][0]["target"] == "VKORC1_Human"
    assert body["receptor_prep"][0]["label"] == "Meeko"
    assert "HEM" in body["receptor_prep"][0]["heterogens_stripped"]

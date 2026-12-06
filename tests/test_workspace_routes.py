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


def test_client_is_local_loopback_only(monkeypatch) -> None:
    from docking_pro.api.workspace_routes import _client_is_local

    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    assert _client_is_local("127.0.0.1") is True
    assert _client_is_local("::1") is True
    assert _client_is_local("172.17.0.1") is False
    # Customer deploy: Docker bridge peers are every browser on the published port.
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    assert _client_is_local("172.17.0.1") is False
    assert _client_is_local("192.168.65.1") is False
    assert _client_is_local("127.0.0.1") is True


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



def test_stations_list_skips_folders_without_station_yaml(client, tmp_path) -> None:
    """Projects only lists stations the server can open."""
    broken = tmp_path / "workspaces" / "Coumarin_2OMe_VKOR"
    broken.mkdir(parents=True)
    (broken / "notes.txt").write_text("no station.yaml", encoding="utf-8")
    created = client.post(
        "/stations",
        json={"name": "Coumarin_CA_FXI", "description": "openable"},
        headers={"X-API-Key": "test-workspace-key"},
    )
    assert created.status_code == 201, created.text
    listed = client.get("/stations", headers={"X-API-Key": "test-workspace-key"})
    assert listed.status_code == 200, listed.text
    ids = [row["id"] for row in listed.json()["stations"]]
    assert "Coumarin_CA_FXI" in ids
    assert "Coumarin_2OMe_VKOR" not in ids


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
    assert applied_taut.json()["replaced"] == []

    replaced_taut = client.post(
        f"/stations/{station_id}/ligands/chemistry/tautomers/apply",
        headers=headers,
        json={"rows": rows},
    )
    assert replaced_taut.status_code == 200, replaced_taut.text
    assert replaced_taut.json()["replaced"] == [row["name"] for row in rows]

    replaced_stereo = client.post(
        f"/stations/{station_id}/ligands/chemistry/stereoisomers",
        headers=headers,
        json={"base_name": "demo", "smiles": "C(O)C(N)C(=O)O", "max_isomers": 4, "persist": True},
    )
    assert replaced_stereo.status_code == 200, replaced_stereo.text
    stereo_names = [entry["name"] for entry in replaced_stereo.json()["entries"]]
    assert stereo_names
    assert replaced_stereo.json()["replaced"] == stereo_names


def test_blank_warhead_is_stored_on_the_ligand_record(client) -> None:
    headers = {"X-API-Key": "test-workspace-key"}
    created = client.post(
        "/stations", json={"name": "Warhead None", "description": "t"}, headers=headers
    )
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]
    put = client.put(
        f"/stations/{station_id}/config",
        headers=headers,
        json={
            "ligands": {
                "ethanol": {"smiles": "CCO", "active": True, "warhead": ""},
            }
        },
    )
    assert put.status_code == 200, put.text
    stored = put.json()["master"]["ligands"]["ethanol"]
    assert stored["warhead"] == ""
    assert stored["warhead"] != "acrylamide"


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


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)
def test_unreadable_master_config_is_not_internal_error(client, tmp_path) -> None:
    headers = {"X-API-Key": "test-workspace-key"}
    created = client.post(
        "/stations",
        json={"name": "Broken Config", "description": ""},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]
    master_path = tmp_path / "workspaces" / station_id / "config_master.yaml"
    broken = "receptors: [\n  - not: valid\n"
    master_path.write_text(broken, encoding="utf-8")

    loaded = client.get(f"/stations/{station_id}/config", headers=headers)
    assert loaded.status_code != 500, loaded.text
    assert "Could not load station config" in loaded.text

    saved = client.put(
        f"/stations/{station_id}/config",
        headers=headers,
        json={"project_name": "should-not-write"},
    )
    assert saved.status_code != 500, saved.text
    assert "Could not load station config" in saved.text
    assert master_path.read_text(encoding="utf-8") == broken


def test_grid_patch_persists_receptor_prep_policy(client) -> None:
    """Setup-tab prep choices must round-trip into the receptor config."""
    headers = {"X-API-Key": "test-workspace-key"}
    created = client.post(
        "/stations", json={"name": "Prep Policy", "description": "t"}, headers=headers
    )
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]
    client.put(
        f"/stations/{station_id}/config",
        headers=headers,
        json={"receptors": {"TARGET_A": {"pdb_id": "1OYT", "active": True, "padding": 6}}},
    )

    patched = client.patch(
        f"/stations/{station_id}/receptors/TARGET_A/grid",
        headers=headers,
        json={
            "prep_waters": "keep",
            "prep_ions": "keep",
            "prep_cofactors": "remove",
            "prep_ph": 6.5,
            "prep_rebuild_missing_loops": False,
            "prep_complete_side_chains": True,
        },
    )
    assert patched.status_code == 200, patched.text
    receptor = patched.json()["receptor"]
    assert receptor["prep_waters"] == "keep"
    assert receptor["prep_ions"] == "keep"
    assert receptor["prep_cofactors"] == "remove"
    assert receptor["prep_ph"] == 6.5
    assert receptor["prep_rebuild_missing_loops"] is False

    from docking_pro.pipeline.prep_policy import ReceptorPrepPolicy

    policy = ReceptorPrepPolicy.from_config(receptor, {})
    assert (policy.waters, policy.ions, policy.cofactors) == ("keep", "keep", "remove")
    assert policy.ph == 6.5
    assert policy.rebuild_missing_loops is False


def test_grid_patch_rejects_an_invalid_prep_disposition(client) -> None:
    headers = {"X-API-Key": "test-workspace-key"}
    created = client.post(
        "/stations", json={"name": "Prep Policy Bad", "description": "t"}, headers=headers
    )
    station_id = created.json()["id"]
    client.put(
        f"/stations/{station_id}/config",
        headers=headers,
        json={"receptors": {"TARGET_A": {"pdb_id": "1OYT", "active": True}}},
    )

    bad = client.patch(
        f"/stations/{station_id}/receptors/TARGET_A/grid",
        headers=headers,
        json={"prep_ions": "maybe"},
    )
    assert bad.status_code == 400
    assert "keep" in bad.json()["detail"]

    bad_ph = client.patch(
        f"/stations/{station_id}/receptors/TARGET_A/grid",
        headers=headers,
        json={"prep_ph": 99},
    )
    assert bad_ph.status_code == 400

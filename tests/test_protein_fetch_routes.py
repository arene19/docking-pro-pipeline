"""Focused tests for station-scoped protein fetch and upload ingestion."""

from __future__ import annotations

import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

import pytest


PDB_TEXT = """\
HEADER    TRANSFERASE                             01-JAN-24   1ABC
TITLE     TEST KINASE FOR DOCKING
EXPDTA    X-RAY DIFFRACTION
REMARK   2 RESOLUTION.    2.10 ANGSTROMS.
REMARK   3   FREE R VALUE                     : 0.245
ATOM      1  N   GLY A   1      11.104  13.207  10.000  1.00 20.00           N
ATOM      2  CA  GLY A   1      12.104  13.207  10.000  1.00 20.00           C
TER
END
"""


@pytest.fixture()
def protein_client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-protein-key")

    from docking_pro.paths import clear_paths_cache, set_active_station
    from docking_pro.api.error_handlers import register_error_handlers
    from docking_pro.api.workspace_routes import create_workspace_router

    set_active_station(None)
    clear_paths_cache()
    app = FastAPI()
    # The same handlers production registers: without them a coded failure
    # from these routes arrives as an unhandled 500 instead of its body.
    register_error_handlers(app)
    app.include_router(create_workspace_router())
    yield TestClient(app), tmp_path
    set_active_station(None)
    clear_paths_cache()


def _create_station(client: TestClient) -> tuple[str, dict[str, str]]:
    headers = {"X-API-Key": "test-protein-key"}
    created = client.post(
        "/stations",
        json={"name": "Protein Fetch", "description": ""},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return created.json()["id"], headers


def test_fetch_protein_downloads_validates_and_activates_station_target(
    protein_client, monkeypatch
) -> None:
    client, root = protein_client
    station_id, headers = _create_station(client)
    calls: list[tuple[str, int]] = []

    class FakeResponse:
        text = PDB_TEXT

        @staticmethod
        def raise_for_status() -> None:
            return None

    def fake_get(url: str, timeout: int):
        calls.append((url, timeout))
        return FakeResponse()

    monkeypatch.setattr("docking_pro.pipeline.protein_prep.requests.get", fake_get)

    response = client.post(
        f"/stations/{station_id}/receptors/fetch",
        headers=headers,
        json={"pdb_id": "1abc", "target_name": "../../Human kinase / alpha"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert calls == [("https://files.rcsb.org/download/1ABC.pdb", 60)]
    assert body["target"] == "Human_kinase_alpha"
    assert body["pdb_id"] == "1ABC"
    assert body["title"] == "test kinase for docking"
    assert body["quality"] == {
        "resolution_angstrom": 2.1,
        "r_free": 0.245,
        "experimental_method": "X-RAY DIFFRACTION",
        "resolution_is_coarse": False,
        "is_ensemble_method": False,
    }
    assert body["atom_count"] == 2
    assert body["chain_ids"] == ["A"]
    assert body["receptor"]["active"] is True
    assert body["receptor"]["source"] == "rcsb"
    assert body["receptor"]["pdb_id"] == "1ABC"
    assert (root / "workspaces" / station_id / "proteins" / "raw" / "1ABC.pdb").is_file()

    config = client.get(f"/stations/{station_id}/config", headers=headers).json()["master"]
    assert config["receptors"]["Human_kinase_alpha"]["active"] is True
    assert config["receptors"]["Human_kinase_alpha"]["source"] == "rcsb"


@pytest.mark.parametrize(
    ("failure", "status_code", "code"),
    [
        # No entry with that ID is a different answer from "we could not reach
        # RCSB": the first is the user's typo, the second is their network.
        ("not_found", 404, "E2004"),
        ("offline", 502, "E2002"),
    ],
)
def test_fetch_protein_reports_network_failures_without_partial_config(
    protein_client, monkeypatch, failure: str, status_code: int, code: str
) -> None:
    client, root = protein_client
    station_id, headers = _create_station(client)

    def fake_get(url: str, timeout: int):
        if failure == "offline":
            raise requests.ConnectionError("no network")
        response = requests.Response()
        response.status_code = 404
        response.url = url
        response.raise_for_status()

    monkeypatch.setattr("docking_pro.pipeline.protein_prep.requests.get", fake_get)
    response = client.post(
        f"/stations/{station_id}/receptors/fetch",
        headers=headers,
        json={"pdb_id": "9ZZZ", "target_name": "Must_Not_Exist"},
    )

    assert response.status_code == status_code, response.text
    body = response.json()
    # The coded body the React error view reads: code, title, hint, ref at the
    # top level, and never the detail, which can name a path on disk.
    assert body["code"] == code, body
    assert body["title"] and body["hint"] and body["ref"], body
    assert "detail" not in body, body
    config = client.get(f"/stations/{station_id}/config", headers=headers).json()["master"]
    assert "Must_Not_Exist" not in (config.get("receptors") or {})
    assert not (
        root / "workspaces" / station_id / "proteins" / "raw" / "9ZZZ.pdb"
    ).exists()


def test_fetch_rejects_invalid_id_before_network(protein_client, monkeypatch) -> None:
    client, _root = protein_client
    station_id, headers = _create_station(client)

    def fail_get(*_args, **_kwargs):
        raise AssertionError("network must not be called")

    monkeypatch.setattr("docking_pro.pipeline.protein_prep.requests.get", fail_get)
    response = client.post(
        f"/stations/{station_id}/receptors/fetch",
        headers=headers,
        json={"pdb_id": "../x", "target_name": "Invalid"},
    )

    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "E2003", body
    # The format rule has to survive the move into the catalogue: it is the
    # whole of what the user needs to fix their typo.
    assert "four characters" in body["hint"]


def test_upload_validates_bytes_before_saving_or_creating_config(protein_client) -> None:
    client, root = protein_client
    station_id, headers = _create_station(client)
    endpoint = f"/stations/{station_id}/receptors/Uploaded_Target/upload"

    invalid = client.post(
        endpoint,
        headers=headers,
        data={"kind": "structure"},
        files={"file": ("bad.pdb", b"this is not a PDB", "chemical/x-pdb")},
    )
    assert invalid.status_code == 400
    assert "ATOM/HETATM" in invalid.json()["detail"]
    assert not (
        root / "workspaces" / station_id / "proteins" / "custom" / "Uploaded_Target.pdb"
    ).exists()
    config = client.get(f"/stations/{station_id}/config", headers=headers).json()["master"]
    assert "Uploaded_Target" not in (config.get("receptors") or {})

    valid = client.post(
        endpoint,
        headers=headers,
        data={"kind": "structure"},
        files={"file": ("good.pdb", PDB_TEXT.encode(), "chemical/x-pdb")},
    )
    assert valid.status_code == 200, valid.text
    body = valid.json()
    assert body["atom_count"] == 2
    assert body["chain_ids"] == ["A"]
    assert body["master"]["receptors"]["Uploaded_Target"]["active"] is True
    assert body["master"]["receptors"]["Uploaded_Target"]["source"] == "upload"

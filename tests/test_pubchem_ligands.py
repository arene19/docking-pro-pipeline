"""Focused PubChem lookup and validated ligand-add tests."""

from __future__ import annotations

import requests
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from docking_pro.integrations.pubchem import (
    PubChemMalformedResponse,
    PubChemNotFound,
    PubChemRateLimited,
    PubChemUnavailable,
    lookup_compound,
)


class FakeResponse:
    def __init__(self, status_code: int, payload=None):
        self.status_code = status_code
        self._payload = payload

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


@pytest.mark.parametrize(
    ("query", "path_part"),
    [("2244", "/cid/2244/"), ("acetyl salicylic/acid", "/name/acetyl%20salicylic%2Facid/")],
)
def test_pubchem_lookup_supports_exact_cid_and_encoded_name(monkeypatch, query, path_part):
    calls = []

    def fake_get(url, timeout, allow_redirects):
        calls.append((url, timeout, allow_redirects))
        return FakeResponse(
            200,
            {
                "PropertyTable": {
                    "Properties": [
                        {
                            "CID": 2244,
                            "Title": "Aspirin",
                            "CanonicalSMILES": "CC(=O)OC1=CC=CC=C1C(=O)O",
                            "IsomericSMILES": "CC(=O)OC1=CC=CC=C1C(=O)O",
                        }
                    ]
                }
            },
        )

    monkeypatch.setattr("docking_pro.integrations.pubchem.requests.get", fake_get)
    result = lookup_compound(query)
    assert result.cid == 2244
    assert result.name == "Aspirin"
    assert result.canonical_smiles
    assert result.isomeric_smiles
    assert path_part in calls[0][0]
    assert calls[0][0].startswith("https://pubchem.ncbi.nlm.nih.gov/")
    assert calls[0][1] == 10
    assert calls[0][2] is False


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (FakeResponse(404), PubChemNotFound),
        (FakeResponse(429), PubChemRateLimited),
        (FakeResponse(302), PubChemUnavailable),
        (FakeResponse(200, {"unexpected": []}), PubChemMalformedResponse),
        (FakeResponse(200, ValueError("not json")), PubChemMalformedResponse),
    ],
)
def test_pubchem_lookup_handles_http_and_malformed_responses(monkeypatch, response, error):
    monkeypatch.setattr(
        "docking_pro.integrations.pubchem.requests.get",
        lambda _url, timeout, allow_redirects: response,
    )
    with pytest.raises(error):
        lookup_compound("aspirin")


@pytest.mark.parametrize("exception", [requests.ConnectionError("offline"), requests.Timeout("slow")])
def test_pubchem_lookup_handles_offline_and_timeout(monkeypatch, exception):
    def fail(_url, timeout, allow_redirects):
        raise exception

    monkeypatch.setattr("docking_pro.integrations.pubchem.requests.get", fail)
    with pytest.raises(PubChemUnavailable):
        lookup_compound("aspirin")


@pytest.mark.parametrize("timeout", [0, -1, 31])
def test_pubchem_lookup_rejects_unsafe_timeout(timeout):
    with pytest.raises(ValueError, match="timeout"):
        lookup_compound("aspirin", timeout=timeout)


@pytest.fixture()
def ligand_client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-ligand-key")
    from docking_pro.api.workspace_routes import create_workspace_router
    from docking_pro.paths import clear_paths_cache, set_active_station

    set_active_station(None)
    clear_paths_cache()
    app = FastAPI()
    app.include_router(create_workspace_router())
    client = TestClient(app)
    headers = {"X-API-Key": "test-ligand-key"}
    created = client.post("/stations", json={"name": "Ligands", "description": ""}, headers=headers)
    assert created.status_code == 201
    yield client, created.json()["id"], headers
    set_active_station(None)
    clear_paths_cache()


def test_validate_add_canonicalizes_and_rejects_invalid_atomically(ligand_client):
    client, station_id, headers = ligand_client
    endpoint = f"/stations/{station_id}/ligands/validate-add"
    invalid = client.post(
        endpoint,
        headers=headers,
        json={
            "entries": [
                {"name": "ethanol", "smiles": "OCC"},
                {"name": "broken", "smiles": "C("},
            ]
        },
    )
    assert invalid.status_code == 400
    assert invalid.json()["detail"]["invalid"][0]["name"] == "broken"
    config = client.get(f"/stations/{station_id}/config", headers=headers).json()["master"]
    assert not config.get("ligands")

    added = client.post(
        endpoint,
        headers=headers,
        json={"entries": [{"name": "ethanol", "smiles": "OCC"}]},
    )
    assert added.status_code == 200, added.text
    assert added.json()["added"][0] == {"name": "ethanol", "smiles": "CCO", "active": True}


def test_validate_add_flags_duplicate_name_and_structure_without_overwrite(ligand_client):
    client, station_id, headers = ligand_client
    endpoint = f"/stations/{station_id}/ligands/validate-add"
    first = client.post(
        endpoint,
        headers=headers,
        json={"entries": [{"name": "ethanol", "smiles": "CCO"}]},
    )
    assert first.status_code == 200

    same_name = client.post(
        endpoint,
        headers=headers,
        json={"entries": [{"name": "ethanol", "smiles": "CCN"}]},
    )
    assert same_name.status_code == 409
    assert same_name.json()["detail"]["duplicate_names"] == ["ethanol"]

    same_structure = client.post(
        endpoint,
        headers=headers,
        json={"entries": [{"name": "ethyl_alcohol", "smiles": "OCC"}]},
    )
    assert same_structure.status_code == 409
    duplicate = same_structure.json()["detail"]["duplicate_structures"][0]
    assert duplicate["name"] == "ethyl_alcohol"
    assert duplicate["matches"] == ["ethanol"]
    config = client.get(f"/stations/{station_id}/config", headers=headers).json()["master"]
    assert config["ligands"] == {"ethanol": {"smiles": "CCO", "active": True}}


def test_pubchem_route_is_station_scoped_and_maps_rate_limit(ligand_client, monkeypatch):
    client, station_id, headers = ligand_client

    def limited(_query):
        raise PubChemRateLimited("PubChem rate limit reached. Wait briefly and try again.")

    monkeypatch.setattr("docking_pro.integrations.pubchem.lookup_compound", limited)
    response = client.post(
        f"/stations/{station_id}/ligands/pubchem/lookup",
        headers=headers,
        json={"query": "aspirin"},
    )
    assert response.status_code == 429
    assert "rate limit" in response.json()["detail"].lower()

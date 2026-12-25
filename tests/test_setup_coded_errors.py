"""Getting a structure into a project answers in codes.

The second batch of plan step 13's conversion. The RCSB fetch is the failure a
lab behind a corporate proxy actually meets — and before this it arrived as a
sentence with no code, so the user had nothing to quote and no Report button.

What is pinned here: the four transport failures collapse to one code (the
user's next move is the same whichever of them it was), a missing entry stays
its own code (that is the user's typo, not their network), and in every case
the body is the shape ``isCodedError`` in ``web/src/api.ts`` reads.
"""

from __future__ import annotations

import re

import pytest
import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

from docking_pro.errors import all_codes

PDB_TEXT = """\
HEADER    TRANSFERASE                             01-JAN-24   1ABC
TITLE     TEST KINASE FOR DOCKING
EXPDTA    X-RAY DIFFRACTION
REMARK   2 RESOLUTION.    2.10 ANGSTROMS.
ATOM      1  N   GLY A   1      11.104  13.207  10.000  1.00 20.00           N
ATOM      2  CA  GLY A   1      12.104  13.207  10.000  1.00 20.00           C
TER
END
"""


def assert_coded(response, code: str) -> dict:
    body = response.json()
    assert body.get("code") == code, body
    assert isinstance(body.get("title"), str) and body["title"].strip(), body
    assert isinstance(body.get("hint"), str) and body["hint"].strip(), body
    assert re.fullmatch(r"[23456789A-HJKMNP-Z]{3}-[23456789A-HJKMNP-Z]{3}", body.get("ref", "")), body
    assert "detail" not in body, body
    assert response.status_code == all_codes()[code]["status"]
    return body


@pytest.fixture()
def setup_client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-setup-key")

    from docking_pro.api.error_handlers import register_error_handlers
    from docking_pro.api.workspace_routes import create_workspace_router
    from docking_pro.paths import clear_paths_cache, set_active_station

    set_active_station(None)
    clear_paths_cache()
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(create_workspace_router())
    client = TestClient(app)
    headers = {"X-API-Key": "test-setup-key"}
    created = client.post("/stations", json={"name": "Coded Setup", "description": ""}, headers=headers)
    assert created.status_code == 201, created.text
    yield client, created.json()["id"], headers, tmp_path
    set_active_station(None)
    clear_paths_cache()


def _fetch(client, station_id, headers, pdb_id="9ZZZ"):
    return client.post(
        f"/stations/{station_id}/receptors/fetch",
        headers=headers,
        json={"pdb_id": pdb_id, "target_name": "Coded_Target"},
    )


# ----------------------------------------------------- one code per situation


@pytest.mark.parametrize(
    "raised",
    [
        requests.Timeout("too slow"),
        requests.ConnectionError("no route to host"),
        requests.RequestException("something else"),
    ],
)
def test_every_way_of_not_reaching_rcsb_is_the_same_code(setup_client, monkeypatch, raised) -> None:
    """Timeout, no network, anything else: the user's next move is identical.

    Support would rather be told E2002 than be asked to tell a 502 from a 504.
    """
    client, station_id, headers, _tmp = setup_client

    def fake_get(*_args, **_kwargs):
        raise raised

    monkeypatch.setattr("docking_pro.pipeline.protein_prep.requests.get", fake_get)
    body = assert_coded(_fetch(client, station_id, headers), "E2002")
    # The hint has to carry the proxy/firewall advice: it is the usual cause in
    # a pharma network, and the user may have no help page to open.
    assert "proxy" in body["hint"].lower() or "firewall" in body["hint"].lower()


def test_an_http_error_from_rcsb_is_not_confused_with_a_missing_entry(
    setup_client, monkeypatch
) -> None:
    client, station_id, headers, _tmp = setup_client

    def fake_get(url: str, timeout: int):
        response = requests.Response()
        response.status_code = 500
        response.url = url
        response.raise_for_status()

    monkeypatch.setattr("docking_pro.pipeline.protein_prep.requests.get", fake_get)
    assert_coded(_fetch(client, station_id, headers), "E2002")


def test_a_malformed_pdb_id_never_reaches_the_network(setup_client, monkeypatch) -> None:
    client, station_id, headers, _tmp = setup_client

    def fail_get(*_args, **_kwargs):
        raise AssertionError("network must not be called")

    monkeypatch.setattr("docking_pro.pipeline.protein_prep.requests.get", fail_get)
    body = assert_coded(_fetch(client, station_id, headers, pdb_id="nope!"), "E2003")
    assert "four characters" in body["hint"]


def test_a_structure_rcsb_cannot_be_used_is_discarded_not_kept(
    setup_client, monkeypatch, tmp_path
) -> None:
    """A bad download must not leave a file behind that looks like a structure."""
    client, station_id, headers, root = setup_client

    class FakeResponse:
        text = "NOT A PDB FILE AT ALL\n"

        @staticmethod
        def raise_for_status() -> None:
            return None

    monkeypatch.setattr(
        "docking_pro.pipeline.protein_prep.requests.get", lambda *a, **k: FakeResponse()
    )
    assert_coded(_fetch(client, station_id, headers, pdb_id="1ABC"), "E2006")
    assert not (root / "workspaces" / station_id / "proteins" / "raw" / "1ABC.pdb").exists()


def test_the_pdb_id_is_in_the_log_not_in_the_body(setup_client, monkeypatch, caplog) -> None:
    """The ref is how the user hands us the id; the body stays generic."""
    client, station_id, headers, _tmp = setup_client

    def fake_get(*_args, **_kwargs):
        raise requests.ConnectionError("no network")

    monkeypatch.setattr("docking_pro.pipeline.protein_prep.requests.get", fake_get)
    with caplog.at_level("ERROR"):
        body = _fetch(client, station_id, headers, pdb_id="7XYZ").json()
    assert "7XYZ" not in str(body)
    assert body["ref"] in caplog.text
    assert "7XYZ" in caplog.text


# ------------------------------------------------------------- the tier gate


def test_the_tier_gate_is_the_licence_code(monkeypatch, tmp_path) -> None:
    """One tier refusal for the whole API, not one sentence per module."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-setup-key")

    from docking_pro.api.error_handlers import register_error_handlers
    from docking_pro.api.workspace_routes import create_workspace_router
    from docking_pro.paths import clear_paths_cache, set_active_station

    set_active_station(None)
    clear_paths_cache()
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(create_workspace_router())
    client = TestClient(app)
    headers = {"X-API-Key": "test-setup-key"}
    station_id = client.post(
        "/stations", json={"name": "Academic Setup", "description": ""}, headers=headers
    ).json()["id"]

    response = client.post(
        f"/stations/{station_id}/receptors/Any_Target/pockets/detect",
        headers=headers,
        json={"method": "p2rank"},
    )
    assert_coded(response, "E5003")
    set_active_station(None)
    clear_paths_cache()


# -------------------------------------------------- the handlers are shared


def test_the_workspace_router_has_no_handlers_of_its_own(tmp_path, monkeypatch) -> None:
    """Why ``register_error_handlers`` exists.

    The handlers used to be written inline in ``server.create_app``. Any other
    app built from these routers had routes that raise ``AreneError`` and
    nothing to catch it, so a coded failure arrived as an unhandled 500.
    """
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.api.error_handlers import register_error_handlers
    from docking_pro.errors import AreneError

    bare = FastAPI()
    assert AreneError not in bare.exception_handlers
    register_error_handlers(bare)
    assert AreneError in bare.exception_handlers
    assert Exception in bare.exception_handlers

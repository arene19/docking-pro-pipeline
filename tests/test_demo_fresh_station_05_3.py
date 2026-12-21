"""05#3: loading the example must never overwrite a station's own work.

``POST /stations/{id}/onboarding/resolve`` with ``mode=demo`` used to write the
demo config over ``config_master.yaml`` and copy the sample pack over
``results/``. Replaying the first-run guide on a populated station therefore
destroyed every receptor, ligand, binding box, docking parameter and report it
held — no confirmation, no backup. The example now goes to a station of its own
whenever the named station holds anything.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

HEADERS = {"X-API-Key": "test-workspace-key"}

_DEMO_TEMPLATE = """\
project_name: Arene Docking Demo
receptors:
  VKORC1_Human:
    pdb_id: 6WV3
    chain: A
    active: true
ligands:
  warfarin:
    smiles: CC(=O)CC(c1ccccc1)c1c(O)c2ccccc2oc1=O
    active: true
  aspirin:
    smiles: CC(=O)Oc1ccccc1C(=O)O
    active: true
docking_params:
  exhaustiveness: 8
"""


@pytest.fixture()
def workspace(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    config_dir = tmp_path / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "default.yaml").write_text(_DEMO_TEMPLATE, encoding="utf-8")
    yield tmp_path
    get_project_root.cache_clear()
    clear_paths_cache()


@pytest.fixture()
def client(workspace):
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


def _make_station(client: TestClient, name: str) -> str:
    created = client.post("/stations", json={"name": name, "description": ""}, headers=HEADERS)
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _populate(station_id: str) -> dict:
    """Give a station a receptor, a ligand and a report, as a user's would have."""
    from docking_pro.paths import station_root
    from docking_pro.pipeline.config_utils import load_master_config, save_master_config

    master = load_master_config(station_id) or {}
    master["project_name"] = "My Real Project"
    master["receptors"] = {"MY_TARGET": {"pdb_id": "1HSG", "chain": "A", "active": True}}
    master["ligands"] = {"my_compound": {"smiles": "CCO", "active": True}}
    save_master_config(master, station_id)

    results = station_root(station_id) / "results"
    results.mkdir(parents=True, exist_ok=True)
    (results / "docking_summary_report.txt").write_text("my real results\n", encoding="utf-8")
    return master


# --------------------------------------------------------------- the finding


def test_demo_does_not_overwrite_a_populated_station(client) -> None:
    """The user's targets, compounds and report survive 'use the example'."""
    from docking_pro.paths import station_root
    from docking_pro.pipeline.config_utils import load_master_config

    station_id = _make_station(client, "My Work")
    _populate(station_id)

    res = client.post(
        f"/stations/{station_id}/onboarding/resolve", headers=HEADERS, json={"mode": "demo"}
    )
    assert res.status_code == 200, res.text

    kept = load_master_config(station_id)
    assert "MY_TARGET" in (kept.get("receptors") or {}), "the user's receptor was destroyed"
    assert "my_compound" in (kept.get("ligands") or {}), "the user's ligand was destroyed"
    assert kept.get("project_name") == "My Real Project"
    report = station_root(station_id) / "results" / "docking_summary_report.txt"
    assert report.read_text(encoding="utf-8") == "my real results\n", "the report was overwritten"


def test_demo_goes_to_a_station_of_its_own(client) -> None:
    """The response names the new station, and the demo is really in it."""
    from docking_pro.workspace.demo_loader import is_demo_station

    station_id = _make_station(client, "My Work")
    _populate(station_id)

    res = client.post(
        f"/stations/{station_id}/onboarding/resolve", headers=HEADERS, json={"mode": "demo"}
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["created_station"] is True
    assert payload["station_id"] != station_id
    assert "VKORC1_Human" in (payload["master"].get("receptors") or {})
    assert is_demo_station(payload["station_id"]) is True
    assert is_demo_station(station_id) is False


def test_repeated_loads_reuse_the_untouched_example_station(client) -> None:
    """Clicking 'use the example' again must not leave a trail of identical
    stations: an example station the user has not worked in is already what the
    click asks for, so it is reused and reopened."""
    first_station = _make_station(client, "Work One")
    _populate(first_station)
    second_station = _make_station(client, "Work Two")
    _populate(second_station)

    first = client.post(
        f"/stations/{first_station}/onboarding/resolve", headers=HEADERS, json={"mode": "demo"}
    ).json()
    assert first["created_station"] is True

    second = client.post(
        f"/stations/{second_station}/onboarding/resolve", headers=HEADERS, json={"mode": "demo"}
    ).json()
    assert second["station_id"] == first["station_id"], "a second example station was created"
    assert second["created_station"] is False, "nothing new was created, so say so"

    from docking_pro.workspace.manager import list_stations

    demo_stations = [
        s["id"]
        for s in list_stations()
        if s["id"] not in {first_station, second_station}
    ]
    assert len(demo_stations) == 1, demo_stations


def test_a_demo_station_the_user_worked_in_is_not_reused(client) -> None:
    """Once the user adds their own target to the example station, it is theirs:
    the next load gets a station of its own rather than overwriting it."""
    from docking_pro.pipeline.config_utils import load_master_config, save_master_config

    work_station = _make_station(client, "Work One")
    _populate(work_station)
    first = client.post(
        f"/stations/{work_station}/onboarding/resolve", headers=HEADERS, json={"mode": "demo"}
    ).json()
    demo_station = first["station_id"]

    master = load_master_config(demo_station)
    master["receptors"]["MY_OWN_TARGET"] = {"pdb_id": "1HSG", "chain": "A", "active": True}
    save_master_config(master, demo_station)

    other_station = _make_station(client, "Work Two")
    _populate(other_station)
    second = client.post(
        f"/stations/{other_station}/onboarding/resolve", headers=HEADERS, json={"mode": "demo"}
    ).json()

    assert second["station_id"] != demo_station
    assert second["created_station"] is True
    kept = load_master_config(demo_station)
    assert "MY_OWN_TARGET" in kept["receptors"], "work added to the example station was destroyed"


def test_a_demo_station_with_runs_is_not_reused(client) -> None:
    """A run in the example station is work too, even with the library untouched."""
    from docking_pro.paths import station_root

    work_station = _make_station(client, "Work One")
    _populate(work_station)
    demo_station = client.post(
        f"/stations/{work_station}/onboarding/resolve", headers=HEADERS, json={"mode": "demo"}
    ).json()["station_id"]

    run_dir = station_root(demo_station) / "runs" / "run_2026_01_01"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "audit.jsonl").write_text("{}\n", encoding="utf-8")

    other_station = _make_station(client, "Work Two")
    _populate(other_station)
    second = client.post(
        f"/stations/{other_station}/onboarding/resolve", headers=HEADERS, json={"mode": "demo"}
    ).json()
    assert second["station_id"] != demo_station
    assert (run_dir / "audit.jsonl").is_file(), "the run was destroyed"


def test_demo_station_names_do_not_collide(workspace) -> None:
    """The names are obvious and sequential, and never reuse a taken folder."""
    from docking_pro.workspace.demo_loader import DEMO_STATION_NAME, create_demo_station
    from docking_pro.workspace.manager import sanitize_station_id

    first = create_demo_station()
    second = create_demo_station()
    assert first == sanitize_station_id(DEMO_STATION_NAME)
    assert second != first
    assert second.startswith(sanitize_station_id(DEMO_STATION_NAME))


# ----------------------------------------------------- behaviour that stays


def test_empty_station_still_gets_the_demo_in_place(client) -> None:
    """A fresh station is what the demo is for — no new station for it."""
    from docking_pro.workspace.demo_loader import is_demo_station

    station_id = _make_station(client, "Brand New")
    res = client.post(
        f"/stations/{station_id}/onboarding/resolve", headers=HEADERS, json={"mode": "demo"}
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["created_station"] is False
    assert payload["station_id"] == station_id
    assert is_demo_station(station_id) is True


def test_empty_mode_is_unchanged(client) -> None:
    station_id = _make_station(client, "Empty Mode")
    res = client.post(
        f"/stations/{station_id}/onboarding/resolve", headers=HEADERS, json={"mode": "empty"}
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"ok": True, "mode": "empty"}


# ------------------------------------------------------------ the predicate


def test_station_has_user_content_sees_each_kind_of_work(client, workspace) -> None:
    from docking_pro.paths import station_root
    from docking_pro.workspace.demo_loader import station_has_user_content

    empty_id = _make_station(client, "Nothing Here")
    assert station_has_user_content(empty_id) is False

    with_results = _make_station(client, "Has Results")
    results = station_root(with_results) / "results"
    results.mkdir(parents=True, exist_ok=True)
    (results / "docking_summary_report.txt").write_text("x\n", encoding="utf-8")
    assert station_has_user_content(with_results) is True

    with_library = _make_station(client, "Has Library")
    _populate(with_library)
    assert station_has_user_content(with_library) is True


def test_station_has_user_content_fails_closed_on_a_bad_id(workspace) -> None:
    """An id that cannot be validated must never take the overwriting path."""
    from docking_pro.workspace.demo_loader import station_has_user_content

    assert station_has_user_content("../escape") is True
    assert station_has_user_content("") is True


# ------------------------------------------------- caller who cannot create


def test_demo_refuses_rather_than_overwrite_when_no_station_can_be_made(client) -> None:
    """With station creation unavailable, the station is left alone and the
    caller is told why — never overwritten as a fallback."""
    from docking_pro.paths import station_root
    from docking_pro.pipeline.config_utils import load_master_config
    from docking_pro.workspace.demo_loader import DemoStationNeeded, resolve_demo_target

    station_id = _make_station(client, "Locked Down")
    _populate(station_id)

    with pytest.raises(DemoStationNeeded):
        resolve_demo_target(station_id, include_sample_results=True, allow_create=False)

    kept = load_master_config(station_id)
    assert "MY_TARGET" in (kept.get("receptors") or {})
    report = station_root(station_id) / "results" / "docking_summary_report.txt"
    assert report.read_text(encoding="utf-8") == "my real results\n"


def test_a_moved_binding_box_survives_the_example(client) -> None:
    """The subtle case: the library still lists only the sample target, but the
    user has moved its binding box. A new station is seeded from the same
    template the demo loads, so "has receptors" cannot tell the two apart —
    what the user changed is what makes the station theirs."""
    from docking_pro.pipeline.config_utils import load_master_config, save_master_config

    station_id = _make_station(client, "Moved Box")
    master = load_master_config(station_id)
    master["receptors"]["VKORC1_Human"]["center_x"] = 12.5
    save_master_config(master, station_id)

    res = client.post(
        f"/stations/{station_id}/onboarding/resolve", headers=HEADERS, json={"mode": "demo"}
    )
    assert res.status_code == 200, res.text
    kept = load_master_config(station_id)
    assert kept["receptors"]["VKORC1_Human"]["center_x"] == 12.5, "the binding box was reset"


def test_a_tuned_docking_parameter_survives_the_example(client) -> None:
    """Same for a docking parameter the user changed from the seeded default."""
    from docking_pro.pipeline.config_utils import load_master_config, save_master_config

    station_id = _make_station(client, "Tuned Params")
    master = load_master_config(station_id)
    master.setdefault("docking_params", {})["exhaustiveness"] = 64
    save_master_config(master, station_id)

    client.post(
        f"/stations/{station_id}/onboarding/resolve", headers=HEADERS, json={"mode": "demo"}
    )
    assert load_master_config(station_id)["docking_params"]["exhaustiveness"] == 64


def test_the_predicate_tells_a_seeded_station_from_a_used_one(client) -> None:
    """The two cases above, asserted on the predicate itself."""
    from docking_pro.pipeline.config_utils import load_master_config, save_master_config
    from docking_pro.workspace.demo_loader import station_has_user_content

    station_id = _make_station(client, "Seeded Then Used")
    assert station_has_user_content(station_id) is False, "a new station holds nothing yet"

    master = load_master_config(station_id)
    master["receptors"]["VKORC1_Human"]["center_x"] = 12.5
    save_master_config(master, station_id)
    assert station_has_user_content(station_id) is True

"""Pro+ keeps the registry current on its own (tier test 2.23, 8.12).

Nothing records a run into the registry when it finishes, so a lab that never pressed
"Index existing runs" saw "0 compound(s)" and "already docked here" answered no. The list and
the seen-before check now catch the registry up first, for tiers that have it.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
import yaml

fastapi = pytest.importorskip("fastapi")
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
CAFFEINE = "Cn1cnc2c1c(=O)n(C)c(=O)n2C"
KEY = "test-auto-index-key"


def _write_run(root: Path, station_id: str, run_id: str, rows: dict[str, str]) -> None:
    """A run as the pipeline leaves it: a results CSV with no SMILES column + config snapshot."""
    run_dir = root / "workspaces" / station_id / "runs" / run_id
    poses = run_dir / "docked_poses" / "T"
    poses.mkdir(parents=True, exist_ok=True)
    (run_dir / "manifest.json").write_text(json.dumps({"run_id": run_id}), encoding="utf-8")
    with (poses / "T_screening_results.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["ligand_name", "target_name", "best_affinity"])
        writer.writeheader()
        for name in rows:
            writer.writerow({"ligand_name": name, "target_name": "T", "best_affinity": -6.5})
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump({"ligands": {n: {"active": True, "smiles": s} for n, s in rows.items()}}),
        encoding="utf-8",
    )


def _app(tmp_path, monkeypatch, tier: str):
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", KEY)
    monkeypatch.setenv("DOCKING_PRO_USER", "chemist@lab.test")
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    from docking_pro.workspace.manager import create_station

    station_id = create_station("Registry")
    from docking_pro.api import compound_registry_routes as routes

    routes._last_refresh.clear()
    app = FastAPI()
    routes.mount_compound_registry_routes(app)
    return TestClient(app, headers={"X-API-Key": KEY}), station_id, routes


@pytest.fixture(autouse=True)
def _reset_paths():
    yield
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()


def test_pro_sees_what_it_docked_without_pressing_index(tmp_path, monkeypatch):
    client, station_id, _routes = _app(tmp_path, monkeypatch, "pro")
    _write_run(tmp_path, station_id, "run-1", {"aspirin": ASPIRIN})
    _write_run(tmp_path, station_id, "run-2", {"aspirin": ASPIRIN, "caffeine": CAFFEINE})

    listing = client.get(f"/stations/{station_id}/compounds")
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert body["registry_present"] is True and body["total"] == 2
    seen = client.post(f"/stations/{station_id}/compounds/seen-before", json={"smiles": ASPIRIN})
    assert seen.status_code == 200, seen.text
    assert seen.json()["checked"][0]["known"] is True


def test_seen_before_alone_is_enough_on_pro(tmp_path, monkeypatch):
    client, station_id, _routes = _app(tmp_path, monkeypatch, "pro")
    _write_run(tmp_path, station_id, "run-1", {"aspirin": ASPIRIN})
    seen = client.post(f"/stations/{station_id}/compounds/seen-before", json={"smiles": ASPIRIN})
    assert seen.json()["checked"][0]["known"] is True
    never = client.post(f"/stations/{station_id}/compounds/seen-before", json={"smiles": CAFFEINE})
    assert never.json()["checked"][0]["known"] is False  # control: not everything is "known"


def test_academic_gets_the_answer_but_none_of_the_paid_views(tmp_path, monkeypatch):
    """Academic recognises what it docked; the cross-run views stay Pro+.

    This test asserted the opposite until 2027-01-01: ``known is False`` and no
    registry file on Academic, which is what I wrote when the catch-up landed,
    reasoning that the registry is a paid feature. That was wrong about the
    product. "Already docked here" is ticked for every tier in the tier table and
    ``/compounds/meta`` reports it enabled on Academic, but nothing other than the
    catch-up ever writes a registry entry -- so on the tier the beta ships the
    answer was no, for every compound, forever (tier test 6.04, tier-fix review
    2026-12-31; owner: fix the code, not the copy).

    What is paid is the cross-run list, the exports and the triage log, and the
    403s below are the control for that: writing the registry file on Academic
    buys none of them.
    """
    client, station_id, routes = _app(tmp_path, monkeypatch, "academic")
    _write_run(tmp_path, station_id, "run-1", {"aspirin": ASPIRIN})
    assert client.get(f"/stations/{station_id}/compounds").status_code == 403

    seen = client.post(f"/stations/{station_id}/compounds/seen-before", json={"smiles": ASPIRIN})
    assert seen.status_code == 200
    assert seen.json()["checked"][0]["known"] is True
    never = client.post(f"/stations/{station_id}/compounds/seen-before", json={"smiles": CAFFEINE})
    assert never.json()["checked"][0]["known"] is False  # control: not everything is "known"

    from docking_pro.registry.store import registry_exists

    assert registry_exists(station_id) is True
    assert client.post(f"/stations/{station_id}/compounds/backfill").status_code == 403
    assert client.get(f"/stations/{station_id}/compounds/export/csv").status_code == 403


def test_the_catch_up_is_throttled_and_never_breaks_the_answer(tmp_path, monkeypatch):
    client, station_id, routes = _app(tmp_path, monkeypatch, "pro")
    calls: list[str] = []

    def boom(station):
        calls.append(station)
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(routes.backfill_module, "backfill_station", boom)
    first = client.get(f"/stations/{station_id}/compounds")
    assert first.status_code == 200  # a failing catch-up is logged, the list still answers
    client.get(f"/stations/{station_id}/compounds")
    client.post(f"/stations/{station_id}/compounds/seen-before", json={"smiles": ASPIRIN})
    assert calls == [station_id]  # three requests inside the throttle window: one walk
    routes._last_refresh.clear()
    client.get(f"/stations/{station_id}/compounds")
    assert calls == [station_id, station_id]  # control: after the window it walks again


def test_a_station_with_no_runs_still_has_no_registry_file(tmp_path, monkeypatch):
    """The catch-up must not create an empty registry (test_compound_registry_api pins this)."""
    client, station_id, _routes = _app(tmp_path, monkeypatch, "pro")
    body = client.get(f"/stations/{station_id}/compounds").json()
    assert body["total"] == 0
    assert body["registry_present"] is False

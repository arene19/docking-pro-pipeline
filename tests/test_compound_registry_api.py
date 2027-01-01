"""Compound registry REST routes: the tier split, the append-only log over
HTTP, and the upload-time "seen before" check."""

from __future__ import annotations

from pathlib import Path

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
ASPIRIN_SALT = "CC(=O)Oc1ccccc1C(=O)[O-].[Na+]"
CAFFEINE = "Cn1cnc2c1c(=O)n(C)c(=O)n2C"


def _bootstrap(tmp_path, monkeypatch, tier: str) -> str:
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-registry-key")
    monkeypatch.setenv("DOCKING_PRO_USER", "chemist@lab.test")

    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(
        template.read_text(encoding="utf-8"), encoding="utf-8"
    )
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    from docking_pro.workspace.manager import create_station

    return create_station("Registry")


@pytest.fixture
def pro_client(tmp_path, monkeypatch):
    station_id = _bootstrap(tmp_path, monkeypatch, "pro")
    from docking_pro.api import server

    yield TestClient(server.create_app(), headers={"X-API-Key": "test-registry-key"}), station_id
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()


@pytest.fixture
def academic_client(tmp_path, monkeypatch):
    station_id = _bootstrap(tmp_path, monkeypatch, "academic")
    from docking_pro.api import server

    yield TestClient(server.create_app(), headers={"X-API-Key": "test-registry-key"}), station_id
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()


def _seed(station_id):
    from docking_pro.paths import active_station_context
    from docking_pro.registry.store import record_observation

    with active_station_context(station_id):
        record_observation(
            station_id,
            smiles=ASPIRIN,
            run_id="run-1",
            target="COX1",
            ligand_name="ASP-001",
            score=-8.4,
        )


def test_compound_list_and_detail(pro_client):
    client, station_id = pro_client
    _seed(station_id)

    listing = client.get(f"/stations/{station_id}/compounds")
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 1
    key = body["compounds"][0]["inchikey"]

    detail = client.get(f"/stations/{station_id}/compounds/{key}")
    assert detail.status_code == 200
    assert detail.json()["best_per_target"][0]["target"] == "COX1"
    assert "not the same assay-relevant species" in detail.json()["identity_caveat"]

    missing = client.get(f"/stations/{station_id}/compounds/ZZZZZZZZZZZZZZ-ZZZZZZZZZZ-Z")
    assert missing.status_code == 404


def test_an_empty_registry_is_an_empty_list_not_an_error(pro_client):
    client, station_id = pro_client
    body = client.get(f"/stations/{station_id}/compounds").json()
    assert body["total"] == 0
    assert body["registry_present"] is False


def test_decisions_append_over_http_and_history_comes_back_in_order(pro_client):
    client, station_id = pro_client
    _seed(station_id)
    key = client.get(f"/stations/{station_id}/compounds").json()["compounds"][0]["inchikey"]

    for state, reason in (("shortlisted", "nice pose"), ("rejected", "hydrolyses")):
        res = client.post(
            f"/stations/{station_id}/compounds/decisions",
            json={"inchikeys": [key], "state": state, "reason": reason},
        )
        assert res.status_code == 200, res.text
        assert res.json()["recorded"] == 1

    history = client.get(f"/stations/{station_id}/compounds/{key}/decisions").json()["history"]
    assert [entry["state"] for entry in history] == ["shortlisted", "rejected"]
    assert [entry["reason"] for entry in history] == ["nice pose", "hydrolyses"]


def test_the_decision_author_comes_from_the_server_not_the_request_body(pro_client):
    client, station_id = pro_client
    _seed(station_id)
    key = client.get(f"/stations/{station_id}/compounds").json()["compounds"][0]["inchikey"]

    client.post(
        f"/stations/{station_id}/compounds/decisions",
        json={"inchikeys": [key], "state": "ordered", "decided_by": "somebody-else@evil.test"},
    )
    history = client.get(f"/stations/{station_id}/compounds/{key}/decisions").json()["history"]
    assert history[-1]["decided_by"] == "chemist@lab.test"


def test_bulk_decision_over_http(pro_client):
    client, station_id = pro_client
    from docking_pro.paths import active_station_context
    from docking_pro.registry.store import register_compound

    with active_station_context(station_id):
        keys = [register_compound(station_id, s).inchikey for s in (ASPIRIN, CAFFEINE)]
    res = client.post(
        f"/stations/{station_id}/compounds/decisions",
        json={"inchikeys": keys, "state": "shortlisted", "reason": "assay batch 3"},
    )
    assert res.json()["recorded"] == 2

    rows = client.get(f"/stations/{station_id}/compounds").json()["compounds"]
    assert {row["current_decision"]["state"] for row in rows} == {"shortlisted"}


def test_unknown_state_is_a_400_not_a_silent_write(pro_client):
    client, station_id = pro_client
    _seed(station_id)
    key = client.get(f"/stations/{station_id}/compounds").json()["compounds"][0]["inchikey"]
    res = client.post(
        f"/stations/{station_id}/compounds/decisions",
        json={"inchikeys": [key], "state": "maybe-later"},
    )
    assert res.status_code == 400
    assert client.get(f"/stations/{station_id}/compounds/{key}/decisions").json()["history"] == []


def test_seen_before_works_on_every_tier(academic_client):
    client, station_id = academic_client
    _seed(station_id)

    res = client.post(
        f"/stations/{station_id}/compounds/seen-before",
        json={"ligands": {"LIG1": ASPIRIN_SALT, "LIG2": CAFFEINE}},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["known_count"] == 1
    hit = next(entry for entry in body["checked"] if entry["known"])
    assert hit["ligand_name"] == "LIG1"
    assert hit["previous_best_score"] == pytest.approx(-8.4)


def test_the_cross_run_view_is_pro_only(academic_client):
    client, station_id = academic_client
    _seed(station_id)

    assert client.get(f"/stations/{station_id}/compounds").status_code == 403
    assert client.post(f"/stations/{station_id}/compounds/backfill").status_code == 403
    assert client.get(f"/stations/{station_id}/compounds/export/csv").status_code == 403

    meta = client.get("/compounds/meta").json()
    assert meta["cross_run_view_enabled"] is False
    assert meta["seen_before_enabled"] is True


def test_export_routes_return_a_file(pro_client):
    client, station_id = pro_client
    _seed(station_id)

    csv_res = client.get(f"/stations/{station_id}/compounds/export/csv")
    assert csv_res.status_code == 200
    assert "attachment" in csv_res.headers["content-disposition"]
    assert b"not the same assay-relevant species" in csv_res.content

    xlsx_res = client.get(f"/stations/{station_id}/compounds/export/xlsx")
    assert xlsx_res.status_code == 200
    assert xlsx_res.content[:2] == b"PK"

    assert client.get(f"/stations/{station_id}/compounds/export/pdf").status_code == 400


def test_backfill_route_reports_what_it_indexed(pro_client, tmp_path):
    client, station_id = pro_client
    import csv as csv_module
    import json

    run_dir = tmp_path / "workspaces" / station_id / "runs" / "run-9" / "docked_poses" / "COX1"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir.parents[1] / "manifest.json").write_text(json.dumps({"run_id": "run-9"}), encoding="utf-8")
    with (run_dir / "COX1_screening_results.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv_module.DictWriter(handle, fieldnames=["Ligand", "SMILES", "best_affinity"])
        writer.writeheader()
        writer.writerow({"Ligand": "ASP-001", "SMILES": ASPIRIN, "best_affinity": -8.4})

    report = client.post(f"/stations/{station_id}/compounds/backfill").json()
    assert report["runs_indexed"] == 1
    assert report["observations"] == 1
    assert client.post(f"/stations/{station_id}/compounds/backfill").json()["runs_skipped"] == 1


def test_an_unknown_project_is_404(pro_client):
    client, _ = pro_client
    assert client.get("/stations/NoSuchStation/compounds").status_code == 404


def _write_pipeline_run(tmp_path, station_id, run_id, target, rows):
    """A run folder in the shape the pipeline leaves it: results CSV with no SMILES
    column, SMILES only in ``config_snapshot.yaml`` (the shape PR 346 taught the
    backfill to read). Nothing here touches the registry, exactly as a real run does
    not."""
    import csv as csv_module
    import json

    import yaml

    run_dir = tmp_path / "workspaces" / station_id / "runs" / run_id
    poses = run_dir / "docked_poses" / target
    poses.mkdir(parents=True, exist_ok=True)
    (run_dir / "manifest.json").write_text(
        json.dumps({"run_id": run_id, "status": "completed"}), encoding="utf-8"
    )
    with (poses / f"{target}_screening_results.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv_module.DictWriter(
            handle, fieldnames=["ligand_name", "target_name", "best_affinity", "success"]
        )
        writer.writeheader()
        for name, score in rows.items():
            writer.writerow(
                {"ligand_name": name, "target_name": target, "best_affinity": score, "success": "True"}
            )
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump(
            {
                "project_name": "demo",
                "ligands": {name: {"active": True, "smiles": smiles} for name, smiles in SMILES_BY_NAME.items() if name in rows},
            }
        ),
        encoding="utf-8",
    )
    return run_dir


SMILES_BY_NAME = {"ASP-001": ASPIRIN, "CAF-001": CAFFEINE}


def test_academic_recognises_a_compound_it_actually_docked(academic_client, tmp_path):
    """The Academic beta pack: dock a compound, upload it again, be told.

    The tier table ticks "already docked here" for every tier and
    ``/compounds/meta`` reports ``seen_before_enabled: True``, but on a pure
    Academic install the answer was always no, for every compound, forever: the
    registry is written by the catch-up, the catch-up was gated on
    ``Feature.COMPOUND_REGISTRY``, and nothing else on Academic ever wrote a
    registry entry (tier test 6.04, tier-fix review 2026-12-31).

    The other Academic test in this file seeds an observation through
    ``record_observation`` first, so it measured the reading half of the feature
    while the writing half was unreachable on that tier. This one writes a run and
    nothing else, which is all an Academic lab can do.
    """
    client, station_id = academic_client
    _write_pipeline_run(tmp_path, station_id, "run-academic-1", "COX1", {"ASP-001": -8.4})

    res = client.post(
        f"/stations/{station_id}/compounds/seen-before",
        json={"ligands": {"LIG1": ASPIRIN_SALT, "LIG2": CAFFEINE}},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["known_count"] == 1, (
        "Academic docked this compound and was told it had never seen it: "
        f"{body}"
    )
    hit = next(entry for entry in body["checked"] if entry["known"])
    assert hit["ligand_name"] == "LIG1"
    assert hit["previous_best_score"] == pytest.approx(-8.4)

    # The control: the compound it did NOT dock stays unknown, so the answer is
    # the registry's and not a blanket yes.
    unknown = next(entry for entry in body["checked"] if not entry["known"])
    assert unknown["ligand_name"] == "LIG2"


def test_the_catch_up_on_academic_buys_no_paid_route(academic_client, tmp_path):
    """The registry file is now written on Academic; the paid views stay shut."""
    client, station_id = academic_client
    _write_pipeline_run(tmp_path, station_id, "run-academic-2", "COX1", {"ASP-001": -8.4})
    client.post(
        f"/stations/{station_id}/compounds/seen-before", json={"smiles": ASPIRIN}
    )

    assert client.get(f"/stations/{station_id}/compounds").status_code == 403
    assert client.post(f"/stations/{station_id}/compounds/backfill").status_code == 403
    assert client.get(f"/stations/{station_id}/compounds/export/csv").status_code == 403
    assert client.get(f"/stations/{station_id}/compounds/export/xlsx").status_code == 403
    from docking_pro.registry.identity import compound_identity

    key = compound_identity(ASPIRIN, with_properties=False).inchikey
    assert client.get(f"/stations/{station_id}/compounds/{key}").status_code == 403
    assert client.get(f"/stations/{station_id}/compounds/{key}/decisions").status_code == 403
    meta = client.get("/compounds/meta").json()
    assert meta["cross_run_view_enabled"] is False
    assert meta["seen_before_enabled"] is True

"""Backfill: index the runs a station already has, resumably and idempotently."""

from __future__ import annotations

import csv
import json

import pytest

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
CAFFEINE = "Cn1cnc2c1c(=O)n(C)c(=O)n2C"


def _write_run(root, station_id, run_id, target, rows):
    run_dir = root / "workspaces" / station_id / "runs" / run_id
    poses = run_dir / "docked_poses" / target
    poses.mkdir(parents=True, exist_ok=True)
    (run_dir / "manifest.json").write_text(
        json.dumps({"run_id": run_id, "status": "completed"}), encoding="utf-8"
    )
    csv_path = poses / f"{target}_screening_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["Ligand", "SMILES", "best_affinity"])
        writer.writeheader()
        for name, smiles, score in rows:
            writer.writerow({"Ligand": name, "SMILES": smiles, "best_affinity": score})
    return csv_path


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "workspaces" / "demo").mkdir(parents=True, exist_ok=True)
    _write_run(tmp_path, "demo", "run-1", "COX1", [("ASP-001", ASPIRIN, -7.1)])
    _write_run(
        tmp_path,
        "demo",
        "run-2",
        "COX1",
        [("ASP-001", ASPIRIN, -8.4), ("CAF-001", CAFFEINE, -5.2)],
    )
    _write_run(tmp_path, "demo", "run-3", "COX2", [("ASP-001", ASPIRIN, -6.8)])
    yield "demo", tmp_path
    get_project_root.cache_clear()
    clear_paths_cache()


def _registry_snapshot(station_id):
    from docking_pro.db.workspace_db import station_registry_connection

    with station_registry_connection(station_id) as conn:
        compounds = [
            tuple(row)
            for row in conn.execute(
                "SELECT inchikey, skeleton, canonical_smiles, first_seen_at FROM compounds"
                " ORDER BY inchikey"
            )
        ]
        runs = [
            tuple(row)
            for row in conn.execute(
                "SELECT inchikey, run_id, target, ligand_name, score FROM compound_runs"
                " ORDER BY inchikey, run_id, target, ligand_name"
            )
        ]
    return compounds, runs


def test_backfill_indexes_existing_runs(workspace):
    station_id, _ = workspace
    from docking_pro.registry.backfill import backfill_station
    from docking_pro.registry.identity import compound_identity
    from docking_pro.registry.store import compound_detail, search_compounds

    report = backfill_station(station_id)
    assert report.runs_seen == 3
    assert report.runs_indexed == 3
    assert report.observations == 4
    assert report.unparseable == 0

    assert search_compounds(station_id)["total"] == 2
    detail = compound_detail(station_id, compound_identity(ASPIRIN).inchikey)
    best = {row["target"]: row["best_score"] for row in detail["best_per_target"]}
    assert best == {"COX1": pytest.approx(-8.4), "COX2": pytest.approx(-6.8)}
    assert detail["run_count"] == 3


def test_backfill_twice_leaves_an_identical_registry(workspace):
    station_id, _ = workspace
    from docking_pro.registry.backfill import backfill_station

    backfill_station(station_id)
    first = _registry_snapshot(station_id)

    second_report = backfill_station(station_id)
    assert second_report.runs_indexed == 0
    assert second_report.runs_skipped == 3
    assert _registry_snapshot(station_id) == first


def test_forced_backfill_re_reads_but_still_changes_nothing(workspace):
    station_id, _ = workspace
    from docking_pro.registry.backfill import backfill_station

    backfill_station(station_id)
    before_compounds, before_runs = _registry_snapshot(station_id)

    report = backfill_station(station_id, force=True)
    assert report.runs_indexed == 3
    after_compounds, after_runs = _registry_snapshot(station_id)
    # first_seen_at is part of the compound tuple: a re-read must not rewrite it
    assert after_compounds == before_compounds
    assert after_runs == before_runs


def test_backfill_resumes_after_an_interruption(workspace):
    """A pass that died halfway leaves no checkpoint for the unfinished run,
    so the next pass picks it up and the end state is the same."""
    station_id, root = workspace
    from docking_pro.registry.backfill import backfill_station
    from docking_pro.registry.store import get_meta

    # Simulate "only run-1 got through" by hiding the other two, indexing, then
    # putting them back.
    runs_root = root / "workspaces" / station_id / "runs"
    parked = root / "parked"
    parked.mkdir()
    for run_id in ("run-2", "run-3"):
        (runs_root / run_id).rename(parked / run_id)
    backfill_station(station_id)
    assert get_meta(station_id, "backfill:run:run-1")
    assert get_meta(station_id, "backfill:run:run-2") is None

    for run_id in ("run-2", "run-3"):
        (parked / run_id).rename(runs_root / run_id)
    report = backfill_station(station_id)
    assert report.runs_indexed == 2
    assert report.runs_skipped == 1

    resumed = _registry_snapshot(station_id)
    backfill_station(station_id, force=True)
    assert _registry_snapshot(station_id) == resumed


def test_backfill_re_indexes_a_run_whose_csv_changed(workspace):
    station_id, root = workspace
    from docking_pro.registry.backfill import backfill_station
    from docking_pro.registry.identity import compound_identity
    from docking_pro.registry.store import compound_detail

    backfill_station(station_id)
    csv_path = _write_run(root, station_id, "run-3", "COX2", [("ASP-001", ASPIRIN, -9.9)])
    # Make the change visible to a mtime/size fingerprint on a fast filesystem.
    import os
    import time

    os.utime(csv_path, (time.time() + 10, time.time() + 10))

    report = backfill_station(station_id)
    assert report.runs_indexed == 1
    detail = compound_detail(station_id, compound_identity(ASPIRIN).inchikey)
    best = {row["target"]: row["best_score"] for row in detail["best_per_target"]}
    assert best["COX2"] == pytest.approx(-9.9)


def test_backfill_counts_rather_than_guesses_an_unusable_structure(workspace):
    station_id, root = workspace
    from docking_pro.registry.backfill import backfill_station

    _write_run(root, station_id, "run-4", "COX1", [("JUNK-001", "not a molecule (((", -1.0)])
    report = backfill_station(station_id)
    assert report.unparseable == 1
    assert any("JUNK-001" in problem for problem in report.problems)


def test_backfill_never_writes_to_a_run_folder(workspace):
    station_id, root = workspace
    from docking_pro.registry.backfill import backfill_station

    runs_root = root / "workspaces" / station_id / "runs"
    before = {
        str(path.relative_to(runs_root)): path.read_bytes()
        for path in sorted(runs_root.rglob("*"))
        if path.is_file()
    }
    backfill_station(station_id)
    backfill_station(station_id, force=True)
    after = {
        str(path.relative_to(runs_root)): path.read_bytes()
        for path in sorted(runs_root.rglob("*"))
        if path.is_file()
    }
    assert after == before


def test_backfill_cli_prints_a_report(workspace, capsys):
    station_id, _ = workspace
    from docking_pro.registry.backfill import main

    assert main([station_id]) == 0
    printed = capsys.readouterr().out
    assert '"runs_indexed": 3' in printed

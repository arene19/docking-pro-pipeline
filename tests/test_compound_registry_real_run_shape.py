"""The registry must index a run the way the pipeline really writes it (tier test 2.23).

``test_compound_registry_backfill.py`` writes its screening CSVs with a ``SMILES`` column.
The pipeline does not: ``<target>_screening_results.csv`` has ``ligand_name, target_name,
best_affinity, ...`` and nothing else that names a structure, so on a real station "Index
existing runs" said "0 compound(s)" and "already docked here" answered ``known: false`` for
a compound docked twice, with no message. The structures are in the run's
``config_snapshot.yaml``; these tests build runs in that shape.
"""

from __future__ import annotations

import csv
import json

import pytest
import yaml

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
WARFARIN = "CC(=O)CC(c1ccccc1)c1c(O)c2ccccc2oc1=O"
CAFFEINE = "Cn1cnc2c1c(=O)n(C)c(=O)n2C"

# What empty_screening_dataframe() gives a real run (checked by test_the_fixture_matches_the_pipeline).
PIPELINE_COLUMNS = [
    "ligand_name",
    "target_name",
    "best_affinity",
    "all_affinities",
    "docked_pdbqt",
    "success",
    "error",
    "runtime_seconds",
    "scoring_engine",
    "docking_mode",
    "docking_mode_used",
]


def _write_real_run(root, station_id, run_id, target, rows, *, snapshot_ligands=None, snapshot_text=None):
    """A run folder as the pipeline leaves it: results CSV without SMILES + config snapshot."""
    run_dir = root / "workspaces" / station_id / "runs" / run_id
    poses = run_dir / "docked_poses" / target
    poses.mkdir(parents=True, exist_ok=True)
    (run_dir / "manifest.json").write_text(json.dumps({"run_id": run_id, "status": "completed"}), encoding="utf-8")
    with (poses / f"{target}_screening_results.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=PIPELINE_COLUMNS)
        writer.writeheader()
        for name, score in rows:
            writer.writerow(
                {
                    "ligand_name": name,
                    "target_name": target,
                    "best_affinity": score,
                    "all_affinities": f"[{score}]",
                    "success": "True",
                    "scoring_engine": "vina",
                    "docking_mode": "standard",
                    "docking_mode_used": "rigid",
                }
            )
    if snapshot_text is not None:
        (run_dir / "config_snapshot.yaml").write_text(snapshot_text, encoding="utf-8")
    elif snapshot_ligands is not None:
        snapshot = {
            "project_name": "demo",
            "ligands": {name: {"active": True, "smiles": smiles} for name, smiles in snapshot_ligands.items()},
        }
        (run_dir / "config_snapshot.yaml").write_text(yaml.safe_dump(snapshot), encoding="utf-8")
    return run_dir


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "workspaces" / "demo").mkdir(parents=True, exist_ok=True)
    yield "demo", tmp_path
    get_project_root.cache_clear()
    clear_paths_cache()


def test_the_fixture_matches_the_pipeline() -> None:
    """If the pipeline's CSV gains or loses a column, this file must be re-checked."""
    pytest.importorskip("pandas")
    from docking_pro.pipeline.docking_engine import empty_screening_dataframe

    assert list(empty_screening_dataframe().columns) == PIPELINE_COLUMNS
    assert not {"SMILES", "smiles", "Smiles"} & set(PIPELINE_COLUMNS)  # the defect's precondition


def test_a_normal_run_is_indexed_from_its_config_snapshot(station) -> None:
    station_id, root = station
    from docking_pro.registry.backfill import backfill_station
    from docking_pro.registry.identity import compound_identity
    from docking_pro.registry.store import compound_detail, search_compounds, seen_before

    for run_id in ("run-a", "run-b"):
        _write_real_run(
            root,
            station_id,
            run_id,
            "VKORC1_Human",
            [("aspirin", -6.8), ("warfarin_S", -10.9)],
            snapshot_ligands={"aspirin": ASPIRIN, "warfarin_S": WARFARIN},
        )
    report = backfill_station(station_id)
    assert report.runs_indexed == 2
    assert report.compounds_registered == 4  # two compounds per run, counted per run
    assert report.observations == 4
    assert report.rows_without_smiles == 0 and report.problems == []

    assert search_compounds(station_id)["total"] == 2
    answer = seen_before(station_id, ASPIRIN)
    assert answer["known"] is True
    detail = compound_detail(station_id, compound_identity(ASPIRIN).inchikey)
    assert detail["run_count"] == 2
    assert {row["target"] for row in detail["best_per_target"]} == {"VKORC1_Human"}
    # Control: a compound that was never docked is still "not seen".
    assert seen_before(station_id, CAFFEINE)["known"] is False


def test_a_run_the_old_code_checkpointed_empty_is_read_again(station) -> None:
    """Before the fix a normal run was indexed as 0 compounds and marked "up to date"."""
    station_id, root = station
    from docking_pro.registry.backfill import _fingerprint, _screening_csvs, backfill_station
    from docking_pro.registry.store import search_compounds, set_meta

    run_dir = _write_real_run(
        root, station_id, "run-a", "T", [("aspirin", -6.0)], snapshot_ligands={"aspirin": ASPIRIN}
    )
    # What the old code stored for it: the right fingerprint, 0 observations, no version.
    old = json.dumps({"fingerprint": _fingerprint(_screening_csvs(run_dir)), "observations": 0}, sort_keys=True)
    set_meta(station_id, "backfill:run:run-a", old)
    assert search_compounds(station_id)["total"] == 0

    report = backfill_station(station_id)
    assert report.runs_indexed == 1 and report.runs_skipped == 0
    assert search_compounds(station_id)["total"] == 1
    # And once re-read at this version, a second pass skips it again (idempotent).
    again = backfill_station(station_id)
    assert again.runs_indexed == 0 and again.runs_skipped == 1


def test_a_csv_smiles_column_still_wins_over_the_snapshot(station) -> None:
    station_id, root = station
    from docking_pro.registry.backfill import backfill_station
    from docking_pro.registry.store import seen_before

    run_dir = _write_real_run(root, station_id, "run-a", "T", [("x", -5.0)], snapshot_ligands={"x": CAFFEINE})
    csv_path = run_dir / "docked_poses" / "T" / "T_screening_results.csv"
    with csv_path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=[*PIPELINE_COLUMNS, "SMILES"])
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "SMILES": ASPIRIN})
    backfill_station(station_id)
    assert seen_before(station_id, ASPIRIN)["known"] is True
    assert seen_before(station_id, CAFFEINE)["known"] is False


@pytest.mark.parametrize(
    "snapshot",
    [
        pytest.param(None, id="no snapshot at all"),
        pytest.param("ligands: [not, a, mapping", id="snapshot that is not valid YAML"),
        pytest.param("project_name: demo\n", id="snapshot without ligands"),
    ],
)
def test_rows_with_no_structure_anywhere_are_reported_not_dropped_silently(station, snapshot) -> None:
    station_id, root = station
    from docking_pro.registry.backfill import backfill_station

    _write_real_run(root, station_id, "run-a", "T", [("aspirin", -6.0), ("warfarin_S", -9.0)], snapshot_text=snapshot)
    report = backfill_station(station_id)
    assert report.observations == 0
    assert report.rows_without_smiles == 2
    assert any("run-a" in problem and "no SMILES" in problem for problem in report.problems)
    assert report.to_dict()["rows_without_smiles"] == 2


def test_only_the_rows_that_have_a_structure_are_indexed(station) -> None:
    station_id, root = station
    from docking_pro.registry.backfill import backfill_station
    from docking_pro.registry.store import search_compounds

    _write_real_run(
        root, station_id, "run-a", "T", [("aspirin", -6.0), ("mystery", -7.0)], snapshot_ligands={"aspirin": ASPIRIN}
    )
    report = backfill_station(station_id)
    assert report.observations == 1
    assert report.rows_without_smiles == 1
    assert search_compounds(station_id)["total"] == 1

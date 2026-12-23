"""Tests for PLIP backfill of docked poses missing from interaction_profile.csv."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd

from docking_pro.pipeline.plip_backfill import backfill_missing_plip, find_missing_plip_jobs


def _write_screening_csv(path, *, ligand_name: str, docked_pdbqt: str, receptor_pdb: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [
            {
                "ligand_name": ligand_name,
                "best_affinity": -8.0,
                "success": True,
                "docked_pdbqt": str(docked_pdbqt),
                "receptor_pdb": str(receptor_pdb),
            }
        ]
    ).to_csv(path, index=False)


@patch("docking_pro.pipeline.plip_backfill.run_plip_analysis")
def test_find_missing_plip_jobs_detects_docked_without_profile(mock_plip, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "BackfillTest")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    target = "VKORC1"
    docked = rel("results", "docked_poses", target, "warfarin_S_docked.pdbqt")
    receptor = rel("proteins", "protonated", "VKORC1.pdb")
    docked.parent.mkdir(parents=True, exist_ok=True)
    docked.write_text("MODEL\nENDMDL\n", encoding="utf-8")
    receptor.parent.mkdir(parents=True, exist_ok=True)
    receptor.write_text("ATOM\nEND\n", encoding="utf-8")

    screening = rel("results", "docked_poses", target, f"{target}_screening_results.csv")
    _write_screening_csv(screening, ligand_name="warfarin_S", docked_pdbqt=docked, receptor_pdb=receptor)

    plip_csv = rel("results", "interaction_profile.csv")
    plip_csv.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{"Receptor": target, "Ligand": "aspirin", "PLIP_Status": "ok"}]).to_csv(plip_csv, index=False)

    missing = find_missing_plip_jobs()
    assert len(missing) == 1
    assert missing[0]["ligand_id"] == "warfarin_S"
    assert missing[0]["target_name"] == target


@patch("docking_pro.pipeline.plip_backfill.generate_interaction_heatmap")
@patch("docking_pro.pipeline.plip_backfill.run_plip_analysis")
def test_backfill_missing_plip_runs_plip_for_missing_pose(
    mock_plip,
    mock_heatmap,
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "BackfillRun")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    target = "VKORC1"
    docked = rel("results", "docked_poses", target, "warfarin_S_docked.pdbqt")
    receptor = rel("proteins", "protonated", "VKORC1.pdb")
    docked.parent.mkdir(parents=True, exist_ok=True)
    docked.write_text("MODEL\nENDMDL\n", encoding="utf-8")
    receptor.parent.mkdir(parents=True, exist_ok=True)
    receptor.write_text("ATOM\nEND\n", encoding="utf-8")

    screening = rel("results", "docked_poses", target, f"{target}_screening_results.csv")
    _write_screening_csv(screening, ligand_name="warfarin_S", docked_pdbqt=docked, receptor_pdb=receptor)

    plip_csv = rel("results", "interaction_profile.csv")
    plip_csv.parent.mkdir(parents=True, exist_ok=True)
    plip_csv.write_text("Receptor,Ligand,PLIP_Status\n", encoding="utf-8")

    mock_plip.return_value = {"PLIP_Status": "ok", "Ligand": "warfarin_S"}

    analyzed = backfill_missing_plip()
    assert analyzed == ["warfarin_S"]
    mock_plip.assert_called_once()
    mock_heatmap.assert_called_once()


def _seed_pose(tmp_path, monkeypatch, station: str, *, run_id: str | None):
    """One docked pose plus its screening row, as a run writes them."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", station)
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    target = "VKORC1"
    docked = rel("results", "docked_poses", target, "warfarin_S_docked.pdbqt")
    receptor = rel("proteins", "protonated", "VKORC1.pdb")
    docked.parent.mkdir(parents=True, exist_ok=True)
    docked.write_text("MODEL\nENDMDL\n", encoding="utf-8")
    receptor.parent.mkdir(parents=True, exist_ok=True)
    receptor.write_text("ATOM\nEND\n", encoding="utf-8")

    row = {
        "ligand_name": "warfarin_S",
        "best_affinity": -8.0,
        "success": True,
        "docked_pdbqt": str(docked),
        "receptor_pdb": str(receptor),
    }
    if run_id is not None:
        row["run_id"] = run_id
    screening = rel("results", "docked_poses", target, f"{target}_screening_results.csv")
    screening.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([row]).to_csv(screening, index=False)
    return target, rel("results", "interaction_profile.csv")


@patch("docking_pro.pipeline.plip_backfill.generate_interaction_heatmap")
@patch("docking_pro.pipeline.plip_backfill.run_plip_analysis")
def test_backfilled_row_is_stamped_with_the_pose_run(
    mock_plip, mock_heatmap, monkeypatch, tmp_path
) -> None:
    """11#9: a backfilled profile row must name the run whose pose it describes.

    An unattributed row leaves ``interaction_profile.csv`` with no ``run_id``
    column at all, and the post-dock H-bond filter then cannot tell that row
    from one of this run's.
    """
    target, plip_csv = _seed_pose(tmp_path, monkeypatch, "BackfillStamp", run_id="run_B")
    plip_csv.parent.mkdir(parents=True, exist_ok=True)
    plip_csv.write_text("Receptor,Ligand,PLIP_Status,run_id\n", encoding="utf-8")
    mock_plip.return_value = {"PLIP_Status": "ok", "Ligand": "warfarin_S"}

    assert backfill_missing_plip() == ["warfarin_S"]
    assert mock_plip.call_args.kwargs["run_id"] == "run_B"


@patch("docking_pro.pipeline.plip_backfill.run_plip_analysis")
def test_an_earlier_runs_ok_row_does_not_suppress_this_runs_backfill(
    mock_plip, monkeypatch, tmp_path
) -> None:
    """11#9: both CSVs hold one row per (receptor, ligand), so an ``ok`` row can be stale.

    The pose on disk belongs to run_B while the only profile row belongs to
    run_A. Treating that row as "already analysed" left run_B with no profile
    of its own, which is what the post-dock filter reads.
    """
    target, plip_csv = _seed_pose(tmp_path, monkeypatch, "BackfillStale", run_id="run_B")
    plip_csv.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [{"Receptor": target, "Ligand": "warfarin_S", "PLIP_Status": "ok", "run_id": "run_A"}]
    ).to_csv(plip_csv, index=False)

    missing = find_missing_plip_jobs()
    assert [job["ligand_id"] for job in missing] == ["warfarin_S"]
    assert missing[0]["run_id"] == "run_B"


@patch("docking_pro.pipeline.plip_backfill.run_plip_analysis")
def test_this_runs_ok_row_still_suppresses_the_backfill(mock_plip, monkeypatch, tmp_path) -> None:
    """11#9: scoping must not make the backfill re-profile a pose it already covered."""
    target, plip_csv = _seed_pose(tmp_path, monkeypatch, "BackfillFresh", run_id="run_B")
    plip_csv.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [{"Receptor": target, "Ligand": "warfarin_S", "PLIP_Status": "ok", "run_id": "run_B"}]
    ).to_csv(plip_csv, index=False)

    assert find_missing_plip_jobs() == []


@patch("docking_pro.pipeline.plip_backfill.run_plip_analysis")
def test_a_screening_csv_without_run_id_keeps_the_old_behaviour(
    mock_plip, monkeypatch, tmp_path
) -> None:
    """11#9: a pose from before run ids were recorded must not be re-profiled forever."""
    target, plip_csv = _seed_pose(tmp_path, monkeypatch, "BackfillLegacy", run_id=None)
    plip_csv.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [{"Receptor": target, "Ligand": "warfarin_S", "PLIP_Status": "ok"}]
    ).to_csv(plip_csv, index=False)

    assert find_missing_plip_jobs() == []

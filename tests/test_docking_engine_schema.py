"""Tests for screening DataFrame schema guards and batch failure rows."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from docking_pro.pipeline.docking_engine import (
    SCREENING_COLUMNS,
    _batch_failure_rows,
    _results_to_dataframe,
    empty_screening_dataframe,
    virtual_screening,
)


def test_empty_screening_dataframe_has_canonical_columns():
    df = empty_screening_dataframe()
    assert list(df.columns) == SCREENING_COLUMNS


def test_results_to_dataframe_empty_list():
    df = _results_to_dataframe([])
    assert list(df.columns) == SCREENING_COLUMNS
    assert df.empty


def test_batch_failure_rows_schema():
    jobs = [
        {"ligand_name": "lig_a", "output_pdbqt": "/tmp/lig_a_out.pdbqt"},
        {"ligand_name": "lig_b", "output_pdbqt": "/tmp/lig_b_out.pdbqt"},
    ]
    rows = _batch_failure_rows(jobs, "TargetA", "worker crashed")
    df = _results_to_dataframe(rows)
    assert list(df.columns) == SCREENING_COLUMNS
    assert len(df) == 2
    assert not df["success"].astype(bool).any()
    assert df.iloc[0]["error"] == "worker crashed"


def test_virtual_screening_additive_merge_with_empty_batch_results(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    ligand_dir = tmp_path / "pdbqt_ligands"
    receptor_dir = tmp_path / "pdbqt_receptors"
    out_dir = tmp_path / "results" / "docked_poses" / "TargetA"
    ligand_dir.mkdir(parents=True)
    receptor_dir.mkdir(parents=True)
    out_dir.mkdir(parents=True)
    (ligand_dir / "lig_a.pdbqt").write_text("REMARK ligand", encoding="utf-8")
    (receptor_dir / "TargetA.pdbqt").write_text("REMARK receptor", encoding="utf-8")

    csv_path = out_dir / "TargetA_screening_results.csv"
    pd.DataFrame(
        {
            "ligand_name": ["old_lig"],
            "target_name": ["TargetA"],
            "best_affinity": [-7.0],
            "all_affinities": ["[-7.0]"],
            "docked_pdbqt": [""],
            "success": [True],
            "error": [""],
            "runtime_seconds": [1.0],
        }
    ).to_csv(csv_path, index=False)

    monkeypatch.setattr(
        "docking_pro.pipeline.docking_engine._run_vina_screening_batch",
        lambda payload, dock_timeout: _batch_failure_rows(payload["ligand_jobs"], payload["target_name"], "boom"),
    )

    df = virtual_screening(
        ligand_pdbqt_dir=ligand_dir,
        receptor_pdbqt=str(receptor_dir / "TargetA.pdbqt"),
        target_name="TargetA",
        box_params={"center": [0.0, 0.0, 0.0], "size": [20.0, 20.0, 20.0]},
        output_dir=out_dir,
        needed_ligands=["lig_a"],
        merge_mode="additive",
        run_id="run_test",
    )

    assert "ligand_name" in df.columns
    assert "lig_a" in set(df["ligand_name"].astype(str))
    assert "old_lig" in set(df["ligand_name"].astype(str))

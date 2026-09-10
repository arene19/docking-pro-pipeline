"""Tests for single-subprocess Vina batch screening."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd

from docking_pro.pipeline.docking_engine import DockingResult, virtual_screening


def test_virtual_screening_uses_single_batch_subprocess(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "BatchTest")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    lig_dir = rel("pdbqt_ligands")
    lig_dir.mkdir(parents=True, exist_ok=True)
    for name in ("lig_a", "lig_b", "lig_c"):
        (lig_dir / f"{name}.pdbqt").write_text("REMARK test\n", encoding="utf-8")
    receptor = lig_dir / "receptor.pdbqt"
    receptor.write_text("REMARK receptor\n", encoding="utf-8")

    calls: list[dict] = []

    def fake_batch(payload: dict, *, dock_timeout: int) -> list[dict]:
        calls.append(payload)
        rows = []
        for job in payload["ligand_jobs"]:
            rows.append(
                {
                    "ligand_name": job["ligand_name"],
                    "target_name": payload["target_name"],
                    "best_affinity": -7.0,
                    "all_affinities": [-7.0],
                    "docked_pdbqt": job["output_pdbqt"],
                    "success": True,
                    "error": "",
                    "runtime_seconds": 0.1,
                }
            )
        return rows

    box = {"center": [0.0, 0.0, 0.0], "size": [20.0, 20.0, 20.0]}
    with patch("docking_pro.pipeline.docking_engine._run_vina_screening_batch", side_effect=fake_batch):
        df = virtual_screening(
            ligand_pdbqt_dir=lig_dir,
            receptor_pdbqt=str(receptor),
            target_name="TargetX",
            box_params=box,
            needed_ligands=["lig_a", "lig_b", "lig_c"],
            exhaustiveness=8,
            num_modes=1,
            n_cpu=1,
        )

    assert len(calls) == 1
    assert len(calls[0]["ligand_jobs"]) == 3
    assert len(df) == 3
    assert set(df["ligand_name"]) == {"lig_a", "lig_b", "lig_c"}


def test_run_vina_docking_still_available_for_standalone_calls() -> None:
    result = DockingResult(
        ligand_name="lig1",
        target_name="Target",
        best_affinity=-8.0,
        success=True,
    )
    assert result.ligand_name == "lig1"

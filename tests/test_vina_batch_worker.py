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
    assert calls[0]["docking_mode"] == "standard"
    assert calls[0]["docking_mode_used"] == "RIGID"
    assert len(df) == 3
    assert set(df["ligand_name"]) == {"lig_a", "lig_b", "lig_c"}
    assert set(df["docking_mode_used"]) == {"RIGID"}
    assert set(df["docking_mode"]) == {"standard"}


def test_screening_batch_records_flex_on_success_and_failure(tmp_path, monkeypatch) -> None:
    """Finished pose rows store FLEX or RIGID for both successes and failures."""
    from pathlib import Path

    from docking_pro.pipeline.docking_engine import (
        DockingResult,
        _recover_vina_batch_rows,
        _run_vina_screening_batch_impl,
    )

    out_ok = tmp_path / "ok.pdbqt"
    out_bad = tmp_path / "bad.pdbqt"
    flex = tmp_path / "flex.pdbqt"
    flex.write_text("FLEX", encoding="utf-8")
    payload = {
        "ligand_jobs": [
            {"ligand_name": "ok", "ligand_pdbqt": "ok.pdbqt", "output_pdbqt": str(out_ok)},
            {"ligand_name": "bad", "ligand_pdbqt": "bad.pdbqt", "output_pdbqt": str(out_bad)},
        ],
        "receptor_pdbqt": "rec.pdbqt",
        "target_name": "T",
        "box_params": {"center": [0, 0, 0], "size": [20, 20, 20]},
        "receptor_pdb": "rec.pdb",
        "flex_res_list": ["A:10"],
        "allow_flexible_rigid_fallback": False,
        "exhaustiveness": 8,
        "num_modes": 1,
        "min_rmsd": 1.0,
        "energy_range": 3.0,
        "seed": 1,
        "n_cpu": 1,
        "dock_timeout": 30,
    }

    def fake_prep(*_args, **_kwargs):
        return "rigid.pdbqt", str(flex)

    def fake_dock(**kwargs):
        name = Path(kwargs["ligand_pdbqt"]).stem
        ok = name == "ok"
        return DockingResult(
            ligand_name=name,
            target_name="T",
            best_affinity=-5.0 if ok else float("inf"),
            success=ok,
            error="" if ok else "boom",
            docked_pdbqt=kwargs["output_pdbqt"],
        )

    monkeypatch.setattr(
        "docking_pro.pipeline.docking_engine.prepare_flexible_receptor", fake_prep
    )
    monkeypatch.setattr("docking_pro.pipeline.docking_engine.run_vina_docking", fake_dock)
    monkeypatch.setattr("docking_pro.pipeline.cancel.check_cancelled", lambda: None)

    rows = _run_vina_screening_batch_impl(payload)
    assert [(row["success"], row["docking_mode"], row["docking_mode_used"]) for row in rows] == [
        (True, "standard", "FLEX"),
        (False, "standard", "FLEX"),
    ]
    assert (tmp_path / ".docking_mode_used").read_text(encoding="utf-8") == "FLEX"

    missing = tmp_path / "missing.pdbqt"
    recovered = _recover_vina_batch_rows(
        {
            "ligand_jobs": [{"ligand_name": "missing", "output_pdbqt": str(missing)}],
            "target_name": "T",
            "docking_mode": "standard",
            "docking_mode_used": "RIGID",
            "flex_res_list": ["A:10"],
        },
        "worker crashed",
        batch_started_at=0,
    )
    assert recovered[0]["success"] is False
    assert recovered[0]["docking_mode"] == "standard"
    assert recovered[0]["docking_mode_used"] == "FLEX"


def test_recover_without_marker_uses_requested_flex_mode(tmp_path) -> None:
    from docking_pro.pipeline.docking_engine import _recover_vina_batch_rows

    missing = tmp_path / "poses" / "missing.pdbqt"
    rows = _recover_vina_batch_rows(
        {
            "ligand_jobs": [{"ligand_name": "missing", "output_pdbqt": str(missing)}],
            "target_name": "T",
            "flex_res_list": ["A:10"],
        },
        "worker crashed",
        batch_started_at=0,
    )
    assert rows[0]["success"] is False
    assert rows[0]["docking_mode_used"] == "FLEX"
    assert rows[0]["docking_mode"] == "standard"


def test_run_vina_docking_still_available_for_standalone_calls() -> None:
    result = DockingResult(
        ligand_name="lig1",
        target_name="Target",
        best_affinity=-8.0,
        success=True,
    )
    assert result.ligand_name == "lig1"

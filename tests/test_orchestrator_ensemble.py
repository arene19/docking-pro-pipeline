"""Integration tests for ensemble docking in run_pipeline."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from docking_pro.paths import clear_paths_cache, set_active_station
from docking_pro.pipeline.orchestrator import run_pipeline
from docking_pro.workflow.ensemble_io import extract_ensemble_zip
from docking_pro.workspace.manager import create_station, delete_station, save_station_config


def _make_zip(count: int = 2) -> bytes:
    fixture = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    content = fixture.read_text(encoding="utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for index in range(count):
            archive.writestr(f"frame_{index}.pdb", content)
    return buffer.getvalue()


@pytest.fixture
def ensemble_station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    clear_paths_cache()
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"))
    station_id = create_station("EnsembleRun")
    set_active_station(station_id)
    yield station_id, tmp_path
    set_active_station(None)
    delete_station(station_id)


def _ensemble_config(members: list[str]) -> dict:
    return {
        "project_name": "Ensemble Integration",
        "workflow": {
            "physiological_protonation": False,
            "pre_dock_filter_pains": False,
            "results_policy": "additive",
        },
        "docking_params": {
            "exhaustiveness": 8,
            "num_modes": 3,
            "energy_range": 3.0,
            "num_conformers": 1,
            "min_rmsd": 1.0,
            "dock_timeout_s": 60,
            "scoring_engine": "vina",
        },
        "ligands": {
            "lig_a": {"active": True, "smiles": "CCO"},
            "lig_b": {"active": True, "smiles": "CC"},
        },
        "receptors": {
            "TargetA": {
                "active": True,
                "pdb_id": "6WV3",
                "chain": "A",
                "native_ligand_resname": "SWF",
                "padding": 6.0,
                "ensemble_enabled": True,
                "ensemble_members": members,
            },
        },
    }


def _seed_ligand_cache(station_id: str, tmp_path: Path) -> Path:
    station_root = tmp_path / "workspaces" / station_id
    for name in ("lig_a", "lig_b"):
        (station_root / "pdbqt_ligands" / f"{name}.pdbqt").write_text(f"REMARK {name}\n", encoding="utf-8")
        (station_root / "results" / "ligands").mkdir(parents=True, exist_ok=True)
        (station_root / "results" / "ligands" / f"{name}.sdf").write_text("", encoding="utf-8")
    return station_root / "config.yaml"


def test_run_pipeline_collapses_ensemble_to_best_score(ensemble_station) -> None:
    station_id, tmp_path = ensemble_station
    members = extract_ensemble_zip(_make_zip(2), "TargetA")
    config = _ensemble_config(members)
    config_path = _seed_ligand_cache(station_id, tmp_path)
    save_station_config(station_id, config)

    call_count = {"n": 0}

    def _mock_vs(*args, **kwargs):
        call_count["n"] += 1
        frame = kwargs.get("output_dir")
        frame_name = Path(str(frame)).name
        if frame_name == "frame_0":
            return pd.DataFrame([{"ligand_name": "lig_a", "best_affinity": -7.0, "docked_pdbqt": "/fake/a0.pdbqt"}])
        return pd.DataFrame([{"ligand_name": "lig_a", "best_affinity": -9.0, "docked_pdbqt": "/fake/a1.pdbqt"}])

    from docking_pro.pipeline.protein_prep import ReceptorPrepResult

    with patch("docking_pro.pipeline.orchestrator.virtual_screening", side_effect=_mock_vs), patch(
        "docking_pro.pipeline.orchestrator._prepare_receptor_conformer",
        return_value=(
            "rec.pdbqt",
            Path("/fake/protonated.pdb"),
            Path("/fake/raw.pdb"),
            ReceptorPrepResult("rec.pdbqt", "meeko"),
        ),
    ), patch(
        "docking_pro.pipeline.orchestrator.resolve_docking_box",
        return_value={"center": [11.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0]},
    ), patch("docking_pro.pipeline.orchestrator.compute_admet_profile", return_value=pd.DataFrame()), patch(
        "docking_pro.pipeline.orchestrator.plot_binding_affinities"
    ), patch(
        "docking_pro.pipeline.orchestrator.generate_interaction_heatmap"
    ):
        results = run_pipeline(config_path=config_path, enable_flexible=False)

    assert call_count["n"] == 2
    assert "TargetA" in results
    lig_a = results["TargetA"][results["TargetA"]["ligand_name"] == "lig_a"].iloc[0]
    assert lig_a["best_affinity"] == -9.0

    run_dirs = sorted((tmp_path / "workspaces" / station_id / "runs").glob("run_*"))
    manifest = json.loads((run_dirs[-1] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["outputs"]["ligand_scores"]["lig_a"]["TargetA"] == -9.0

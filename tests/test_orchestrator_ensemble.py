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


def _patched_pipeline(config_path, mock_vs):
    """Run the pipeline with everything but the docking call stubbed out."""
    from docking_pro.pipeline.protein_prep import ReceptorPrepResult

    with patch("docking_pro.pipeline.orchestrator.virtual_screening", side_effect=mock_vs), patch(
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
        return run_pipeline(config_path=config_path, enable_flexible=False)


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        # frame_0 scores -7.0, frame_1 scores -9.0.
        ("best", -9.0),
        ("worst", -7.0),
        ("mean", -8.0),  # (-7.0 + -9.0) / 2
        (None, -8.0),  # unset must behave as mean, not as best
    ],
)
def test_run_pipeline_honours_the_ensemble_frame_aggregation(
    ensemble_station, mode, expected
) -> None:
    """The frame-aggregation mode reaches the collapse, and the default is mean.

    Best-of-N across frames is optimistic, so an unset ``ensemble_scoring`` must
    not silently pick the best frame the way it used to.
    """
    station_id, tmp_path = ensemble_station
    members = extract_ensemble_zip(_make_zip(2), "TargetA")
    config = _ensemble_config(members)
    if mode is not None:
        config["docking_params"]["ensemble_scoring"] = mode
    config_path = _seed_ligand_cache(station_id, tmp_path)
    save_station_config(station_id, config)

    call_count = {"n": 0}

    def _mock_vs(*args, **kwargs):
        call_count["n"] += 1
        frame_name = Path(str(kwargs.get("output_dir"))).name
        score = -7.0 if frame_name == "frame_0" else -9.0
        return pd.DataFrame(
            [
                {
                    "ligand_name": "lig_a",
                    "best_affinity": score,
                    "docked_pdbqt": f"/fake/a_{frame_name}.pdbqt",
                }
            ]
        )

    results = _patched_pipeline(config_path, _mock_vs)

    assert call_count["n"] == 2
    assert "TargetA" in results
    lig_a = results["TargetA"][results["TargetA"]["ligand_name"] == "lig_a"].iloc[0]
    assert lig_a["best_affinity"] == pytest.approx(expected)
    # The spread travels with the headline score, whichever mode produced it.
    assert lig_a["ensemble_score_spread"] == pytest.approx(2.0)
    assert lig_a["ensemble_frames_docked"] == 2
    assert lig_a["ensemble_aggregation"] == (mode or "mean")

    run_dirs = sorted((tmp_path / "workspaces" / station_id / "runs").glob("run_*"))
    manifest = json.loads((run_dirs[-1] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["outputs"]["ligand_scores"]["lig_a"]["TargetA"] == pytest.approx(expected)


def test_run_pipeline_consensus_docks_every_engine_and_adds_rank_columns(
    ensemble_station,
) -> None:
    """Consensus runs each engine over every frame and aggregates their ranks.

    Two frames x two engines = four docking calls. Vina ranks lig_a 1st and
    lig_b 2nd; Vinardo reverses them. Mean rank is 1.5 for both, so both tie at
    Consensus_Rank 1 with Rank_Disagreement 1.
    """
    station_id, tmp_path = ensemble_station
    members = extract_ensemble_zip(_make_zip(2), "TargetA")
    config = _ensemble_config(members)
    config["docking_params"]["consensus_scoring"] = True
    config["docking_params"]["ensemble_scoring"] = "mean"
    config_path = _seed_ligand_cache(station_id, tmp_path)
    save_station_config(station_id, config)

    seen_engines: list[str] = []
    # Vina: lig_a better. Vinardo: lig_b better, and on its own (shifted) scale.
    scores = {
        "vina": {"lig_a": -9.0, "lig_b": -8.0},
        "vinardo": {"lig_a": -6.0, "lig_b": -6.5},
    }

    def _mock_vs(*args, **kwargs):
        engine = str(kwargs["scoring_engine"])
        seen_engines.append(engine)
        return pd.DataFrame(
            [
                {
                    "ligand_name": name,
                    "best_affinity": score,
                    "scoring_engine": engine,
                    "success": True,
                    "docked_pdbqt": f"/fake/{name}_{engine}.pdbqt",
                }
                for name, score in scores[engine].items()
            ]
        )

    results = _patched_pipeline(config_path, _mock_vs)

    assert sorted(seen_engines) == ["vina", "vina", "vinardo", "vinardo"]
    frame = results["TargetA"]
    assert {"Consensus_Rank", "Consensus_Engines", "Rank_Disagreement"} <= set(frame.columns)
    lig_a = frame[frame["ligand_name"] == "lig_a"].iloc[0]
    lig_b = frame[frame["ligand_name"] == "lig_b"].iloc[0]
    assert lig_a["Consensus_Rank"] == 1
    assert lig_b["Consensus_Rank"] == 1
    assert lig_a["Rank_Disagreement"] == pytest.approx(1.0)
    assert set(str(lig_a["Consensus_Engines"]).split(",")) == {"vina", "vinardo"}
    # The headline score stays on the primary engine's scale, never averaged.
    assert lig_a["best_affinity"] == pytest.approx(-9.0)

    # The per-engine scores are kept side by side, each labelled with its engine.
    long_csv = (
        tmp_path
        / "workspaces"
        / station_id
        / "results"
        / "docked_poses"
        / "TargetA"
        / "TargetA_consensus_screening.csv"
    )
    assert long_csv.is_file()
    long_frame = pd.read_csv(long_csv)
    assert set(long_frame["scoring_engine"]) == {"vina", "vinardo"}


def test_run_pipeline_without_consensus_docks_one_engine(ensemble_station) -> None:
    """Consensus is opt-in: the default run must not pay for a second engine."""
    station_id, tmp_path = ensemble_station
    members = extract_ensemble_zip(_make_zip(2), "TargetA")
    config = _ensemble_config(members)
    config_path = _seed_ligand_cache(station_id, tmp_path)
    save_station_config(station_id, config)

    seen_engines: list[str] = []

    def _mock_vs(*args, **kwargs):
        seen_engines.append(str(kwargs["scoring_engine"]))
        return pd.DataFrame(
            [{"ligand_name": "lig_a", "best_affinity": -8.0, "docked_pdbqt": "/fake/a.pdbqt"}]
        )

    results = _patched_pipeline(config_path, _mock_vs)
    assert seen_engines == ["vina", "vina"]
    assert "Consensus_Rank" not in results["TargetA"].columns

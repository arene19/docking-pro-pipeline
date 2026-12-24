"""Integration tests for post-dock H-bond pharmacophore enforcement in run_pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from docking_pro.paths import clear_paths_cache, set_active_station
from docking_pro.pipeline.orchestrator import run_pipeline
from docking_pro.workspace.manager import create_station, delete_station, save_station_config


def _hbond_test_config() -> dict:
    return {
        "project_name": "Hbond Integration Test",
        "workflow": {
            "post_dock_enforce_hbond": True,
            "required_hbond_residues": ["ASP217"],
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
            "pass_lig": {"active": True, "smiles": "CCO"},
            "fail_lig": {"active": True, "smiles": "CC"},
        },
        "receptors": {
            "TargetA": {
                "active": True,
                "pdb_id": "6WV3",
                "chain": "A",
                "native_ligand_resname": "SWF",
                "padding": 6.0,
            },
        },
    }


def _hbond_test_config_empty_residues() -> dict:
    config = _hbond_test_config()
    config["workflow"]["required_hbond_residues"] = []
    return config


@pytest.fixture
def hbond_station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    clear_paths_cache()
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"))
    station_id = create_station("HbondTest")
    set_active_station(station_id)
    yield station_id, tmp_path
    set_active_station(None)
    delete_station(station_id)


def _seed_station_artifacts(station_id: str, tmp_path: Path) -> Path:
    fixture_pdb = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    station_root = tmp_path / "workspaces" / station_id
    raw_pdb = station_root / "proteins" / "raw" / "6WV3.pdb"
    raw_pdb.parent.mkdir(parents=True, exist_ok=True)
    raw_pdb.write_text(fixture_pdb.read_text(encoding="utf-8"))

    receptor_base = "TargetA_A_protonated"
    pdbqt_dir = station_root / "pdbqt_receptors"
    pdbqt_dir.mkdir(parents=True, exist_ok=True)
    (pdbqt_dir / f"{receptor_base}.pdbqt").write_text("REMARK fixture\n", encoding="utf-8")

    lig_dir = station_root / "pdbqt_ligands"
    lig_dir.mkdir(parents=True, exist_ok=True)
    pose_dir = station_root / "results" / "poses"
    pose_dir.mkdir(parents=True, exist_ok=True)
    for name in ("pass_lig", "fail_lig"):
        (lig_dir / f"{name}.pdbqt").write_text(f"REMARK {name}\n", encoding="utf-8")
        (station_root / "results" / "ligands").mkdir(parents=True, exist_ok=True)
        (station_root / "results" / "ligands" / f"{name}.sdf").write_text("", encoding="utf-8")
        # run_pipeline only profiles a row whose docked pose is on disk.
        (pose_dir / f"{name}_TargetA.pdbqt").write_text(f"REMARK docked {name}\n", encoding="utf-8")

    # An EARLIER run's profile rows, which under the additive results policy are
    # still in the cumulative CSV and carry no run_id (11#9: that is what any
    # profile predating the run-scoping fix, or one plip_backfill wrote, looks
    # like). They deliberately contradict what this run finds, so that a filter
    # which trusted them would invert the expected outcome instead of matching it.
    plip_csv = station_root / "results" / "interaction_profile.csv"
    plip_csv.parent.mkdir(parents=True, exist_ok=True)
    plip_df = pd.DataFrame(
        [
            {
                "Ligand": "pass_lig",
                "Receptor": "TargetA",
                "H_Bond_Residues": "None",
                "Key_Interactions": "None",
            },
            {
                "Ligand": "fail_lig",
                "Receptor": "TargetA",
                "H_Bond_Residues": "ASP217(2.8A)",
                "Key_Interactions": "H-bond ASP217",
            },
        ]
    )
    plip_df.to_csv(plip_csv, index=False)
    return station_root / "config.yaml"


def _mock_screening_df(station_root: Path) -> pd.DataFrame:
    pose_dir = station_root / "results" / "poses"
    return pd.DataFrame(
        [
            {
                "ligand_name": "pass_lig",
                "best_affinity": -8.0,
                "docked_pdbqt": str(pose_dir / "pass_lig_TargetA.pdbqt"),
            },
            {
                "ligand_name": "fail_lig",
                "best_affinity": -7.0,
                "docked_pdbqt": str(pose_dir / "fail_lig_TargetA.pdbqt"),
            },
        ]
    )


# What this run's PLIP pass finds, keyed by ligand: H_Bond_Residues and
# Key_Interactions, the two cells the post-dock filter reads.
_THIS_RUN_CONTACTS = {
    "pass_lig": ("ASP217(2.8A)", "H-bond ASP217"),
    "fail_lig": ("None", "None"),
}


def _stamping_plip_stub(plip_csv: Path):
    """Stand in for ``run_plip_analysis``, writing rows the way the real one does.

    The real function appends to ``results/interaction_profile.csv`` with each
    row stamped with the ``run_id`` it was handed, and the post-dock filter only
    trusts rows it can attribute to the current run (11#9). A stub that writes
    unstamped rows is a profile from before that fix, which the filter correctly
    refuses to read, so the stub has to stamp them too.
    """

    def _write(*_args, **kwargs) -> None:
        ligand = str(kwargs["ligand_display_name"])
        hbonds, key_interactions = _THIS_RUN_CONTACTS.get(ligand, ("None", "None"))
        row = pd.DataFrame(
            [
                {
                    "Ligand": ligand,
                    "Receptor": str(kwargs["target_display_name"]),
                    "H_Bond_Residues": hbonds,
                    "Key_Interactions": key_interactions,
                    "run_id": str(kwargs["run_id"]),
                }
            ]
        )
        existing = pd.read_csv(plip_csv) if plip_csv.exists() else pd.DataFrame()
        pd.concat([existing, row], ignore_index=True).to_csv(plip_csv, index=False)

    return _write


def _run_with_mocks(
    config_path: Path,
    station_root: Path,
    *,
    enable_plip: bool = True,
) -> dict[str, pd.DataFrame]:
    screening_df = _mock_screening_df(station_root)
    plip_csv = station_root / "results" / "interaction_profile.csv"
    patches = [
        patch(
            "docking_pro.pipeline.orchestrator.virtual_screening",
            return_value=screening_df.copy(),
        ),
        patch(
            "docking_pro.pipeline.orchestrator.resolve_docking_box",
            return_value={"center": [11.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0]},
        ),
        patch(
            "docking_pro.pipeline.orchestrator.run_plip_analysis",
            side_effect=_stamping_plip_stub(plip_csv),
        ),
        patch("docking_pro.pipeline.orchestrator.compute_admet_profile", return_value=pd.DataFrame()),
        patch("docking_pro.pipeline.orchestrator.plot_binding_affinities"),
        patch("docking_pro.pipeline.orchestrator.generate_interaction_heatmap"),
    ]
    for item in patches:
        item.start()
    try:
        return run_pipeline(
            config_path=config_path,
            enable_plip=enable_plip,
            enable_flexible=False,
        )
    finally:
        for item in patches:
            item.stop()


def test_run_pipeline_enforces_hbond_and_records_manifest_skips(hbond_station) -> None:
    station_id, tmp_path = hbond_station
    config = _hbond_test_config()
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, config)

    station_root = tmp_path / "workspaces" / station_id
    results = _run_with_mocks(config_path, station_root, enable_plip=True)

    assert "TargetA" in results
    assert list(results["TargetA"]["ligand_name"]) == ["pass_lig"]

    run_dirs = sorted((tmp_path / "workspaces" / station_id / "runs").glob("run_*"))
    assert run_dirs, "expected run folder"
    manifest = json.loads((run_dirs[-1] / "manifest.json").read_text(encoding="utf-8"))
    skips = manifest.get("workflow", {}).get("post_dock_hbond_skips", [])
    fail_entries = [entry for entry in skips if "fail_lig" in entry and "TargetA" in entry]
    assert fail_entries
    # Dropped for want of the contact, not for want of PLIP data: the filter
    # reports those two as different reasons (11#9) and only the first means
    # the pharmacophore was actually evaluated against this run's poses.
    assert "missing required H-bond to ASP217" in fail_entries[0]
    assert not any("pass_lig" in entry for entry in skips)


def test_run_pipeline_auto_enables_plip(hbond_station, tmp_path) -> None:
    station_id, root = hbond_station
    config = _hbond_test_config()
    config_path = _seed_station_artifacts(station_id, root)
    save_station_config(station_id, config)

    fake_pass = tmp_path / "pass.pdbqt"
    fake_fail = tmp_path / "fail.pdbqt"
    fake_pass.write_text("REMARK\n", encoding="utf-8")
    fake_fail.write_text("REMARK\n", encoding="utf-8")

    screening_df = pd.DataFrame(
        [
            {"ligand_name": "pass_lig", "best_affinity": -8.0, "docked_pdbqt": str(fake_pass)},
            {"ligand_name": "fail_lig", "best_affinity": -7.0, "docked_pdbqt": str(fake_fail)},
        ]
    )

    with patch(
        "docking_pro.pipeline.orchestrator.virtual_screening",
        return_value=screening_df,
    ), patch(
        "docking_pro.pipeline.orchestrator.resolve_docking_box",
        return_value={"center": [11.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0]},
    ), patch("docking_pro.pipeline.orchestrator.run_plip_analysis") as mock_plip, patch(
        "docking_pro.pipeline.orchestrator.compute_admet_profile",
        return_value=pd.DataFrame(),
    ), patch("docking_pro.pipeline.orchestrator.plot_binding_affinities"), patch(
        "docking_pro.pipeline.orchestrator.generate_interaction_heatmap"
    ):
        run_pipeline(
            config_path=config_path,
            enable_plip=False,
            enable_flexible=False,
        )

    assert mock_plip.called


def test_enforcement_noop_when_residues_empty(hbond_station) -> None:
    station_id, tmp_path = hbond_station
    config = _hbond_test_config_empty_residues()
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, config)

    station_root = tmp_path / "workspaces" / station_id
    results = _run_with_mocks(config_path, station_root, enable_plip=False)

    assert set(results["TargetA"]["ligand_name"]) == {"pass_lig", "fail_lig"}

    run_dirs = sorted((tmp_path / "workspaces" / station_id / "runs").glob("run_*"))
    manifest = json.loads((run_dirs[-1] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest.get("workflow", {}).get("post_dock_hbond_skips", []) == []

"""``run_pipeline(enable_plip=True)`` has to pass the tier gate too.

``effective_enable_plip`` is the one place that applies ``Feature.PLIP``, but
the orchestrator consulted it only when post-dock H-bond enforcement wanted
PLIP implicitly: the branch was guarded by ``not enable_plip``. A caller that
set the flag itself therefore ran PLIP on a tier that does not license it,
ungated and unrecorded. The decision is routed through the gate for every
caller now, and a downgrade is disclosed the way D7's was (PR #111): a run
warning in ``manifest.json``, which ``build_run_caveats`` reads back into the
Run Caveats of every export surface.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from docking_pro.export.report_export import build_run_caveats
from docking_pro.paths import clear_paths_cache, set_active_station
from docking_pro.pipeline.orchestrator import run_pipeline
from docking_pro.workspace.manager import create_station, delete_station, save_station_config


def _plip_run_config() -> dict:
    """A plain run: no post-dock H-bond enforcement anywhere in it.

    That is the point — the implicit PLIP path is not involved, so the only
    thing that can switch PLIP on is the ``enable_plip=True`` argument.
    """
    return {
        "project_name": "PLIP Tier Gate Test",
        "workflow": {
            "post_dock_enforce_hbond": False,
            "required_hbond_residues": [],
            "physiological_protonation": False,
            "pre_dock_filter_pains": False,
            "pre_dock_filter_sa": False,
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
        "ligands": {"lig_a": {"active": True, "smiles": "CCO"}},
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


def _station_on_tier(tmp_path, monkeypatch, tier: str, name: str):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    clear_paths_cache()
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"))
    station_id = create_station(name)
    set_active_station(station_id)
    try:
        yield station_id, tmp_path
    finally:
        set_active_station(None)
        delete_station(station_id)


@pytest.fixture
def academic_station(tmp_path, monkeypatch):
    """Academic does not license ``Feature.PLIP``."""
    yield from _station_on_tier(tmp_path, monkeypatch, "academic", "PlipAcademic")


@pytest.fixture
def pro_station(tmp_path, monkeypatch):
    yield from _station_on_tier(tmp_path, monkeypatch, "pro", "PlipPro")


def _seed_station_artifacts(station_id: str, tmp_path: Path) -> Path:
    fixture_pdb = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    station_root = tmp_path / "workspaces" / station_id
    raw_pdb = station_root / "proteins" / "raw" / "6WV3.pdb"
    raw_pdb.parent.mkdir(parents=True, exist_ok=True)
    raw_pdb.write_text(fixture_pdb.read_text(encoding="utf-8"))

    pdbqt_dir = station_root / "pdbqt_receptors"
    pdbqt_dir.mkdir(parents=True, exist_ok=True)
    (pdbqt_dir / "TargetA_A_protonated.pdbqt").write_text("REMARK fixture\n", encoding="utf-8")

    (station_root / "pdbqt_ligands").mkdir(parents=True, exist_ok=True)
    (station_root / "pdbqt_ligands" / "lig_a.pdbqt").write_text("REMARK lig_a\n", encoding="utf-8")
    pose_dir = station_root / "results" / "poses"
    pose_dir.mkdir(parents=True, exist_ok=True)
    (pose_dir / "lig_a_TargetA.pdbqt").write_text("REMARK docked\n", encoding="utf-8")
    (station_root / "results" / "ligands").mkdir(parents=True, exist_ok=True)
    (station_root / "results" / "ligands" / "lig_a.sdf").write_text("", encoding="utf-8")
    return station_root / "config.yaml"


def _run_watching_plip(config_path: Path, station_root: Path):
    """Run with docking stubbed; return the ``run_plip_analysis`` mock."""
    screening_df = pd.DataFrame(
        [
            {
                "ligand_name": "lig_a",
                "best_affinity": -8.0,
                "docked_pdbqt": str(station_root / "results" / "poses" / "lig_a_TargetA.pdbqt"),
            }
        ]
    )
    patches = [
        patch(
            "docking_pro.pipeline.orchestrator.virtual_screening",
            return_value=screening_df.copy(),
        ),
        patch(
            "docking_pro.pipeline.orchestrator.resolve_docking_box",
            return_value={"center": [11.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0]},
        ),
        patch("docking_pro.pipeline.orchestrator.run_plip_analysis"),
        patch("docking_pro.pipeline.orchestrator.compute_admet_profile", return_value=pd.DataFrame()),
        patch("docking_pro.pipeline.orchestrator.plot_binding_affinities"),
        patch("docking_pro.pipeline.orchestrator.generate_interaction_heatmap"),
    ]
    started = [item.start() for item in patches]
    try:
        run_pipeline(config_path=config_path, enable_plip=True, enable_flexible=False)
    finally:
        for item in patches:
            item.stop()
    return started[2]


def _latest_run(station_root: Path):
    run_dirs = sorted((station_root / "runs").glob("run_*"))
    assert run_dirs, "expected a run folder"
    return run_dirs[-1].name, json.loads((run_dirs[-1] / "manifest.json").read_text(encoding="utf-8"))


def _plip_downgrade_lines(texts) -> list[str]:
    """Entries that disclose the PLIP downgrade, keyed on what they say.

    A disclosure has to name PLIP, say it was requested, and say no profile
    came out of the run; a line missing any of the three leaves the reader
    unable to tell what the absent interaction data means.
    """
    found = []
    for text in texts:
        blob = str(text)
        low = blob.lower()
        if "plip" in low and "requested" in low and "no interaction profile" in low:
            found.append(blob)
    return found


def test_academic_run_does_not_profile_when_the_caller_asks_for_plip(
    academic_station,
) -> None:
    """On main the flag bypassed the gate entirely and PLIP ran here."""
    station_id, tmp_path = academic_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _plip_run_config())
    station_root = tmp_path / "workspaces" / station_id

    plip = _run_watching_plip(config_path, station_root)

    assert not plip.called, "PLIP ran on a tier that does not license Feature.PLIP"


def test_academic_plip_downgrade_reaches_the_manifest_and_run_caveats(
    academic_station,
) -> None:
    """The downgrade is disclosed the way D7's is, not only in a log line."""
    station_id, tmp_path = academic_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _plip_run_config())
    station_root = tmp_path / "workspaces" / station_id

    _run_watching_plip(config_path, station_root)

    run_id, manifest = _latest_run(station_root)
    assert _plip_downgrade_lines(manifest.get("warnings") or []), (
        "manifest.json records no PLIP tier downgrade; warnings were "
        f"{manifest.get('warnings') or []!r}"
    )
    caveats = build_run_caveats(run_id)
    assert _plip_downgrade_lines(caveats.get("warnings") or []), (
        "the downgrade does not reach the Run Caveats every export surface reads"
    )


def test_pro_run_still_profiles_and_says_nothing(pro_station) -> None:
    """The gate must not cost a licensed run its profile or add a false caveat."""
    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _plip_run_config())
    station_root = tmp_path / "workspaces" / station_id

    plip = _run_watching_plip(config_path, station_root)

    assert plip.called
    _run_id, manifest = _latest_run(station_root)
    assert not _plip_downgrade_lines(manifest.get("warnings") or [])

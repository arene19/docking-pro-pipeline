"""Stereoisomer enumeration is a Pro+ feature; both layers have to say so.

``Feature.STEREOISOMER_ENUM`` is licensed exactly like
``Feature.TAUTOMER_ENUM`` (both are in ``_PRO_FEATURES``), but nothing enforced
it: ``orchestrator`` expanded on the bare ``workflow.stereo_enum`` switch and
``dry_run`` had no stereo check at all. An Academic install that hand-edited
the config therefore got a Pro feature, with the run manifest recording the
expansion as policy.

The gate now lives in one place -- ``LigandPrepPolicy.from_config``, which
records the *outcome* (requested AND licensed) alongside the request and the
reason they differ -- and both layers read that one record, so they cannot
drift apart again.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from docking_pro.paths import clear_paths_cache, set_active_station
from docking_pro.pipeline.dry_run import validate_pipeline_config
from docking_pro.pipeline.orchestrator import run_pipeline
from docking_pro.pipeline.prep_policy import STEREOISOMER_ENUM_TIER_MESSAGE, LigandPrepPolicy
from docking_pro.workspace.manager import create_station, delete_station, save_station_config

# One undefined stereocentre, so a real expansion would actually produce
# variants rather than returning the input unchanged.
CHIRAL_SMILES = "CC(N)C(=O)O"


# --------------------------------------------------------------------------
# The record: LigandPrepPolicy.from_config
# --------------------------------------------------------------------------


def test_policy_records_the_outcome_not_the_request_on_academic(monkeypatch) -> None:
    """On main ``stereoisomers`` mirrored the config switch, so this was True."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    policy = LigandPrepPolicy.from_config({"stereo_enum": True}, {})
    assert policy.stereoisomers is False
    assert policy.stereoisomers_requested is True
    assert policy.stereo_note == STEREOISOMER_ENUM_TIER_MESSAGE
    as_dict = policy.as_dict()
    assert as_dict["stereoisomers"] is False
    assert as_dict["stereoisomers_requested"] is True
    assert as_dict["stereo_note"] == STEREOISOMER_ENUM_TIER_MESSAGE


def test_policy_records_a_licensed_expansion(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    policy = LigandPrepPolicy.from_config({"stereo_enum": True}, {})
    assert policy.stereoisomers is True
    assert policy.stereoisomers_requested is True
    assert policy.stereo_note is None


def test_policy_is_silent_when_nothing_was_asked_for(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    policy = LigandPrepPolicy.from_config({}, {})
    assert policy.stereoisomers is False
    assert policy.stereoisomers_requested is False
    assert policy.stereo_note is None


# --------------------------------------------------------------------------
# The validator: dry_run
# --------------------------------------------------------------------------


def _dry_run_config(stereo: bool) -> dict:
    return {
        "ligands": {"chiral": {"smiles": CHIRAL_SMILES, "active": True}},
        "receptors": {
            "T1": {
                "pdb_id": "6WV3",
                "chain": "A",
                "active": True,
                "native_ligand_resname": "SWF",
            }
        },
        "docking_params": {},
        "workflow": {"stereo_enum": stereo},
    }


def test_dry_run_rejects_stereo_enum_on_academic(monkeypatch) -> None:
    """On main the validator had no stereo check, so this config passed clean."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    result = validate_pipeline_config(_dry_run_config(True), download_missing_pdb=False)
    assert any(STEREOISOMER_ENUM_TIER_MESSAGE in err for err in result.errors), result.errors


def test_dry_run_allows_stereo_enum_on_pro(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    result = validate_pipeline_config(_dry_run_config(True), download_missing_pdb=False)
    assert not any("Stereoisomer enumeration requires" in err for err in result.errors)


def test_dry_run_is_silent_when_stereo_is_off(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    result = validate_pipeline_config(_dry_run_config(False), download_missing_pdb=False)
    assert not any("Stereoisomer enumeration requires" in err for err in result.errors)


# --------------------------------------------------------------------------
# The run: orchestrator
# --------------------------------------------------------------------------


def _stereo_run_config() -> dict:
    return {
        "project_name": "Stereo Tier Gate Test",
        "workflow": {
            "stereo_enum": True,
            "stereo_only_undefined": True,
            "max_stereoisomers": 4,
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
        "ligands": {"chiral": {"active": True, "smiles": CHIRAL_SMILES}},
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
    yield from _station_on_tier(tmp_path, monkeypatch, "academic", "StereoAcademic")


@pytest.fixture
def pro_station(tmp_path, monkeypatch):
    yield from _station_on_tier(tmp_path, monkeypatch, "pro", "StereoPro")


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
    (station_root / "results" / "poses").mkdir(parents=True, exist_ok=True)
    (station_root / "results" / "ligands").mkdir(parents=True, exist_ok=True)
    return station_root / "config.yaml"


def _run_counting_stereo_expansion(config_path: Path, station_root: Path):
    """Run the pipeline with docking stubbed, watching the stereo expansion.

    Returns the mock standing in for ``expand_ligands_with_stereoisomers``;
    ``.called`` is the whole question. The real function is the side effect, so
    a run that is allowed to expand still behaves as it always did.
    """
    from docking_pro.chemistry.enantiomer_tools import expand_ligands_with_stereoisomers

    screening_df = pd.DataFrame(columns=["ligand_name", "best_affinity", "docked_pdbqt"])
    patches = [
        patch(
            "docking_pro.pipeline.orchestrator.expand_ligands_with_stereoisomers",
            side_effect=expand_ligands_with_stereoisomers,
        ),
        patch(
            "docking_pro.pipeline.orchestrator.virtual_screening",
            return_value=screening_df.copy(),
        ),
        patch(
            "docking_pro.pipeline.orchestrator.resolve_docking_box",
            return_value={"center": [11.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0]},
        ),
        patch("docking_pro.pipeline.orchestrator.compute_admet_profile", return_value=pd.DataFrame()),
        patch("docking_pro.pipeline.orchestrator.plot_binding_affinities"),
        patch("docking_pro.pipeline.orchestrator.generate_interaction_heatmap"),
    ]
    started = [item.start() for item in patches]
    try:
        run_pipeline(config_path=config_path, enable_plip=False, enable_flexible=False)
    finally:
        for item in patches:
            item.stop()
    return started[0]


def _latest_manifest(station_root: Path) -> dict:
    run_dirs = sorted((station_root / "runs").glob("run_*"))
    assert run_dirs, "expected a run folder"
    return json.loads((run_dirs[-1] / "manifest.json").read_text(encoding="utf-8"))


def test_academic_run_does_not_expand_stereoisomers(academic_station) -> None:
    """On main the expansion ran here: the orchestrator never checked the tier."""
    station_id, tmp_path = academic_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _stereo_run_config())
    station_root = tmp_path / "workspaces" / station_id

    expand = _run_counting_stereo_expansion(config_path, station_root)

    assert not expand.called, "stereoisomer expansion ran on a tier that does not license it"
    policy = (_latest_manifest(station_root).get("ligand_prep") or {}).get("policy") or {}
    assert policy.get("stereoisomers") is False
    assert policy.get("stereoisomers_requested") is True
    assert policy.get("stereo_note") == STEREOISOMER_ENUM_TIER_MESSAGE


def test_pro_run_still_expands_stereoisomers(pro_station) -> None:
    """The gate must not cost a licensed run its expansion."""
    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _stereo_run_config())
    station_root = tmp_path / "workspaces" / station_id

    expand = _run_counting_stereo_expansion(config_path, station_root)

    assert expand.called
    policy = (_latest_manifest(station_root).get("ligand_prep") or {}).get("policy") or {}
    assert policy.get("stereoisomers") is True
    assert policy.get("stereoisomers_requested") is True
    assert policy.get("stereo_note") is None

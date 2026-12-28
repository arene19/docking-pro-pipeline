"""What a run records about itself, for the two clauses that had nothing to read.

The methods paragraph is built to be pasted into a paper, so every clause in it
is keyed to ``manifest.json``, not to ``config_snapshot.yaml`` -- the config the
run was *given*, before any tier gate. Two records were missing:

* ``workflow.plip_profiled``. ``effective_enable_plip`` returns False on a tier
  without ``Feature.PLIP`` and writes the refusal nowhere the snapshot can see,
  so an Academic run whose own manifest warned "No interaction profile was
  generated" still read "Interaction profiling used PLIP."
* the molecule the exported descriptors describe. ``compute_admet_profile``
  received ``flat_ligands`` *after* ``expand_ligands_with_protonation``, so every
  descriptor was the pH-7.4 ion's, undisclosed.

Harness copied from ``test_plip_enable_tier_gate.py``, with one deliberate
difference: ``config/default.yaml`` is written with an explicit encoding, so
these tests also run on a cp1252 host rather than only in the container.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from docking_pro.paths import clear_paths_cache, set_active_station
from docking_pro.pipeline.orchestrator import run_pipeline
from docking_pro.workspace.manager import create_station, delete_station, save_station_config

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
ASPIRIN_ANION = "CC(=O)Oc1ccccc1C(=O)[O-]"
PLIP_CLAIM = "Interaction profiling used PLIP."
PLIP_DID_NOT_RUN = "PLIP interaction profiling was requested but did not run"


def _run_config(*, protonation: bool, ligand_smiles: str = "CCO") -> dict:
    return {
        "project_name": "Run Record Test",
        "workflow": {
            "post_dock_enforce_hbond": False,
            "required_hbond_residues": [],
            "physiological_protonation": protonation,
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
        "ligands": {"lig_a": {"active": True, "smiles": ligand_smiles}},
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
    (tmp_path / "config" / "default.yaml").write_text(
        template.read_text(encoding="utf-8"), encoding="utf-8"
    )
    station_id = create_station(name)
    set_active_station(station_id)
    try:
        yield station_id, tmp_path
    finally:
        set_active_station(None)
        delete_station(station_id)


@pytest.fixture
def academic_station(tmp_path, monkeypatch):
    yield from _station_on_tier(tmp_path, monkeypatch, "academic", "RecordAcademic")


@pytest.fixture
def pro_station(tmp_path, monkeypatch):
    yield from _station_on_tier(tmp_path, monkeypatch, "pro", "RecordPro")


def _seed_station_artifacts(station_id: str, tmp_path: Path) -> Path:
    fixture_pdb = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    station_root = tmp_path / "workspaces" / station_id
    raw_pdb = station_root / "proteins" / "raw" / "6WV3.pdb"
    raw_pdb.parent.mkdir(parents=True, exist_ok=True)
    raw_pdb.write_text(fixture_pdb.read_text(encoding="utf-8"), encoding="utf-8")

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


def _run(config_path: Path, station_root: Path, *, enable_plip: bool, real_admet: bool):
    screening_df = pd.DataFrame(
        [
            {
                "ligand_name": "lig_a",
                "best_affinity": -7.0,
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
        patch("docking_pro.pipeline.orchestrator.plot_binding_affinities"),
        patch("docking_pro.pipeline.orchestrator.generate_interaction_heatmap"),
    ]
    if not real_admet:
        patches.append(
            patch(
                "docking_pro.pipeline.orchestrator.compute_admet_profile",
                return_value=pd.DataFrame(),
            )
        )
    for item in patches:
        item.start()
    try:
        run_pipeline(config_path=config_path, enable_plip=enable_plip, enable_flexible=False)
    finally:
        for item in patches:
            item.stop()


def _latest_manifest(station_root: Path) -> tuple[str, dict]:
    run_dirs = sorted((station_root / "runs").glob("run_*"))
    assert run_dirs, "expected a run folder"
    return run_dirs[-1].name, json.loads(
        (run_dirs[-1] / "manifest.json").read_text(encoding="utf-8")
    )


# ---------------------------------------------------------------------------
# manifest.workflow.plip_profiled
# ---------------------------------------------------------------------------


def test_an_academic_run_records_that_plip_did_not_profile(academic_station) -> None:
    station_id, tmp_path = academic_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(protonation=False))
    station_root = tmp_path / "workspaces" / station_id

    _run(config_path, station_root, enable_plip=True, real_admet=False)
    run_id, manifest = _latest_manifest(station_root)

    assert manifest["workflow"]["plip_profiled"] is False

    from docking_pro.export.methods_export import build_methods_paragraph

    text = build_methods_paragraph(None, run_id=run_id)
    assert PLIP_CLAIM not in text
    assert PLIP_DID_NOT_RUN in text


def test_a_pro_run_records_that_plip_profiled(pro_station) -> None:
    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(protonation=False))
    station_root = tmp_path / "workspaces" / station_id

    _run(config_path, station_root, enable_plip=True, real_admet=False)
    run_id, manifest = _latest_manifest(station_root)

    assert manifest["workflow"]["plip_profiled"] is True

    from docking_pro.export.methods_export import build_methods_paragraph

    assert PLIP_CLAIM in build_methods_paragraph(None, run_id=run_id)


# ---------------------------------------------------------------------------
# admet_profile.csv, end to end through the real orchestrator
# ---------------------------------------------------------------------------


def test_a_real_run_writes_parent_basis_descriptors(pro_station) -> None:
    """The whole defect, end to end: aspirin docks as its anion and the exported
    row reports the parent's numbers, with both molecules named."""
    pytest.importorskip("dimorphite_dl")
    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(protonation=True, ligand_smiles=ASPIRIN))
    station_root = tmp_path / "workspaces" / station_id

    _run(config_path, station_root, enable_plip=False, real_admet=True)

    admet = pd.read_csv(station_root / "results" / "admet_profile.csv")
    assert not admet.empty
    row = admet.iloc[0].to_dict()

    assert row["Docked_SMILES"] == ASPIRIN_ANION, "the run should dock the pH-7.4 anion"
    assert row["SMILES"] == ASPIRIN
    assert row["Descriptor_Basis"] == "parent compound as supplied"
    assert row["LogP"] == pytest.approx(1.31)
    assert int(row["HBD"]) == 1
    assert row["MW"] == pytest.approx(180.16)
    assert row["QED"] == pytest.approx(0.5501, abs=1e-4)
    assert row["SA_Score"] == pytest.approx(1.58, abs=1e-2)


def test_a_second_run_reuses_the_cached_row_instead_of_recomputing(pro_station) -> None:
    """Keying the cache on ``SMILES`` after the basis moved would have made every
    run recompute every ligand, because the parent never equals the docked ion."""
    pytest.importorskip("dimorphite_dl")
    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(protonation=True, ligand_smiles=ASPIRIN))
    station_root = tmp_path / "workspaces" / station_id

    _run(config_path, station_root, enable_plip=False, real_admet=True)

    with patch(
        "docking_pro.pipeline.orchestrator.compute_admet_profile",
        return_value=pd.DataFrame(),
    ) as recompute:
        _run(config_path, station_root, enable_plip=False, real_admet=False)
    assert not recompute.called, "the cached parent-basis row should have been reused"


def test_an_api_style_plip_request_is_not_lost_when_the_snapshot_never_held_it(
    academic_station,
) -> None:
    """``run_pipeline(enable_plip=True)`` writes nothing into
    ``config_snapshot.yaml``, so reading the request from ``run_enable_plip``
    alone could not tell "the tier refused it" from "nobody asked" -- and the
    clause went silent on exactly the run that needed telling."""
    import yaml

    station_id, tmp_path = academic_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(protonation=False))
    station_root = tmp_path / "workspaces" / station_id

    _run(config_path, station_root, enable_plip=True, real_admet=False)
    run_id, manifest = _latest_manifest(station_root)

    run_dir = station_root / "runs" / run_id
    snapshot = yaml.safe_load((run_dir / "config_snapshot.yaml").read_text(encoding="utf-8"))
    assert not (snapshot.get("workflow") or {}).get("run_enable_plip"), (
        "fixture assumption: the request reached the run as an argument, not as config"
    )
    assert manifest["workflow"]["plip_requested"] is True
    assert manifest["workflow"]["plip_profiled"] is False

    from docking_pro.export.methods_export import build_methods_paragraph

    text = build_methods_paragraph(None, run_id=run_id)
    assert PLIP_CLAIM not in text
    assert PLIP_DID_NOT_RUN in text


def test_a_mixed_admet_file_reaches_the_run_caveats(pro_station) -> None:
    """A lab that already has results gets told, on every export surface.

    Seeds a pre-change row for a compound this run does not re-dock, so it
    cannot be refreshed, then checks the caveat is in the manifest and comes
    back out of ``build_run_caveats`` -- which the PDF, CSV, Excel and methods
    text all read.
    """
    from docking_pro.export.report_export import build_run_caveats

    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(protonation=False))
    station_root = tmp_path / "workspaces" / station_id

    results = station_root / "results"
    results.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [{"Name": "warfarin", "SMILES": ASPIRIN_ANION, "MW": 179.15, "LogP": -0.025}]
    ).to_csv(results / "admet_profile.csv", index=False)

    _run(config_path, station_root, enable_plip=False, real_admet=True)
    run_id, manifest = _latest_manifest(station_root)

    merged = pd.read_csv(results / "admet_profile.csv")
    assert set(merged["Name"].astype(str)) == {"warfarin", "lig_a"}

    caveat = [
        w for w in (manifest.get("warnings") or []) if "admet_profile.csv" in str(w)
    ]
    assert caveat, f"no mixed-basis caveat in {manifest.get('warnings')}"
    assert "1 of 2 row(s)" in caveat[0]
    assert "are not recomputed by this run" in caveat[0]

    from_exports = [
        w for w in build_run_caveats(run_id)["warnings"] if "admet_profile.csv" in str(w)
    ]
    assert from_exports == caveat


def test_a_clean_run_records_no_mixed_basis_caveat(pro_station) -> None:
    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(protonation=False))
    station_root = tmp_path / "workspaces" / station_id

    _run(config_path, station_root, enable_plip=False, real_admet=True)
    _, manifest = _latest_manifest(station_root)

    assert not [
        w for w in (manifest.get("warnings") or []) if "admet_profile.csv" in str(w)
    ]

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


#: What a PLIP call returns when it profiled something. ``run_plip_analysis``
#: returns ``dict | None``; ``None`` is what an install without the PLIP package
#: gets, which is every install that is not the Docker image.
#:
#: ``PLIP_Status: "ok"`` is part of the real success shape -- ``analysis.py``
#: sets it on every ``interaction_data`` it returns -- and it is spelled out
#: here because the orchestrator now reads it. Without it this fixture modelled
#: only half of the return and a run whose every pose FAILED was indistinguishable
#: from one that profiled (#156).
PLIP_RESULT = {"Ligand": "lig_a", "Interaction_Score": 3.0, "PLIP_Status": "ok"}

#: What that same call returns when PLIP is installed and the pose errors: the
#: worker catches it, writes this row, returns it and exits 0, so the
#: orchestrator sees a non-None dict for a pose with no contacts.
PLIP_FAILURE = {
    "Ligand": "lig_a",
    "PLIP_Status": "failed",
    "PLIP_Error": "boom",
    "Interaction_Score": 0.0,
}


def _run(
    config_path: Path,
    station_root: Path,
    *,
    enable_plip: bool,
    real_admet: bool,
    plip_result: object = PLIP_RESULT,
):
    """Run the real pipeline with the slow parts mocked.

    ``plip_result`` is what ``run_plip_analysis`` returns, and it has to be
    stated rather than left to ``MagicMock``'s default: an unconfigured patch
    returns a truthy mock, so every test here looked like a run in which PLIP
    had profiled successfully. That is why these tests passed while
    ``plip_profiled`` was recording the tier gate's answer instead of the
    outcome -- the two are indistinguishable when the mock always produces.
    """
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
        patch(
            "docking_pro.pipeline.orchestrator.run_plip_analysis",
            return_value=plip_result,
        ),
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


def test_a_pro_run_without_plip_installed_records_that_nothing_was_profiled(
    pro_station,
) -> None:
    """The defect: PLIP allowed by the tier, absent from the environment.

    ``run_plip_analysis`` returns None when ``plip`` is not importable, and that
    is the normal state of every install that is not the Docker image -- PLIP is
    deliberately absent from requirements.txt and pyproject.toml because it
    cannot be installed before openbabel-wheel without --no-build-isolation.
    Before this fix the manifest recorded ``plip_profiled: True`` from
    ``bool(enable_plip)`` and the methods paragraph asserted "Interaction
    profiling used PLIP." over a run that profiled nothing.
    """
    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(protonation=False))
    station_root = tmp_path / "workspaces" / station_id

    _run(config_path, station_root, enable_plip=True, real_admet=False, plip_result=None)
    run_id, manifest = _latest_manifest(station_root)

    assert manifest["workflow"]["plip_profiled"] is False
    # The request is still recorded, so the clause can tell this from "nobody asked".
    assert manifest["workflow"]["plip_requested"] is True

    from docking_pro.export.methods_export import build_methods_paragraph

    text = build_methods_paragraph(None, run_id=run_id)
    assert PLIP_CLAIM not in text
    assert PLIP_DID_NOT_RUN in text


def test_a_pro_run_whose_plip_poses_all_failed_records_that_nothing_was_profiled(
    pro_station,
) -> None:
    """#156: PLIP installed, every pose errored, and the run still claimed it.

    ``run_plip_analysis`` returns None only when the PLIP package is absent. With
    PLIP installed it returns ``_plip_subprocess_result``, which is
    ``json.loads`` of the worker's stdout; the worker catches the pose error,
    returns the failure dict (``PLIP_Status: "failed"``) and exits 0. The
    orchestrator counted ``is not None``, so every failed pose counted as a
    profile: ``plip_profiled`` was True, the ``not plip_produced`` disclosure
    never fired, and the methods paragraph asserted "Interaction profiling used
    PLIP." over a run in which no pose has a recorded contact.

    The warning this newly reaches is the ``installed=True, attempted>0`` branch
    of ``plip_unavailable_warning``, which already said "enabled and ran, but
    produced no result for any of the N pose(s) offered to it" -- correct for
    this case, and unreachable for it until now.
    """
    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(protonation=False))
    station_root = tmp_path / "workspaces" / station_id

    _run(
        config_path,
        station_root,
        enable_plip=True,
        real_admet=False,
        plip_result=PLIP_FAILURE,
    )
    run_id, manifest = _latest_manifest(station_root)

    assert manifest["workflow"]["plip_profiled"] is False, (
        "a failed profile is not a profile; counting it is the #156 defect"
    )
    assert manifest["workflow"]["plip_requested"] is True

    warnings = manifest.get("warnings") or []
    assert any("PLIP" in str(w) for w in warnings), warnings

    from docking_pro.export.methods_export import build_methods_paragraph

    text = build_methods_paragraph(None, run_id=run_id)
    assert PLIP_CLAIM not in text
    assert PLIP_DID_NOT_RUN in text


def test_a_pro_run_without_plip_reaches_the_run_caveats(pro_station) -> None:
    """A log line dies with the process; the lab reads the caveats.

    fpocket and P2Rank raise when missing and PoseBusters carries a reason
    string. PLIP alone degraded to a ``logger.warning`` and a None -- and it is
    the one the methods paragraph makes a claim about.
    """
    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(protonation=False))
    station_root = tmp_path / "workspaces" / station_id

    _run(config_path, station_root, enable_plip=True, real_admet=False, plip_result=None)
    run_id, manifest = _latest_manifest(station_root)

    warnings = manifest.get("warnings") or []
    assert any("PLIP" in str(w) for w in warnings), warnings

    # build_run_caveats returns a dict, and it is the one helper the PDF, CSV,
    # Excel and methods text all read, so reaching its ``warnings`` is what
    # "reaches the surfaces a lab reads" means.
    from docking_pro.export.report_export import build_run_caveats

    caveats = build_run_caveats(run_id)
    text = " ".join(str(w) for w in caveats["warnings"])
    assert "PLIP" in text
    assert "no pose in this report has recorded protein-ligand contacts" in text


def test_a_successful_plip_run_still_records_and_claims_it(pro_station) -> None:
    """The fix must not silence a run that genuinely profiled."""
    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(protonation=False))
    station_root = tmp_path / "workspaces" / station_id

    _run(
        config_path,
        station_root,
        enable_plip=True,
        real_admet=False,
        plip_result=PLIP_RESULT,
    )
    run_id, manifest = _latest_manifest(station_root)

    assert manifest["workflow"]["plip_profiled"] is True
    warnings = " ".join(str(w) for w in (manifest.get("warnings") or []))
    assert "not installed in this environment" not in warnings

    from docking_pro.export.methods_export import build_methods_paragraph

    assert PLIP_CLAIM in build_methods_paragraph(None, run_id=run_id)


# ---------------------------------------------------------------------------
# The disclosure text itself
# ---------------------------------------------------------------------------


def test_the_absence_warning_names_the_package_and_how_to_install_it() -> None:
    from docking_pro.pipeline.run_defaults import plip_unavailable_warning

    text = plip_unavailable_warning(installed=False, attempted=0)
    assert "not installed in this environment" in text
    assert "--no-build-isolation" in text
    assert "no pose in this report has recorded protein-ligand contacts" in text
    # A blank column must not read as a measured absence of contacts.
    assert "because nothing was measured, not because nothing was found" in text


def test_the_absence_warning_separates_no_poses_from_a_failed_profile() -> None:
    """Three different situations, three different things for a lab to do."""
    from docking_pro.pipeline.run_defaults import plip_unavailable_warning

    missing = plip_unavailable_warning(installed=False, attempted=0)
    no_poses = plip_unavailable_warning(installed=True, attempted=0)
    failed = plip_unavailable_warning(installed=True, attempted=4)

    assert "no docked pose was available to profile" in no_poses
    assert "not installed" not in no_poses
    assert "produced no result for any of the 4 pose(s)" in failed
    assert len({missing, no_poses, failed}) == 3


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

"""Tier downgrades have to be disclosed on the paths real callers actually use.

PR #114 put two tier gates in place and disclosed one of them, but both
disclosures sat behind a condition no shipped caller can satisfy:

* **PLIP.** ``_run_pipeline_locked`` warns only when ``enable_plip`` arrived
  ``True`` and the gate refused it. Every shipped caller resolves
  ``effective_enable_plip`` *before* calling ``run_pipeline``
  (``api.server._run_options_from_payload`` /
  ``_run_options_from_request_dict``, ``run_defaults.pipeline_options_from_workflow``
  for the batch queue, and the CLI in ``orchestrator.main``), so on an
  unlicensed tier the orchestrator sees ``False`` and finds nothing to
  disclose. An Academic API/SDK/CLI job with ``enable_plip=true`` therefore
  lost PLIP with no Run Caveat — the exact hole PR #114 set out to close, one
  frame further out.
* **Stereoisomers.** The expansion is gated on the policy record
  (``LigandPrepPolicy.stereoisomers`` = requested AND licensed) and the only
  thing that says a request was refused is ``stereo_note`` on that record,
  which the dry-run validator turns into an error and a real run turns into
  nothing. ``validate_pipeline_config`` runs on the dry-run branch only, so a
  real Academic run dropped the expansion silently.

Both are disclosed the way D7's H-bond downgrade is (PR #111): a run warning in
``manifest.json``, which ``build_run_caveats`` reads back into the Run Caveats
of every export surface.

The tests drive the shipped caller helpers rather than calling
``run_pipeline`` with hand-built arguments: a disclosure that only appears for
an argument list no caller produces is what was wrong in the first place.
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
from docking_pro.pipeline.prep_policy import (
    STEREOISOMER_ENUM_TIER_MESSAGE,
    TAUTOMER_ENUM_TIER_MESSAGE,
)
from docking_pro.workspace.manager import create_station, delete_station, save_station_config


def _run_config(**workflow_overrides) -> dict:
    """A plain run: no post-dock H-bond enforcement anywhere in it.

    That is the point for the PLIP cases — the implicit PLIP path is not
    involved, so the only thing that can ask for PLIP is the caller's own
    ``enable_plip``.
    """
    workflow = {
        "post_dock_enforce_hbond": False,
        "required_hbond_residues": [],
        "physiological_protonation": False,
        "pre_dock_filter_pains": False,
        "pre_dock_filter_sa": False,
        "results_policy": "additive",
    }
    workflow.update(workflow_overrides)
    return {
        "project_name": "Tier Disclosure Test",
        "workflow": workflow,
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
    """Academic licenses neither ``Feature.PLIP`` nor ``Feature.STEREOISOMER_ENUM``."""
    yield from _station_on_tier(tmp_path, monkeypatch, "academic", "DisclosureAcademic")


@pytest.fixture
def pro_station(tmp_path, monkeypatch):
    yield from _station_on_tier(tmp_path, monkeypatch, "pro", "DisclosurePro")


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
#: is ``dict | None``; ``None`` is what an install without the PLIP package
#: gets, which is every install that is not the Docker image. Same constant and
#: same reason as ``tests/test_orchestrator_run_records.py``. ``PLIP_Status`` is
#: what ``pipeline/analysis.py`` sets on a profile; ``plip_profiled`` now needs it.
PLIP_RESULT = {"Ligand": "lig_a", "Interaction_Score": 3.0, "PLIP_Status": "ok"}


def _run_with_kwargs(
    config_path: Path,
    station_root: Path,
    kwargs: dict,
    *,
    plip_result: object = PLIP_RESULT,
):
    """Run with docking stubbed; return the ``run_plip_analysis`` mock.

    ``kwargs`` is spread exactly the way ``api.server._execute_job`` and
    ``batch.queue_runner.run_batch_queue`` spread ``run_options.as_kwargs()``.

    ``plip_result`` is what ``run_plip_analysis`` returns, and it is stated
    rather than left to ``MagicMock``'s default. An unconfigured patch returns
    a truthy mock, so ``plip_profiled`` would read ``True`` here however the
    producer behaved -- which is the defect this file would otherwise assert
    its way past.
    """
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
        patch(
            "docking_pro.pipeline.orchestrator.run_plip_analysis",
            return_value=plip_result,
        ),
        patch("docking_pro.pipeline.orchestrator.compute_admet_profile", return_value=pd.DataFrame()),
        patch("docking_pro.pipeline.orchestrator.plot_binding_affinities"),
        patch("docking_pro.pipeline.orchestrator.generate_interaction_heatmap"),
    ]
    started = [item.start() for item in patches]
    try:
        run_pipeline(config_path=config_path, enable_flexible=False, **kwargs)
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


def _stereo_downgrade_lines(texts) -> list[str]:
    return [str(text) for text in texts if STEREOISOMER_ENUM_TIER_MESSAGE in str(text)]


def _tautomer_downgrade_lines(texts) -> list[str]:
    return [str(text) for text in texts if TAUTOMER_ENUM_TIER_MESSAGE in str(text)]


def _api_payload_kwargs(enable_plip: bool) -> dict:
    """What the REST ``/jobs`` route hands the worker (``server.py`` ~640)."""
    from docking_pro.api.server import DockJobRequestModel, _run_options_from_payload

    payload = DockJobRequestModel(
        ligands={"lig_a": "CCO"},
        receptor_name="TargetA",
        enable_plip=enable_plip,
        enable_flexible=False,
        report_current_only=True,
    )
    options = _run_options_from_payload(payload)
    kwargs = options.as_kwargs()
    kwargs.pop("enable_flexible", None)
    return kwargs


def _api_request_dict_kwargs(enable_plip: bool) -> dict:
    """What job recovery/resume hands the worker (``server.py`` ~656)."""
    from docking_pro.api.server import _run_options_from_request_dict

    options = _run_options_from_request_dict(
        {
            "ligands": {"lig_a": "CCO"},
            "receptor_name": "TargetA",
            "enable_plip": enable_plip,
            "enable_flexible": False,
            "report_current_only": True,
        }
    )
    kwargs = options.as_kwargs()
    kwargs.pop("enable_flexible", None)
    return kwargs


def _queue_runner_kwargs(enable_plip: bool) -> dict:
    """What the batch queue runner hands the pipeline (``queue_runner.py`` ~369)."""
    from docking_pro.pipeline.run_defaults import pipeline_options_from_workflow

    options = pipeline_options_from_workflow(
        {"post_dock_enforce_hbond": False, "required_hbond_residues": []},
        enable_plip=enable_plip,
        skip_pre_dock_filter=True,
    )
    kwargs = options.as_kwargs()
    kwargs.pop("enable_flexible", None)
    return kwargs


CALLERS = {
    "api_payload": _api_payload_kwargs,
    "api_request_dict": _api_request_dict_kwargs,
    "queue_runner": _queue_runner_kwargs,
}


@pytest.mark.parametrize("caller", sorted(CALLERS))
def test_academic_plip_request_is_disclosed_through_every_shipped_caller(
    academic_station, caller: str
) -> None:
    """On main each caller pre-resolves the gate, so the orchestrator saw False."""
    station_id, tmp_path = academic_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config())
    station_root = tmp_path / "workspaces" / station_id

    plip = _run_with_kwargs(config_path, station_root, CALLERS[caller](True))

    assert not plip.called, "PLIP ran on a tier that does not license Feature.PLIP"

    run_id, manifest = _latest_run(station_root)
    disclosures = _plip_downgrade_lines(manifest.get("warnings") or [])
    assert disclosures, (
        f"a {caller} job asked for PLIP, lost it to the tier gate and manifest.json "
        f"records no downgrade; warnings were {manifest.get('warnings') or []!r}"
    )
    assert len(disclosures) == 1, f"the downgrade is disclosed more than once: {disclosures!r}"
    caveats = build_run_caveats(run_id)
    assert _plip_downgrade_lines(caveats.get("warnings") or []), (
        "the downgrade does not reach the Run Caveats every export surface reads"
    )


@pytest.mark.parametrize("caller", sorted(CALLERS))
def test_academic_run_without_plip_says_nothing_about_it(academic_station, caller: str) -> None:
    """No request, no caveat: the disclosure must not fire on every Academic run."""
    station_id, tmp_path = academic_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config())
    station_root = tmp_path / "workspaces" / station_id

    plip = _run_with_kwargs(config_path, station_root, CALLERS[caller](False))

    assert not plip.called
    _run_id, manifest = _latest_run(station_root)
    assert not _plip_downgrade_lines(manifest.get("warnings") or [])


@pytest.mark.parametrize("caller", sorted(CALLERS))
def test_pro_plip_request_still_profiles_and_says_nothing(pro_station, caller: str) -> None:
    """The fix must not cost a licensed run its profile or add a false caveat."""
    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config())
    station_root = tmp_path / "workspaces" / station_id

    plip = _run_with_kwargs(config_path, station_root, CALLERS[caller](True))

    assert plip.called
    _run_id, manifest = _latest_run(station_root)
    # Not just that PLIP was invoked: that it produced a profile and the
    # manifest says so. ``plip.called`` is the gate's answer one frame on;
    # ``plip_profiled`` is the outcome, and it is the field the methods
    # paragraph makes its claim from.
    assert manifest["workflow"]["plip_profiled"] is True
    assert not _plip_downgrade_lines(manifest.get("warnings") or [])


def test_academic_stereoisomer_request_is_disclosed(academic_station) -> None:
    """A refused stereo request reaches the manifest, not just the policy record."""
    station_id, tmp_path = academic_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(stereo_enum=True, max_stereoisomers=4))
    station_root = tmp_path / "workspaces" / station_id

    _run_with_kwargs(config_path, station_root, {})

    run_id, manifest = _latest_run(station_root)
    policy = (manifest.get("ligand_prep") or {}).get("policy") or {}
    assert policy.get("stereoisomers") is False, "the expansion should have been dropped"
    assert policy.get("stereoisomers_requested") is True

    disclosures = _stereo_downgrade_lines(manifest.get("warnings") or [])
    assert disclosures, (
        "the run asked for stereoisomer enumeration, dropped it to the tier gate and "
        f"manifest.json records no downgrade; warnings were {manifest.get('warnings') or []!r}"
    )
    assert len(disclosures) == 1, f"the downgrade is disclosed more than once: {disclosures!r}"
    caveats = build_run_caveats(run_id)
    assert _stereo_downgrade_lines(caveats.get("warnings") or []), (
        "the downgrade does not reach the Run Caveats every export surface reads"
    )


def test_academic_run_without_stereo_request_says_nothing(academic_station) -> None:
    station_id, tmp_path = academic_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config())
    station_root = tmp_path / "workspaces" / station_id

    _run_with_kwargs(config_path, station_root, {})

    _run_id, manifest = _latest_run(station_root)
    assert not _stereo_downgrade_lines(manifest.get("warnings") or [])


def test_pro_stereoisomer_request_expands_and_says_nothing(pro_station) -> None:
    """Licensed: the expansion is recorded as having run and nothing is disclosed."""
    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(stereo_enum=True, max_stereoisomers=4))
    station_root = tmp_path / "workspaces" / station_id

    _run_with_kwargs(config_path, station_root, {})

    _run_id, manifest = _latest_run(station_root)
    policy = (manifest.get("ligand_prep") or {}).get("policy") or {}
    assert policy.get("stereoisomers") is True
    assert not _stereo_downgrade_lines(manifest.get("warnings") or [])


# --------------------------------------------------------------------------- audit #125


def test_academic_tautomer_request_is_disclosed(academic_station) -> None:
    """A refused tautomer request reaches Run Caveats, not just the policy record.

    Audit #125: the sibling of the stereoisomer hole above. The manifest already
    recorded ``tautomers_requested`` / ``tautomer_note`` and the methods paragraph
    read them, but the orchestrator never raised a run warning, so Run Caveats --
    the surface whose whole job is saying what did NOT run -- stayed silent about
    a Pro feature the run had quietly skipped.
    """
    station_id, tmp_path = academic_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(tautomer_enum=True, max_tautomers=3))
    station_root = tmp_path / "workspaces" / station_id

    _run_with_kwargs(config_path, station_root, {})

    run_id, manifest = _latest_run(station_root)
    policy = (manifest.get("ligand_prep") or {}).get("policy") or {}
    assert policy.get("tautomers") is False, "the expansion should have been dropped"
    assert policy.get("tautomers_requested") is True

    disclosures = _tautomer_downgrade_lines(manifest.get("warnings") or [])
    assert disclosures, (
        "the run asked for tautomer enumeration, dropped it to the tier gate and "
        f"manifest.json records no downgrade; warnings were {manifest.get('warnings') or []!r}"
    )
    assert len(disclosures) == 1, f"the downgrade is disclosed more than once: {disclosures!r}"
    caveats = build_run_caveats(run_id)
    assert _tautomer_downgrade_lines(caveats.get("warnings") or []), (
        "the downgrade does not reach the Run Caveats every export surface reads"
    )


def test_academic_run_without_tautomer_request_says_nothing(academic_station) -> None:
    """Control: no request, no caveat. Without this the fix could warn always."""
    station_id, tmp_path = academic_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config())
    station_root = tmp_path / "workspaces" / station_id

    _run_with_kwargs(config_path, station_root, {})

    _run_id, manifest = _latest_run(station_root)
    assert not _tautomer_downgrade_lines(manifest.get("warnings") or [])


def test_pro_tautomer_request_expands_and_says_nothing(pro_station) -> None:
    """Licensed: the expansion is recorded as having run and nothing is disclosed."""
    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(tautomer_enum=True, max_tautomers=3))
    station_root = tmp_path / "workspaces" / station_id

    _run_with_kwargs(config_path, station_root, {})

    _run_id, manifest = _latest_run(station_root)
    policy = (manifest.get("ligand_prep") or {}).get("policy") or {}
    assert policy.get("tautomers") is True
    assert not _tautomer_downgrade_lines(manifest.get("warnings") or [])

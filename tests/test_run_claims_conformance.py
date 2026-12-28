"""A claim about what a run did must come from what the run recorded.

Why this file exists
--------------------
Three of the four defects found by hand on 2026-12-27/28 were the same mistake:
a customer-facing sentence built from the *request* in the config rather than
from the *outcome* in the manifest.  D1 was the engine label, D7 was the
pharmacophore filter, and PR #112 was tautomer enumeration — all three in
``docking_pro.export.methods_export``, all three fixed by keying off the
manifest, and each fix carries a comment saying so in that file::

    key off what the run recorded, never off what it was asked for.

``_plip_clause`` was not part of any of those fixes and is the one clause in
the file that still reads a config key.  Nothing in the suite exercises it —
``tests/test_methods_export.py`` and ``tests/test_plip_enable_tier_gate.py``
between them cover the engine label, the H-bond filter, the tautomer record and
the tier gate's disclosure, and none of them covers the PLIP sentence.

So the check here is deliberately **artefact-internal**: it does not ask this
test to know what the tier policy is, it asks whether one run's own paperwork
contradicts itself.  A manifest whose ``warnings`` say in so many words that no
interaction profile was generated, beside a methods paragraph that says
interaction profiling used PLIP, is wrong whatever the policy — and this is the
paragraph the product exists to have pasted into a paper.

``test_the_used_features_block_reads_a_key_the_manifest_writer_writes`` is the
mirror image on the API side: a reader keyed to a manifest field that the
writer never writes.  It fails open in the other direction — a run that *did*
profile reports that it did not — which is why both directions are here rather
than only the one that overclaims.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
import yaml


@pytest.fixture()
def station(monkeypatch, tmp_path):
    """A workspace with one run directory, isolated from the repo."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "ClaimsConformance")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("ClaimsConformance")
    run_dir = tmp_path / "workspaces" / "ClaimsConformance" / "runs" / "run_claims"
    run_dir.mkdir(parents=True)
    yield run_dir
    get_project_root.cache_clear()
    clear_paths_cache()


def write_run(
    run_dir: Path,
    *,
    warnings: list[str],
    workflow_request: dict,
    workflow_record: dict | None = None,
    status: str = "completed",
) -> None:
    """A finished run: the manifest the pipeline writes, and its config snapshot.

    The two workflow arguments are deliberately separate, because the two files
    are:

    * ``workflow_request`` lands in ``config_snapshot.yaml``, which
      ``create_run_dir`` writes verbatim from the config the run was *given*.
      It is the request, and nothing corrects it afterwards.
    * ``workflow_record`` is merged into ``manifest.workflow``, which
      ``finalize_run_manifest`` writes from what the run actually did.

    A clause keyed to the first can claim what the second denies -- which is
    the defect this file exists to pin. A fixture that wrote one value into
    both files could not tell the two readings apart, and so could not fail.
    """
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": run_dir.name,
                "status": status,
                "inputs": {
                    "active_ligands": ["ligand_1"],
                    "active_receptors": ["TARGET_1"],
                    "docking_params": {"scoring_engine": "vina"},
                },
                "warnings": warnings,
                # What the orchestrator actually records about the run, as
                # finalize_run_manifest writes it.
                "workflow": {
                    "results_policy": "merge",
                    "post_dock_hbond_enforced": False,
                    "post_dock_hbond_skips": [],
                    **(workflow_record or {}),
                },
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump(
            {
                "receptors": {"TARGET_1": {"active": True}},
                "workflow": workflow_request,
            }
        ),
        encoding="utf-8",
    )


#: The sentence ``_plip_clause`` emits. Spelled out rather than imported
#: because the point of the check is the delivered text.
PLIP_CLAIM = "Interaction profiling used PLIP."


def test_the_methods_paragraph_does_not_contradict_the_runs_own_caveats(station) -> None:
    """A run that recorded "no interaction profile" must not claim PLIP.

    KNOWN RED on main at 168b905. ``_plip_clause`` reads
    ``workflow.run_enable_plip`` out of ``config_snapshot.yaml``, which is the
    config the run was *given* — ``create_run_dir`` writes the config verbatim,
    and the tier gate in ``_run_pipeline_locked`` resolves
    ``effective_enable_plip`` into a local that is never written back. So an
    Academic run that asked for PLIP produces a manifest carrying
    ``plip_tier_downgrade_warning()`` and a methods paragraph claiming the
    profiling happened, in the same run folder.
    """
    from docking_pro.export.methods_export import build_methods_paragraph
    from docking_pro.pipeline.run_defaults import plip_tier_downgrade_warning

    downgrade = plip_tier_downgrade_warning()
    write_run(
        station,
        warnings=[downgrade],
        workflow_request={"run_enable_plip": True},
        workflow_record={"plip_profiled": False},
    )
    text = build_methods_paragraph(run_id=station.name)

    assert "No interaction profile was generated" in downgrade, (
        "the fixture no longer states the fact this test is checking against"
    )
    assert PLIP_CLAIM not in text, (
        "the methods paragraph claims interaction profiling used PLIP for a run "
        "whose own manifest warning says no interaction profile was generated. "
        "The paragraph is built to be pasted into a manuscript.\n"
        f"warning recorded: {downgrade}\n"
        f"paragraph: {text.splitlines()[0]}"
    )


def test_a_run_that_did_profile_still_says_so(station) -> None:
    """The other direction: the clause must not be silenced, only made truthful.

    A fix that keys the clause off the run's record has to leave this green, so
    it is here beside the failing one. A run that asked for PLIP and recorded
    no downgrade is a run that profiled.
    """
    from docking_pro.export.methods_export import build_methods_paragraph

    write_run(
        station,
        warnings=[],
        workflow_request={"run_enable_plip": True},
        workflow_record={"plip_profiled": True},
    )
    text = build_methods_paragraph(run_id=station.name)

    assert PLIP_CLAIM in text


def test_a_run_that_never_asked_for_plip_claims_nothing(station) -> None:
    from docking_pro.export.methods_export import build_methods_paragraph

    write_run(
        station,
        warnings=[],
        workflow_request={"run_enable_plip": False},
        workflow_record={"plip_profiled": False},
    )
    text = build_methods_paragraph(run_id=station.name)

    assert PLIP_CLAIM not in text


def test_the_used_features_block_reads_a_key_the_manifest_writer_writes(tmp_path) -> None:
    """``used_features.plip_enabled`` must read a key some writer actually writes.

    FIXED here. It used to read::

        workflow = inputs.get("workflow") if isinstance(inputs.get("workflow"), dict) else {}
        "plip_enabled": bool(workflow.get("run_enable_plip", False)),

    ``build_run_manifest`` writes ``inputs`` with exactly three keys --
    ``active_ligands``, ``active_receptors``, ``docking_params`` -- and no
    ``workflow``, so the lookup always missed and the field reported ``false``
    for every run ever made, the Pro runs that did profile included. A field
    that is always false is worse than an absent one, because a reader takes it
    as evidence.

    The reader was the side fixed, not the writer. Reasons, since the choice is
    the point: ``inputs`` is what the run was *given* and the run record is what
    it *did*, and ``used_features`` answers "what did this run actually use" --
    so adding ``inputs.workflow`` would have made the field honest about the
    request while still wrong about the outcome, which is the defect #142 just
    removed from the methods paragraph. ``manifest.workflow`` already carries
    the run's own record, and after #142 carries ``plip_profiled``, the
    post-gate outcome. So there was an honest source already written, and
    nothing needed a new key.

    This test is the plumbing half and runs anywhere: the key the reader reads
    is the key the writer writes, at the level it writes it.
    ``test_used_features_reports_the_runs_own_plip_outcome`` is the value half.
    """
    from docking_pro.workflow.run_manager import finalize_run_manifest

    config = {
        "project_name": "Claims",
        "receptors": {"TARGET_1": {"active": True}},
        "ligands": {"ligand_1": {"smiles": "CCO"}},
        "docking_params": {"scoring_engine": "vina"},
        # The request, which is all the config can carry.
        "workflow": {"run_enable_plip": True},
    }
    run_dir = tmp_path / "runs" / "run_fixed"
    run_dir.mkdir(parents=True)
    finalize_run_manifest(
        run_dir,
        config,
        {},
        status="completed",
        started_at="2026-12-28T00:00:00+00:00",
        # What the orchestrator records after the tier gate, as a real run does.
        workflow_meta={"plip_profiled": False, "plip_requested": True},
    )
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))

    assert "plip_profiled" in (manifest.get("workflow") or {}), (
        "api/results_export_routes.py reads manifest['workflow']['plip_profiled'] "
        "for the Results page's 'features used' block, and finalize_run_manifest "
        f"wrote a run record without it (it wrote {sorted((manifest.get('workflow') or {}))}). "
        "A reader keyed to a field no writer writes reports the same answer for "
        "every run, which is how plip_enabled came to be false for all of them."
    )
    assert manifest["workflow"]["plip_profiled"] is False, (
        "the run record must carry the post-gate outcome, not the request: this "
        "run requested PLIP and did not get it"
    )
    assert "workflow" not in manifest["inputs"], (
        "inputs is what the run was given. If a writer starts putting the "
        "workflow request there, say so deliberately -- a reader keyed to the "
        "request reports what was asked for, not what happened, which is the "
        "defect this file exists to catch."
    )


# Guarded on what this route actually needs, which is FastAPI's test client and
# nothing else. Other API test files here skip on ``fcntl`` (Unix-only) and
# ``rdkit``, but ``/results/overview`` needs neither -- checked by building the
# router and calling the endpoint on a Windows host. Copying the broader guard
# would have skipped these three on the one machine where the fix was written.
_API_SKIP = pytest.mark.skipif(
    importlib.util.find_spec("fastapi") is None,
    reason="needs fastapi's TestClient",
)
_HEADERS = {"X-API-Key": "test-workspace-key"}


@pytest.fixture()
def api_client(monkeypatch, tmp_path):
    """The workspace API on an empty root, Pro tier so PLIP is not gated off."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from docking_pro.api.workspace_routes import create_workspace_router
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    app = FastAPI()
    app.include_router(create_workspace_router())
    yield TestClient(app)
    clear_paths_cache()


@_API_SKIP
@pytest.mark.parametrize(
    ("recorded", "expected"),
    [
        (True, True),
        (False, False),
        (None, None),
    ],
    ids=["profiled", "refused-or-not-run", "unrecorded"],
)
def test_used_features_reports_the_runs_own_plip_outcome(api_client, recorded, expected) -> None:
    """The value half: what the endpoint reports for each recorded outcome.

    ``None`` is the manifest that predates ``plip_profiled`` -- every run merged
    before #142. Neither ``true`` nor ``false`` is true of it, and a bool cannot
    say "unrecorded", so the field is null there. Reporting ``false`` for those
    runs is the original defect, not a safe default: it asserts that profiling
    did not happen for runs that may well have profiled.
    """
    from docking_pro.paths import active_station_context, rel

    created = api_client.post(
        "/stations", json={"name": "ClaimsAPI", "description": "t"}, headers=_HEADERS
    )
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]

    # A run that asked for PLIP in its config, so a reader keyed to the request
    # would say True in all three cases and this test would catch it.
    record: dict = {"results_policy": "keep_all", "plip_requested": True}
    if recorded is not None:
        record["plip_profiled"] = recorded
    manifest = {
        "run_id": "r_plip",
        "status": "completed",
        "inputs": {
            "active_ligands": ["ligand_1"],
            "active_receptors": ["TARGET_1"],
            "docking_params": {"scoring_engine": "vina"},
        },
        "workflow": record,
    }
    with active_station_context(station_id):
        path = rel("runs", "r_plip", "manifest.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(manifest), encoding="utf-8")

    res = api_client.get(
        f"/stations/{station_id}/results/overview",
        headers=_HEADERS,
        params={"view_scope": "selected", "selected_run_id": "r_plip"},
    )
    assert res.status_code == 200, res.text
    used = res.json()["used_features"]

    assert used["plip_enabled"] is expected, (
        f"the run recorded plip_profiled={recorded!r} and its config asked for "
        f"PLIP, so used_features.plip_enabled must be {expected!r}, not "
        f"{used['plip_enabled']!r}"
    )

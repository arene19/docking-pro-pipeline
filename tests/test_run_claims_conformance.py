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
    """``used_features.plip_enabled`` is read from a manifest key nobody writes.

    KNOWN RED on main at 168b905.
    ``api/results_export_routes.py`` builds the Results page's "features used"
    block with::

        workflow = inputs.get("workflow") if isinstance(inputs.get("workflow"), dict) else {}
        "plip_enabled": bool(workflow.get("run_enable_plip", False)),

    ``build_run_manifest`` writes ``inputs`` with exactly three keys —
    ``active_ligands``, ``active_receptors``, ``docking_params`` — and no
    ``workflow``. The lookup therefore always misses and the block reports
    ``plip_enabled: false`` for every run ever made, including the Pro runs
    that did profile. This is the same two-lists-drifting shape as the column
    surface defects, with the drift between a writer and a reader of the
    manifest rather than between two column lists.
    """
    from docking_pro.workflow.run_manager import build_run_manifest

    config = {
        "project_name": "Claims",
        "receptors": {"TARGET_1": {"active": True}},
        "ligands": {"ligand_1": {"smiles": "CCO"}},
        "docking_params": {"scoring_engine": "vina"},
        "workflow": {"run_enable_plip": True},
    }
    manifest = build_run_manifest(tmp_path, config, {})

    assert "workflow" in manifest["inputs"], (
        "api/results_export_routes.py reads inputs.workflow.run_enable_plip for the "
        "Results page's 'features used' block, and build_run_manifest writes no "
        f"'workflow' key under inputs (it writes {sorted(manifest['inputs'])}), so "
        "plip_enabled is False for every run, profiled or not"
    )

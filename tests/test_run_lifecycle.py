"""Run-lifecycle fixes: review PR 15 (06#1-06#5, 11#12).

Each test names the finding it covers. The shared station fixture mirrors
``tests/test_orchestrator_post_dock_hbond.py``, which is the only harness that
drives the orchestrator's per-target loop end to end.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from docking_pro.paths import clear_paths_cache, rel, set_active_station
from docking_pro.pipeline import orchestrator as orch
from docking_pro.pipeline.cancel import PipelineCancelledError
from docking_pro.pipeline.protein_prep import ReceptorPrepResult
from docking_pro.workflow import run_manager
from docking_pro.workflow.run_manager import (
    begin_run_tracking,
    create_run_folder,
    mark_run_cancelled,
    write_run_manifest,
)
from docking_pro.workspace.manager import create_station, delete_station


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    from docking_pro.paths import get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("RunLifecycle")
    set_active_station(station_id)
    yield station_id, tmp_path
    set_active_station(None)
    delete_station(station_id)


def _seed_run_station(station_id: str, tmp_path: Path, *, receptors: str) -> Path:
    """Write a config plus the receptor/ligand artifacts a run needs on disk."""
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(
        template.read_text(encoding="utf-8"), encoding="utf-8"
    )
    fixture_pdb = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    root = tmp_path / "workspaces" / station_id
    raw = root / "proteins" / "raw" / "6WV3.pdb"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_text(fixture_pdb.read_text(encoding="utf-8"), encoding="utf-8")

    pdbqt_dir = root / "pdbqt_receptors"
    pdbqt_dir.mkdir(parents=True, exist_ok=True)
    (pdbqt_dir / "TargetA_A_protonated.pdbqt").write_text("REMARK fixture\n", encoding="utf-8")

    lig_dir = root / "pdbqt_ligands"
    lig_dir.mkdir(parents=True, exist_ok=True)
    (lig_dir / "lig_one.pdbqt").write_text("REMARK lig_one\n", encoding="utf-8")
    (root / "results" / "ligands").mkdir(parents=True, exist_ok=True)
    (root / "results" / "ligands" / "lig_one.sdf").write_text("", encoding="utf-8")

    config_path = root / "config.yaml"
    config_path.write_text(
        "project_name: RunLifecycle\n"
        "workflow:\n  physiological_protonation: false\n  pre_dock_filter_pains: false\n"
        "docking_params:\n  exhaustiveness: 8\n  num_modes: 9\n  num_conformers: 5\n"
        f"{receptors}"
        "ligands:\n  lig_one:\n    active: true\n    smiles: CCO\n",
        encoding="utf-8",
    )
    return config_path


_RECEPTOR_WITH_PDB_ID = "receptors:\n  TargetA:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"


def _latest_manifest() -> dict:
    latest = rel("runs", "_latest_run_id").read_text(encoding="utf-8").strip()
    return json.loads(rel("runs", latest, "manifest.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 06#1 — a cancel inside the target loop must end the run as cancelled
# ---------------------------------------------------------------------------


def test_cancel_during_docking_ends_the_run_as_cancelled(station) -> None:
    """06#1: the per-target `except Exception` swallowed PipelineCancelledError.

    The run then carried on to RMSD, report and archive and finalized as
    failed/completed_with_errors, and the cancelled path was never reached.
    """
    station_id, tmp_path = station
    config_path = _seed_run_station(station_id, tmp_path, receptors=_RECEPTOR_WITH_PDB_ID)

    with patch(
        "docking_pro.pipeline.orchestrator.resolve_docking_box",
        side_effect=PipelineCancelledError("cancelled by user"),
    ):
        with pytest.raises(PipelineCancelledError):
            orch.run_pipeline(config_path=config_path, enable_flexible=False)

    assert _latest_manifest()["status"] == "cancelled"


def test_a_real_target_failure_is_still_skipped(station) -> None:
    """The narrower handler must not turn ordinary target failures into run failures."""
    station_id, tmp_path = station
    config_path = _seed_run_station(station_id, tmp_path, receptors=_RECEPTOR_WITH_PDB_ID)

    with patch(
        "docking_pro.pipeline.orchestrator.resolve_docking_box",
        side_effect=RuntimeError("grid went wrong"),
    ):
        results = orch.run_pipeline(config_path=config_path, enable_flexible=False)

    assert results == {}
    assert _latest_manifest()["status"] in {"failed", "completed_with_errors"}


# ---------------------------------------------------------------------------
# 06#2 — the startup sweep must not fail a run that is executing
# ---------------------------------------------------------------------------


def test_startup_sweep_spares_the_live_lock_owner(station, monkeypatch) -> None:
    """06#2: starting a second run failed run A's live manifest once it passed 15 min."""
    import os

    station_id, _tmp = station
    config = {"project_name": "RunLifecycle", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("RunLifecycle", config)
    begin_run_tracking(run_dir, config)

    manifest_path = run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["started_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    write_run_manifest(run_dir, manifest)

    # A live lock: this process's own pid, so is_lock_active() is true.
    lock_path = rel("runs", ".active_pipeline.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(
        json.dumps({"pid": os.getpid(), "run_id": run_dir.name, "station_id": station_id}),
        encoding="utf-8",
    )

    try:
        recovered = orch._sweep_startup_stale_runs(stale_after_seconds=60)
    finally:
        lock_path.unlink(missing_ok=True)

    assert run_dir.name not in recovered
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["status"] == "in_progress"


def test_startup_sweep_still_recovers_an_orphan_with_no_lock(station) -> None:
    """The sweep must keep repairing genuinely abandoned runs."""
    config = {"project_name": "RunLifecycle", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("RunLifecycle", config)
    begin_run_tracking(run_dir, config)
    manifest_path = run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["started_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    write_run_manifest(run_dir, manifest)

    recovered = orch._sweep_startup_stale_runs(stale_after_seconds=60)

    assert run_dir.name in recovered
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["status"] == "failed"


# ---------------------------------------------------------------------------
# 06#3 — redocking RMSD validation
# ---------------------------------------------------------------------------


def test_rmsd_validation_reads_the_target_it_is_looping_over(station) -> None:
    """06#3: the RMSD call used an undefined `receptor_info`, so it always raised NameError.

    The broad handler logged it and left rmsd_results empty, so no run ever
    reported an RMSD. Here the native-ligand keys must reach
    calculate_docking_rmsd instead.
    """
    station_id, tmp_path = station
    receptors = (
        "receptors:\n  TargetA:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
        "    native_ligand_resname: LIG\n"
        "    native_ligand_chain: B\n"
        "    native_ligand_resnum: 501\n"
    )
    config_path = _seed_run_station(station_id, tmp_path, receptors=receptors)
    root = tmp_path / "workspaces" / station_id
    pose = root / "results" / "docked_poses" / "TargetA" / "lig_one_ref_docked.pdbqt"
    pose.parent.mkdir(parents=True, exist_ok=True)
    pose.write_text("REMARK pose\n", encoding="utf-8")
    screening = pd.DataFrame(
        [{"ligand_name": "lig_one_ref", "best_affinity": -8.0, "docked_pdbqt": str(pose)}]
    )

    calls: list[dict] = []

    def fake_rmsd(*args, **kwargs):
        calls.append(kwargs)
        return 1.25

    with patch(
        "docking_pro.pipeline.orchestrator.virtual_screening", return_value=screening.copy()
    ), patch(
        "docking_pro.pipeline.orchestrator.resolve_docking_box",
        return_value={"center": [11.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0]},
    ), patch(
        "docking_pro.pipeline.orchestrator._prepare_receptor_conformer",
        return_value=(
            root / "pdbqt_receptors" / "TargetA_A_protonated.pdbqt",
            root / "proteins" / "raw" / "6WV3.pdb",
            root / "proteins" / "raw" / "6WV3.pdb",
            ReceptorPrepResult(
                pdbqt_path=str(root / "pdbqt_receptors" / "TargetA_A_protonated.pdbqt"),
                tool="openbabel",
            ),
        ),
    ), patch(
        "docking_pro.pipeline.orchestrator.calculate_docking_rmsd", side_effect=fake_rmsd
    ), patch(
        "docking_pro.pipeline.orchestrator.compute_admet_profile", return_value=pd.DataFrame()
    ), patch(
        "docking_pro.pipeline.orchestrator.plot_binding_affinities"
    ), patch(
        "docking_pro.pipeline.orchestrator.generate_interaction_heatmap"
    ):
        orch.run_pipeline(config_path=config_path, enable_flexible=False)

    assert calls, "calculate_docking_rmsd was never reached"
    assert calls[0]["native_chain"] == "B"
    assert calls[0]["native_resnum"] == 501


def test_product_path_passes_a_bond_order_template(station) -> None:
    """The product path passed no ``ref_smiles``, so it could not use the template branch.

    ``calculate_docking_rmsd`` takes a reference SMILES to assign bond orders
    onto both the crystal residue and the docked pose. The validation path
    passed one; this path did not, so it fell back to perceiving bond orders
    from coordinates -- which fails outright on some crystal ligands. 1GPK
    reported no RMSD at all here while the validation path measured 0.314 A.

    Both directions are asserted: a resolved template must reach the call, and
    an unresolvable one must still leave the call happening with None, so this
    cannot pass by always handing back a SMILES.
    """
    station_id, tmp_path = station
    receptors = (
        "receptors:\n  TargetA:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
        "    native_ligand_resname: LIG\n"
        "    native_ligand_chain: B\n"
        "    native_ligand_resnum: 501\n"
    )
    config_path = _seed_run_station(station_id, tmp_path, receptors=receptors)
    root = tmp_path / "workspaces" / station_id
    pose = root / "results" / "docked_poses" / "TargetA" / "lig_one_ref_docked.pdbqt"
    pose.parent.mkdir(parents=True, exist_ok=True)
    pose.write_text("REMARK pose\n", encoding="utf-8")
    screening = pd.DataFrame(
        [{"ligand_name": "lig_one_ref", "best_affinity": -8.0, "docked_pdbqt": str(pose)}]
    )

    def run_once(chemistry):
        calls: list[dict] = []
        asked: list[tuple] = []

        def fake_rmsd(*args, **kwargs):
            calls.append(kwargs)
            return 1.25

        def fake_chemistry(pdb_path, resname, chain, resnum, **kwargs):
            asked.append((resname, chain, resnum))
            return chemistry

        with patch(
            "docking_pro.pipeline.orchestrator.virtual_screening",
            return_value=screening.copy(),
        ), patch(
            "docking_pro.pipeline.orchestrator.resolve_docking_box",
            return_value={"center": [11.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0]},
        ), patch(
            "docking_pro.pipeline.orchestrator._prepare_receptor_conformer",
            return_value=(
                root / "pdbqt_receptors" / "TargetA_A_protonated.pdbqt",
                root / "proteins" / "raw" / "6WV3.pdb",
                root / "proteins" / "raw" / "6WV3.pdb",
                ReceptorPrepResult(
                    pdbqt_path=str(root / "pdbqt_receptors" / "TargetA_A_protonated.pdbqt"),
                    tool="openbabel",
                ),
            ),
        ), patch(
            "docking_pro.pipeline.orchestrator.calculate_docking_rmsd", side_effect=fake_rmsd
        ), patch(
            "docking_pro.validation.receptor_validation.resolve_native_ligand_chemistry",
            side_effect=fake_chemistry,
        ), patch(
            "docking_pro.pipeline.orchestrator.compute_admet_profile",
            return_value=pd.DataFrame(),
        ), patch(
            "docking_pro.pipeline.orchestrator.plot_binding_affinities"
        ), patch(
            "docking_pro.pipeline.orchestrator.generate_interaction_heatmap"
        ):
            orch.run_pipeline(config_path=config_path, enable_flexible=False)
        return calls, asked

    calls, asked = run_once(("CCO", "ccd"))
    assert calls, "calculate_docking_rmsd was never reached"
    assert "ref_smiles" in calls[0], (
        "the product path passed no ref_smiles at all, so the template branch "
        "of calculate_docking_rmsd can never run from a real docking run"
    )
    assert calls[0]["ref_smiles"] == "CCO"
    assert asked == [("LIG", "B", 501)], (
        f"the native residue was not the one looked up: {asked}"
    )

    calls, asked = run_once((None, "ccd_mismatch"))
    assert calls, "an unresolvable template must not stop the RMSD call"
    assert calls[0]["ref_smiles"] is None
    assert calls[0]["native_chain"] == "B"


def test_orchestrator_has_no_undefined_receptor_info() -> None:
    """Guard against the name coming back: `receptor_info` is not a module name."""
    source = Path(orch.__file__).read_text(encoding="utf-8")
    assert "receptor_info" not in source


# ---------------------------------------------------------------------------
# 06#4 — an uploaded receptor has no pdb_id
# ---------------------------------------------------------------------------


def test_dry_run_accepts_an_uploaded_receptor_without_a_pdb_id(station) -> None:
    """06#4: dry-run rejected "missing pdb_id", so validated runs refused uploads."""
    from docking_pro.pipeline.dry_run import validate_pipeline_config

    station_id, tmp_path = station
    uploaded = tmp_path / "workspaces" / station_id / "proteins" / "custom" / "TargetA.pdb"
    uploaded.parent.mkdir(parents=True, exist_ok=True)
    fixture = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    uploaded.write_text(fixture.read_text(encoding="utf-8"), encoding="utf-8")

    config = {
        "project_name": "RunLifecycle",
        "ligands": {"lig_one": {"smiles": "CCO", "active": True}},
        "receptors": {
            "TargetA": {
                "active": True,
                "source": "upload",
                "custom_pdb_path": str(uploaded),
                "chain": "A",
                "force_center": [11.0, 10.0, 10.0],
                "force_size": [20.0, 20.0, 20.0],
            }
        },
        "docking_params": {"scoring_engine": "vina", "random_seed": 1},
        "workflow": {},
    }

    result = validate_pipeline_config(config, download_missing_pdb=False)

    assert not [e for e in result.errors if "pdb_id" in e], result.errors


def test_dry_run_still_rejects_a_receptor_with_neither(station) -> None:
    from docking_pro.pipeline.dry_run import validate_pipeline_config

    config = {
        "project_name": "RunLifecycle",
        "ligands": {"lig_one": {"smiles": "CCO", "active": True}},
        "receptors": {"TargetA": {"active": True, "chain": "A"}},
        "docking_params": {},
        "workflow": {},
    }

    result = validate_pipeline_config(config, download_missing_pdb=False)

    assert any("pdb_id" in e for e in result.errors)


def test_a_receptor_without_a_pdb_id_does_not_fail_the_other_targets(station) -> None:
    """06#4: `target_info["pdb_id"]` raised KeyError outside the per-target try.

    The outer handler then failed the whole run, including targets that were
    perfectly fine.
    """
    station_id, tmp_path = station
    receptors = (
        "receptors:\n"
        "  NoPdbId:\n    active: true\n    chain: A\n"
        "  TargetA:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
    )
    config_path = _seed_run_station(station_id, tmp_path, receptors=receptors)
    root = tmp_path / "workspaces" / station_id
    screening = pd.DataFrame(
        [{"ligand_name": "lig_one", "best_affinity": -8.0, "docked_pdbqt": "/fake/x.pdbqt"}]
    )

    with patch(
        "docking_pro.pipeline.orchestrator.virtual_screening", return_value=screening.copy()
    ), patch(
        "docking_pro.pipeline.orchestrator.resolve_docking_box",
        return_value={"center": [11.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0]},
    ), patch(
        "docking_pro.pipeline.orchestrator._prepare_receptor_conformer",
        return_value=(
            root / "pdbqt_receptors" / "TargetA_A_protonated.pdbqt",
            root / "proteins" / "raw" / "6WV3.pdb",
            root / "proteins" / "raw" / "6WV3.pdb",
            ReceptorPrepResult(
                pdbqt_path=str(root / "pdbqt_receptors" / "TargetA_A_protonated.pdbqt"),
                tool="openbabel",
            ),
        ),
    ), patch(
        "docking_pro.pipeline.orchestrator.compute_admet_profile", return_value=pd.DataFrame()
    ), patch(
        "docking_pro.pipeline.orchestrator.plot_binding_affinities"
    ), patch(
        "docking_pro.pipeline.orchestrator.generate_interaction_heatmap"
    ):
        results = orch.run_pipeline(config_path=config_path, enable_flexible=False)

    assert "TargetA" in results
    assert "NoPdbId" not in results


# ---------------------------------------------------------------------------
# 06#5 — one bad covalent ligand must not abort the target
# ---------------------------------------------------------------------------


def test_one_failed_covalent_conjugate_does_not_abort_the_target(station) -> None:
    """06#5: the per-ligand prep had no try, so one failure skipped the whole target."""
    station_id, tmp_path = station
    receptors = (
        "receptors:\n  TargetA:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
        "    covalent_residue: CYS91\n"
    )
    config_path = _seed_run_station(station_id, tmp_path, receptors=receptors)
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace(
            "docking_params:\n", "docking_params:\n  docking_mode: covalent\n"
        ),
        encoding="utf-8",
    )
    root = tmp_path / "workspaces" / station_id
    for name in ("lig_bad", "lig_good"):
        (root / "pdbqt_ligands" / f"{name}.pdbqt").write_text("REMARK\n", encoding="utf-8")
        (root / "results" / "ligands" / f"{name}.sdf").write_text("", encoding="utf-8")
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace(
            "ligands:\n  lig_one:\n    active: true\n    smiles: CCO\n",
            "ligands:\n"
            "  lig_bad:\n    active: true\n    smiles: CCO\n"
            "  lig_good:\n    active: true\n    smiles: CCO\n",
        ),
        encoding="utf-8",
    )

    screening = pd.DataFrame(
        [{"ligand_name": "lig_good", "best_affinity": -8.0, "docked_pdbqt": "/fake/g.pdbqt"}]
    )
    prepared: list[str] = []

    def fake_prep(ligand_name, *args, **kwargs):
        if ligand_name == "lig_bad":
            raise ValueError("3D embedding failed for lig_bad")
        prepared.append(ligand_name)
        return root / "pdbqt_ligands" / f"{ligand_name}.pdbqt"

    with patch(
        "docking_pro.pipeline.orchestrator.prepare_covalent_ligand_for_target",
        side_effect=fake_prep,
    ), patch(
        "docking_pro.pipeline.orchestrator.virtual_screening", return_value=screening.copy()
    ) as mock_vs, patch(
        "docking_pro.pipeline.orchestrator.resolve_docking_box",
        return_value={"center": [11.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0]},
    ), patch(
        "docking_pro.pipeline.orchestrator._prepare_receptor_conformer",
        return_value=(
            root / "pdbqt_receptors" / "TargetA_A_protonated.pdbqt",
            root / "proteins" / "raw" / "6WV3.pdb",
            root / "proteins" / "raw" / "6WV3.pdb",
            ReceptorPrepResult(
                pdbqt_path=str(root / "pdbqt_receptors" / "TargetA_A_protonated.pdbqt"),
                tool="openbabel",
            ),
        ),
    ), patch(
        "docking_pro.pipeline.orchestrator.compute_admet_profile", return_value=pd.DataFrame()
    ), patch(
        "docking_pro.pipeline.orchestrator.plot_binding_affinities"
    ), patch(
        "docking_pro.pipeline.orchestrator.generate_interaction_heatmap"
    ):
        results = orch.run_pipeline(config_path=config_path, enable_flexible=False)

    assert mock_vs.called, "docking never ran: the bad ligand aborted the target"
    assert "lig_bad" not in (mock_vs.call_args.kwargs.get("conjugate_paths") or {})
    assert "TargetA" in results
    warnings = _latest_manifest().get("warnings") or []
    assert any("lig_bad" in str(w) for w in warnings), warnings


# ---------------------------------------------------------------------------
# 11#12 — shutdown must not finalize other processes' runs
# ---------------------------------------------------------------------------


def test_shutdown_sweep_spares_a_run_another_process_is_executing(station, monkeypatch) -> None:
    """11#12: shutdown passed keep_live_lock_owner=False, so a live dock was failed."""
    station_id, _tmp = station
    config = {"project_name": "RunLifecycle", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("RunLifecycle", config)
    begin_run_tracking(run_dir, config)

    monkeypatch.setattr(run_manager, "_keep_run_id_from_active_lock", lambda: run_dir.name)
    monkeypatch.setattr(
        "docking_pro.workspace.manager.list_stations", lambda *a, **k: [station_id]
    )

    recovered = run_manager.sweep_interrupted_runs_all_stations(
        "API shutdown", keep_live_lock_owner=False
    )

    assert f"{station_id}:{run_dir.name}" not in recovered
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "in_progress"


def test_the_sweep_does_not_delete_vina_maps(station) -> None:
    """11#12: every swept run called cleanup_temp_vina_maps, wiping a live run's maps."""
    config = {"project_name": "RunLifecycle", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("RunLifecycle", config)
    begin_run_tracking(run_dir, config)
    manifest_path = run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["started_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    write_run_manifest(run_dir, manifest)

    maps = rel("results", "vina_maps")
    maps.mkdir(parents=True, exist_ok=True)
    in_use = maps / "TargetA.W.map"
    in_use.write_text("map data", encoding="utf-8")

    run_manager.sweep_stale_in_progress_runs(stale_after_seconds=60)

    assert in_use.is_file(), "a sweep deleted maps a live Vina batch may be reading"
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["status"] == "failed"


def test_a_finished_run_is_not_rewritten_as_cancelled(station) -> None:
    """11#12 (also here): a late cancel rewrote a completed manifest and fired a webhook."""
    config = {"project_name": "RunLifecycle", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("RunLifecycle", config)
    begin_run_tracking(run_dir, config)
    manifest_path = run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["status"] = "completed"
    manifest["completed_at"] = datetime.now(timezone.utc).isoformat()
    write_run_manifest(run_dir, manifest)

    with patch("docking_pro.integrations.webhooks.maybe_notify_run_webhook") as hook:
        mark_run_cancelled(run_dir, "Cancelled by user")

    assert json.loads(manifest_path.read_text(encoding="utf-8"))["status"] == "completed"
    assert not hook.called


def test_a_running_run_is_still_cancellable(station) -> None:
    config = {"project_name": "RunLifecycle", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("RunLifecycle", config)
    begin_run_tracking(run_dir, config)

    mark_run_cancelled(run_dir, "Cancelled by user")

    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "cancelled"
    assert manifest["error"] == "Cancelled by user"


# ---------------------------------------------------------------------------
# 11#12 — a live run is spared even when the lock cannot vouch for it
# ---------------------------------------------------------------------------


def test_sweep_spares_a_run_owned_by_another_live_process(station) -> None:
    """11#12: "only sweep runs whose owning PID is gone".

    The live-lock check alone misses a run whose lock file is gone, or was
    acquired for a different pid (the UI parent acquires it for its worker).
    Uses a real child process, so this is meaningful on every platform.
    """
    import subprocess
    import sys

    from docking_pro.pipeline.run_lock import _container_boot_token, _pid_start_time

    config = {"project_name": "RunLifecycle", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("RunLifecycle", config)
    begin_run_tracking(run_dir, config)
    manifest_path = run_dir / "manifest.json"
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["owner_process"]["pid"] > 0

    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["started_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        manifest["owner_process"] = {
            "pid": child.pid,
            "boot_token": _container_boot_token(),
            "pid_start_time": _pid_start_time(child.pid),
        }
        write_run_manifest(run_dir, manifest)

        # No lock at all: only the manifest can say the run is still executing.
        recovered = run_manager.sweep_stale_in_progress_runs(stale_after_seconds=60)

        assert run_dir.name not in recovered
        assert json.loads(manifest_path.read_text(encoding="utf-8"))["status"] == "in_progress"
    finally:
        child.kill()
        child.wait(timeout=10)

    # The owner-is-gone half is covered by
    # test_sweep_recovers_a_run_whose_process_is_gone: on Windows a killed
    # child still answers as alive while Popen holds its handle, so reusing
    # this child for that half would not test what it claims to.


def test_shutdown_still_finalizes_this_processs_own_runs(station) -> None:
    """The carve-out: a run owned by *this* process must stay sweepable.

    The API is alive while its graceful shutdown runs, so skipping every live
    owner would leave its own interrupted runs stuck at in_progress.
    """
    import os

    config = {"project_name": "RunLifecycle", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("RunLifecycle", config)
    begin_run_tracking(run_dir, config)
    manifest_path = run_dir / "manifest.json"
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["owner_process"]["pid"] == os.getpid()

    recovered = run_manager.sweep_stale_in_progress_runs(stale_after_seconds=0)

    assert run_dir.name in recovered
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["status"] == "failed"


def test_sweep_recovers_a_run_whose_process_is_gone(station) -> None:
    """A dead owner must still be recovered, or an orphan sticks as in_progress."""
    config = {"project_name": "RunLifecycle", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("RunLifecycle", config)
    begin_run_tracking(run_dir, config)

    manifest_path = run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["started_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    manifest["owner_process"] = {"pid": 999_999, "boot_token": "x", "pid_start_time": None}
    write_run_manifest(run_dir, manifest)

    recovered = run_manager.sweep_stale_in_progress_runs(stale_after_seconds=60)

    assert run_dir.name in recovered
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["status"] == "failed"


def test_the_dead_lock_owner_is_failed_even_if_its_pid_was_recycled(station) -> None:
    """The dead-lock-owner path must stay unconditional."""
    import os

    config = {"project_name": "RunLifecycle", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("RunLifecycle", config)
    begin_run_tracking(run_dir, config)

    # This process is alive, so the owner check would otherwise spare the run.
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["owner_process"]["pid"] == os.getpid()

    recovered = run_manager.sweep_stale_in_progress_runs(
        stale_after_seconds=10_000,
        dead_lock_pid=999_999,
        dead_lock_run_id=run_dir.name,
    )

    assert run_dir.name in recovered
    assert json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))["status"] == "failed"


def test_rmsd_runs_for_an_uploaded_receptor(station) -> None:
    """06#4 + 06#3: an uploaded target has no proteins/raw file, so RMSD was skipped."""
    station_id, tmp_path = station
    receptors = (
        "receptors:\n  TargetA:\n    active: true\n    chain: A\n"
        "    source: upload\n"
        "    custom_pdb_path: CUSTOM_PDB\n"
        "    native_ligand_resname: LIG\n"
        "    native_ligand_chain: B\n"
        "    native_ligand_resnum: 501\n"
        "    force_center: [11.0, 10.0, 10.0]\n"
        "    force_size: [20.0, 20.0, 20.0]\n"
    )
    config_path = _seed_run_station(station_id, tmp_path, receptors=receptors)
    root = tmp_path / "workspaces" / station_id
    uploaded = root / "proteins" / "custom" / "TargetA.pdb"
    uploaded.parent.mkdir(parents=True, exist_ok=True)
    fixture = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    uploaded.write_text(fixture.read_text(encoding="utf-8"), encoding="utf-8")
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace("CUSTOM_PDB", str(uploaded).replace("\\", "/")),
        encoding="utf-8",
    )

    pose = root / "results" / "docked_poses" / "TargetA" / "lig_one_ref_docked.pdbqt"
    pose.parent.mkdir(parents=True, exist_ok=True)
    pose.write_text("REMARK pose\n", encoding="utf-8")
    screening = pd.DataFrame(
        [{"ligand_name": "lig_one_ref", "best_affinity": -8.0, "docked_pdbqt": str(pose)}]
    )
    calls: list[dict] = []

    with patch(
        "docking_pro.pipeline.orchestrator.virtual_screening", return_value=screening.copy()
    ), patch(
        "docking_pro.pipeline.orchestrator.resolve_docking_box",
        return_value={"center": [11.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0]},
    ), patch(
        "docking_pro.pipeline.orchestrator._prepare_receptor_conformer",
        return_value=(
            root / "pdbqt_receptors" / "TargetA_A_protonated.pdbqt",
            uploaded,
            uploaded,
            ReceptorPrepResult(
                pdbqt_path=str(root / "pdbqt_receptors" / "TargetA_A_protonated.pdbqt"),
                tool="openbabel",
            ),
        ),
    ), patch(
        "docking_pro.pipeline.orchestrator.calculate_docking_rmsd",
        side_effect=lambda *a, **k: calls.append(k) or 1.1,
    ), patch(
        "docking_pro.pipeline.orchestrator.compute_admet_profile", return_value=pd.DataFrame()
    ), patch(
        "docking_pro.pipeline.orchestrator.plot_binding_affinities"
    ), patch(
        "docking_pro.pipeline.orchestrator.generate_interaction_heatmap"
    ):
        orch.run_pipeline(config_path=config_path, enable_flexible=False)

    assert calls, "an uploaded receptor with a native ligand got no RMSD"
    assert calls[0]["native_resnum"] == 501


def test_a_failed_rmsd_is_reported_in_the_run_warnings(station) -> None:
    """06#3: a failed RMSD went to the log only, so a missing metric was invisible.

    The handler stays broad on purpose — this loop runs after all docking and
    after the per-target CSVs are written, so raising would discard a finished
    run — but the failure is now recorded where a reader will see it.
    """
    station_id, tmp_path = station
    receptors = (
        "receptors:\n  TargetA:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
        "    native_ligand_resname: LIG\n"
    )
    config_path = _seed_run_station(station_id, tmp_path, receptors=receptors)
    root = tmp_path / "workspaces" / station_id
    pose = root / "results" / "docked_poses" / "TargetA" / "lig_one_ref_docked.pdbqt"
    pose.parent.mkdir(parents=True, exist_ok=True)
    pose.write_text("REMARK pose\n", encoding="utf-8")
    screening = pd.DataFrame(
        [{"ligand_name": "lig_one_ref", "best_affinity": -8.0, "docked_pdbqt": str(pose)}]
    )

    with patch(
        "docking_pro.pipeline.orchestrator.virtual_screening", return_value=screening.copy()
    ), patch(
        "docking_pro.pipeline.orchestrator.resolve_docking_box",
        return_value={"center": [11.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0]},
    ), patch(
        "docking_pro.pipeline.orchestrator._prepare_receptor_conformer",
        return_value=(
            root / "pdbqt_receptors" / "TargetA_A_protonated.pdbqt",
            root / "proteins" / "raw" / "6WV3.pdb",
            root / "proteins" / "raw" / "6WV3.pdb",
            ReceptorPrepResult(
                pdbqt_path=str(root / "pdbqt_receptors" / "TargetA_A_protonated.pdbqt"),
                tool="openbabel",
            ),
        ),
    ), patch(
        "docking_pro.pipeline.orchestrator.calculate_docking_rmsd",
        side_effect=ValueError("no native ligand in the structure"),
    ), patch(
        "docking_pro.pipeline.orchestrator.compute_admet_profile", return_value=pd.DataFrame()
    ), patch(
        "docking_pro.pipeline.orchestrator.plot_binding_affinities"
    ), patch(
        "docking_pro.pipeline.orchestrator.generate_interaction_heatmap"
    ):
        results = orch.run_pipeline(config_path=config_path, enable_flexible=False)

    assert "TargetA" in results, "a failed RMSD must not discard the finished run"
    warnings = _latest_manifest().get("warnings") or []
    assert any("RMSD" in str(w) and "lig_one_ref" in str(w) for w in warnings), warnings

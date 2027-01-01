"""Run-lifecycle fixes: review PR 15 (06#1-06#5, 11#12).

Each test names the finding it covers. The shared station fixture mirrors
``tests/test_orchestrator_post_dock_hbond.py``, which is the only harness that
drives the orchestrator's per-target loop end to end.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from docking_pro.paths import clear_paths_cache, rel, set_active_station
from docking_pro.pipeline import orchestrator as orch
from docking_pro.pipeline.cancel import PipelineCancelledError
from docking_pro.pipeline.protein_prep import ReceptorPrepResult

#: Covalent runs are refused in this build (owner, 2027-01-01): the orchestrator
#: raises ``covalent_unavailable_reason(docking_mode)`` before the covalent prep
#: loop these four tests drive, so each now stops on that refusal rather than on
#: its own assertion. They are kept rather than deleted because what they pin is
#: real and has to come back with the feature: 06#5 (one failed conjugate must not
#: skip the whole target) and tier test 2.09 (the reactive site is resolved against
#: the PREPARED receptor, which PDBFixer renumbers 1..N). The resolution logic
#: itself is still covered live, at unit level, by
#: ``tests/test_covalent_residue_numbering.py``; what is unreachable here is only
#: its path through the orchestrator. Strict on purpose: the day a protocol lands
#: these pass, the suite goes red, and the marker comes off with the refusal.
covalent_refused = pytest.mark.xfail(
    strict=True,
    reason=(
        "covalent runs are refused in this build -- the shipped engine cannot "
        "search the tethered conjugate; see "
        "docs/reviews/COVALENT-VINA-PROTOCOL-2027-01-01.md"
    ),
)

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


def _seed_run_station(
    station_id: str,
    tmp_path: Path,
    *,
    receptors: str,
    ligands: str | None = None,
    pains: bool = False,
) -> Path:
    """Write a config plus the receptor/ligand artifacts a run needs on disk.

    *ligands* replaces the default single-ligand library. A test that drives
    the reference-ligand path needs its reference ligand declared here: the
    summary report is scoped to the configured library, so a ligand that only
    exists in the screening frame is filtered out of it.
    """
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

    ligands_block = ligands or "ligands:\n  lig_one:\n    active: true\n    smiles: CCO\n"
    lig_dir = root / "pdbqt_ligands"
    lig_dir.mkdir(parents=True, exist_ok=True)
    (root / "results" / "ligands").mkdir(parents=True, exist_ok=True)
    for name in re.findall(r"^  (\w+):$", ligands_block, flags=re.MULTILINE):
        (lig_dir / f"{name}.pdbqt").write_text(f"REMARK {name}\n", encoding="utf-8")
        (root / "results" / "ligands" / f"{name}.sdf").write_text("", encoding="utf-8")

    config_path = root / "config.yaml"
    config_path.write_text(
        "project_name: RunLifecycle\n"
        "workflow:\n  physiological_protonation: false\n"
        f"  pre_dock_filter_pains: {'true' if pains else 'false'}\n"
        "docking_params:\n  exhaustiveness: 8\n  num_modes: 9\n  num_conformers: 5\n"
        f"{receptors}"
        f"{ligands_block}",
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


@covalent_refused
def test_one_failed_covalent_conjugate_does_not_abort_the_target(station) -> None:
    """06#5: the per-ligand prep had no try, so one failure skipped the whole target."""
    station_id, tmp_path = station
    receptors = (
        "receptors:\n  TargetA:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
        # A parseable chain:resnum token for the one residue the fixture receptor has.
        # This read "CYS91", which no caller can parse; the covalent prep that would have
        # rejected it is patched out below, so nothing in this test ever looked at it.
        "    covalent_residue: A:1\n"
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
# Tier test 2.09 — the picked covalent site must be found in the PREPARED receptor
# ---------------------------------------------------------------------------


def _pdb_with(path: Path, residues: list[tuple[str, int]]) -> Path:
    """A receptor with one CA per residue, 3.8 A apart along x."""
    lines = []
    for index, (resname, resnum) in enumerate(residues):
        lines.append(
            f"ATOM  {index + 1:>5d}  CA  {resname:>3s} A{resnum:>4d}    "
            f"{index * 3.8:>8.3f}{0.0:>8.3f}{0.0:>8.3f}  1.00  0.00           C\n"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(lines) + "TER\nEND\n", encoding="utf-8")
    return path


def _covalent_run(station_id, tmp_path, *, token: str, prepared: list[tuple[str, int]] | None):
    """Drive one covalent run; returns (prep calls, virtual_screening mock, results)."""
    receptors = (
        "receptors:\n  TargetA:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
        f"    covalent_residue: {token}\n"
    )
    config_path = _seed_run_station(station_id, tmp_path, receptors=receptors)
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace(
            "docking_params:\n", "docking_params:\n  docking_mode: covalent\n"
        ),
        encoding="utf-8",
    )
    root = tmp_path / "workspaces" / station_id
    # The structure the lab picked the residue on: crystal numbering, with a gap.
    raw = _pdb_with(root / "proteins" / "raw" / "6WV3.pdb", [("ALA", 5), ("CYS", 8), ("ALA", 9)])
    protonated = (
        _pdb_with(root / "proteins" / "protonated" / "TargetA_A_protonated.pdb", prepared)
        if prepared is not None
        else raw
    )
    calls: list[dict] = []

    def fake_prep(ligand_name, *args, **kwargs):
        calls.append({"ligand": ligand_name, **kwargs})
        return root / "pdbqt_ligands" / f"{ligand_name}.pdbqt"

    screening = pd.DataFrame(
        [{"ligand_name": "lig_one", "best_affinity": -8.0, "docked_pdbqt": "/fake/g.pdbqt"}]
    )
    with patch(
        "docking_pro.pipeline.orchestrator.prepare_covalent_ligand_for_target", side_effect=fake_prep
    ), patch(
        "docking_pro.pipeline.orchestrator.virtual_screening", return_value=screening.copy()
    ) as mock_vs, patch(
        "docking_pro.pipeline.orchestrator.resolve_docking_box",
        return_value={"center": [11.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0]},
    ), patch(
        "docking_pro.pipeline.orchestrator._prepare_receptor_conformer",
        return_value=(
            root / "pdbqt_receptors" / "TargetA_A_protonated.pdbqt",
            protonated,
            raw,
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
    return calls, mock_vs, results


@covalent_refused
def test_the_covalent_site_is_resolved_against_the_prepared_receptor(station) -> None:
    """Tier test 2.09: preparation renumbers, so A:8 of the lab's structure is A:2 here."""
    station_id, tmp_path = station
    calls, mock_vs, results = _covalent_run(
        station_id, tmp_path, token="A:8", prepared=[("ALA", 1), ("CYS", 2), ("ALA", 3)]
    )

    assert [call["ligand"] for call in calls] == ["lig_one"]
    assert calls[0]["covalent_residue"] == "A:2"  # not A:8, which is an ALA after preparation
    assert calls[0]["covalent_residue_type"] == "CYS"
    # The tether check compares this with the BEGIN_RES marker Meeko writes, so it must agree.
    assert mock_vs.call_args.kwargs["covalent_residue"] == "A:2"
    assert "TargetA" in results


@covalent_refused
def test_a_prepared_receptor_that_kept_the_numbering_changes_nothing(station) -> None:
    """Control: with no renumbering the lab's own token is what reaches the prep."""
    station_id, tmp_path = station
    calls, mock_vs, _results = _covalent_run(
        station_id, tmp_path, token="A:8", prepared=[("ALA", 5), ("CYS", 8), ("ALA", 9)]
    )
    assert calls[0]["covalent_residue"] == "A:8"
    assert mock_vs.call_args.kwargs["covalent_residue"] == "A:8"


@covalent_refused
def test_an_unidentifiable_site_drops_its_ligands_with_the_reason(station) -> None:
    """06#5 still holds for a bad site: the target carries on, the warning says why."""
    station_id, tmp_path = station
    calls, mock_vs, _results = _covalent_run(
        station_id, tmp_path, token="A:999", prepared=[("ALA", 1), ("CYS", 2), ("ALA", 3)]
    )
    assert calls == []  # nothing was tethered
    assert mock_vs.call_args.kwargs["conjugate_paths"] == {}
    warnings = _latest_manifest().get("warnings") or []
    assert any("A:999" in str(w) and "lig_one" in str(w) for w in warnings), warnings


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


# ---------------------------------------------------------------------------
# A reference ligand always gets a verdict: a number, or a stated reason
# ---------------------------------------------------------------------------


def _run_with_rmsd(
    station,
    *,
    rmsd_value,
    pose_parsed,
    chemistry=("CCO", "ccd"),
    pose_note="pose atoms do not match the docked ligand's SMILES (ValueError: No matching found)",
    native_resname: str | None = "LIG",
    pose_body: str = "REMARK pose\n",
    reread_mol: object = None,
):
    """Drive one run whose single ligand is a reference, and return its artefacts.

    ``pose_parsed`` is stamped into the frame through the real
    :func:`encode_checks`, so the column holds what ``annotate_screening_frame``
    would really have written rather than a hand-rolled string.

    ``pose_body`` is the docked pose file's text, so a test can plant the atom
    types a real Meeko macrocycle pose carries.  ``reread_mol`` is what the
    live pose reader hands back: ``None`` (the default) is a read that failed,
    and any object is one that succeeded, which is how a stored verdict and a
    fresh read come to disagree.
    """
    from docking_pro.pipeline.pose_validity import (
        POSE_STRAIN_COLUMN,
        POSE_VALIDITY_CHECKS_COLUMN,
        encode_checks,
    )

    station_id, tmp_path = station
    receptors = (
        "receptors:\n  TargetA:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
        + (f"    native_ligand_resname: {native_resname}\n" if native_resname else "")
        + "    native_ligand_chain: B\n"
        "    native_ligand_resnum: 501\n"
    )
    config_path = _seed_run_station(
        station_id,
        tmp_path,
        receptors=receptors,
        ligands=(
            "ligands:\n  lig_one_ref:\n    active: true\n    smiles: CCO\n"
            "    is_reference: true\n"
        ),
    )
    root = tmp_path / "workspaces" / station_id
    pose = root / "results" / "docked_poses" / "TargetA" / "lig_one_ref_docked.pdbqt"
    pose.parent.mkdir(parents=True, exist_ok=True)
    pose.write_text(pose_body, encoding="utf-8")
    screening = pd.DataFrame(
        [{"ligand_name": "lig_one_ref", "best_affinity": -8.0, "docked_pdbqt": str(pose)}]
    )

    def fake_annotate(df, **_kwargs):
        df[POSE_VALIDITY_CHECKS_COLUMN] = [encode_checks({"pose_parsed": pose_parsed})]
        df[POSE_STRAIN_COLUMN] = [None]
        return df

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
        "docking_pro.pipeline.orchestrator.annotate_screening_frame", side_effect=fake_annotate
    ), patch(
        "docking_pro.pipeline.orchestrator.calculate_docking_rmsd", return_value=rmsd_value
    ), patch(
        "docking_pro.pipeline.pose_validity.pose_mol_from_pdbqt",
        return_value=(reread_mol, pose_note),
    ), patch(
        "docking_pro.validation.receptor_validation.resolve_native_ligand_chemistry",
        return_value=chemistry,
    ), patch(
        "docking_pro.pipeline.orchestrator.compute_admet_profile", return_value=pd.DataFrame()
    ), patch(
        "docking_pro.pipeline.orchestrator.plot_binding_affinities"
    ), patch(
        "docking_pro.pipeline.orchestrator.generate_interaction_heatmap"
    ):
        orch.run_pipeline(config_path=config_path, enable_flexible=False)

    warnings = [str(w) for w in (_latest_manifest().get("warnings") or [])]
    summary = rel("results", "docking_summary_report.txt").read_text(encoding="utf-8")
    return warnings, summary


def test_a_reference_ligand_with_no_rmsd_says_why(station) -> None:
    """``calculate_docking_rmsd`` answering ``None`` recorded nothing at all.

    Only the ``except`` branch of the orchestrator's RMSD block surfaced a
    problem; the documented ``return None`` paths are not exceptions, so they
    slipped past ``if rmsd is not None:`` and left no warning, no manifest
    entry and no key — a blank where a sanity check's verdict belongs. Five of
    the 58 held-out complexes of 2026-12-30 took that path.
    """
    from docking_pro.pipeline import rmsd_verdict as rv

    warnings, summary = _run_with_rmsd(station, rmsd_value=None, pose_parsed=False)

    stated = [w for w in warnings if w.startswith(rv.RMSD_NOT_COMPUTED_PREFIX)]
    assert stated, (
        "a reference ligand with no RMSD left no warning on the manifest: "
        f"{warnings}"
    )
    assert "lig_one_ref" in stated[0] and "TargetA" in stated[0], stated
    assert rv.POSE_UNREADABLE_REASON in stated[0], stated
    assert "ValueError: No matching found" in stated[0], (
        "the validity check's own note must be quoted, not reworded: " + stated[0]
    )
    assert rv.RMSD_NOT_COMPUTED_PREFIX in summary, (
        "the summary report printed a blank where the verdict belongs:\n" + summary
    )
    assert rv.POSE_UNREADABLE_REASON in summary, summary


def test_the_situations_for_no_rmsd_do_not_look_the_same(station) -> None:
    """Different situations, different sentences — and none of them overclaims.

    An unreadable pose, a receptor naming no crystal ligand and a comparison
    that simply did not come out are three different reports; conflating them
    tells a reader the tool failed when the honest answer is that there was
    nothing to compare against, or the reverse.

    The ``ccd_mismatch`` arm is here for a specific retraction. It used to read
    "no reference pose to compare against", which was false: the crystal
    structure was on disk, the crystal ligand was named, and the comparison ran
    against it with ``ref_smiles=None``. It now reports the template lookup as
    the lookup fact it is.
    """
    from docking_pro.pipeline import rmsd_verdict as rv

    def reason_for(**kwargs) -> str:
        warnings, _ = _run_with_rmsd(station, rmsd_value=None, **kwargs)
        stated = [w for w in warnings if w.startswith(rv.RMSD_NOT_COMPUTED_PREFIX)]
        assert len(stated) == 1, f"expected exactly one stated reason, got {stated}"
        return stated[0]

    unreadable = reason_for(pose_parsed=False)
    no_template = reason_for(pose_parsed=True, chemistry=(None, "ccd_mismatch"))
    no_resname = reason_for(pose_parsed=True, native_resname=None)
    not_matched = reason_for(pose_parsed=True)

    assert rv.POSE_UNREADABLE_REASON in unreadable

    assert rv.NO_REFERENCE_POSE_REASON not in no_template, (
        "an unresolved bond-order template is not evidence that there was "
        "nothing to compare against: " + no_template
    )
    assert "no bond-order template for LIG was resolved" in no_template

    assert rv.NO_REFERENCE_POSE_REASON in no_resname
    assert rv.NO_NATIVE_RESNAME_DETAIL in no_resname

    assert "could not be matched up" in not_matched
    assert "a bond-order template for LIG was available" in not_matched

    sentences = {unreadable, no_template, no_resname, not_matched}
    assert len(sentences) == 4, f"two situations produced the same sentence: {sentences}"
    for sentence in sentences:
        assert "both readable" not in sentence.lower(), (
            "nothing recorded that the crystal ligand was readable: " + sentence
        )

    # A reference ligand that *does* measure must stay silent, or the warning
    # above is printed by a check that cannot tell the two apart.
    measured, summary = _run_with_rmsd(station, rmsd_value=1.25, pose_parsed=True)
    assert not [w for w in measured if w.startswith(rv.RMSD_NOT_COMPUTED_PREFIX)], measured
    assert "RMSD: 1.25" in summary, summary


def test_the_reason_reaches_the_lines_the_screens_render(station) -> None:
    """The manifest is not a screen: assert the list the Run/Results pages show.

    ``RunNotesPanel`` renders ``caveat_lines`` and falls back to ``warnings``
    only when that list is empty, so a warning on the manifest is not by itself
    evidence that anybody sees it. ``build_run_caveats`` reads the manifest the
    run actually wrote and ``run_caveats_lines`` builds the list the panel, the
    PDF and the CSV comment block all take their text from.
    """
    from docking_pro.export.report_export import build_run_caveats, run_caveats_lines
    from docking_pro.pipeline import rmsd_verdict as rv

    warnings, _ = _run_with_rmsd(station, rmsd_value=None, pose_parsed=False)
    assert warnings, "precondition: the run recorded no warnings at all"

    run_id = rel("runs", "_latest_run_id").read_text(encoding="utf-8").strip()
    lines = run_caveats_lines(build_run_caveats(run_id))
    stated = [line for line in lines if rv.RMSD_NOT_COMPUTED_PREFIX in line]
    assert stated, (
        "the reason is on the manifest but not in the lines the screens render: "
        f"{lines}"
    )
    assert rv.POSE_UNREADABLE_REASON in stated[0], stated
    assert "lig_one_ref" in stated[0], stated


_GLUE_POSE_BODY = (
    "MODEL 1\n"
    "HETATM    1  C1  LIG A   1       1.100   0.000   0.000  1.00  0.00     0.000 C\n"
    "HETATM    2  G1  LIG A   1       4.100   0.000   0.000  1.00  0.00     0.000 CG0\n"
    "ENDMDL\n"
)


def test_the_run_names_macrocycle_glue_atoms_on_the_manifest(station) -> None:
    """The named cause has to survive the trip to the screens, not just exist.

    Every wording in ``rmsd_verdict`` had a unit test, and the glue clause was
    reachable through the orchestrator — but nothing asserted the orchestrator
    still *passes* the atom types it reads off the pose file. Handing it an
    empty tuple left all 24 of these tests green, which is a test suite
    agreeing that the product may stop naming the one cause it can name.
    """
    warnings, summary = _run_with_rmsd(
        station, rmsd_value=None, pose_parsed=True, pose_body=_GLUE_POSE_BODY
    )

    stated = [w for w in warnings if "ring-closure pseudo-atoms (CG0)" in w]
    assert stated, f"the manifest never named the glue atoms: {warnings}"
    assert "lig_one_ref" in stated[0] and "TargetA" in stated[0], stated
    assert "ring-closure pseudo-atoms (CG0)" in summary, (
        "the summary report did not name them either:\n" + summary
    )

    # Control: the same run on a pose with no glue atoms must not say it.
    plain, plain_summary = _run_with_rmsd(station, rmsd_value=None, pose_parsed=True)
    assert not [w for w in plain if "ring-closure" in w], plain
    assert "ring-closure" not in plain_summary, plain_summary


def test_a_stale_pose_verdict_the_live_read_contradicts_is_reported_as_one(station) -> None:
    """Stored "unreadable" plus a live read that works is not a fact about the pose.

    The orchestrator re-reads the pose itself and hands both answers to the
    wording function, which refuses to pick one. Nothing asserted that it
    passes the live answer at all: dropping it left these 24 tests green while
    the product went back to stating a stale verdict as the reason.
    """
    from docking_pro.pipeline import rmsd_verdict as rv

    warnings, summary = _run_with_rmsd(
        station, rmsd_value=None, pose_parsed=False, reread_mol=object()
    )

    stated = [w for w in warnings if rv.POSE_VERDICT_DISAGREEMENT_REASON in w]
    assert stated, f"a contradicted verdict was not reported as a disagreement: {warnings}"
    assert rv.POSE_UNREADABLE_REASON not in stated[0], (
        "the stale verdict is still being stated as the reason: " + stated[0]
    )
    assert rv.POSE_VERDICT_DISAGREEMENT_REASON in summary, summary

    # Control: with the live read failing too, the verdicts agree and the
    # ordinary unreadable-pose reason is what comes out.
    agreed, _ = _run_with_rmsd(station, rmsd_value=None, pose_parsed=False)
    assert [w for w in agreed if rv.POSE_UNREADABLE_REASON in w], agreed
    assert not [w for w in agreed if rv.POSE_VERDICT_DISAGREEMENT_REASON in w], agreed


# Tetrodotoxin: the real SA scorer puts it at 7.14, over the 6.0 default, so
# the real pre-dock filter skips it. Chosen by measuring candidates, not
# guessed -- CCO beside it scores 1.98 and passes, so one run exercises both
# sides of the gate.
_HARD_TO_MAKE_SMILES = (
    "OC[C@]12[C@@H](O)[C@H](O)[C@@]3(O)[C@@H](O)[C@H]4O[C@](O)(N=C(N)N4)"
    "[C@@H]1[C@@H]3O2"
)


def _run_with_pre_dock_skip(
    station,
    *,
    skipped_name: str,
    smiles: str = _HARD_TO_MAKE_SMILES,
    pains: bool = False,
):
    """Drive a run whose complex ligand the real pre-dock filter removes.

    ``skipped_name`` decides whether that ligand is a reference ligand, since
    the orchestrator treats a ``_ref`` suffix as one. Nothing about the filter
    is patched: the gate, its 6.0 threshold and its message are the product's.
    """
    station_id, tmp_path = station
    config_path = _seed_run_station(
        station_id,
        tmp_path,
        receptors=(
            "receptors:\n  TargetA:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
            "    native_ligand_resname: LIG\n    native_ligand_chain: B\n"
            "    native_ligand_resnum: 501\n"
        ),
        ligands=(
            "ligands:\n  lig_one:\n    active: true\n    smiles: CCO\n"
            f"  {skipped_name}:\n    active: true\n    smiles: {smiles}\n"
        ),
        pains=pains,
    )
    root = tmp_path / "workspaces" / station_id
    pose = root / "results" / "docked_poses" / "TargetA" / "lig_one_docked.pdbqt"
    pose.parent.mkdir(parents=True, exist_ok=True)
    pose.write_text("REMARK pose\n", encoding="utf-8")
    screening = pd.DataFrame(
        [{"ligand_name": "lig_one", "best_affinity": -8.0, "docked_pdbqt": str(pose)}]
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
        orch.run_pipeline(config_path=config_path, enable_flexible=False)

    warnings = [str(w) for w in (_latest_manifest().get("warnings") or [])]
    summary = rel("results", "docking_summary_report.txt").read_text(encoding="utf-8")
    return warnings, summary


def test_a_reference_ligand_skipped_before_docking_says_so(station) -> None:
    """The last route to a blank verdict that #336 and #337 did not close.

    A reference ligand the pre-dock filter removes is never docked, so it
    reaches none of the RMSD machinery: no pose, no row in the screening
    frame, no key in ``rmsd_unavailable``. The skip loop called
    ``logger.warning`` only -- stderr, which no screen reads -- while
    ``add_run_warning`` is used 19 times elsewhere in the same file. The
    held-out set has one such ligand, 3SU3_ref at SA 6.34 against 6.0.
    """
    from docking_pro.export.report_export import build_run_caveats, run_caveats_lines
    from docking_pro.pipeline import rmsd_verdict as rv

    # An unreadable SMILES is the one route left: since the owner's decision of
    # 2026-12-31 a reference ligand is exempt from the PAINS and SA gates, but
    # nothing can dock a molecule RDKit cannot parse, so that skip still
    # happens and still has to be said out loud.
    warnings, summary = _run_with_pre_dock_skip(
        station, skipped_name="lig_two_ref", smiles="not-a-smiles"
    )

    # Precondition: the filter really removed it. Without this the test would
    # pass quietly on a run where the gate never fired -- and the seeded empty
    # .sdf makes ligand prep warn about this name either way, so "a warning
    # mentions it" is not evidence of anything. This precondition earned itself:
    # it is what caught the exemption changing this test's branch.
    assert "lig_two_ref: invalid SMILES" in summary, (
        "the pre-dock filter did not skip it, so this asserts the wrong branch:\n" + summary
    )

    stated = [w for w in warnings if rv.RMSD_NOT_COMPUTED_PREFIX in w and "lig_two_ref" in w]
    assert stated, f"a skipped reference ligand left no warning on the manifest: {warnings}"
    assert "invalid SMILES" in stated[0], (
        "the filter's own reason must reach the reader, not a reworded summary: "
        + stated[0]
    )

    # The manifest is not a screen.
    run_id = rel("runs", "_latest_run_id").read_text(encoding="utf-8").strip()
    lines = run_caveats_lines(build_run_caveats(run_id))
    assert [ln for ln in lines if "lig_two_ref" in ln and rv.RMSD_NOT_COMPUTED_PREFIX in ln], (
        f"on the manifest but not in the lines the screens render: {lines}"
    )

    # And the summary report says why, beside the skip it already printed.
    assert "lig_two_ref" in summary and rv.PRE_DOCK_SKIP_REFERENCE_NOTE in summary, summary


def test_an_ordinary_skipped_ligand_does_not_warn(station) -> None:
    """Otherwise a screening run of 500 PAINS hits would bury the manifest.

    Same molecule, same gate, same message -- only the name differs, so this
    isolates referenceness rather than skipping. An ordinary skip is the filter
    working, and the summary's own ``[SKIP]`` block is where it belongs.
    """
    from docking_pro.pipeline import rmsd_verdict as rv

    warnings, summary = _run_with_pre_dock_skip(station, skipped_name="lig_two_hard")

    # Scoped to the RMSD wording: ligand prep warns about the seeded empty .sdf
    # under either name, which is not what this test is about.
    assert not [
        w for w in warnings if rv.RMSD_NOT_COMPUTED_PREFIX in w and "lig_two_hard" in w
    ], ("an ordinary skipped ligand must not reach the manifest warnings: " + str(warnings))
    assert "lig_two_hard: SA score 7.14 exceeds max 6.0" in summary, (
        "the pre-dock filter's own [SKIP] line is still expected:\n" + summary
    )
    assert rv.PRE_DOCK_SKIP_REFERENCE_NOTE not in summary, summary


def test_a_reference_ligand_is_not_judged_on_synthetic_accessibility(station) -> None:
    """Owner decision, 2026-12-31: exempt the reference ligand from both gates.

    PAINS and SA both ask "is this a sensible molecule to pursue". For the
    reference ligand the question does not arise -- it exists as a solved
    crystal structure, nobody is going to synthesise it, and it is already a
    known binder of this very receptor. #341 made the old behaviour audible;
    this makes it stop happening. The held-out set's 3SU3_ref, at SA 6.34
    against 6.0, is the case that prompted it.
    """
    from docking_pro.pipeline import rmsd_verdict as rv

    exempt, exempt_summary = _run_with_pre_dock_skip(station, skipped_name="lig_two_ref")

    assert "lig_two_ref" not in exempt_summary.split("PRE-DOCK FILTER")[-1], (
        "the reference ligand is still being filtered out:\n" + exempt_summary
    )
    assert not [w for w in exempt if rv.RMSD_NOT_COMPUTED_PREFIX in w and "lig_two_ref" in w], (
        "a ligand that was never skipped must not be reported as skipped: " + str(exempt)
    )

    # Control, same molecule: under a name that is not a reference it is still
    # skipped, so this isolates the exemption and not the SA score.
    plain, plain_summary = _run_with_pre_dock_skip(station, skipped_name="lig_two_hard")
    assert "lig_two_hard: SA score 7.14 exceeds max 6.0" in plain_summary, plain_summary
    assert plain_summary != exempt_summary


# Catechol, flagged by RDKit's PAINS catalog as catechol_A(92) and not in
# PAINS_BYPASS_LIGAND_IDS, so it exercises the gate and not the bypass list.
_PAINS_FLAGGED_SMILES = "Oc1ccccc1O"


def test_a_reference_ligand_is_not_judged_on_pains_either(station) -> None:
    """The `_ref` name has to carry the PAINS exemption through the run.

    The unit test proves the filter honours `exempt`; this proves the product
    actually puts a reference ligand in it for the PAINS gate too, which is
    the thing a professor experiences. Owner decision, 2026-12-31.
    """
    from docking_pro.pipeline import rmsd_verdict as rv

    exempt, exempt_summary = _run_with_pre_dock_skip(
        station, skipped_name="lig_two_ref", smiles=_PAINS_FLAGGED_SMILES, pains=True
    )
    assert "lig_two_ref" not in exempt_summary.split("PRE-DOCK FILTER")[-1], (
        "a PAINS-flagged reference ligand is still being filtered out:\n" + exempt_summary
    )
    assert not [w for w in exempt if rv.RMSD_NOT_COMPUTED_PREFIX in w and "lig_two_ref" in w], (
        "a ligand that was never skipped must not be reported as skipped: " + str(exempt)
    )

    # Control, same molecule without the _ref name: still rejected, with its
    # own alert quoted, so #341's behaviour for everyone else is unchanged.
    _, plain_summary = _run_with_pre_dock_skip(
        station, skipped_name="lig_two_hard", smiles=_PAINS_FLAGGED_SMILES, pains=True
    )
    assert "lig_two_hard: PAINS alert — catechol_A(92)" in plain_summary, plain_summary

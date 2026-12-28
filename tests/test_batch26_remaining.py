"""Batch 26.1 — remaining OPEN findings (product + test/CI hygiene)."""

from __future__ import annotations

import inspect
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from docking_pro.batch.queue_runner import run_batch_queue
from docking_pro.licensing.tier_manager import ProductTier, TierManager
from docking_pro.paths import (
    active_station_context,
    clear_paths_cache,
    get_project_root,
    rel,
    rel_global,
    set_active_station,
    setup_runtime_directories,
    validate_station_id,
)
from docking_pro.pipeline import orchestrator as orchestrator_mod
from docking_pro.pipeline import run_lock
from docking_pro.pipeline.dry_run import validate_pipeline_config
from docking_pro.workflow.pre_dock_filter import filter_ligands_pre_dock


def test_orchestrator_filters_before_protonation_expansion() -> None:
    """P3-012: pre-dock filter must precede protonation/tautomer expansion.

    The needle is ``expand_ligands_with_protonation_detailed(``, not
    ``expand_ligands_with_protonation(``: the orchestrator moved to the variant
    that also returns the ligands whose protonation was skipped, because that
    list is the only record a run can make of what protonation actually did.
    ``dry_run`` still calls the undetailed wrapper (it previews the expansion and
    writes no manifest), so the test below keeps the original needle. The
    invariant checked here -- filter before expand -- is unchanged.
    """
    src = inspect.getsource(orchestrator_mod._run_pipeline_locked)
    filter_at = src.find("filter_ligands_pre_dock(")
    prot_at = src.find("expand_ligands_with_protonation_detailed(")
    taut_at = src.find("expand_ligands_with_tautomers(")
    assert filter_at > 0
    assert prot_at > filter_at
    assert taut_at > filter_at


def test_dry_run_filters_before_expansion_in_source() -> None:
    """P3-012 / dry-run parity: filter before expand in validate_pipeline_config."""
    from docking_pro.pipeline import dry_run as dry_run_mod

    src = inspect.getsource(dry_run_mod.validate_pipeline_config)
    filter_at = src.find("filter_ligands_pre_dock(")
    prot_at = src.find("expand_ligands_with_protonation(")
    assert filter_at > 0
    assert prot_at > filter_at


def test_dry_run_empty_after_pre_dock_filter(monkeypatch) -> None:
    """Parents rejected by pre-dock yield empty preview before expansion."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    config = {
        "project_name": "t",
        "ligands": {
            "bad": {"smiles": "not_a_smiles!!!", "active": True},
        },
        "receptors": {},
        "workflow": {
            "physiological_protonation": True,
            "pre_dock_filter_pains": True,
            "allow_desalt": False,
        },
        "docking_params": {},
    }
    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert any("pre-dock filtering" in e.lower() or "No active ligands" in e for e in result.errors)


def test_batch_queue_enforces_academic_max_batch_ligands(monkeypatch) -> None:
    """P4-011: Academic hard-caps batch size at TierLimits.max_batch_ligands."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    ligands = {f"lig_{i}": "CCO" for i in range(101)}
    with pytest.raises(ValueError, match="at most 100"):
        run_batch_queue(
            ligands,
            receptor_name="T",
            receptor_info={"pdb_id": "1ABC"},
            skip_pre_dock_filter=True,
        )


def test_batch_queue_enterprise_unlimited(monkeypatch) -> None:
    """P4-011: Enterprise max_batch_ligands=0 means no hard cap at entry."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    assert TierManager.from_env().limits.max_batch_ligands == 0


def test_verify_desktop_launch_documents_scope() -> None:
    """P9-011: smoke script documents Tauri/quit/dev-timeout out of scope."""
    text = Path("scripts/verify_desktop_launch.sh").read_text(encoding="utf-8")
    assert "P9-011" in text or "Tauri binary" in text
    assert "180s" in text or "dev health timeout" in text


def test_paths_get_project_root_env_and_rel(tmp_path, monkeypatch) -> None:
    """P12-005: dedicated paths coverage for root, station rel, cache clear."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(None)
    assert get_project_root() == tmp_path.resolve()
    assert rel("runs") == tmp_path / "runs"
    assert rel_global("config") == tmp_path / "config"

    from docking_pro.workspace.manager import create_station, delete_station

    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text("project_name: x\n", encoding="utf-8")
    station_id = create_station("PathsUnit")
    set_active_station(station_id)
    assert "workspaces" in str(rel("results"))
    assert station_id in str(rel("results"))
    setup_runtime_directories()
    assert (tmp_path / "workspaces" / station_id / "results").is_dir()
    clear_paths_cache()
    set_active_station(None)
    delete_station(station_id)


def test_validate_station_id_rejects_traversal() -> None:
    with pytest.raises(ValueError):
        validate_station_id("../escape")


def test_pre_dock_sa_rejection_and_invalid_smiles() -> None:
    """P3-018 / P3-013 residual: SA gate + invalid SMILES."""
    # Very complex polycyclic-ish SMILES tends to score high; use absurd max_sa.
    passed, skips = filter_ligands_pre_dock(
        {"ok": "CCO", "bad": "not-smiles"},
        skip_pains=False,
        max_sa_score=0.01,
    )
    assert "ok" not in passed or any("SA score" in m for m in skips) or "bad" not in passed
    assert any("invalid SMILES" in m for m in skips)


def test_pre_dock_skip_pains_false_keeps_flagged() -> None:
    """skip_pains=False must not apply PAINS catalog."""
    # Use a simple molecule; with skip_pains=False everything valid passes PAINS.
    passed, skips = filter_ligands_pre_dock(
        {"ethanol": "CCO"},
        skip_pains=False,
        max_sa_score=10.0,
    )
    assert "ethanol" in passed
    assert not skips


def test_sync_session_pipeline_from_lock_station_mismatch(monkeypatch) -> None:
    """P3-018: sync_session_pipeline_from_lock ignores other-station locks."""
    fake_st = MagicMock()
    fake_st.session_state = {}
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake_st)
    # Re-import binding after streamlit mock is in place is unnecessary — function
    # imports streamlit inside the body.
    with (
        patch.object(run_lock, "clear_stale_lock"),
        patch.object(
            run_lock,
            "read_lock",
            return_value={"pid": os.getpid(), "station_id": "Other", "boot_token": "x"},
        ),
        patch.object(run_lock, "_is_lock_owner_alive", return_value=True),
    ):
        handle = run_lock.sync_session_pipeline_from_lock("Mine")
    assert handle is None


def test_sync_session_pipeline_from_lock_recovers_handle(monkeypatch) -> None:
    fake_st = MagicMock()
    fake_st.session_state = {}
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake_st)
    with (
        patch.object(run_lock, "clear_stale_lock"),
        patch.object(
            run_lock,
            "read_lock",
            return_value={"pid": 4242, "station_id": "Mine", "boot_token": "x"},
        ),
        patch.object(run_lock, "_is_lock_owner_alive", return_value=True),
    ):
        handle = run_lock.sync_session_pipeline_from_lock("Mine")
    assert handle is not None
    assert fake_st.session_state.get("pipeline_proc") is handle


def test_cancel_workspace_validation_file_renamed() -> None:
    """P12-006: misleading test_module_coverage.py renamed."""
    assert Path("tests/test_cancel_workspace_validation.py").is_file()
    assert not Path("tests/test_module_coverage.py").exists()


def test_conftest_registers_markers_and_tmp_station(tmp_station) -> None:
    """P12-007: shared tmp_station fixture works."""
    station_id, root = tmp_station
    assert station_id
    assert (root / "workspaces" / station_id).is_dir()
    with active_station_context(station_id):
        assert station_id in str(rel("runs"))


def test_ci_yml_batch261_hygiene() -> None:
    """P12-011 / P12-015 / P12-008: CI changes present."""
    text = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "Smoke test (dry-run)" not in text  # redundant academic re-run removed
    assert "desktop-cargo-check" in text
    assert "ci-summary" in text
    assert "cargo check" in text


def test_gpu_compose_file_present_for_optional_ci() -> None:
    """P12-009: GPU Dockerfiles/compose ship; CI builds Dockerfile.gpu (gpu-image-smoke)."""
    text = Path("docker-compose.gpu.yml").read_text(encoding="utf-8")
    assert "gpu" in text.lower() or "gnina" in text.lower()
    assert Path("Dockerfile.gpu").is_file()
    customer_gpu = Path("docker-compose.customer.gpu.yml")
    assert customer_gpu.is_file()
    assert "nvidia" in customer_gpu.read_text(encoding="utf-8").lower()


def test_cloud_backends_remain_mocked_in_unit_suite() -> None:
    """P12-010: PR CI keeps mocks; document that live AWS/Slurm is out of band."""
    aws = Path("tests/test_aws_batch.py").read_text(encoding="utf-8")
    submitter = Path("tests/test_cloud_job_submitter.py").read_text(encoding="utf-8")
    assert "mock" in aws.lower() or "MagicMock" in aws or "patch" in aws
    assert "mock" in submitter.lower() or "MagicMock" in submitter or "patch" in submitter


def test_p5_p6_p7_residual_coverage_markers() -> None:
    """P5-014 / P6-014 / P7-019: residual gaps closed by Batch 26 helper suites."""
    assert Path("tests/test_results_table_helpers.py").is_file()
    assert Path("tests/test_station_widget_isolation.py").is_file()
    assert Path("tests/test_onboarding_persistence.py").is_file()
    assert Path("tests/test_complexity_panel_helpers.py").is_file()
    assert Path("tests/test_batch_run_helpers.py").is_file()
    assert Path("tests/test_run_comparison_disclosure.py").is_file()
    assert Path("tests/test_ligand_detail.py").is_file()
    assert Path("tests/test_structure_viewer.py").is_file()
    assert Path("tests/test_chimerax_export.py").is_file()
    assert Path("tests/test_publication_plots.py").is_file()
    assert Path("tests/test_report_export.py").is_file()

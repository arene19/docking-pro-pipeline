"""Regression tests for audit backlog fixes (DP-001–DP-040 subset)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from docking_pro.chemistry.protonation import collapse_protonation_screening_results
from docking_pro.pipeline import gnina_engine
from docking_pro.pipeline.covalent_prep import meeko_rec_residue
from docking_pro.pipeline.docking_engine import filter_pose_indices_by_energy_range, trim_pdbqt_models
from docking_pro.workflow.pharmacophore_filter import row_passes_hbond_filter
from docking_pro.compliance.audit_events import is_audit_strict
from docking_pro.compliance.audit_trail import (
    export_audit_certificate_pdf_bytes,
    load_audit_trail,
    load_audit_trail_verified,
    validate_run_id,
    write_audit_trail,
)
from docking_pro.licensing.tier_manager import ProductTier
from docking_pro.workspace.manager import create_station, delete_station, station_exists, validate_station_id


def test_orchestrator_rmsd_call_order() -> None:
    text = Path(__file__).resolve().parents[1].joinpath(
        "src/docking_pro/pipeline/orchestrator.py"
    ).read_text(encoding="utf-8")
    assert "calculate_docking_rmsd(str(docked_file), str(raw_pdb)" in text


def test_filter_pose_indices_by_energy_range() -> None:
    affinities = [-8.0, -7.0, -5.0]
    indices = filter_pose_indices_by_energy_range(affinities, energy_range=3.0)
    assert indices == [0, 1, 2]


def test_trim_pdbqt_models_keeps_selected_poses(tmp_path: Path) -> None:
    pdbqt = tmp_path / "out.pdbqt"
    pdbqt.write_text(
        "MODEL     1\nATOM      1\nENDMDL\n"
        "MODEL     2\nATOM      2\nENDMDL\n"
        "MODEL     3\nATOM      3\nENDMDL\n",
        encoding="utf-8",
    )
    trim_pdbqt_models(pdbqt, [0, 2])
    text = pdbqt.read_text(encoding="utf-8")
    assert text.count("ENDMDL") == 2
    assert "ATOM      1" in text
    assert "ATOM      3" in text
    assert "ATOM      2" not in text


def test_gnina_energy_filter_reindexes_cnn_scores(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    log = """
mode |  affinity  |  intramol  |  CNNscore  |  CNNaffinity
-----+------------+------------+------------+-------------
   1       -4.00        -0.12       0.900         -9.10
   2       -8.00        -0.08       0.701         -8.20
"""
    out_file = tmp_path / "lig_target_docked.pdbqt"
    # run_gnina_docking deletes any stale pose before launching GNINA, so the fake
    # process writes the pose file when it is started, as the real binary does.
    pose_text = "MODEL     1\nATOM      1\nENDMDL\nMODEL     2\nATOM      2\nENDMDL\n"
    mock_proc = type(
        "P",
        (),
        {
            "returncode": 0,
            "poll": lambda self: 0,
            "communicate": lambda self, timeout=None: (log, ""),
        },
    )()

    def fake_popen(*_args, **_kwargs):
        out_file.write_text(pose_text, encoding="utf-8")
        return mock_proc

    with patch.object(gnina_engine, "gnina_binary", return_value="/gnina"), patch.object(
        gnina_engine, "require_gnina_available", return_value=None
    ), patch.object(
        gnina_engine, "prepare_flexible_receptor", return_value=("/rec.pdbqt", None)
    ), patch.object(gnina_engine.subprocess, "Popen", side_effect=fake_popen):
        result = gnina_engine.run_gnina_docking(
            receptor_pdbqt="/rec.pdbqt",
            ligand_pdbqt="/lig.pdbqt",
            output_pdbqt=str(out_file),
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            energy_range=3.0,
        )
    assert result.best_affinity == -8.0
    assert result.best_cnn_score == 0.701
    # Pose 1 (-4.0) is outside the 3 kcal/mol window of the best pose and is trimmed.
    trimmed = out_file.read_text(encoding="utf-8")
    assert "ATOM      2" in trimmed
    assert "ATOM      1" not in trimmed


def test_meeko_rec_residue_includes_chain() -> None:
    assert meeko_rec_residue("B", 797, "CYS") == "B:CYS:797"


def test_collapse_protonation_screening_results() -> None:
    df = pd.DataFrame(
        {
            "ligand_name": ["drug_prot_1", "drug_prot_2"],
            "best_affinity": [-6.0, -8.0],
        }
    )
    collapsed = collapse_protonation_screening_results(df)
    assert list(collapsed["ligand_name"]) == ["drug"]
    assert collapsed.iloc[0]["best_affinity"] == -8.0


def test_validate_station_id_rejects_traversal() -> None:
    with pytest.raises(ValueError):
        validate_station_id("../../results")


@pytest.mark.parametrize(
    "bad_id",
    [
        "../../config.yaml",
        "foo/../OtherRun",
        "..",
        "run/id",
        "run\\id",
        "",
        "   ",
    ],
)
def test_validate_run_id_rejects_traversal(bad_id: str) -> None:
    with pytest.raises(ValueError):
        validate_run_id(bad_id)
    assert load_audit_trail(bad_id) is None
    assert export_audit_certificate_pdf_bytes(bad_id) == b""


def test_audit_trail_loads_from_station_scoped_run_dir(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "AuditScope")
    from docking_pro.paths import clear_paths_cache, set_active_station

    clear_paths_cache()
    set_active_station("AuditScope")

    run_dir = tmp_path / "workspaces" / "AuditScope" / "runs" / "run_scope"
    run_dir.mkdir(parents=True)
    config = {
        "project_name": "Scoped Audit",
        "ligands": {"warfarin": {"smiles": "CCO", "active": True}},
        "receptors": {"VKORC1": {"active": True}},
        "docking_params": {"exhaustiveness": 8},
    }
    write_audit_trail(run_dir, config)

    record = load_audit_trail_verified("run_scope")
    assert record["inputs"]["project_name"] == "Scoped Audit"
    assert record.get("station_id") == "AuditScope"
    assert record.get("app_version")
    pdf = export_audit_certificate_pdf_bytes("run_scope")
    assert pdf.startswith(b"%PDF")

    # Station-safe load: clear active station and load via explicit station_id (P11-007).
    set_active_station(None)
    clear_paths_cache()
    cross = load_audit_trail("run_scope", station_id="AuditScope")
    assert cross is not None
    assert cross["station_id"] == "AuditScope"

    from docking_pro.compliance.audit_trail import record_station_created_event

    event = record_station_created_event("AuditScope")
    assert event["event_type"] == "station_created"
    assert event["station_id"] == "AuditScope"
    assert event.get("app_version")


def test_station_exists_requires_station_yaml(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    (tmp_path / "workspaces" / "BareDir").mkdir(parents=True)
    assert station_exists("BareDir") is False
    station_id = create_station("YamlStation")
    assert station_exists(station_id)
    delete_station(station_id)


def test_pharmacophore_chain_token_matches_plip_resname_resnum() -> None:
    # A:217 must match PLIP's "ASP217"-style cells (PLIP never emits chain IDs — P3-004).
    row = pd.Series({"H_Bond_Residues": "ASP217", "Key_Interactions_PLIP": "None"})
    assert row_passes_hbond_filter(row, ["A:217"])
    # A different chain:resnum must NOT match a different residue number.
    row_no_match = pd.Series({"H_Bond_Residues": "ASP218", "Key_Interactions_PLIP": "None"})
    assert not row_passes_hbond_filter(row_no_match, ["A:217"])


def test_production_tier_downgrades_without_license(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_USE_PREBUILT", "true")
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    from docking_pro.licensing.tier_manager import ProductTier, TierManager

    assert TierManager.resolve_tier() == ProductTier.ACADEMIC


def test_enforce_production_deploy_no_longer_refuses_a_missing_audit_hmac_key(monkeypatch) -> None:
    """Moved, not removed: the boot reports, the signing refuses.

    This asserted ``ProductionDeployError``. Refusing the boot answered a `.env`
    mistake with a container that restarts in a loop and a reason only in
    ``docker logs`` (tier test 6.05, 6.06, and the webhook secret before this).
    Owner's call, 2027-01-01: start, show the reason on screen
    (``shared.deploy_notices``), and keep the guarantee where it always was --
    ``audit_trail._audit_hmac_key`` will not sign on a customer deploy without the
    key. Both halves are pinned in ``tests/test_audit_key_missing_boots_with_notice.py``;
    the refusal half is re-asserted here so this file still proves it.
    """
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "dummy")
    monkeypatch.delenv("DOCKING_PRO_AUDIT_HMAC_KEY", raising=False)

    from docking_pro.compliance.audit_trail import _sign_record
    from docking_pro.licensing.license_manager import ProductionDeployError, enforce_production_deploy

    with patch("docking_pro.licensing.license_manager.verify_license", return_value=ProductTier.ENTERPRISE):
        enforce_production_deploy()  # boots
    with pytest.raises(ProductionDeployError, match="DOCKING_PRO_AUDIT_HMAC_KEY"):
        _sign_record({"x": 1})  # and still signs nothing


def test_validate_deploy_secrets_warns_missing_audit_key_for_enterprise(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SECRET", "customer-secret-not-default")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.delenv("DOCKING_PRO_AUDIT_HMAC_KEY", raising=False)

    from docking_pro.licensing.license_manager import validate_deploy_secrets

    warnings = validate_deploy_secrets()
    assert any("DOCKING_PRO_AUDIT_HMAC_KEY" in message for message in warnings)


def test_is_audit_strict_reads_env(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_AUDIT_STRICT", raising=False)
    assert is_audit_strict() is False
    monkeypatch.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    assert is_audit_strict() is True


@pytest.fixture
def api_client(monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-key")
    from docking_pro.api import server

    server._reset_job_runtime()
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    return TestClient(server.create_app(), headers={"X-API-Key": "test-key"})


def test_api_results_prefers_run_scoped_summary(api_client, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()
    run_dir = rel("runs", "run_api_scope")
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "docking_summary_report.txt").write_text("RUN SCOPED SUMMARY", encoding="utf-8")
    global_summary = rel("results", "docking_summary_report.txt")
    global_summary.parent.mkdir(parents=True, exist_ok=True)
    global_summary.write_text("GLOBAL SUMMARY", encoding="utf-8")

    job_id = "scoped01"
    server._jobs[job_id] = {
        "job_id": job_id,
        "status": "completed",
        "run_id": "run_api_scope",
        "submitted_api_key": "test-key",
    }
    response = api_client.get(f"/jobs/{job_id}/results")
    assert response.status_code == 200
    assert response.json()["summary_report"] == "RUN SCOPED SUMMARY"

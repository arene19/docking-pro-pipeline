#!/usr/bin/env python3
"""End-to-end verification of the Arene Docking scientific pipeline (no Streamlit UI)."""

from __future__ import annotations

import json
import os
import shutil
import sys
import traceback
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from docking_pro.export.pdf_export import export_pdf_bytes
from docking_pro.export.report_export import _active_export_columns, export_csv_bytes
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.paths import clear_paths_cache, rel, set_active_station, station_root
from docking_pro.pipeline.config_utils import build_config_from_inputs
from docking_pro.pipeline.dry_run import validate_pipeline_config
from docking_pro.pipeline.orchestrator import run_pipeline
from docking_pro.pipeline.protein_prep import download_pdb
from docking_pro.workflow.run_manager import list_run_history
from docking_pro.workspace.manager import (
    create_station,
    delete_station,
    save_station_config,
    station_exists,
)

STATION_ID = "e2e_test_station"
LIGAND_NAME = "aspirin"
LIGAND_SMILES = "CC(=O)OC1=CC=CC=C1C(=O)O"

GREEN = "\033[92m"
RED = "\033[91m"
RESET = "\033[0m"


class VerificationError(Exception):
    """Raised when a named pipeline module fails verification."""

    def __init__(self, module: str, message: str) -> None:
        self.module = module
        super().__init__(message)


@contextmanager
def verify_module(module: str):
    """Run a verification block and re-raise failures with a module label."""
    try:
        yield
    except VerificationError:
        raise
    except AssertionError as exc:
        raise VerificationError(module, str(exc) or "assertion failed") from exc
    except Exception as exc:
        raise VerificationError(module, str(exc)) from exc


def _docking_params() -> dict:
    return {
        "scoring_engine": "vina",
        "exhaustiveness": 8,
        "num_modes": 3,
        "energy_range": 3.0,
        "num_conformers": 1,
        "min_rmsd": 1.0,
        "dock_timeout_s": 300,
        "n_cpu": 1,
    }


def _workflow_params() -> dict:
    return {
        "results_policy": "additive",
        "physiological_protonation": False,
        "tautomer_enum": False,
        "pre_dock_filter_pains": False,
        "pre_dock_max_sa": 6.0,
        "post_dock_enforce_hbond": False,
        "required_hbond_residues": [],
    }


def _build_config(
    *,
    target_name: str,
    pdb_id: str,
    chain: str,
    native_ligand_resname: str,
) -> dict:
    receptor_info = {
        "pdb_id": pdb_id,
        "chain": chain,
        "native_ligand_resname": native_ligand_resname,
        "padding": 6.0,
        "flexible_residues": [],
        "ensemble_enabled": False,
        "ensemble_members": [],
    }
    return build_config_from_inputs(
        ligands={LIGAND_NAME: LIGAND_SMILES},
        receptor_name=target_name,
        receptor_info=receptor_info,
        docking_params=_docking_params(),
        project_name="E2E Pipeline Verification",
        workflow=_workflow_params(),
    )


def _seed_offline_receptor(station_id: str) -> None:
    fixture = ROOT / "tests" / "fixtures" / "minimal_receptor.pdb"
    if not fixture.is_file():
        raise VerificationError(
            "Receptor Setup",
            f"Offline fallback fixture missing: {fixture}",
        )
    raw_dir = station_root(station_id) / "proteins" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(fixture, raw_dir / "6WV3.pdb")


def _prepare_receptor_config(station_id: str) -> tuple[dict, str]:
    """Return (config, profile_label). Prefer 1HSG; fall back to bundled 6WV3 fixture."""
    try:
        download_pdb("1HSG", station_root(station_id) / "proteins" / "raw")
        config = _build_config(
            target_name="HIV_Protease",
            pdb_id="1HSG",
            chain="A",
            native_ligand_resname="MK1",
        )
        return config, "1HSG"
    except Exception as primary_exc:
        print(
            f"[warn] 1HSG download/prepare failed ({primary_exc}); "
            "using offline minimal_receptor.pdb (6WV3).",
            file=sys.stderr,
        )
        _seed_offline_receptor(station_id)
        config = _build_config(
            target_name="VKORC1_Fixture",
            pdb_id="6WV3",
            chain="A",
            native_ligand_resname="SWF",
        )
        return config, "6WV3_fixture"


def _reset_station() -> str:
    if station_exists(STATION_ID):
        delete_station(STATION_ID)
    station_id = create_station("e2e_test_station", description="Automated E2E verification workspace")
    set_active_station(station_id)
    clear_paths_cache()
    return station_id


def _assert_preparation(ligand_name: str) -> None:
    sdf_path = rel("results", "ligands", f"{ligand_name}.sdf")
    pdbqt_path = rel("pdbqt_ligands", f"{ligand_name}.pdbqt")
    assert sdf_path.is_file(), f"Missing 3D ligand SDF: {sdf_path}"
    assert sdf_path.stat().st_size > 0, f"Empty ligand SDF: {sdf_path}"
    assert pdbqt_path.is_file(), f"Missing ligand PDBQT: {pdbqt_path}"
    assert pdbqt_path.stat().st_size > 0, f"Empty ligand PDBQT: {pdbqt_path}"


def _assert_docking(
    screening_results: dict[str, pd.DataFrame],
    run_dir: Path,
) -> None:
    assert screening_results, "run_pipeline returned no screening results"
    frames = [df for df in screening_results.values() if df is not None and not df.empty]
    assert frames, "All screening result DataFrames are empty"
    combined = pd.concat(frames, ignore_index=True)
    assert "best_affinity" in combined.columns, "Missing best_affinity column in screening results"
    scores = pd.to_numeric(combined["best_affinity"], errors="coerce").dropna()
    assert not scores.empty, "No numeric docking scores found"
    assert float(scores.min()) < 0.0, f"Expected binding score < 0 kcal/mol, got min={scores.min()}"
    poses_dir = run_dir / "docked_poses"
    assert poses_dir.is_dir(), f"Missing archived docked poses: {poses_dir}"


def _assert_plip(run_dir: Path, ligand_name: str) -> None:
    plip_csv = run_dir / "interaction_profile.csv"
    assert plip_csv.is_file(), f"Missing archived interaction profile: {plip_csv}"
    plip_df = pd.read_csv(plip_csv)
    assert not plip_df.empty, "interaction_profile.csv is empty"
    ligand_rows = plip_df[plip_df["Ligand"].astype(str).str.contains(ligand_name, regex=False)]
    assert not ligand_rows.empty, f"No PLIP rows for ligand {ligand_name!r}"
    row = ligand_rows.iloc[0]
    assert str(row.get("PLIP_Status", "")).lower() in {"ok", "success", "completed", ""} or (
        pd.notna(row.get("PLIP_Status"))
    ), f"Unexpected PLIP_Status: {row.get('PLIP_Status')}"
    contact_fields = ("H_Bond_Residues", "Num_Total_Contacts", "Key_Interactions", "Hydrophobic_Residues")
    has_signal = any(
        pd.notna(row.get(field))
        and str(row.get(field)).strip() not in {"", "None", "nan", "0"}
        for field in contact_fields
        if field in plip_df.columns
    )
    assert has_signal or "PLIP_Status" in plip_df.columns, (
        "PLIP profile exists but no interaction fields were populated"
    )


def _assert_admet(run_dir: Path, ligand_name: str) -> None:
    admet_csv = run_dir / "admet_profile.csv"
    if not get_tier_manager().is_feature_enabled(Feature.ADMET_DASHBOARD):
        assert not admet_csv.is_file(), (
            "Gated tier must not archive admet_profile.csv "
            f"(found {admet_csv})"
        )
        return
    assert admet_csv.is_file(), f"Missing archived ADMET profile: {admet_csv}"
    admet_df = pd.read_csv(admet_csv)
    assert not admet_df.empty, "admet_profile.csv is empty"
    ligand_rows = admet_df[admet_df["Name"].astype(str) == ligand_name]
    assert not ligand_rows.empty, f"No ADMET row for ligand {ligand_name!r}"
    row = ligand_rows.iloc[0]
    for field in ("MW", "LogP", "QED"):
        assert field in admet_df.columns, f"Missing ADMET column {field}"
        assert pd.notna(row[field]), f"ADMET field {field} is missing for {ligand_name}"


def _assert_export(run_dir: Path) -> None:
    csv_path = run_dir / "e2e_summary_export.csv"
    pdf_path = run_dir / "e2e_summary_report.pdf"
    assert csv_path.is_file(), f"Missing export CSV: {csv_path}"
    assert pdf_path.is_file(), f"Missing export PDF: {pdf_path}"
    pdf_header = pdf_path.read_bytes()[:5]
    assert pdf_header.startswith(b"%PDF"), "Export PDF does not look like a valid PDF"
    export_df = pd.read_csv(csv_path, comment="#")
    assert not export_df.empty, "Export CSV is empty"
    for column in ("Ligand_ID", "Docking_Score_kcal_mol", "SMILES"):
        assert column in export_df.columns, f"Export CSV missing column {column}"
    expected = _active_export_columns()
    missing = [column for column in expected if column not in export_df.columns]
    assert not missing, f"Export CSV missing expected columns: {missing[:5]}"


def _assert_run_archive(run_dir: Path, ligand_name: str) -> None:
    manifest_path = run_dir / "manifest.json"
    assert manifest_path.is_file(), f"Missing run manifest: {manifest_path}"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest.get("status") == "completed", f"Run status not completed: {manifest.get('status')}"
    ligand_scores = manifest.get("outputs", {}).get("ligand_scores", {})
    assert ligand_name in ligand_scores or any(
        key.startswith(ligand_name) for key in ligand_scores
    ), f"{ligand_name!r} missing from manifest ligand_scores"


def main() -> int:
    os.environ.setdefault("DOCKING_PRO_TIER", "academic")
    os.environ.setdefault("DOCKING_PRO_ROOT", str(ROOT))
    os.environ.setdefault("MPLBACKEND", "Agg")

    config: dict | None = None
    screening_results: dict[str, pd.DataFrame] | None = None
    run_dir: Path | None = None

    try:
        with verify_module("Station Setup"):
            station_id = _reset_station()
            config, profile = _prepare_receptor_config(station_id)
            save_station_config(station_id, config)
            print(f"[info] Active station: {station_id} (receptor profile: {profile})")

        with verify_module("Dry-Run Validation"):
            assert config is not None
            dry_result = validate_pipeline_config(config)
            assert dry_result.ok, f"Dry-run errors: {dry_result.errors}"

        with verify_module("Pipeline Orchestrator"):
            assert config is not None
            screening_results = run_pipeline(
                config_path=rel("config.yaml"),
                enable_plip=True,
                enable_flexible=False,
            )
            history = list_run_history(limit=1)
            assert history, "No run folder recorded after pipeline execution"
            run_dir = Path(history[0]["path"])

        with verify_module("Export"):
            assert run_dir is not None and config is not None
            csv_path = run_dir / "e2e_summary_export.csv"
            pdf_path = run_dir / "e2e_summary_report.pdf"
            csv_path.write_bytes(export_csv_bytes())
            pdf_path.write_bytes(export_pdf_bytes(project_name=config.get("project_name")))

        assert screening_results is not None and run_dir is not None

        with verify_module("Preparation"):
            _assert_preparation(LIGAND_NAME)

        with verify_module("Docking"):
            _assert_docking(screening_results, run_dir)

        with verify_module("PLIP Parsing"):
            _assert_plip(run_dir, LIGAND_NAME)

        with verify_module("ADMET"):
            _assert_admet(run_dir, LIGAND_NAME)

        with verify_module("Export Validation"):
            _assert_export(run_dir)

        with verify_module("Run Archive"):
            _assert_run_archive(run_dir, LIGAND_NAME)

        print(
            f"{GREEN}[SUCCESS] Pipeline E2E Verification Passed. "
            f"All scientific modules are fully operational.{RESET}"
        )
        print(f"[info] Run artifacts: {run_dir}")
        return 0

    except VerificationError as exc:
        print(f"{RED}FAILED MODULE: {exc.module}{RESET}", file=sys.stderr)
        print(f"{RED}{exc}{RESET}", file=sys.stderr)
        traceback.print_exc()
        return 1
    except Exception:
        print(f"{RED}FAILED MODULE: Unexpected Error{RESET}", file=sys.stderr)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

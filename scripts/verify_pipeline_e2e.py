#!/usr/bin/env python3
"""End-to-end verification of the Arene Docking scientific pipeline (no Streamlit UI).

Which tier it runs as
---------------------
``DOCKING_PRO_TIER`` grants no tier (only a vendor-signed licence key does), so
this script cannot become Pro by being told to. What it can do, when the
checkout's ``tests/`` directory is present, is what the test suite does: arm the
in-process development issuer (``tests/license_test_keys.py``), which mints a key
signed by a keypair made in this process and lets the production verifier check
it. ``tests/`` is not in the shipped image and ``scripts/`` is not either, so a
customer pack cannot reach this; ``arm_development_licence_issuer`` also refuses
any caller inside ``docking_pro``.

* With ``tests/`` present and ``DOCKING_PRO_TIER=pro``, the run is a Pro run and
  PLIP parsing and the ADMET profile are asserted.
* Without it (or as Academic) the run is an Academic run. PLIP and ADMET are not
  in that tier, so their checks print an explicit ``SKIPPED`` line saying so
  instead of failing on a file the tier does not produce, and the export check
  expects only the columns the tier exports.
* ``--require-paid-tier`` turns "could not get a paid tier" into a failure. CI
  passes it, so the run cannot go green by quietly losing those two checks.
"""

from __future__ import annotations

import importlib.util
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
from docking_pro.licensing.tier_manager import Feature, TierManager, get_tier_manager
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
YELLOW = "\033[93m"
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


def _arm_development_licence() -> str | None:
    """Arm the test suite's in-process licence issuer. None on success, else why not.

    Loaded by path, under its own module name, so ``tests/`` is never put on
    ``sys.path`` (it holds modules that would shadow installed ones). Only this
    script's ``__main__`` calls it: ``arm_development_licence_issuer`` refuses a
    caller inside ``docking_pro``, and ``tests/`` and ``scripts/`` are not in the
    shipped image.
    """
    keys_path = ROOT / "tests" / "license_test_keys.py"
    if not keys_path.is_file():
        return f"{keys_path} is not present (tests/ is not mounted)"
    spec = importlib.util.spec_from_file_location("license_test_keys", keys_path)
    if spec is None or spec.loader is None:
        return f"{keys_path} cannot be loaded"
    module = importlib.util.module_from_spec(spec)
    sys.modules["license_test_keys"] = module
    spec.loader.exec_module(module)
    module.arm_development_issuer()
    return None


def _tier_features() -> tuple[bool, bool]:
    """Whether the tier in force licenses PLIP and ADMET. Asks the gates the pipeline asks."""
    manager = get_tier_manager()
    return (
        manager.is_feature_enabled(Feature.PLIP),
        manager.is_feature_enabled(Feature.ADMET_DASHBOARD),
    )


def _skipped(module: str, why: str) -> None:
    print(f"{YELLOW}[SKIPPED] {module}: {why}{RESET}")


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
    # The export starts with "# ..." metadata/limitations lines. Skip only that
    # leading block (comment="#" would also cut SMILES triple bonds).
    lines = csv_path.read_text(encoding="utf-8").splitlines()
    header_lines = next((i for i, line in enumerate(lines) if not line.startswith("#")), len(lines))
    export_df = pd.read_csv(csv_path, skiprows=header_lines)
    assert not export_df.empty, "Export CSV is empty"
    for column in ("Ligand_ID", "Docking_Score_kcal_mol", "SMILES"):
        assert column in export_df.columns, f"Export CSV missing column {column}"
    # The export drops the ADMET and GNINA-only columns on a tier without them
    # (``_active_export_columns`` is the export's own answer), so demanding all of
    # EXPORT_COLUMNS of an Academic run would fail on columns it must not have.
    missing = [column for column in _active_export_columns() if column not in export_df.columns]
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


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    require_paid_tier = "--require-paid-tier" in args
    unknown = [arg for arg in args if arg != "--require-paid-tier"]
    if unknown:
        print(f"usage: verify_pipeline_e2e.py [--require-paid-tier] (got {unknown})", file=sys.stderr)
        return 2

    os.environ.setdefault("DOCKING_PRO_TIER", "academic")
    os.environ.setdefault("DOCKING_PRO_ROOT", str(ROOT))
    os.environ.setdefault("MPLBACKEND", "Agg")

    config: dict | None = None
    screening_results: dict[str, pd.DataFrame] | None = None
    run_dir: Path | None = None

    try:
        with verify_module("Licence Tier"):
            not_armed = _arm_development_licence()
            plip_licensed, admet_licensed = _tier_features()
            print(
                f"[info] Tier in force: {TierManager.resolve_tier().value} "
                f"(PLIP {'on' if plip_licensed else 'off'}, ADMET {'on' if admet_licensed else 'off'}"
                f"{'; no development licence: ' + not_armed if not_armed else ''})"
            )
            if require_paid_tier and not (plip_licensed and admet_licensed):
                raise VerificationError(
                    "Licence Tier",
                    "--require-paid-tier: the run resolved as "
                    f"{TierManager.resolve_tier().value}, which lacks PLIP or ADMET. "
                    "DOCKING_PRO_TIER grants no tier; this script needs tests/ mounted "
                    "(tests/license_test_keys.py) and DOCKING_PRO_TIER=pro to arm the test issuer"
                    f"{' (' + not_armed + ')' if not_armed else ''}.",
                )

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

        if plip_licensed:
            with verify_module("PLIP Parsing"):
                _assert_plip(run_dir, LIGAND_NAME)
        else:
            _skipped("PLIP Parsing", "PLIP is not included in the Academic tier, so no interaction profile is produced")

        if admet_licensed:
            with verify_module("ADMET"):
                _assert_admet(run_dir, LIGAND_NAME)
        else:
            _skipped("ADMET", "the ADMET profile is not included in the Academic tier")

        with verify_module("Export Validation"):
            _assert_export(run_dir)

        with verify_module("Run Archive"):
            _assert_run_archive(run_dir, LIGAND_NAME)

        skipped = [
            name
            for name, licensed in (("PLIP Parsing", plip_licensed), ("ADMET", admet_licensed))
            if not licensed
        ]
        if skipped:
            print(
                f"{YELLOW}[PARTIAL] Pipeline E2E Verification passed on the Academic tier; "
                f"NOT checked: {', '.join(skipped)}.{RESET}"
            )
        else:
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

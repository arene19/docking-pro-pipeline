"""Batch 26 Chat 1 focused regressions (ops / export / tier / PDB)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_verify_release_warns_when_desktop_smoke_not_executable() -> None:
    """P10-11: Docker available but verify_desktop_launch.sh missing → else-warn."""
    text = (ROOT / "scripts" / "verify-release.sh").read_text(encoding="utf-8")
    assert "verify_desktop_launch.sh missing or not executable" in text
    assert "desktop smoke skipped" in text


def test_requirements_txt_documents_plip_install_order() -> None:
    """P10-07: bare plip removed; install-order comment points at Docker path."""
    text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "\nplip\n" not in text and not text.strip().endswith("plip")
    assert "no-build-isolation" in text
    assert "openbabel-wheel" in text
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "pip install --no-cache-dir plip --no-build-isolation" in docker


def test_stereo_export_fields_multi_center_ligand() -> None:
    """P2-011: multi-center SMILES populate Stereocenters + Stereo_Warning."""
    from docking_pro.export.report_export import _stereo_export_fields

    # Ephedrine-like scaffold with two tetrahedral centers (assigned).
    smiles = "C[C@H](O)[C@H](C)N"
    summary, warning = _stereo_export_fields(smiles)
    assert "atom" in summary
    assert ":" in summary
    assert warning
    assert "lowest-index" in warning.lower() or "chiral centers" in warning.lower()


def test_build_export_dataframe_includes_stereo_columns(tmp_path, monkeypatch) -> None:
    """P2-011: CSV/Excel export columns include Stereocenters / Stereo_Warning."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel
    from docking_pro.export.report_export import EXPORT_COLUMNS, build_export_dataframe

    get_project_root.cache_clear()
    clear_paths_cache()
    multi = "C[C@H](O)[C@H](C)N"
    pose_dir = rel("results", "docked_poses", "T1")
    pose_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "ligand_name": "ephedrine_like",
                "best_affinity": -7.5,
                "success": True,
                "Target": "T1",
                "scoring_engine": "vina",
            }
        ]
    ).to_csv(pose_dir / "T1_screening_results.csv", index=False)
    pd.DataFrame(
        [
            {
                "Name": "ephedrine_like",
                "SMILES": multi,
                "MW": 165.0,
                "LogP": 1.0,
                "QED": 0.5,
                "Lipinski": True,
            }
        ]
    ).to_csv(rel("results", "admet_profile.csv"), index=False)

    df = build_export_dataframe(collapse_by_parent=False)
    assert "Stereocenters" in EXPORT_COLUMNS
    assert "Stereo_Warning" in EXPORT_COLUMNS
    assert "Stereocenters" in df.columns
    assert not df.empty, f"export df empty; columns={list(df.columns)}"
    row = df[df["Ligand_ID"] == "ephedrine_like"].iloc[0]
    assert "atom" in str(row["Stereocenters"])
    assert str(row["Stereo_Warning"])


def test_tier_comparison_rows_cover_customer_facing_features() -> None:
    """P5-009: upgrade_panel table data includes every Feature enum member."""
    from docking_pro.licensing.tier_manager import Feature
    from docking_pro.ui.components.upgrade_panel import TIER_COMPARISON_ROWS

    featured = {row[4] for row in TIER_COMPARISON_ROWS if row[4] is not None}
    assert featured == set(Feature)


def test_normalize_rcsb_pdb_id() -> None:
    """P5-012: RCSB PDB IDs must be exactly 4 alphanumeric characters."""
    from docking_pro.ui.components.receptor_input import normalize_rcsb_pdb_id

    assert normalize_rcsb_pdb_id("6wv3") == ("6WV3", None)
    pdb_id, warn = normalize_rcsb_pdb_id("TOOLONG")
    assert pdb_id == "6WV3"
    assert warn is not None
    assert normalize_rcsb_pdb_id("")[0] == "6WV3"


def test_desktop_capabilities_drop_shell_execute_spawn() -> None:
    """P9-008: unused shell:allow-execute / allow-spawn removed."""
    text = (ROOT / "desktop" / "src-tauri" / "capabilities" / "default.json").read_text(
        encoding="utf-8"
    )
    assert "shell:allow-execute" not in text
    assert "shell:allow-spawn" not in text
    assert "shell:allow-open" in text


def test_customer_install_documents_mplconfigdir_and_rel_fallback() -> None:
    """P11-009 / P11-010: ops note on shared MPLCONFIGDIR and paths.rel() fallback."""
    text = (ROOT / "CUSTOMER_INSTALL.md").read_text(encoding="utf-8")
    assert "MPLCONFIGDIR=/tmp/matplotlib" in text
    assert "paths.rel()" in text
    assert "active station" in text.lower() or "DOCKING_PRO_STATION" in text


def test_a_docked_stereoisomer_keeps_its_own_cip_label(tmp_path, monkeypatch) -> None:
    """KNOWN-PROBLEMS #142: the stereo columns read the docked species, not the parent."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel
    from docking_pro.export.report_export import build_export_dataframe

    get_project_root.cache_clear()
    clear_paths_cache()
    pose_dir = rel("results", "docked_poses", "T1")
    pose_dir.mkdir(parents=True)
    pd.DataFrame(
        [{"ligand_name": "cmpd_R", "best_affinity": -7.5, "success": True, "Target": "T1", "scoring_engine": "vina"}]
    ).to_csv(pose_dir / "T1_screening_results.csv", index=False)
    # Only the PARENT has a descriptor row, and its structure marks no stereo.
    pd.DataFrame(
        [{"Name": "cmpd", "SMILES": "CC(O)CN", "MW": 75.0, "LogP": -0.5, "QED": 0.4, "Lipinski": True}]
    ).to_csv(rel("results", "admet_profile.csv"), index=False)
    # The station knows the docked R species.
    rel("config.yaml").write_text("ligands:\n  cmpd_R: C[C@@H](O)CN\n", encoding="utf-8")

    df = build_export_dataframe(collapse_by_parent=False)
    row = df[df["Ligand_ID"] == "cmpd_R"].iloc[0]
    assert "R" in str(row["Stereocenters"]) or "S" in str(row["Stereocenters"]), row["Stereocenters"]
    assert "unassigned" not in str(row["Stereocenters"])

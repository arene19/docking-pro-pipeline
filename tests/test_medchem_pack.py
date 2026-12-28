"""Tests for Results medchem / investor pack (no live docking / ChimeraX)."""

from __future__ import annotations

from license_test_keys import install_test_keypair

import base64
import io
import zipfile
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
from pypdf import PdfReader

from docking_pro.export.medchem_pack import (
    TOP_N_DEFAULT,
    build_medchem_methods_block,
    build_medchem_pack_pdf,
    build_medchem_pack_zip,
    clamp_top_n,
)
from docking_pro.licensing.tier_manager import Feature, TierManager

_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _pdf_text(pdf_bytes: bytes) -> str:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, TOP_N_DEFAULT),
        (3, 5),
        (10, 10),
        (25, 20),
        ("12", 12),
    ],
)
def test_clamp_top_n(raw, expected) -> None:
    assert clamp_top_n(raw) == expected


@pytest.mark.parametrize("tier", ["pro", "enterprise"])
def test_medchem_pack_enabled_on_pro_plus(monkeypatch, tier: str) -> None:
    from docking_pro.licensing.license_manager import generate_license_key
    from docking_pro.licensing.tier_manager import ProductTier

    install_test_keypair(monkeypatch)
    monkeypatch.setenv(
        "DOCKING_PRO_LICENSE_KEY",
        generate_license_key(ProductTier.PRO if tier == "pro" else ProductTier.ENTERPRISE),
    )
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    assert TierManager.from_env().is_feature_enabled(Feature.MEDCHEM_PACK) is True


def test_medchem_pack_disabled_on_academic(monkeypatch) -> None:
    # Customer/prebuilt + a Pro license in the shell must not leak into this check.
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    assert TierManager.from_env().is_feature_enabled(Feature.MEDCHEM_PACK) is False


def test_methods_block_includes_redock_and_disclaimer(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MedchemTest")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    results = tmp_path / "workspaces" / "MedchemTest" / "results"
    results.mkdir(parents=True, exist_ok=True)
    (results / "redocking_validation.json").write_text(
        '{"VKORC1": {"target_name": "VKORC1", "status": "pass", "rmsd_angstrom": 1.25}}',
        encoding="utf-8",
    )

    config = {
        "docking_params": {
            "scoring_engine": "vina",
            "exhaustiveness": 8,
            "num_modes": 9,
        },
        "receptors": {
            "VKORC1": {
                "active": True,
                "force_center": [10.0, 20.0, 30.0],
                "force_size": [20.0, 20.0, 20.0],
            }
        },
        "ligands": {"lig_a": {}},
        "workflow": {},
    }

    text = build_medchem_methods_block(config, target_names=["VKORC1"])

    assert "AutoDock Vina" in text or "vina" in text.lower()
    assert "box center" in text.lower() or "10.00" in text
    assert "1.25" in text
    assert "approximate ranking" in text.lower() or "Docking scores" in text
    assert "communication aid" in text.lower()


@patch("docking_pro.export.medchem_pack.build_export_dataframe")
@patch("docking_pro.export.medchem_pack.rel")
def test_pack_pdf_and_zip_without_plip(mock_rel, mock_export_df, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MedchemTest")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    root = tmp_path / "workspaces" / "MedchemTest"
    plots = root / "results" / "plots"
    plots.mkdir(parents=True, exist_ok=True)
    # Intentionally no heatmap — pack must still succeed.
    (root / "figures").mkdir(parents=True, exist_ok=True)
    affinity = root / "figures" / "VKORC1_affinities.png"
    affinity.write_bytes(_TINY_PNG)

    mock_rel.side_effect = lambda *parts: root / Path(*parts)
    mock_export_df.return_value = pd.DataFrame(
        [
            {
                "Ligand_ID": "warfarin_S",
                "Target": "VKORC1",
                "Docking_Score_kcal_mol": -8.06,
                "CNN_Affinity_kcal_mol": None,
                "SMILES": "CC(=O)Oc1ccccc1C(=O)O",
                "Scoring_Engine": "vina",
            },
            {
                "Ligand_ID": "aspirin",
                "Target": "VKORC1",
                "Docking_Score_kcal_mol": -7.11,
                "CNN_Affinity_kcal_mol": None,
                "SMILES": "CC(=O)Oc1ccccc1C(=O)O",
                "Scoring_Engine": "vina",
            },
        ]
    )

    config = {
        "docking_params": {"scoring_engine": "vina", "exhaustiveness": 8},
        "receptors": {"VKORC1": {"active": True, "native_ligand_resname": "WF1"}},
        "ligands": {"warfarin_S": {}, "aspirin": {}},
        "workflow": {},
    }

    with patch("docking_pro.export.medchem_pack._resolve_context") as mock_ctx:
        mock_ctx.return_value = {
            "docking_params": config["docking_params"],
            "receptors": config["receptors"],
            "receptor_names": ["VKORC1"],
            "ligand_count": 2,
            "workflow": {},
            "environment": {},
            "run_id": "run_test",
            "warning_count": 0,
        }
        with patch("docking_pro.export.medchem_pack.build_export_metadata") as mock_meta:
            mock_meta.return_value = {
                "app_version": "1.0.1",
                "tier": "pro",
                "run_id": "run_test",
                "generated_at": "2026-07-13 12:00:00 UTC",
            }
            pdf_bytes = build_medchem_pack_pdf(
                "MedchemTest",
                view_scope="all",
                top_n=5,
                config=config,
            )
            zip_bytes = build_medchem_pack_zip(
                "MedchemTest",
                view_scope="all",
                top_n=5,
                config=config,
                pdf_filename="test_medchem_pack.pdf",
            )

    assert pdf_bytes.startswith(b"%PDF")
    text = _pdf_text(pdf_bytes)
    assert "Medchem pack" in text
    assert "warfarin_S" in text
    assert "aspirin" in text
    assert "PLIP" in text or "interaction" in text.lower()
    assert "communication aid" in text.lower() or "not clinical" in text.lower()

    assert zip_bytes[:2] == b"PK"
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = zf.namelist()
        assert "test_medchem_pack.pdf" in names
        assert "README.txt" in names
        assert any(n.startswith("png/") for n in names)


@patch("docking_pro.export.medchem_pack.build_export_dataframe")
@patch("docking_pro.export.medchem_pack.rel")
def test_pack_embeds_heatmap_when_present(mock_rel, mock_export_df, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MedchemTest")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    root = tmp_path / "workspaces" / "MedchemTest"
    plots = root / "results" / "plots"
    plots.mkdir(parents=True, exist_ok=True)
    heatmap = plots / "VKORC1_interaction_heatmap.png"
    heatmap.write_bytes(_TINY_PNG)

    mock_rel.side_effect = lambda *parts: root / Path(*parts)
    mock_export_df.return_value = pd.DataFrame(
        [
            {
                "Ligand_ID": "lig1",
                "Target": "VKORC1",
                "Docking_Score_kcal_mol": -9.0,
                "SMILES": "",
                "Scoring_Engine": "vina",
            }
        ]
    )

    with patch("docking_pro.export.medchem_pack._resolve_context") as mock_ctx:
        mock_ctx.return_value = {
            "docking_params": {"scoring_engine": "vina"},
            "receptors": {"VKORC1": {"active": True}},
            "receptor_names": ["VKORC1"],
            "ligand_count": 1,
            "workflow": {},
            "environment": {},
            "run_id": None,
            "warning_count": 0,
        }
        with patch("docking_pro.export.medchem_pack.build_export_metadata") as mock_meta:
            mock_meta.return_value = {
                "app_version": "1.0.1",
                "tier": "pro",
                "run_id": "n/a",
                "generated_at": "2026-07-13",
            }
            pdf_bytes = build_medchem_pack_pdf("MedchemTest", view_scope="all", top_n=5)

    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 500

"""Tests for methods export with GNINA settings."""

from __future__ import annotations

import json

import yaml

from docking_pro.export.limitations import LIMITATIONS_BULLETS
from docking_pro.export.methods_export import build_methods_paragraph


def test_methods_paragraph_mentions_gnina_when_configured(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setattr(
        "docking_pro.export.methods_export.latest_run_id",
        lambda: None,
    )
    text = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True}},
            "docking_params": {
                "scoring_engine": "gnina",
                "cnn_scoring": "rescore",
                "exhaustiveness": 16,
                "num_modes": 9,
                "energy_range": 3.0,
                "min_rmsd": 1.0,
            },
        }
    )
    assert "GNINA" in text
    assert "rescore" in text


def test_methods_paragraph_includes_random_seed(monkeypatch) -> None:
    monkeypatch.setattr(
        "docking_pro.export.methods_export.latest_run_id",
        lambda: None,
    )
    text = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True}},
            "docking_params": {
                "random_seed": 123,
                "exhaustiveness": 8,
                "num_modes": 5,
                "energy_range": 3.0,
                "min_rmsd": 1.0,
            },
        }
    )
    assert "random seed 123" in text


def test_methods_paragraph_hides_gnina_text_when_tier_disallows(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_FORCE_DOWNGRADE", "1")
    monkeypatch.setattr(
        "docking_pro.export.methods_export.latest_run_id",
        lambda: None,
    )
    text = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True}},
            "docking_params": {"scoring_engine": "gnina", "cnn_scoring": "rescore"},
        }
    )
    methods_only = text.split("Scientific limitations")[0]
    assert "Molecular docking used GNINA" not in methods_only
    assert "AutoDock Vina" in methods_only


def test_methods_paragraph_prefers_manifest_over_live_config(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MethodsManifest")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("MethodsManifest")

    station_root = tmp_path / "workspaces" / "MethodsManifest"
    run_dir = station_root / "runs" / "run_manifest_test"
    run_dir.mkdir(parents=True)
    manifest = {
        "run_id": "run_manifest_test",
        "inputs": {
            "active_ligands": ["warfarin_S"],
            "active_receptors": ["VKORC1_Human"],
            "docking_params": {
                "scoring_engine": "vina",
                "exhaustiveness": 32,
                "num_modes": 3,
                "random_seed": 99,
            },
        },
        "random_seed": 99,
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump(
            {
                "receptors": {"VKORC1_Human": {"active": True, "native_ligand_resname": "SWF"}},
                "workflow": {"physiological_protonation": True, "run_enable_plip": True},
            }
        ),
        encoding="utf-8",
    )

    live_config = {
        "ligands": {"aspirin": {"smiles": "CC"}},
        "receptors": {"OtherTarget": {"active": True}},
        "docking_params": {
            "scoring_engine": "gnina",
            "cnn_scoring": "rescore",
            "exhaustiveness": 8,
            "random_seed": 1,
        },
    }
    text = build_methods_paragraph(live_config, run_id="run_manifest_test")

    assert "Run run_manifest_test:" in text
    assert "exhaustiveness was set to 32" in text
    assert "random seed 99" in text
    assert "VKORC1_Human" in text
    assert "Molecular docking used GNINA" not in text
    assert "aspirin" not in text
    assert "Interaction profiling used PLIP." in text


def test_methods_paragraph_omits_invented_defaults_without_manifest(monkeypatch) -> None:
    monkeypatch.setattr(
        "docking_pro.export.methods_export.latest_run_id",
        lambda: None,
    )
    text = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True}},
            "docking_params": {"scoring_engine": "vina"},
        }
    )
    assert "exhaustiveness was set to 16" not in text
    assert "random seed 42" not in text
    assert "RDKit ETKDGv3" not in text


def test_methods_paragraph_includes_caveat_pointer_when_manifest_has_warnings(monkeypatch, tmp_path) -> None:
    """Batch 14: a customer reading the methods text 6 months later must be
    pointed at the run's warnings, not just silently miss them."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MethodsCaveats")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("MethodsCaveats")

    station_root = tmp_path / "workspaces" / "MethodsCaveats"
    run_dir = station_root / "runs" / "run_caveat_methods"
    run_dir.mkdir(parents=True)
    manifest = {
        "run_id": "run_caveat_methods",
        "inputs": {"active_ligands": ["lig1"], "active_receptors": ["TargetA"], "docking_params": {}},
        "warnings": ["Meeko fallback used for lig1", "Desalted lig2"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    text = build_methods_paragraph(run_id="run_caveat_methods")
    assert "See run caveats — 2 warnings recorded for this run" in text

    set_active_station(None)


def test_methods_paragraph_omits_caveat_pointer_when_no_warnings(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MethodsCleanRun")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("MethodsCleanRun")

    station_root = tmp_path / "workspaces" / "MethodsCleanRun"
    run_dir = station_root / "runs" / "run_clean_methods"
    run_dir.mkdir(parents=True)
    manifest = {
        "run_id": "run_clean_methods",
        "inputs": {"active_ligands": ["lig1"], "active_receptors": ["TargetA"], "docking_params": {}},
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    text = build_methods_paragraph(run_id="run_clean_methods")
    assert "See run caveats" not in text

    set_active_station(None)


def test_methods_paragraph_includes_limitations_block(monkeypatch) -> None:
    monkeypatch.setattr(
        "docking_pro.export.methods_export.latest_run_id",
        lambda: None,
    )
    text = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True}},
            "docking_params": {"scoring_engine": "vina", "exhaustiveness": 8},
        }
    )
    assert "Scientific limitations" in text
    snippet = " ".join(LIMITATIONS_BULLETS[0].split()[:6])
    assert snippet in text.replace("\n", " ")

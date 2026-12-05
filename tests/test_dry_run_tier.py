"""Tests for dry-run tier validation."""

from pathlib import Path

from docking_pro.pipeline.dry_run import validate_pipeline_config


def test_dry_run_rejects_gnina_on_academic(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    config = {
        "ligands": {"aspirin": {"smiles": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O", "active": True}},
        "receptors": {
            "T1": {
                "pdb_id": "6WV3",
                "chain": "A",
                "active": True,
                "native_ligand_resname": "SWF",
            }
        },
        "docking_params": {"scoring_engine": "gnina"},
        "workflow": {},
    }
    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert any("GNINA requires Pro tier" in err for err in result.errors)


def test_dry_run_rejects_tautomer_on_academic(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    config = {
        "ligands": {"aspirin": {"smiles": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O", "active": True}},
        "receptors": {
            "T1": {
                "pdb_id": "6WV3",
                "chain": "A",
                "active": True,
                "native_ligand_resname": "SWF",
            }
        },
        "docking_params": {},
        "workflow": {"tautomer_enum": True},
    }
    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert any("Tautomer enumeration requires Pro tier" in err for err in result.errors)


def test_dry_run_enforces_max_ensemble_frames(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    config = {
        "ligands": {"aspirin": {"smiles": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O", "active": True}},
        "receptors": {
            "T1": {
                "pdb_id": "6WV3",
                "chain": "A",
                "active": True,
                "ensemble_enabled": True,
                "ensemble_members": [f"frame_{i}.pdb" for i in range(21)],
            }
        },
        "docking_params": {"scoring_engine": "vina"},
        "workflow": {},
    }

    def _fake_members(_target_info):
        return [Path(f"/tmp/frame_{i}.pdb") for i in range(21)]

    monkeypatch.setattr("docking_pro.pipeline.dry_run.list_configured_ensemble_members", _fake_members)
    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert any("tier limit is 20" in err for err in result.errors)

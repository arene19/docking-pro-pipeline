"""Dry-run validation tests for covalent docking config."""

from __future__ import annotations

from pathlib import Path

from docking_pro.paths import clear_paths_cache
from docking_pro.pipeline.dry_run import validate_pipeline_config


def _covalent_config() -> dict:
    return {
        "project_name": "Covalent Test",
        "docking_params": {
            "docking_mode": "covalent",
            "scoring_engine": "vina",
        },
        "ligands": {
            "inhibitor": {
                "active": True,
                "smiles": "C=CC(=O)Nc1ccccc1",
                "warhead": "acrylamide",
            },
        },
        "receptors": {
            "EGFR": {
                "active": True,
                "pdb_id": "6WV3",
                "chain": "A",
                "native_ligand_resname": "SWF",
                "padding": 6.0,
                "covalent_residue": "A:1",
                "covalent_residue_type": "ALA",
            },
        },
    }


def _seed_pdb(tmp_path: Path) -> None:
    fixture = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    raw = tmp_path / "proteins" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    (raw / "6WV3.pdb").write_text(fixture.read_text(encoding="utf-8"), encoding="utf-8")


def _configure_tmp_root(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()


def test_dry_run_covalent_requires_pro_tier(monkeypatch, tmp_path) -> None:
    _configure_tmp_root(monkeypatch, tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    _seed_pdb(tmp_path)

    result = validate_pipeline_config(_covalent_config(), download_missing_pdb=False)
    assert not result.ok
    assert any("Pro tier" in err for err in result.errors)


def test_dry_run_covalent_rejects_gnina(monkeypatch, tmp_path) -> None:
    _configure_tmp_root(monkeypatch, tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    config = _covalent_config()
    config["docking_params"]["scoring_engine"] = "gnina"
    _seed_pdb(tmp_path)

    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert any("GNINA" in err for err in result.errors)


def test_dry_run_missing_warhead_is_none_not_acrylamide(monkeypatch, tmp_path) -> None:
    _configure_tmp_root(monkeypatch, tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    _seed_pdb(tmp_path)
    config = _covalent_config()
    del config["ligands"]["inhibitor"]["warhead"]

    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert any("warhead is (none)" in err for err in result.errors)
    assert not any("acrylamide" in err.lower() for err in result.errors)

    config["ligands"]["inhibitor"]["warhead"] = ""
    blank = validate_pipeline_config(config, download_missing_pdb=False)
    assert any("warhead is (none)" in err for err in blank.errors)


def test_dry_run_covalent_validates_residue(monkeypatch, tmp_path) -> None:
    _configure_tmp_root(monkeypatch, tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    _seed_pdb(tmp_path)

    result = validate_pipeline_config(_covalent_config(), download_missing_pdb=False)
    assert not result.ok
    assert any("ALA" in err for err in result.errors)


def test_dry_run_covalent_missing_residue(monkeypatch, tmp_path) -> None:
    _configure_tmp_root(monkeypatch, tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    config = _covalent_config()
    config["receptors"]["EGFR"]["covalent_residue"] = ""
    _seed_pdb(tmp_path)

    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert any("covalent_residue is required" in err for err in result.errors)

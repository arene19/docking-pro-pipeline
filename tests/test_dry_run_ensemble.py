"""Dry-run validation tests for ensemble docking."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from docking_pro.paths import clear_paths_cache
from docking_pro.pipeline.dry_run import validate_pipeline_config
from docking_pro.workflow.ensemble_io import extract_ensemble_zip


def _ensemble_config(members: list[str]) -> dict:
    return {
        "project_name": "Ensemble Dry Run",
        "docking_params": {"docking_mode": "standard"},
        "ligands": {"lig1": {"active": True, "smiles": "CCO"}},
        "receptors": {
            "EGFR": {
                "active": True,
                "pdb_id": "6WV3",
                "chain": "A",
                "native_ligand_resname": "SWF",
                "padding": 6.0,
                "ensemble_enabled": True,
                "ensemble_members": members,
            },
        },
    }


def _configure_tmp_root(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()


def _make_zip(count: int = 2) -> bytes:
    fixture = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    content = fixture.read_text(encoding="utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for index in range(count):
            archive.writestr(f"frame_{index}.pdb", content)
    return buffer.getvalue()


def test_dry_run_ensemble_requires_pro_tier(monkeypatch, tmp_path) -> None:
    _configure_tmp_root(monkeypatch, tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    members = extract_ensemble_zip(_make_zip(), "EGFR")
    result = validate_pipeline_config(_ensemble_config(members), download_missing_pdb=False)
    assert not result.ok
    assert any("Pro tier" in err for err in result.errors)


def test_dry_run_ensemble_validates_members(monkeypatch, tmp_path) -> None:
    _configure_tmp_root(monkeypatch, tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    members = extract_ensemble_zip(_make_zip(), "EGFR")
    result = validate_pipeline_config(_ensemble_config(members), download_missing_pdb=False)
    assert result.ok
    assert any("ensemble docking with" in msg for msg in result.messages)


def test_dry_run_ensemble_missing_members(monkeypatch, tmp_path) -> None:
    _configure_tmp_root(monkeypatch, tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    result = validate_pipeline_config(_ensemble_config([]), download_missing_pdb=False)
    assert any("at least 2 ensemble_members" in err for err in result.errors)


def _single_receptor_config(required_hbond_residues: list[str]) -> dict:
    return {
        "project_name": "Pharmacophore Dry Run",
        "workflow": {"required_hbond_residues": required_hbond_residues},
        "docking_params": {"docking_mode": "standard"},
        "ligands": {"lig1": {"active": True, "smiles": "CCO"}},
        "receptors": {
            "TEST1": {
                "active": True,
                "pdb_id": "TEST1",
                "chain": "A",
                "native_ligand_resname": "SWF",
                "padding": 6.0,
            },
        },
    }


def _stage_raw_pdb(tmp_path: Path, pdb_code: str) -> None:
    fixture = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    raw_dir = tmp_path / "proteins" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / f"{pdb_code}.pdb").write_text(fixture.read_text(encoding="utf-8"), encoding="utf-8")


def test_dry_run_rejects_invalid_hbond_token_format(monkeypatch, tmp_path) -> None:
    """P3-004: malformed pharmacophore tokens must fail fast at dry-run, not post-dock."""
    _configure_tmp_root(monkeypatch, tmp_path)
    _stage_raw_pdb(tmp_path, "TEST1")
    result = validate_pipeline_config(
        _single_receptor_config(["217A"]), download_missing_pdb=False
    )
    assert not result.ok
    assert any("Invalid required_hbond_residues token" in err for err in result.errors)


def test_dry_run_rejects_hbond_token_not_in_receptor(monkeypatch, tmp_path) -> None:
    """A well-formed chain:resnum token that doesn't exist in the receptor errors early."""
    _configure_tmp_root(monkeypatch, tmp_path)
    _stage_raw_pdb(tmp_path, "TEST1")
    result = validate_pipeline_config(
        _single_receptor_config(["A:999"]), download_missing_pdb=False
    )
    assert not result.ok
    assert any("not found in" in err for err in result.errors)


def test_dry_run_accepts_valid_chain_resnum_hbond_token(monkeypatch, tmp_path) -> None:
    _configure_tmp_root(monkeypatch, tmp_path)
    _stage_raw_pdb(tmp_path, "TEST1")
    result = validate_pipeline_config(
        _single_receptor_config(["A:1"]), download_missing_pdb=False
    )
    assert not any("required_hbond_residues" in err for err in result.errors)


def test_dry_run_ensemble_validates_flex_residues_per_member(monkeypatch, tmp_path) -> None:
    """P3-008: flexible residues must be checked on each ensemble member PDB."""
    _configure_tmp_root(monkeypatch, tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    members = extract_ensemble_zip(_make_zip(), "EGFR")
    config = _ensemble_config(members)
    config["receptors"]["EGFR"]["flexible_residues"] = ["A:999"]
    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert not result.ok
    assert any("Flexible residue A:999 not found" in err for err in result.errors)
    assert any("frame_" in err for err in result.errors)


def test_dry_run_skips_flex_residues_when_this_run_will_not_use_them(monkeypatch, tmp_path) -> None:
    """Flexible residue checks apply only when this run has flexible docking on."""
    _configure_tmp_root(monkeypatch, tmp_path)
    _stage_raw_pdb(tmp_path, "TEST1")
    config = _single_receptor_config([])
    config["workflow"]["run_enable_flexible"] = False
    config["receptors"]["TEST1"]["flexible_residues"] = ["A:999"]
    result = validate_pipeline_config(config, download_missing_pdb=False)
    text = " ".join(result.errors + result.messages)
    assert "Flexible residue" not in text
    assert "flexible side-chains" not in text

    forced = validate_pipeline_config(
        config, download_missing_pdb=False, enable_flexible=True
    )
    assert any("Flexible residue A:999 not found" in err for err in forced.errors)


def test_dry_run_checks_flex_residues_when_flexible_docking_is_on(monkeypatch, tmp_path) -> None:
    _configure_tmp_root(monkeypatch, tmp_path)
    _stage_raw_pdb(tmp_path, "TEST1")
    config = _single_receptor_config([])
    config["workflow"]["run_enable_flexible"] = True
    config["receptors"]["TEST1"]["flexible_residues"] = ["A:999"]
    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert any("Flexible residue A:999 not found" in err for err in result.errors)

    skipped = validate_pipeline_config(
        config, download_missing_pdb=False, enable_flexible=False
    )
    assert not any("Flexible residue" in err for err in skipped.errors)
    assert not any("flexible side-chains" in msg for msg in skipped.messages)


def test_dry_run_ensemble_flex_does_not_require_primary_raw_pdb(monkeypatch, tmp_path) -> None:
    """P3-008: ensemble flex validation must not crash when primary raw PDB is absent."""
    _configure_tmp_root(monkeypatch, tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    members = extract_ensemble_zip(_make_zip(), "EGFR")
    config = _ensemble_config(members)
    config["receptors"]["EGFR"]["flexible_residues"] = ["A:1"]
    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert not any("Cannot validate flexible residues" in err for err in result.errors)
    assert not any("raw PDB missing" in err for err in result.errors)

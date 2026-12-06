"""Dry-run metalloprotein checks (BETA-SCI-002 / BETA-SCI-005)."""

from __future__ import annotations

from pathlib import Path

from docking_pro.paths import clear_paths_cache
from docking_pro.pipeline.dry_run import validate_pipeline_config

FIXTURES = Path(__file__).parent / "fixtures"
MINIMAL_PDB = (FIXTURES / "minimal_receptor.pdb").read_text(encoding="utf-8")

_METAL_PDB = """\
HEADER    METAL FIXTURE
ATOM      1  N   ALA A   1      10.000  10.000  10.000  1.00 20.00           N
ATOM      2  CA  ALA A   1      11.000  10.000  10.000  1.00 20.00           C
ATOM      3  C   ALA A   1      12.000  10.000  10.000  1.00 20.00           C
ATOM      4  O   ALA A   1      12.500  11.000  10.000  1.00 20.00           O
HETATM    5  C1  SWF A 100      11.500  10.500  10.500  1.00 20.00           C
HETATM    6  C2  SWF A 100      11.700  10.700  10.700  1.00 20.00           C
HETATM    7 ZN   ZN  A 200      15.000  15.000  15.000  1.00 20.00          ZN
END
"""


def _configure(monkeypatch, tmp_path) -> Path:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    raw_dir = tmp_path / "proteins" / "raw"
    raw_dir.mkdir(parents=True)
    pdb_path = raw_dir / "1MET.pdb"
    pdb_path.write_text(_METAL_PDB, encoding="utf-8")
    return pdb_path


def _metal_config(**receptor_overrides) -> dict:
    receptor = {
        "active": True,
        "pdb_id": "1MET",
        "chain": "A",
        "native_ligand_resname": "SWF",
        "padding": 6.0,
    }
    receptor.update(receptor_overrides)
    return {
        "project_name": "Metal Dry Run",
        "docking_params": {"docking_mode": "standard"},
        "ligands": {"lig1": {"active": True, "smiles": "CCO"}},
        "receptors": {"Metallo": receptor},
    }


def test_dry_run_metals_hard_fail_when_prep_strips(monkeypatch, tmp_path) -> None:
    """BETA-SCI-002: metals are errors when retain_heterogens is false (default)."""
    _configure(monkeypatch, tmp_path)
    result = validate_pipeline_config(_metal_config(), download_missing_pdb=False)
    assert not result.ok
    assert any("metalloprotein ions detected" in err and "Metallo" in err for err in result.errors)


def test_dry_run_metals_warn_when_retain_heterogens(monkeypatch, tmp_path) -> None:
    """BETA-SCI-002: keeping ions downgrades metals to a non-blocking message.

    The legacy ``retain_heterogens`` flag now resolves through
    ``ReceptorPrepPolicy`` (ions=keep), so the message names the policy rather
    than the flag.
    """
    _configure(monkeypatch, tmp_path)
    result = validate_pipeline_config(
        _metal_config(retain_heterogens=True),
        download_missing_pdb=False,
    )
    assert result.ok
    assert not any("metalloprotein" in err for err in result.errors)
    assert any("policy keeps ions" in msg for msg in result.messages)


def test_dry_run_metals_warn_when_prep_ions_kept(monkeypatch, tmp_path) -> None:
    """The new per-category setting must satisfy the metal gate on its own."""
    _configure(monkeypatch, tmp_path)
    config = _metal_config()
    for entry in config["receptors"].values():
        entry["prep_ions"] = "keep"
    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert result.ok
    assert not any("metalloprotein" in err for err in result.errors)
    assert any("policy keeps ions" in msg for msg in result.messages)


def test_dry_run_ensemble_metals_checked_per_member(monkeypatch, tmp_path) -> None:
    """BETA-SCI-005: ensemble member PDBs get metal detection."""
    import io
    import zipfile

    from docking_pro.workflow.ensemble_io import extract_ensemble_zip

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    clear_paths_cache()

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("frame_0.pdb", _METAL_PDB)
        archive.writestr("frame_1.pdb", _METAL_PDB)
    members = extract_ensemble_zip(buffer.getvalue(), "Metallo")

    config = {
        "project_name": "Ensemble Metal Dry Run",
        "docking_params": {"docking_mode": "standard"},
        "ligands": {"lig1": {"active": True, "smiles": "CCO"}},
        "receptors": {
            "Metallo": {
                "active": True,
                "pdb_id": "1MET",
                "chain": "A",
                "native_ligand_resname": "SWF",
                "padding": 6.0,
                "ensemble_enabled": True,
                "ensemble_members": members,
            }
        },
    }
    result = validate_pipeline_config(config, download_missing_pdb=False)
    metal_errors = [err for err in result.errors if "metalloprotein ions detected" in err]
    assert len(metal_errors) >= 2
    assert any("frame_0" in err or "frame_1" in err for err in metal_errors)

"""Tests for ChimeraX export path resolution and MODEL parsing (P12-002)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
import yaml

from docking_pro.viz.chimerax_export import (
    _compound_name_from_screening,
    _parse_model_number,
    _relative_path,
    extract_ligand_only,
    parse_ligand_selection,
    sanitize_environment,
)


@pytest.mark.parametrize(
    "line,expected",
    [
        ("MODEL     1\n", 1),
        ("MODEL     2\n", 2),
        ("MODEL abc\n", None),
        ("ATOM      1\n", None),
        ("ENDMDL\n", None),
    ],
)
def test_parse_model_number(line: str, expected: int | None) -> None:
    assert _parse_model_number(line) == expected


def test_relative_path_is_portable_between_dirs(tmp_path) -> None:
    base = tmp_path / "vis" / "TargetA"
    base.mkdir(parents=True)
    receptor = tmp_path / "proteins" / "TargetA.pdb"
    receptor.parent.mkdir(parents=True)
    receptor.write_text("ATOM\n", encoding="utf-8")

    rel_path = _relative_path(base, receptor)
    assert rel_path == "../../proteins/TargetA.pdb"
    assert (base / rel_path).resolve() == receptor.resolve()


def test_compound_name_from_screening_prefers_csv_ligand_name(tmp_path) -> None:
    dock_path = tmp_path / "warfarin_S_VKORC1_docked.pdbqt"
    dock_path.write_text("MODEL 1\nENDMDL\n", encoding="utf-8")
    screening = pd.DataFrame({"ligand_name": ["warfarin_S"], "best_affinity": [-8.0]})
    name = _compound_name_from_screening(dock_path, "VKORC1", screening)
    assert name == "warfarin_S"


def test_compound_name_from_screening_falls_back_to_stem_pattern(tmp_path) -> None:
    dock_path = tmp_path / "aspirin_TargetA_docked.pdbqt"
    dock_path.write_text("MODEL 1\nENDMDL\n", encoding="utf-8")
    name = _compound_name_from_screening(dock_path, "TargetA", pd.DataFrame())
    assert name == "aspirin"


def test_extract_ligand_only_keeps_first_model_and_skips_protein(tmp_path) -> None:
    source = tmp_path / "pose.pdbqt"
    source.write_text(
        "MODEL     1\n"
        "HETATM    1  C   LIG A   1       0.000   0.000   0.000\n"
        "ATOM      2  CA  ALA A   2       1.000   0.000   0.000\n"
        "ENDMDL\n"
        "MODEL     2\n"
        "HETATM    3  C   LIG A   1       2.000   0.000   0.000\n"
        "ENDMDL\n",
        encoding="utf-8",
    )
    output = tmp_path / "lig_only.pdbqt"
    assert extract_ligand_only(source, output) is True
    text = output.read_text(encoding="utf-8")
    assert "HETATM    1" in text
    assert "HETATM    3" not in text
    assert "ALA" not in text


def test_extract_ligand_only_returns_false_for_empty_input(tmp_path) -> None:
    source = tmp_path / "empty.pdbqt"
    source.write_text("", encoding="utf-8")
    output = tmp_path / "out.pdbqt"
    assert extract_ligand_only(source, output) is False


def test_parse_ligand_selection() -> None:
    assert parse_ligand_selection("a,b") == {"a", "b"}
    assert parse_ligand_selection("") == set()


def test_sanitize_environment_host_mode_skips_llvmpipe(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_CHIMERAX_GL", "host")
    monkeypatch.setenv("PATH", "/usr/bin:/usr/lib/wsl/lib")
    env = sanitize_environment()
    assert env.get("GALLIUM_DRIVER") != "llvmpipe"
    assert "/usr/lib/wsl/lib" in env.get("PATH", "")


def test_sanitize_environment_wsl_mode_forces_llvmpipe(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_CHIMERAX_GL", "wsl")
    monkeypatch.setenv("PATH", "/usr/bin:/usr/lib/wsl/lib")
    env = sanitize_environment()
    assert env.get("GALLIUM_DRIVER") == "llvmpipe"
    assert env.get("LIBGL_ALWAYS_SOFTWARE") == "1"
    assert "/usr/lib/wsl/lib" not in env.get("PATH", "")


def test_export_success_not_counted_when_render_fails(tmp_path, monkeypatch) -> None:
    """P7-014: headless render failure after .cxc write must not inflate success_runs."""
    from docking_pro.viz import chimerax_export

    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "receptors": {
                    "TargetA": {
                        "pdb_id": "1ABC",
                        "active": True,
                        "chain_mode": "single",
                        "chain": "A",
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    clean_dir = tmp_path / "clean"
    clean_dir.mkdir()
    (clean_dir / "TargetA.pdb").write_text("ATOM\n", encoding="utf-8")
    dock_dir = tmp_path / "dock" / "TargetA"
    dock_dir.mkdir(parents=True)
    pose = dock_dir / "lig_TargetA_docked.pdbqt"
    pose.write_text(
        "MODEL     1\nHETATM    1  C   LIG A   1       0.000   0.000   0.000\nENDMDL\n",
        encoding="utf-8",
    )
    out_dir = tmp_path / "vis"

    def _fail_render(*_args, **_kwargs):
        raise chimerax_export.subprocess.CalledProcessError(1, "chimerax", stderr="boom")

    with (
        patch.object(chimerax_export, "check_chimerax_installation", return_value="/usr/bin/chimerax"),
        patch.object(chimerax_export.subprocess, "run", side_effect=_fail_render),
        patch.object(chimerax_export, "convert_pdbqt_to_pdb", side_effect=lambda src, dst: src),
    ):
        success, total = chimerax_export.export_chimerax_visualizations(
            config_path=config_path,
            output_dir=out_dir,
            clean_dir=clean_dir,
            raw_dir=tmp_path / "raw",
            dock_dir=tmp_path / "dock",
            render_headless=True,
        )
    assert total == 1
    assert success == 0
    assert (out_dir / "TargetA" / "lig_load.cxc").is_file()

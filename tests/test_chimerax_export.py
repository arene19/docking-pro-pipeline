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


# --------------------------------------------------------------------------- audit #20


def _chimerax_station(tmp_path, receptors: dict) -> dict:
    """Lay out a config plus a protonated receptor and one pose per target."""
    config_path = tmp_path / "config.yaml"
    # sort_keys=False: safe_dump sorts by default, which silently reordered the
    # receptors and broke the "uploaded one is visited first" property below.
    config_path.write_text(
        yaml.safe_dump({"receptors": receptors}, sort_keys=False), encoding="utf-8"
    )
    clean_dir = tmp_path / "clean"
    clean_dir.mkdir(exist_ok=True)
    dock_root = tmp_path / "dock"
    for target in receptors:
        (clean_dir / f"{target}.pdb").write_text("ATOM\n", encoding="utf-8")
        dock_dir = dock_root / target
        dock_dir.mkdir(parents=True, exist_ok=True)
        (dock_dir / f"lig_{target}_docked.pdbqt").write_text(
            "MODEL     1\nHETATM    1  C   LIG A   1       0.000   0.000   0.000\nENDMDL\n",
            encoding="utf-8",
        )
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir(exist_ok=True)
    return {
        "config_path": config_path,
        "clean_dir": clean_dir,
        "raw_dir": raw_dir,
        "dock_dir": dock_root,
        "output_dir": tmp_path / "vis",
    }


def test_export_survives_an_uploaded_receptor_with_no_pdb_id(tmp_path) -> None:
    """Audit #20: an uploaded receptor must not 400 the whole station's figures.

    The upload route pops ``pdb_id`` along with the other fetch-only keys, and
    this function used to subscript it — ``KeyError('pdb_id')``, which the
    chimerax-export route turns into an HTTP 400. The loop runs over every
    receptor, so the uploaded one also took down the fetched targets beside it.
    ``Uploaded`` is first here so an unfixed tree never reaches ``Fetched``.
    """
    from docking_pro.viz import chimerax_export

    layout = _chimerax_station(
        tmp_path,
        {
            # Exactly what save_uploaded_receptor + the stale-key pop leave behind.
            "Uploaded": {
                "custom_pdb_path": str(tmp_path / "upload.pdb"),
                "source": "upload",
                "active": True,
                "padding": 8.0,
                "retain_heterogens": True,
            },
            "Fetched": {"pdb_id": "1ABC", "active": True, "chain_mode": "single", "chain": "A"},
        },
    )

    with patch.object(chimerax_export, "convert_pdbqt_to_pdb", side_effect=lambda src, dst: src):
        success, total = chimerax_export.export_chimerax_visualizations(
            render_headless=False, **layout
        )

    assert total == 2, "both receptors should have been visited"
    assert success == 2
    out_dir = layout["output_dir"]
    assert (out_dir / "Uploaded" / "lig_load.cxc").is_file()
    assert (out_dir / "Fetched" / "lig_load.cxc").is_file(), (
        "the uploaded receptor took the fetched target down with it"
    )


def test_export_still_overlays_the_crystal_when_pdb_id_is_present(tmp_path) -> None:
    """Control for audit #20: the crystal overlay itself must still happen.

    Without this, the #20 fix could have passed by never overlaying anything.
    """
    from docking_pro.viz import chimerax_export

    layout = _chimerax_station(
        tmp_path,
        {
            "Fetched": {
                "pdb_id": "1ABC",
                "native_ligand_resname": "LIG",
                "active": True,
                "chain_mode": "single",
                "chain": "A",
            }
        },
    )
    (layout["raw_dir"] / "1ABC.pdb").write_text("ATOM\n", encoding="utf-8")

    with patch.object(chimerax_export, "convert_pdbqt_to_pdb", side_effect=lambda src, dst: src):
        chimerax_export.export_chimerax_visualizations(render_headless=False, **layout)

    cxc = (layout["output_dir"] / "Fetched" / "lig_load.cxc").read_text(encoding="utf-8")
    assert "1ABC.pdb" in cxc, "the deposited crystal structure is no longer opened"


def test_export_writes_no_crystal_overlay_for_an_uploaded_receptor(tmp_path) -> None:
    """Audit #20: with no pdb_id there is no deposited structure to overlay."""
    from docking_pro.viz import chimerax_export

    layout = _chimerax_station(
        tmp_path,
        {
            "Uploaded": {
                "custom_pdb_path": str(tmp_path / "upload.pdb"),
                "native_ligand_resname": "LIG",
                "source": "upload",
                "active": True,
            }
        },
    )
    # A stray file named for the empty pdb_id must not be picked up either.
    (layout["raw_dir"] / ".pdb").write_text("ATOM\n", encoding="utf-8")

    with patch.object(chimerax_export, "convert_pdbqt_to_pdb", side_effect=lambda src, dst: src):
        chimerax_export.export_chimerax_visualizations(render_headless=False, **layout)

    cxc = (layout["output_dir"] / "Uploaded" / "lig_load.cxc").read_text(encoding="utf-8")
    assert "raw" not in cxc, f"an uploaded receptor should overlay no crystal: {cxc!r}"

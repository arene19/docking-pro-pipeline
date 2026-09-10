"""Unit tests for structure viewer PDBQT helpers (P12-001 / structure_viewer.py)."""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.ui.components.structure_viewer import (
    _count_pdbqt_models,
    _filter_pose_paths,
    _pdbqt_model_to_pdb_text,
    _pdbqt_top_pose_to_pdb,
)


def _write_sample_pdbqt(path: Path) -> None:
    path.write_text(
        "MODEL     1\n"
        "HETATM    1  C   LIG A   1       0.000   0.000   0.000  0.00  0.00    +0.000 C \n"
        "ATOM      2  CA  ALA A   2       1.000   0.000   0.000  0.00  0.00    +0.000 C \n"
        "ENDMDL\n"
        "MODEL     2\n"
        "HETATM    3  C   LIG A   1       2.000   0.000   0.000  0.00  0.00    +0.000 C \n"
        "ENDMDL\n",
        encoding="utf-8",
    )


def test_count_pdbqt_models_returns_zero_for_missing_file(tmp_path) -> None:
    assert _count_pdbqt_models(tmp_path / "missing.pdbqt") == 0


def test_count_pdbqt_models_counts_models(tmp_path) -> None:
    pdbqt = tmp_path / "pose.pdbqt"
    _write_sample_pdbqt(pdbqt)
    assert _count_pdbqt_models(pdbqt) == 2


def test_pdbqt_model_to_pdb_text_extracts_first_model_atoms(tmp_path) -> None:
    pdbqt = tmp_path / "pose.pdbqt"
    _write_sample_pdbqt(pdbqt)
    text = _pdbqt_model_to_pdb_text(pdbqt, model_index=0)
    assert text is not None
    assert "HETATM    1" in text
    assert "ATOM      2" in text
    assert "HETATM    3" not in text
    assert text.rstrip().endswith(" C")


def test_pdbqt_model_to_pdb_text_second_model(tmp_path) -> None:
    pdbqt = tmp_path / "pose.pdbqt"
    _write_sample_pdbqt(pdbqt)
    text = _pdbqt_model_to_pdb_text(pdbqt, model_index=1)
    assert text is not None
    assert "HETATM    3" in text
    assert "HETATM    1" not in text


def test_pdbqt_model_to_pdb_text_missing_file_returns_none(tmp_path) -> None:
    assert _pdbqt_model_to_pdb_text(tmp_path / "missing.pdbqt") is None


def test_pdbqt_top_pose_to_pdb_delegates_to_model_zero(tmp_path) -> None:
    pdbqt = tmp_path / "pose.pdbqt"
    _write_sample_pdbqt(pdbqt)
    assert _pdbqt_top_pose_to_pdb(pdbqt) == _pdbqt_model_to_pdb_text(pdbqt, model_index=0)


def test_filter_pose_paths_by_ligand_id_prefix() -> None:
    poses = [
        Path("warfarin_S_VKORC1_docked.pdbqt"),
        Path("aspirin_VKORC1_docked.pdbqt"),
    ]
    filtered = _filter_pose_paths(poses, ligand_id="warfarin_S")
    assert filtered == [poses[0]]


def test_filter_pose_paths_query_matches_stem() -> None:
    poses = [
        Path("warfarin_S_VKORC1_docked.pdbqt"),
        Path("aspirin_VKORC1_docked.pdbqt"),
    ]
    filtered = _filter_pose_paths(poses, query="aspirin")
    assert filtered == [poses[1]]


def test_filter_pose_paths_unknown_ligand_keeps_all() -> None:
    poses = [Path("a.pdbqt"), Path("b.pdbqt")]
    assert _filter_pose_paths(poses, ligand_id="missing") == poses

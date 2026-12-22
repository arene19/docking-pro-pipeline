"""Tests for fpocket and P2Rank pocket parsing."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from docking_pro.pipeline.pocket_detection import (
    DetectedPocket,
    parse_fpocket_output,
    parse_p2rank_output,
    pocket_to_box,
)


def test_pocket_to_box() -> None:
    pocket = DetectedPocket(
        pocket_id=1,
        score=0.5,
        center=(1.0, 2.0, 3.0),
        size=(20.0, 20.0, 20.0),
        residues=["A:217"],
    )
    box = pocket_to_box(pocket)
    assert box["center"] == (1.0, 2.0, 3.0)
    assert box["size"] == (20.0, 20.0, 20.0)


def test_parse_fpocket_output(tmp_path: Path) -> None:
    stem = "protein"
    info = tmp_path / f"{stem}_info.txt"
    info.write_text(
        "Pocket 1 :\n\tScore :  0.42\nPocket 2 :\n\tScore :  0.10\n",
        encoding="utf-8",
    )
    pockets_dir = tmp_path / f"{stem}_out" / "pockets"
    pockets_dir.mkdir(parents=True)
    pocket_file = pockets_dir / "pocket1_atm.pdb"
    pocket_file.write_text(
        "\n".join(
            [
                "ATOM      1  CA  ALA A 217      10.000  10.000  10.000  1.00  0.00           C",
                "ATOM      2  CA  ALA A 218      12.000  11.000  10.500  1.00  0.00           C",
            ]
        ),
        encoding="utf-8",
    )
    pockets = parse_fpocket_output(tmp_path, stem, padding=2.0, top_n=3)
    assert len(pockets) == 1
    assert pockets[0].pocket_id == 1
    assert pockets[0].score == 0.42
    assert np.allclose(pockets[0].center[0], 11.0, atol=0.1)


def test_parse_p2rank_output(tmp_path: Path) -> None:
    csv_path = tmp_path / "protein_predictions.csv"
    csv_path.write_text(
        "\n".join(
            [
                "name , rank, score, probability, sas_points, surf_atoms, center_x, center_y, center_z, residue_ids, surf_atom_ids",
                "pocket1 , 1, 10.40, 0.482, 67, 37, -1.5809, 8.2592, -15.3101, A_311 A_312, 1 2",
                "pocket2 , 2, 5.20, 0.200, 40, 20, 1.0, 2.0, 3.0, A_100, 3",
            ]
        ),
        encoding="utf-8",
    )
    pockets = parse_p2rank_output(csv_path, padding=5.0, top_n=2)
    assert len(pockets) == 2
    assert pockets[0].method == "p2rank"
    assert pockets[0].pocket_id == 1
    assert pockets[0].score == 10.4
    assert pockets[0].center == (-1.5809, 8.2592, -15.3101)
    assert pockets[0].residues == ["A:311", "A:312"]
    # 07#10: default_size (20.0) is already an edge length. Adding 2*padding to
    # it gave a 30 A cube here and a 32 A cube at the REST route's default
    # padding of 6.0 — past MAX_SAFE_BOX_EDGE_A.
    assert all(size == 20.0 for size in pockets[0].size)


def test_parse_p2rank_output_uses_receptor_extent_when_available(tmp_path: Path) -> None:
    """H-05 regression: box size should reflect the real pocket extent, not a fixed 20 A cube."""
    csv_path = tmp_path / "protein_predictions.csv"
    csv_path.write_text(
        "\n".join(
            [
                "name , rank, score, probability, sas_points, surf_atoms, center_x, center_y, center_z, residue_ids, surf_atom_ids",
                "pocket1 , 1, 10.40, 0.482, 67, 37, 0.0, 0.0, 0.0, A_1 A_2, 1 2",
            ]
        ),
        encoding="utf-8",
    )
    receptor_pdb = tmp_path / "receptor.pdb"
    receptor_pdb.write_text(
        "\n".join(
            [
                "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.00           C",
                "ATOM      2  CA  ALA A   2      40.000  40.000  40.000  1.00  0.00           C",
                "END",
            ]
        ),
        encoding="utf-8",
    )

    pockets = parse_p2rank_output(csv_path, padding=5.0, top_n=1, receptor_pdb=receptor_pdb)
    assert len(pockets) == 1
    # extent is (40-0) + 2*5 padding = 50 in each axis, not the fixed 30.0 A default cube
    assert all(np.isclose(size, 50.0) for size in pockets[0].size)


def test_parse_p2rank_output_falls_back_to_fixed_size_without_receptor(tmp_path: Path) -> None:
    csv_path = tmp_path / "protein_predictions.csv"
    csv_path.write_text(
        "\n".join(
            [
                "name , rank, score, probability, sas_points, surf_atoms, center_x, center_y, center_z, residue_ids, surf_atom_ids",
                "pocket1 , 1, 10.40, 0.482, 67, 37, 0.0, 0.0, 0.0, A_1 A_2, 1 2",
            ]
        ),
        encoding="utf-8",
    )

    pockets = parse_p2rank_output(csv_path, padding=5.0, top_n=1, receptor_pdb=None)
    # 07#10: the fixed fallback is the edge length itself, not edge + 2*padding.
    assert all(size == 20.0 for size in pockets[0].size)

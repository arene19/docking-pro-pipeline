"""Tests for grid box resolution."""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.pipeline.grid_box import auto_box_from_native_ligand, resolve_docking_box

FIXTURES_DIR = Path(__file__).parent / "fixtures"
MULTI_CHAIN_LIGAND_PDB = str(FIXTURES_DIR / "multi_chain_ligand.pdb")


def test_resolve_docking_box_manual_override() -> None:
    receptor_info = {
        "force_center": [1.0, 2.0, 3.0],
        "force_size": [20.0, 20.0, 20.0],
    }
    box = resolve_docking_box("dummy.pdb", receptor_info)
    assert box["center"] == (1.0, 2.0, 3.0)
    assert box["size"] == (20.0, 20.0, 20.0)


def test_resolve_docking_box_selected_pocket() -> None:
    receptor_info = {
        "selected_pocket": 1,
        "detected_pockets": [
            {
                "pocket_id": 1,
                "center": [5.0, 6.0, 7.0],
                "size": [18.0, 18.0, 18.0],
            }
        ],
    }
    box = resolve_docking_box("dummy.pdb", receptor_info)
    assert box["center"] == (5.0, 6.0, 7.0)


def test_resolve_docking_box_missing_source_raises() -> None:
    with pytest.raises(ValueError, match="Could not define a docking grid"):
        resolve_docking_box("dummy.pdb", {})


def test_auto_box_from_native_ligand_not_found_raises() -> None:
    with pytest.raises(ValueError, match="not found"):
        auto_box_from_native_ligand(MULTI_CHAIN_LIGAND_PDB, "ZZZ")


def test_auto_box_from_native_ligand_scopes_to_first_chain_only() -> None:
    """P1-013: a repeated HETATM resname across chains must not be aggregated.

    Chain A's LIG occupies a small box near the origin; chain B's LIG (same
    resname) is far away near (100, 100, 100). Aggregating both would blow up
    the box size and shift the center dramatically. The fix must scope to the
    first occurrence (chain A) only.
    """
    box = auto_box_from_native_ligand(MULTI_CHAIN_LIGAND_PDB, "LIG", padding=5.0)
    # 07#9: the centre is the bounding-box midpoint, which is what `size` is
    # derived from. Chain A's LIG spans 0..2 on each axis, so that is 1.0; the
    # old value 0.5 was the atom centroid, leaving the padding asymmetric.
    assert box["center"] == pytest.approx((1.0, 1.0, 1.0))
    assert box["size"] == pytest.approx((12.0, 12.0, 12.0))


def test_auto_box_from_native_ligand_explicit_chain_disambiguates() -> None:
    box_a = auto_box_from_native_ligand(
        MULTI_CHAIN_LIGAND_PDB, "LIG", padding=5.0, ligand_chain="A"
    )
    box_b = auto_box_from_native_ligand(
        MULTI_CHAIN_LIGAND_PDB, "LIG", padding=5.0, ligand_chain="B"
    )
    # 07#9: bounding-box midpoints, not centroids.
    assert box_a["center"] == pytest.approx((1.0, 1.0, 1.0))
    assert box_b["center"] == pytest.approx((101.0, 101.0, 101.0))
    assert box_a["center"] != box_b["center"]


def test_resolve_docking_box_native_ligand_uses_single_chain() -> None:
    receptor_info = {
        "native_ligand_resname": "LIG",
        "native_ligand_chain": "B",
    }
    box = resolve_docking_box(MULTI_CHAIN_LIGAND_PDB, receptor_info)
    # 07#9: bounding-box midpoint (chain B's LIG spans 100..102), not centroid.
    assert box["center"] == pytest.approx((101.0, 101.0, 101.0))


def test_resolve_docking_box_omitted_padding_defaults_to_six() -> None:
    """BETA-SCI-001: omitted padding must match UI/validation default of 6.0 Å."""
    from docking_pro.pipeline.grid_box import DEFAULT_GRID_PADDING

    assert DEFAULT_GRID_PADDING == 6.0
    receptor_info = {"native_ligand_resname": "LIG", "native_ligand_chain": "A"}
    box_default = resolve_docking_box(MULTI_CHAIN_LIGAND_PDB, receptor_info)
    box_explicit = resolve_docking_box(
        MULTI_CHAIN_LIGAND_PDB, {**receptor_info, "padding": 6.0}
    )
    assert box_default["size"] == pytest.approx(box_explicit["size"])
    box_five = resolve_docking_box(
        MULTI_CHAIN_LIGAND_PDB, {**receptor_info, "padding": 5.0}
    )
    assert box_default["size"] != pytest.approx(box_five["size"])


def test_auto_box_multi_copy_ligand_emits_run_warning() -> None:
    """BETA-SCI-009: multi-copy native ligand must surface in run warnings."""
    from docking_pro.pipeline.docking_engine import clear_run_warnings, consume_run_warnings

    clear_run_warnings()
    auto_box_from_native_ligand(MULTI_CHAIN_LIGAND_PDB, "LIG", padding=5.0)
    warnings = consume_run_warnings()
    assert any("occurs" in w and "LIG" in w for w in warnings)

"""Binding-site definition: which of the three sources was used, and warnings.

A wrong binding site invalidates every pose and score a run produces, and
nothing else in the output reveals it — so the source must be recorded and a
predicted (guessed) pocket must warn loudly.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.pipeline.docking_engine import clear_run_warnings, consume_run_warnings
from docking_pro.pipeline.grid_box import (
    BINDING_SITE_SOURCES,
    describe_binding_site,
    resolve_docking_box,
)

# One protein residue plus a co-crystal ligand "STI" in chain A.
PDB_WITH_LIGAND = """\
ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C
HETATM    2  C1  STI A 500      10.000  10.000  10.000  1.00 20.00           C
HETATM    3  C2  STI A 500      12.000  11.000  10.000  1.00 20.00           C
HETATM    4  N1  STI A 500      11.000  13.000  12.000  1.00 20.00           N
END
"""


@pytest.fixture()
def pdb_with_ligand(tmp_path: Path) -> Path:
    path = tmp_path / "holo.pdb"
    path.write_text(PDB_WITH_LIGAND, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _clean_warnings():
    clear_run_warnings()
    yield
    clear_run_warnings()


POCKET = {
    "pocket_id": 2,
    "score": 0.83,
    "center": [5.0, 5.0, 5.0],
    "size": [18.0, 18.0, 18.0],
    "residues": ["A:ASP10", "A:PHE12"],
    "method": "fpocket",
}


def test_explicit_coordinates_are_recorded_and_not_guessed(pdb_with_ligand: Path) -> None:
    record: dict = {}
    box = resolve_docking_box(
        str(pdb_with_ligand),
        {"force_center": [1.0, 2.0, 3.0], "force_size": [20.0, 20.0, 20.0]},
        record=record,
    )
    assert box["center"] == (1.0, 2.0, 3.0)
    assert record["source"] == "explicit_coordinates"
    assert record["guessed"] is False
    assert not consume_run_warnings()


def test_cocrystal_ligand_source_is_recorded(pdb_with_ligand: Path) -> None:
    record: dict = {}
    resolve_docking_box(
        str(pdb_with_ligand),
        {"native_ligand_resname": "STI", "native_ligand_chain": "A", "padding": 6.0},
        record=record,
    )
    assert record["source"] == "cocrystal_ligand"
    assert record["guessed"] is False
    assert record["native_ligand_resname"] == "STI"
    assert record["native_ligand_chain"] == "A"
    assert record["padding_angstrom"] == pytest.approx(6.0)
    assert not consume_run_warnings()


def test_detected_pocket_is_marked_guessed_and_warns_loudly(pdb_with_ligand: Path) -> None:
    record: dict = {}
    box = resolve_docking_box(
        str(pdb_with_ligand),
        {"detected_pockets": [POCKET], "selected_pocket": 2},
        record=record,
        target_name="EGFR",
    )
    assert box["center"] == (5.0, 5.0, 5.0)
    assert record["source"] == "detected_pocket"
    assert record["guessed"] is True
    assert record["pocket_method"] == "fpocket"
    assert record["pocket_id"] == 2
    assert record["pocket_score"] == pytest.approx(0.83)
    assert record["pocket_residues"] == ["A:ASP10", "A:PHE12"]

    warnings = consume_run_warnings()
    assert len(warnings) == 1
    warning = warnings[0]
    assert "EGFR" in warning
    assert "PREDICTED" in warning
    assert "fpocket" in warning
    assert "score 0.83" in warning


def test_cocrystal_ligand_wins_over_a_detected_pocket(pdb_with_ligand: Path) -> None:
    """An observed ligand must outrank a prediction, and not warn."""
    record: dict = {}
    resolve_docking_box(
        str(pdb_with_ligand),
        {
            "native_ligand_resname": "STI",
            "detected_pockets": [POCKET],
            "selected_pocket": 2,
        },
        record=record,
    )
    assert record["source"] == "cocrystal_ligand"
    assert not consume_run_warnings()


def test_missing_native_ligand_falls_back_to_pocket_and_warns(pdb_with_ligand: Path) -> None:
    """A configured ligand that is absent from the structure must not be claimed."""
    record: dict = {}
    resolve_docking_box(
        str(pdb_with_ligand),
        {
            "native_ligand_resname": "NOPE",
            "detected_pockets": [POCKET],
            "selected_pocket": 2,
        },
        record=record,
    )
    assert record["source"] == "detected_pocket"
    assert record["guessed"] is True
    assert consume_run_warnings()


def test_describe_binding_site_reports_undefined_instead_of_raising(pdb_with_ligand: Path) -> None:
    record = describe_binding_site(str(pdb_with_ligand), {})
    assert record["source"] == "undefined"
    assert record["guessed"] is True
    assert "Could not define a docking grid" in record["error"]


def test_resolve_docking_box_still_raises_without_a_site(pdb_with_ligand: Path) -> None:
    with pytest.raises(ValueError, match="Could not define a docking grid"):
        resolve_docking_box(str(pdb_with_ligand), {})


def test_declared_sources_cover_every_recorded_source(pdb_with_ligand: Path) -> None:
    seen = set()
    for info in (
        {"force_center": [0, 0, 0], "force_size": [10, 10, 10]},
        {"native_ligand_resname": "STI"},
        {"detected_pockets": [POCKET], "selected_pocket": 2},
    ):
        record: dict = {}
        resolve_docking_box(str(pdb_with_ligand), info, record=record)
        seen.add(record["source"])
    assert seen == set(BINDING_SITE_SOURCES)

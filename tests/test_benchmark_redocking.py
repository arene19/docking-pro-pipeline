"""Redocking benchmark harness: set loading, ligand discovery, honest summaries."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from docking_pro.validation.benchmark_redocking import (
    MIN_LIGAND_HEAVY_ATOMS,
    SUCCESS_RMSD_ANGSTROM,
    RedockOutcome,
    discover_native_ligand,
    list_benchmark_sets,
    load_benchmark_set,
    outcomes_to_csv,
    render_markdown_report,
    summarize_outcomes,
    write_benchmark_outputs,
)

SHIPPED_SET = "casf2013_core_subset20"


def _hetatm(serial: int, name: str, resname: str, chain: str, resnum: int, x: float, element: str) -> str:
    return (
        f"HETATM{serial:>5}  {name:<3} {resname:>3} {chain}{resnum:>4}    "
        f"{x:>8.3f}{0.0:>8.3f}{0.0:>8.3f}  1.00 20.00          {element:>2}\n"
    )


def _structure_with(resname: str, n_atoms: int, *, element: str = "C") -> str:
    lines = [
        "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\n",
        _hetatm(900, "O", "HOH", "A", 300, 40.0, "O"),
        _hetatm(901, "C1", "GOL", "A", 301, 45.0, "C"),
    ]
    for index in range(n_atoms):
        lines.append(_hetatm(1000 + index, f"C{index}", resname, "A", 500, 10.0 + index, element))
    lines.append("END\n")
    return "".join(lines)


# --------------------------------------------------------------------------
# Benchmark set definitions
# --------------------------------------------------------------------------


def test_shipped_set_is_listed_and_loads() -> None:
    assert SHIPPED_SET in list_benchmark_sets()
    bset = load_benchmark_set(SHIPPED_SET)
    assert len(bset.complexes) == 20
    assert bset.source_url.startswith("https://")
    assert bset.citation


def test_shipped_set_names_every_complex_explicitly() -> None:
    """A published benchmark must enumerate exactly which complexes it used."""
    bset = load_benchmark_set(SHIPPED_SET)
    ids = [c.pdb_id for c in bset.complexes]
    assert len(set(ids)) == len(ids), "duplicate PDB ids in the set"
    assert all(len(pdb_id) == 4 and pdb_id.isupper() for pdb_id in ids)


def test_shipped_set_does_not_hardcode_ligand_codes() -> None:
    """Ligands are discovered from the structures, not remembered."""
    bset = load_benchmark_set(SHIPPED_SET)
    assert all(c.native_ligand_resname is None for c in bset.complexes)


def test_load_set_accepts_plain_id_list(tmp_path: Path) -> None:
    path = tmp_path / "mine.json"
    path.write_text(json.dumps({"name": "mine", "complexes": ["1abc", "2def"]}), encoding="utf-8")
    bset = load_benchmark_set(path)
    assert [c.pdb_id for c in bset.complexes] == ["1ABC", "2DEF"]


def test_missing_set_names_the_available_ones(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match=SHIPPED_SET):
        load_benchmark_set("no_such_set")


def test_empty_set_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "empty.json"
    path.write_text(json.dumps({"name": "empty", "complexes": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="lists no complexes"):
        load_benchmark_set(path)


# --------------------------------------------------------------------------
# Native-ligand discovery
# --------------------------------------------------------------------------


def test_discovers_largest_druglike_ligand(tmp_path: Path) -> None:
    path = tmp_path / "holo.pdb"
    path.write_text(_structure_with("STI", 20), encoding="utf-8")
    ligand = discover_native_ligand(path)
    assert ligand is not None
    assert ligand["resname"] == "STI"
    assert ligand["chain"] == "A"
    assert ligand["n_heavy"] == 20


def test_skips_solvent_and_buffer_residues(tmp_path: Path) -> None:
    """Water and glycerol must never be mistaken for the co-crystal ligand."""
    path = tmp_path / "apo.pdb"
    path.write_text(_structure_with("GOL", 20), encoding="utf-8")
    assert discover_native_ligand(path) is None


def test_skips_fragments_below_the_heavy_atom_floor(tmp_path: Path) -> None:
    path = tmp_path / "frag.pdb"
    path.write_text(_structure_with("FRG", MIN_LIGAND_HEAVY_ATOMS - 1), encoding="utf-8")
    assert discover_native_ligand(path) is None


def test_ignores_hydrogens_when_sizing_a_ligand(tmp_path: Path) -> None:
    path = tmp_path / "h.pdb"
    path.write_text(_structure_with("LIG", 30, element="H"), encoding="utf-8")
    assert discover_native_ligand(path) is None


def test_unparseable_structure_returns_none(tmp_path: Path) -> None:
    path = tmp_path / "junk.pdb"
    path.write_text("this is not a pdb file\n", encoding="utf-8")
    assert discover_native_ligand(path) is None


# --------------------------------------------------------------------------
# Summary honesty
# --------------------------------------------------------------------------


def _outcome(pdb: str, engine: str, status: str, rmsd: float | None) -> RedockOutcome:
    return RedockOutcome(pdb_id=pdb, engine=engine, status=status, rmsd_angstrom=rmsd, seconds=1.0)


def test_success_rate_denominator_excludes_unevaluated_complexes() -> None:
    """Errors must not be counted as failures, nor silently inflate the rate."""
    outcomes = [
        _outcome("1AAA", "vina", "pass", 0.8),
        _outcome("2BBB", "vina", "pass", 1.5),
        _outcome("3CCC", "vina", "fail", 5.0),
        _outcome("4DDD", "vina", "error", None),
        _outcome("5EEE", "vina", "no_native_ligand", None),
    ]
    summary = summarize_outcomes(outcomes)["vina"]

    assert summary["n_attempted"] == 5
    assert summary["n_evaluated"] == 3
    assert summary["n_pass"] == 2
    assert summary["success_rate_pct"] == pytest.approx(66.7)
    assert summary["n_errors"] == 1
    assert summary["n_no_ligand"] == 1


def test_excluded_and_failed_complexes_are_named() -> None:
    outcomes = [
        _outcome("3CCC", "vina", "fail", 5.0),
        _outcome("4DDD", "vina", "error", None),
        _outcome("5EEE", "vina", "no_native_ligand", None),
    ]
    summary = summarize_outcomes(outcomes)["vina"]
    assert summary["failed_complexes"] == ["3CCC"]
    assert summary["errored_complexes"] == ["4DDD"]
    assert summary["no_ligand_complexes"] == ["5EEE"]


def test_marginal_rmsd_is_not_a_success() -> None:
    """The criterion is strict: 2.0 A exactly does not pass."""
    assert _outcome("1AAA", "vina", "marginal", SUCCESS_RMSD_ANGSTROM).success is False
    assert _outcome("1AAA", "vina", "pass", SUCCESS_RMSD_ANGSTROM - 0.01).success is True


def test_summary_is_per_engine() -> None:
    outcomes = [
        _outcome("1AAA", "vina", "pass", 1.0),
        _outcome("1AAA", "gnina", "fail", 4.0),
    ]
    summary = summarize_outcomes(outcomes)
    assert summary["vina"]["success_rate_pct"] == pytest.approx(100.0)
    assert summary["gnina"]["success_rate_pct"] == pytest.approx(0.0)


def test_summary_of_nothing_reports_none_not_zero() -> None:
    """A rate of 0% and "no data" are different claims."""
    summary = summarize_outcomes([_outcome("1AAA", "vina", "error", None)])["vina"]
    assert summary["success_rate_pct"] is None
    assert summary["median_rmsd_angstrom"] is None


# --------------------------------------------------------------------------
# Output rendering
# --------------------------------------------------------------------------


def _payload() -> dict:
    outcomes = [
        _outcome("1AAA", "vina", "pass", 0.95),
        _outcome("2BBB", "vina", "error", None),
    ]
    outcomes[0].native_ligand_resname = "STI"
    outcomes[1].detail = 'boom, with "quotes" and\na newline'
    return {
        "benchmark_set": {"name": "demo", "n_complexes": 2},
        "completed_at": "2026-01-01T00:00:00Z",
        "wall_clock_seconds": 12.0,
        "settings": {"engines": ["vina"], "success_rmsd_angstrom": 2.0},
        "outcomes": [o.as_dict() for o in outcomes],
        "summary": summarize_outcomes(outcomes),
    }


def test_csv_has_one_row_per_attempt_and_survives_messy_detail() -> None:
    csv = outcomes_to_csv(_payload())
    lines = csv.strip().splitlines()
    assert len(lines) == 3  # header + two attempts
    assert lines[1].startswith("1AAA,vina,pass,0.950,1,STI")
    assert "\n" not in lines[2].split(",", 10)[-1]


def test_markdown_report_shows_failures_and_the_criterion() -> None:
    report = render_markdown_report(_payload())
    assert "RMSD < 2.0 A" in report
    assert "1AAA" in report and "2BBB" in report
    assert "| vina | 1/2 |" in report


def test_write_benchmark_outputs_emits_all_three_files(tmp_path: Path) -> None:
    paths = write_benchmark_outputs(_payload(), tmp_path / "out")
    assert set(paths) == {"json", "csv", "markdown"}
    for path in paths.values():
        assert Path(path).is_file()
    reloaded = json.loads(Path(paths["json"]).read_text(encoding="utf-8"))
    assert reloaded["summary"]["vina"]["n_pass"] == 1

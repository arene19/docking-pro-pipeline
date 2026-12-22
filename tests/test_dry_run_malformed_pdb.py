"""06#12: a PDB that Biopython cannot parse must be a validation error.

Three parses in `dry_run.py` called `PDBParser().get_structure(...)` with no
guard, while the grid-box call directly above them was wrapped. The same bad
file was therefore reported as a validation error by one check and raised
straight out of the other three - so `POST /validate` and `POST /jobs` returned
500 with a stack trace instead of 400 listing the bad file, and the CLI
preflight ended in a traceback instead of "Preflight validation failed".

Two realistic sources of such a file, both from the review: a receptor
pre-staged by hand under `proteins/raw/`, which dry_run's own message tells
air-gapped installs to do, and an ensemble member extracted from a user-supplied
ZIP, which `extract_ensemble_zip` stores without inspecting.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.pipeline.dry_run import (
    DryRunResult,
    _report_metal_ions,
    _validate_flex_residues,
    _validate_required_hbond_residues,
    detect_metal_ions_in_pdb,
)

# A coordinate line cut short mid-field. Verified to raise
# PDBConstructionException("Invalid or missing coordinate(s)") on this Biopython.
TRUNCATED = "ATOM      1  N   ALA A   1      11.104\n"
NON_NUMERIC = (
    "ATOM      1  N   ALA A   1      ABCDEF  13.207   2.555  1.00 20.00           N\n"
)
VALID = (
    "ATOM      1  N   ALA A   1      11.104  13.207   2.555  1.00 20.00           N\n"
    "TER\nEND\n"
)


@pytest.fixture(params=[TRUNCATED, NON_NUMERIC], ids=["truncated", "non_numeric"])
def bad_pdb(request, tmp_path: Path) -> Path:
    path = tmp_path / "broken.pdb"
    path.write_text(request.param, encoding="utf-8")
    return path


@pytest.fixture
def good_pdb(tmp_path: Path) -> Path:
    path = tmp_path / "good.pdb"
    path.write_text(VALID, encoding="utf-8")
    return path


def test_the_fixture_really_is_unparseable(bad_pdb: Path) -> None:
    """Guard the premise: if Biopython stops raising, these tests mean nothing."""
    with pytest.raises(Exception):
        detect_metal_ions_in_pdb(bad_pdb)


def test_flex_residue_validation_reports_instead_of_raising(bad_pdb: Path) -> None:
    errors = _validate_flex_residues(bad_pdb, ["A:217"])

    assert errors, "a malformed PDB produced no validation error"
    assert any("could not parse pdb" in e.lower() for e in errors), errors
    assert any(bad_pdb.name in e for e in errors), errors


def test_required_hbond_validation_reports_instead_of_raising(bad_pdb: Path) -> None:
    errors = _validate_required_hbond_residues(bad_pdb, ["A:217"])

    assert errors
    assert any("could not parse pdb" in e.lower() for e in errors), errors


def test_metal_ion_report_records_the_parse_failure(bad_pdb: Path) -> None:
    result = DryRunResult()
    _report_metal_ions(
        result,
        label="TargetA",
        pdb_path=bad_pdb,
        chain_ids=None,
        target_info={},
        workflow=None,
    )

    assert result.errors, "a malformed PDB produced no validation error"
    assert any("TargetA" in e for e in result.errors), result.errors
    assert not result.ok


def test_metal_parse_failure_is_not_reported_as_no_metals(bad_pdb: Path) -> None:
    """Swallowing the error would pass a metalloprotein through as ion-free."""
    result = DryRunResult()
    _report_metal_ions(
        result,
        label="TargetA",
        pdb_path=bad_pdb,
        chain_ids=None,
        target_info={},
        workflow=None,
    )
    assert result.errors
    assert not any("ions detected" in m for m in result.messages)


def test_a_valid_pdb_is_unaffected(good_pdb: Path) -> None:
    assert _validate_flex_residues(good_pdb, []) == []
    # A:1 exists in the fixture, A:999 does not - the real check still runs.
    assert _validate_flex_residues(good_pdb, ["A:1"]) == []
    assert _validate_flex_residues(good_pdb, ["A:999"])

    result = DryRunResult()
    _report_metal_ions(
        result,
        label="TargetA",
        pdb_path=good_pdb,
        chain_ids=None,
        target_info={},
        workflow=None,
    )
    assert result.errors == []


def test_a_missing_file_still_reports_its_own_error(tmp_path: Path) -> None:
    """P3-008's missing-file handling must not be disturbed."""
    absent = tmp_path / "nope.pdb"
    errors = _validate_flex_residues(absent, ["A:217"])
    assert errors
    assert "not found" in errors[0].lower()
    assert _validate_required_hbond_residues(absent, ["A:217"]) == []

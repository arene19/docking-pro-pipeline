"""Unit tests for receptor input pure helpers (P12-001 / receptor_input.py)."""

from __future__ import annotations

import pytest

from docking_pro.ui.components.receptor_input import (
    normalize_rcsb_pdb_id,
    parse_comma_separated_list,
)


@pytest.mark.parametrize(
    ("raw", "expected_id", "expect_warn"),
    [
        ("6wv3", "6WV3", False),
        ("1ABC", "1ABC", False),
        ("", "6WV3", False),
        ("   ", "6WV3", False),
        ("TOOLONG", "6WV3", True),
        ("AB", "6WV3", True),
        ("6WV!", "6WV3", True),
        (" 6wv3 ", "6WV3", False),
    ],
)
def test_normalize_rcsb_pdb_id_cases(raw: str, expected_id: str, expect_warn: bool) -> None:
    """P5-012: RCSB PDB IDs must be exactly 4 alphanumeric characters."""
    pdb_id, warn = normalize_rcsb_pdb_id(raw)
    assert pdb_id == expected_id
    assert (warn is not None) is expect_warn
    if expect_warn:
        assert "4 alphanumeric" in warn


def test_normalize_rcsb_pdb_id_custom_default() -> None:
    pdb_id, warn = normalize_rcsb_pdb_id("bad", default="1ABC")
    assert pdb_id == "1ABC"
    assert warn is not None
    assert "1ABC" in warn


def test_parse_comma_separated_list_chains_and_flex() -> None:
    assert parse_comma_separated_list("A, B") == ["A", "B"]
    assert parse_comma_separated_list("  A:100 , B:200 , ") == ["A:100", "B:200"]
    assert parse_comma_separated_list("") == []
    assert parse_comma_separated_list("   ") == []
    assert parse_comma_separated_list("A") == ["A"]

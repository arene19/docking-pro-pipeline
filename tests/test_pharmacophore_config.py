"""Tests for pharmacophore residue config helpers."""

from __future__ import annotations

from docking_pro.workflow.pharmacophore_filter import parse_required_residues


def test_parse_required_residues_from_string() -> None:
    assert parse_required_residues("A:217, ASP276") == ["A:217", "ASP276"]


def test_parse_required_residues_from_list() -> None:
    assert parse_required_residues(["A:217", "ASP276"]) == ["A:217", "ASP276"]

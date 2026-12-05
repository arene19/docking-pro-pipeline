"""Regression tests for cache fingerprint helpers (P3-010 / mtime resolution)."""

from __future__ import annotations

import os
from pathlib import Path

from docking_pro.workflow.cache_fingerprint import file_content_fingerprint


def test_file_content_fingerprint_changes_when_bytes_change_same_mtime(tmp_path: Path) -> None:
    """Content-hash must drive invalidation even when wall-clock mtime is unchanged."""
    path = tmp_path / "receptor.pdb"
    path.write_text("ATOM      1  CA  ALA A   1\n", encoding="utf-8")
    stat = path.stat()
    first = file_content_fingerprint(path)

    path.write_text("ATOM      1  CA  GLY A   1\n", encoding="utf-8")
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert path.stat().st_mtime_ns == stat.st_mtime_ns

    second = file_content_fingerprint(path)
    assert first != second


def test_file_content_fingerprint_stable_when_unchanged(tmp_path: Path) -> None:
    path = tmp_path / "receptor.pdb"
    path.write_text("ATOM      1  CA  ALA A   1\n", encoding="utf-8")
    assert file_content_fingerprint(path) == file_content_fingerprint(path)

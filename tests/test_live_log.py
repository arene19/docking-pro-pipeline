"""Tests for Run-tab live log scoping."""

from __future__ import annotations

from pathlib import Path

from docking_pro.ui.live_log import read_live_log_snippet


def test_read_live_log_snippet_returns_none_when_missing(tmp_path: Path) -> None:
    assert read_live_log_snippet(tmp_path / "missing.log") is None


def test_read_live_log_snippet_tails_unscoped_log(tmp_path: Path) -> None:
    log_path = tmp_path / "docking_pro.log"
    log_path.write_text("alpha\nbeta\n", encoding="utf-8")
    assert read_live_log_snippet(log_path) == "alpha\nbeta\n"


def test_read_live_log_snippet_scopes_to_byte_offset(tmp_path: Path) -> None:
    log_path = tmp_path / "docking_pro.log"
    prefix = "2026-07-07 20:18:35 | INFO | old run completed\n"
    suffix = "2026-07-08 12:06:24 | INFO | Starting pipeline\n"
    log_path.write_text(prefix + suffix, encoding="utf-8")
    offset = len(prefix.encode("utf-8"))

    scoped = read_live_log_snippet(log_path, start_offset=offset)
    assert scoped == suffix
    assert "old run completed" not in scoped


def test_read_live_log_snippet_offset_beyond_file_returns_empty(tmp_path: Path) -> None:
    log_path = tmp_path / "docking_pro.log"
    log_path.write_text("hello", encoding="utf-8")
    assert read_live_log_snippet(log_path, start_offset=999) == ""

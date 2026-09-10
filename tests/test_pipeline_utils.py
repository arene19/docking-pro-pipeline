"""Tests for pipeline subprocess helpers."""

from __future__ import annotations

import sys
from pathlib import Path

from docking_pro.pipeline.pipeline_utils import clean_subprocess_env


def test_clean_subprocess_env_preserves_venv_bin_on_path() -> None:
    env = clean_subprocess_env()
    path_entries = env["PATH"].split(":")
    venv_bin = str(Path(sys.executable).resolve().parent)
    assert path_entries[0] == venv_bin
    if Path("/opt/venv/bin").is_dir():
        assert "/opt/venv/bin" in path_entries
    assert "PYTHONPATH" not in env


def test_clean_subprocess_env_strips_polluting_vars() -> None:
    import os

    os.environ["PYTHONPATH"] = "/polluted"
    os.environ["LD_LIBRARY_PATH"] = "/polluted"
    try:
        env = clean_subprocess_env()
        assert "PYTHONPATH" not in env
        assert "LD_LIBRARY_PATH" not in env
    finally:
        os.environ.pop("PYTHONPATH", None)
        os.environ.pop("LD_LIBRARY_PATH", None)

"""Smoke checks for Docker runtime dependencies."""

from __future__ import annotations

import importlib.util
import shutil

import pytest

from docking_pro.pipeline.pipeline_utils import clean_subprocess_env

_PRODY_AVAILABLE = importlib.util.find_spec("prody") is not None
_MK_PREPARE_RECEPTOR_ON_PATH = (
    shutil.which("mk_prepare_receptor.py", path=clean_subprocess_env()["PATH"]) is not None
)


@pytest.mark.skipif(not _PRODY_AVAILABLE, reason="prody is a Docker-image-only dependency")
def test_prody_importable() -> None:
    import prody  # noqa: F401


@pytest.mark.skipif(
    not _MK_PREPARE_RECEPTOR_ON_PATH,
    reason="mk_prepare_receptor.py (Meeko) is only guaranteed to be on PATH inside the Docker image",
)
def test_mk_prepare_receptor_on_path() -> None:
    env = clean_subprocess_env()
    assert shutil.which("mk_prepare_receptor.py", path=env["PATH"]) is not None

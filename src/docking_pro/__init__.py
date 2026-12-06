"""Arene Docking Pipeline — commercial molecular docking product."""

from __future__ import annotations

import os
from pathlib import Path


def _load_version() -> str:
    """Read product version from the repo ``VERSION`` file when present."""
    candidates: list[Path] = []
    env_root = os.environ.get("DOCKING_PRO_ROOT")
    if env_root:
        candidates.append(Path(env_root) / "VERSION")
    candidates.append(Path(__file__).resolve().parents[2] / "VERSION")
    for version_file in candidates:
        if version_file.is_file():
            text = version_file.read_text(encoding="utf-8").strip()
            if text:
                return text
    return "1.0.3"


__version__ = _load_version()

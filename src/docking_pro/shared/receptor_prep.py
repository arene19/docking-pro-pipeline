"""Receptor prep sidecar loader (Streamlit-free)."""

from __future__ import annotations

import json
from typing import Any

from docking_pro.paths import rel


def load_receptor_prep_sidecar() -> dict[str, Any]:
    """Return the cumulative ``results/receptor_prep.json`` sidecar, or ``{}``."""
    path = rel("results", "receptor_prep.json")
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    return data if isinstance(data, dict) else {}

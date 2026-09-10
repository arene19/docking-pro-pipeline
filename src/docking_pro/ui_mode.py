"""UI front-end mode flag.

Controlled by ``DOCKING_PRO_UI=react|streamlit`` (default **react**).
Streamlit remains in-tree for legacy rollback only; client ship is React.
"""

from __future__ import annotations

import os

_VALID = frozenset({"streamlit", "react"})


def resolve_ui_mode() -> str:
    raw = (os.environ.get("DOCKING_PRO_UI") or "react").strip().lower()
    if raw in _VALID:
        return raw
    return "react"


def ui_app_url(*, react_dev: bool = False) -> str:
    """Default local URL for the active UI mode."""
    if resolve_ui_mode() == "react":
        if react_dev or os.environ.get("DOCKING_PRO_REACT_DEV") == "1":
            return os.environ.get("DOCKING_PRO_REACT_URL", "http://127.0.0.1:5173").rstrip("/")
        return os.environ.get("DOCKING_PRO_REACT_URL", "http://127.0.0.1:8000/app").rstrip("/")
    return os.environ.get("DOCKING_PRO_STREAMLIT_URL", "http://127.0.0.1:8501").rstrip("/")

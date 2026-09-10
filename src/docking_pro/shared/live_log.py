"""Helpers for the Run-tab live log panel (Streamlit-free)."""

from __future__ import annotations

from pathlib import Path


def read_live_log_snippet(
    log_path: Path,
    *,
    start_offset: int | None = None,
    max_chars: int = 12000,
) -> str | None:
    """Return log text for display, optionally scoped to bytes appended after ``start_offset``."""
    if not log_path.is_file():
        return None
    try:
        raw = log_path.read_bytes()
    except OSError:
        return None

    if start_offset is not None:
        start = max(0, int(start_offset))
        if start >= len(raw):
            chunk = b""
        else:
            chunk = raw[start:]
    else:
        chunk = raw

    text = chunk.decode("utf-8", errors="replace")
    if len(text) > max_chars:
        return text[-max_chars:]
    return text

"""Progress display helpers."""

from __future__ import annotations

import streamlit as st


def progress_fraction(current: int, total: int) -> float:
    """Clamp docking progress to ``[0, 1]`` for Streamlit progress widgets."""
    if total <= 0:
        return 0.0
    return min(current / max(total, 1), 1.0)


def render_progress_panel(
    current: int,
    total: int,
    ligand_id: str,
    status: str,
    *,
    progress_bar=None,
) -> None:
    """Update Streamlit progress widgets (single bar when progress_bar is passed)."""
    if total <= 0:
        return
    fraction = progress_fraction(current, total)
    label = f"Docking {ligand_id} ({current}/{total}) — {status}"
    if progress_bar is not None:
        progress_bar.progress(fraction, text=label)
    else:
        st.progress(fraction, text=label)

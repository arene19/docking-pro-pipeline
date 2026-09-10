"""Helpers to avoid full-app Streamlit white-flash on fragment updates."""

from __future__ import annotations

import streamlit as st


def fragment_rerun() -> None:
    """Rerun only the current ``@st.fragment`` when supported.

    Full-app ``st.rerun()`` paints Streamlit's white “running” overlay over the
    whole page — the main cause of tab-switch clunk. Prefer fragment scope.
    """
    try:
        st.rerun(scope="fragment")
    except TypeError:
        # Older Streamlit without scope= — last resort.
        st.rerun()

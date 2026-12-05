"""Main workspace tab labels and session-state helpers."""

from __future__ import annotations

import streamlit as st

from docking_pro.ui.session_keys import station_key

MAIN_TAB_LABELS: tuple[str, ...] = (
    "1. Setup",
    "2. Ligands",
    "3. Run",
    "4. Results",
    "5. Export",
    "6. Admin",
)
MAIN_TAB_RUN = "3. Run"


def main_tab_session_key(station_id: str | None) -> str:
    return station_key(station_id, "main_tab")


def active_main_tab(station_id: str | None) -> str:
    key = main_tab_session_key(station_id)
    if key not in st.session_state and station_id and "main_tab" in st.session_state:
        legacy = st.session_state.get("main_tab")
        if legacy in MAIN_TAB_LABELS:
            st.session_state[key] = legacy
    current = st.session_state.get(key, MAIN_TAB_LABELS[0])
    if current not in MAIN_TAB_LABELS:
        return MAIN_TAB_LABELS[0]
    return str(current)


def is_active_main_tab(station_id: str | None, tab_label: str) -> bool:
    return active_main_tab(station_id) == tab_label

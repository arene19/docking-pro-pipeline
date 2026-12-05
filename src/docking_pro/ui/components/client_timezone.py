"""Capture the browser timezone via Streamlit context for export timestamps."""

from __future__ import annotations

import streamlit as st
from zoneinfo import ZoneInfo


def ensure_client_timezone() -> None:
    """Persist ``st.context`` timezone info in ``st.session_state`` (once per session)."""
    if st.session_state.get("_client_timezone"):
        return
    if st.session_state.get("_client_timezone_offset") is not None:
        return

    if not hasattr(st, "context"):
        return

    ctx_tz = getattr(st.context, "timezone", None)
    if isinstance(ctx_tz, str) and ctx_tz.strip():
        try:
            ZoneInfo(ctx_tz.strip())
            st.session_state["_client_timezone"] = ctx_tz.strip()
            return
        except Exception:
            pass

    ctx_offset = getattr(st.context, "timezone_offset", None)
    if ctx_offset is not None and ctx_offset != "":
        try:
            st.session_state["_client_timezone_offset"] = int(ctx_offset)
        except (TypeError, ValueError):
            pass

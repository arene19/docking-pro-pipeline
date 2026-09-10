"""Export timestamp helpers (browser-local when available)."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


def _env_timezone_name() -> str | None:
    for name in (os.environ.get("DOCKING_PRO_TIMEZONE"), os.environ.get("TZ")):
        if name and name.strip():
            return name.strip()
    return None


def _session_timezone_name() -> str | None:
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        if get_script_run_ctx() is None:
            return None
        import streamlit as st

        client_tz = st.session_state.get("_client_timezone")
        if client_tz:
            return str(client_tz)
    except Exception:
        pass
    return None


def _session_timezone_offset() -> int | None:
    """Return Streamlit ``st.context.timezone_offset`` cached in session_state."""
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        if get_script_run_ctx() is None:
            return None
        import streamlit as st

        offset = st.session_state.get("_client_timezone_offset")
        if offset is not None:
            return int(offset)
    except Exception:
        pass
    return None


def resolve_export_timezone_name() -> str | None:
    """Return the best IANA timezone name for user-facing export timestamps."""
    return _session_timezone_name() or _env_timezone_name()


def timezone_from_streamlit_offset(offset_minutes: int) -> timezone:
    """Convert ``st.context.timezone_offset`` to a ``datetime.timezone``."""
    return timezone(-timedelta(minutes=offset_minutes))


def resolve_export_timezone(timezone_name: str | None = None) -> ZoneInfo | timezone:
    """Resolve the timezone object used for export timestamps."""
    for name in (timezone_name, _session_timezone_name(), _env_timezone_name()):
        if not name:
            continue
        try:
            return ZoneInfo(name.strip())
        except Exception:
            continue

    offset = _session_timezone_offset()
    if offset is not None:
        return timezone_from_streamlit_offset(offset)

    local_tz = datetime.now().astimezone().tzinfo
    return local_tz if local_tz is not None else timezone.utc


def export_now(timezone_name: str | None = None) -> datetime:
    """Current time in the export timezone."""
    return datetime.now(resolve_export_timezone(timezone_name))


def export_filename_stamp(timezone_name: str | None = None) -> str:
    """Filename-safe local timestamp (``YYYYMMDD_HHMM``)."""
    return export_now(timezone_name).strftime("%Y%m%d_%H%M")

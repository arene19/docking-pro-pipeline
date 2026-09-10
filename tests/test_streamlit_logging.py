"""Tests for Streamlit run-log handler attachment (no duplicate emits)."""

from __future__ import annotations

import logging
from unittest.mock import MagicMock

from docking_pro.ui.app import _StreamlitLogHandler, _attach_streamlit_logging, _detach_streamlit_logging


def test_attach_streamlit_logging_single_handler_on_root() -> None:
    placeholder = MagicMock()
    handler = _attach_streamlit_logging(placeholder)
    root = logging.getLogger()
    streamlit_handlers = [h for h in root.handlers if isinstance(h, _StreamlitLogHandler)]
    assert len(streamlit_handlers) == 1
    assert handler in root.handlers

    record = logging.LogRecord(
        name="docking_pro.pipeline.orchestrator",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="pipeline started once",
        args=(),
        exc_info=None,
    )
    try:
        handler.emit(record)
        assert len(handler.lines) == 1
        assert "pipeline started once" in handler.lines[0]
    finally:
        _detach_streamlit_logging(handler)
        from docking_pro.paths import clear_paths_cache, set_active_station

        set_active_station(None)
        clear_paths_cache()


def test_attach_replaces_existing_streamlit_handler() -> None:
    placeholder_a = MagicMock()
    placeholder_b = MagicMock()
    first = _attach_streamlit_logging(placeholder_a)
    second = _attach_streamlit_logging(placeholder_b)
    root = logging.getLogger()
    streamlit_handlers = [h for h in root.handlers if isinstance(h, _StreamlitLogHandler)]
    assert len(streamlit_handlers) == 1
    assert second is not first
    _detach_streamlit_logging(second)
    from docking_pro.paths import clear_paths_cache, set_active_station

    set_active_station(None)
    clear_paths_cache()

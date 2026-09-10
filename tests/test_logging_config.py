"""Tests for logging configuration helpers."""

from __future__ import annotations

import io
import logging

from docking_pro.logging_config import configure_logging, set_run_context


def test_set_run_context_injects_run_id_into_log_records(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
    root.filters.clear()

    configure_logging(rotate=False)
    set_run_context(run_id="run_abc123", station_id="demo_station")

    buffer = io.StringIO()
    capture = logging.StreamHandler(buffer)
    capture.setFormatter(root.handlers[0].formatter)
    capture.addFilter(root.filters[0])
    root.addHandler(capture)

    logging.getLogger("test.logging").info("pipeline started")
    output = buffer.getvalue()
    assert "run_abc123" in output


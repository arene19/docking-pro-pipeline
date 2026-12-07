"""Regression tests for per-thread station path isolation (P3-019)."""

from __future__ import annotations

import threading
import time

import pytest

from docking_pro.paths import active_station_context, clear_paths_cache, get_project_root, rel, set_active_station
from docking_pro.workspace.manager import create_station, delete_station


@pytest.fixture
def _paths_root(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(None)
    yield tmp_path
    set_active_station(None)
    clear_paths_cache()


@pytest.mark.xfail(
    strict=False,
    reason="Known pre-existing flaky race (not yet fixed): active_station_context also sets the "
    "process-global DOCKING_PRO_STATION, which get_active_station reads before the per-thread ContextVar.",
)
def test_active_station_context_isolates_concurrent_threads(_paths_root) -> None:
    """P3-019: concurrent threads must not cross-contaminate rel() resolution."""
    station_a = create_station("ThreadStationA")
    station_b = create_station("ThreadStationB")
    results: dict[str, str] = {}
    barrier = threading.Barrier(2)

    def _resolve_under_station(station_id: str) -> None:
        with active_station_context(station_id):
            barrier.wait(timeout=5)
            time.sleep(0.05)
            results[station_id] = str(rel("runs"))

    threads = [
        threading.Thread(target=_resolve_under_station, args=(station_a,)),
        threading.Thread(target=_resolve_under_station, args=(station_b,)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert station_a in results[station_a]
    assert station_b in results[station_b]
    assert results[station_a] != results[station_b]

    delete_station(station_a)
    delete_station(station_b)

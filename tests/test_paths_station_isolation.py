"""Regression tests for per-thread station path isolation (P3-019)."""

from __future__ import annotations

import os
import threading
import time

import pytest

from docking_pro.paths import (
    active_station_context,
    clear_paths_cache,
    get_active_station,
    get_project_root,
    rel,
    set_active_station,
    station_root,
)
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


def test_active_station_context_isolates_concurrent_threads(_paths_root) -> None:
    """P3-019: concurrent threads must not cross-contaminate rel() resolution."""
    station_a = create_station("ThreadStationA")
    station_b = create_station("ThreadStationB")
    results: dict[str, str] = {}
    barrier = threading.Barrier(2)

    errors: list[str] = []

    def _resolve_under_station(station_id: str) -> None:
        try:
            with active_station_context(station_id):
                # Both threads are inside their own context before either
                # resolves a path, so a process-wide station would be the
                # other thread's by the time rel() runs.
                barrier.wait(timeout=5)
                time.sleep(0.05)
                resolved = get_active_station()
                if resolved != station_id:
                    errors.append(f"get_active_station() returned {resolved!r} inside context for {station_id!r}")
                results[station_id] = str(rel("runs"))
        except Exception as exc:  # pragma: no cover - surfaced through `errors`
            errors.append(f"{station_id}: {exc!r}")

    threads = [
        threading.Thread(target=_resolve_under_station, args=(station_a,)),
        threading.Thread(target=_resolve_under_station, args=(station_b,)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert not errors, errors
    assert results[station_a] == str(station_root(station_a) / "runs")
    assert results[station_b] == str(station_root(station_b) / "runs")
    assert results[station_a] != results[station_b]

    delete_station(station_a)
    delete_station(station_b)


def test_active_station_context_does_not_leak_into_environment(_paths_root) -> None:
    """P3-019: the context must not mutate (or get stuck on) DOCKING_PRO_STATION."""
    station = create_station("EnvLeakStation")
    try:
        assert os.environ.get("DOCKING_PRO_STATION") is None

        with active_station_context(station):
            assert get_active_station() == station
            # The process-wide variable is what child processes and other
            # threads read; scoping one request must not touch it.
            assert os.environ.get("DOCKING_PRO_STATION") is None

        assert get_active_station() is None
        assert os.environ.get("DOCKING_PRO_STATION") is None
    finally:
        delete_station(station)


def test_interleaved_contexts_do_not_strand_the_environment(_paths_root) -> None:
    """Overlapping enter/exit must leave an inherited env station exactly as it was.

    The stuck-environment half of P3-019: thread A enters, thread B enters,
    thread A exits, thread B exits. With a process-wide station each exit
    restores the value *it* saw on entry, so the last exit reinstates thread
    A's station and every later unscoped ``rel()`` in the process reads it.
    """
    os.environ["DOCKING_PRO_STATION"] = "InheritedStation"
    a_entered = threading.Event()
    b_entered = threading.Event()
    a_exited = threading.Event()
    errors: list[str] = []

    def _thread_a() -> None:
        try:
            with active_station_context("StationA"):
                a_entered.set()
                assert b_entered.wait(timeout=5)
        except Exception as exc:  # pragma: no cover - surfaced through `errors`
            errors.append(f"A: {exc!r}")
        finally:
            a_exited.set()

    def _thread_b() -> None:
        try:
            assert a_entered.wait(timeout=5)
            with active_station_context("StationB"):
                b_entered.set()
                assert a_exited.wait(timeout=5)
        except Exception as exc:  # pragma: no cover - surfaced through `errors`
            errors.append(f"B: {exc!r}")

    threads = [threading.Thread(target=_thread_a), threading.Thread(target=_thread_b)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)

        assert not errors, errors
        assert os.environ.get("DOCKING_PRO_STATION") == "InheritedStation"
        assert get_active_station() == "InheritedStation"
    finally:
        os.environ.pop("DOCKING_PRO_STATION", None)


def test_context_var_takes_precedence_over_environment(_paths_root, monkeypatch) -> None:
    """A scoped station wins over a process-wide one, not the other way round."""
    monkeypatch.setenv("DOCKING_PRO_STATION", "EnvStation")
    assert get_active_station() == "EnvStation"

    with active_station_context("ScopedStation"):
        assert get_active_station() == "ScopedStation"
        assert str(rel("runs")) == str(station_root("ScopedStation") / "runs")

    assert get_active_station() == "EnvStation"


def test_worker_env_carries_the_scoped_station(_paths_root) -> None:
    """Child processes resolve rel() themselves, so they get the station explicitly."""
    from docking_pro.pipeline.pipeline_utils import python_worker_env

    assert python_worker_env().get("DOCKING_PRO_STATION") is None

    with active_station_context("WorkerStation"):
        assert python_worker_env().get("DOCKING_PRO_STATION") == "WorkerStation"

    assert python_worker_env().get("DOCKING_PRO_STATION") is None

"""Tests for pipeline run lock."""

from __future__ import annotations

import os
import threading
import time

import pytest

from docking_pro.pipeline import run_lock
from docking_pro.pipeline.run_lock import (
    PipelineLockError,
    acquire_lock,
    clear_stale_lock,
    is_lock_active,
    read_lock,
    release_lock,
    update_lock_run_id,
)


@pytest.fixture(autouse=True)
def _isolated_root(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(None)
    yield
    set_active_station(None)
    clear_paths_cache()


def test_acquire_and_release_lock() -> None:
    acquire_lock(os.getpid(), "TestStation", run_id="run_1")
    data = read_lock()
    assert data is not None
    assert data["station_id"] == "TestStation"
    assert data["run_id"] == "run_1"
    assert data["pid"] == os.getpid()
    assert "boot_token" in data

    release_lock(os.getpid())
    assert read_lock() is None


def test_clear_stale_lock() -> None:
    acquire_lock(999999, "StaleStation")
    clear_stale_lock()
    assert read_lock() is None


def test_lock_includes_user_when_env_set(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_SSO_AUTHENTICATED_USER", "alice@corp.example")
    acquire_lock(os.getpid(), "StationA", run_id="run_1")
    data = read_lock()
    assert data is not None
    assert data["user"] == "alice@corp.example"
    release_lock(os.getpid())


def test_lock_includes_user_from_resolve_run_user(monkeypatch) -> None:
    """``resolve_run_user()`` fallback (``DOCKING_PRO_USER``) is stored when SSO is absent."""
    monkeypatch.delenv("DOCKING_PRO_SSO_AUTHENTICATED_USER", raising=False)
    monkeypatch.setenv("DOCKING_PRO_USER", "bob@corp.example")
    acquire_lock(os.getpid(), "StationA", run_id="run_1")
    data = read_lock()
    assert data is not None
    assert data["user"] == "bob@corp.example"
    release_lock(os.getpid())


def test_cancel_releases_lock_for_holder_pid() -> None:
    """UI cancel path: terminate/kill the holder, then ``release_lock(holder_pid)``."""
    holder_pid = os.getpid() + 75_000
    acquire_lock(holder_pid, "StationA", run_id="run_1", user="alice@corp.example")
    release_lock(holder_pid)
    assert read_lock() is None


def test_format_pipeline_lock_holder_includes_user_and_run() -> None:
    from docking_pro.pipeline.run_lock import PipelineLockError, format_pipeline_lock_holder

    lock = {
        "station_id": "Alpha",
        "run_id": "run_20260708",
        "pid": 4242,
        "user": "alice@corp.example",
    }
    message = format_pipeline_lock_holder(lock)
    assert "Alpha" in message
    assert "run_20260708" in message
    assert "4242" in message
    assert "alice@corp.example" in message

    err = PipelineLockError(lock)
    assert str(err) == message
    """P3-001: a second caller must be refused while the first still holds the lock."""
    acquire_lock(os.getpid(), "StationA", run_id="run_1")
    with pytest.raises(PipelineLockError):
        acquire_lock(os.getpid() + 100000, "StationA", run_id="run_2")
    # The original holder's lock must be untouched.
    data = read_lock()
    assert data["run_id"] == "run_1"


def test_second_caller_same_station_reports_holder_user(monkeypatch) -> None:
    """Two users on one station: second caller gets a fast refusal naming the holder."""
    monkeypatch.setenv("DOCKING_PRO_SSO_AUTHENTICATED_USER", "alice@corp.example")
    acquire_lock(os.getpid(), "StationA", run_id="run_1", user="alice@corp.example")
    with pytest.raises(PipelineLockError) as exc_info:
        acquire_lock(os.getpid() + 100000, "StationA", run_id="run_2", user="bob@corp.example")
    message = str(exc_info.value)
    assert "alice@corp.example" in message
    assert exc_info.value.holder["user"] == "alice@corp.example"


def test_api_and_ui_lock_station_id_parity(tmp_path) -> None:
    """API ``active_station_context`` and UI explicit station_id write the same lock field."""
    from docking_pro.paths import active_station_context, clear_paths_cache, get_active_station, set_active_station
    from docking_pro.workspace.manager import create_station, delete_station

    station_id = create_station("LockParityStation")
    try:
        set_active_station(station_id)
        clear_paths_cache()
        acquire_lock(1001, station_id, run_id="ui_run")
        assert read_lock()["station_id"] == station_id
        release_lock(1001)

        with active_station_context(station_id):
            clear_paths_cache()
            acquire_lock(1002, get_active_station(), run_id="api_run")
            assert read_lock()["station_id"] == station_id
            release_lock(1002)
    finally:
        set_active_station(station_id)
        clear_paths_cache()
        release_lock(force=True)
        set_active_station(None)
        clear_paths_cache()
        delete_station(station_id)


def test_acquire_lock_idempotent_refreshes_user(monkeypatch) -> None:
    """UI parent pre-acquire can be enriched when the subprocess env carries SSO user."""
    owner = acquire_lock(os.getpid(), "StationA", run_id=None)
    monkeypatch.setenv("DOCKING_PRO_SSO_AUTHENTICATED_USER", "alice@corp.example")
    acquire_lock(os.getpid(), "StationA", run_id=None, owner=owner)
    assert read_lock()["user"] == "alice@corp.example"
    assert read_lock()["owner"] == owner


def test_acquire_lock_is_idempotent_for_same_owner_token() -> None:
    """UI parent pre-acquire + subprocess self-acquire share the owner token — no conflict.

    Before 06#7 this was keyed on the pid alone, which also let a second run in
    the same process share the lock; see test_run_lock_cancel_d4_d5.py.
    """
    owner = acquire_lock(os.getpid(), "StationA", run_id=None)
    assert acquire_lock(os.getpid(), "StationA", run_id=None, owner=owner) == owner  # must not raise
    assert read_lock()["pid"] == os.getpid()
    with pytest.raises(PipelineLockError):
        acquire_lock(os.getpid(), "StationA", run_id=None)
    release_lock(owner=owner)
    assert read_lock() is None


def test_acquire_lock_reclaims_dead_pid_lock() -> None:
    acquire_lock(999999, "DeadStation")
    assert is_lock_active() is False
    acquire_lock(os.getpid(), "NewStation", run_id="run_2")
    data = read_lock()
    assert data["station_id"] == "NewStation"
    assert data["run_id"] == "run_2"


def test_acquire_lock_reclaims_lock_from_previous_container_boot(monkeypatch) -> None:
    """P3-007: a lock with a stale boot token must be reclaimed even if the pid
    happens to be alive again (coincidental pid reuse across container restarts)."""
    monkeypatch.setattr(run_lock, "is_process_alive", lambda pid: True)
    monkeypatch.setattr(run_lock, "_container_boot_token", lambda: "old-boot")
    acquire_lock(4242, "StationA", run_id="run_old")

    monkeypatch.setattr(run_lock, "_container_boot_token", lambda: "new-boot")
    acquire_lock(4242, "StationA", run_id="run_new")
    data = read_lock()
    assert data["run_id"] == "run_new"
    assert data["boot_token"] == "new-boot"


def test_acquire_lock_reclaims_lock_after_pid_reuse(monkeypatch) -> None:
    """P3-007: same pid, same boot, but the recorded process start time no longer
    matches — the pid was recycled by a different process."""
    monkeypatch.setattr(run_lock, "is_process_alive", lambda pid: True)
    monkeypatch.setattr(run_lock, "_pid_start_time", lambda pid: 111)
    acquire_lock(4242, "StationA", run_id="run_old")

    monkeypatch.setattr(run_lock, "_pid_start_time", lambda pid: 222)
    acquire_lock(4242, "StationA", run_id="run_new")
    data = read_lock()
    assert data["run_id"] == "run_new"


def test_update_lock_run_id() -> None:
    acquire_lock(os.getpid(), "StationA", run_id=None)
    update_lock_run_id(os.getpid(), "run_later")
    assert read_lock()["run_id"] == "run_later"

    # No-op when the pid does not own the current lock.
    update_lock_run_id(os.getpid() + 1, "should_not_apply")
    assert read_lock()["run_id"] == "run_later"


def test_concurrent_acquire_second_caller_fails_fast(monkeypatch, tmp_path) -> None:
    """Two callers race for the same lock — exactly one wins, and the loser is
    refused immediately with no blocking/retry delay."""
    monkeypatch.setenv("DOCKING_PRO_SSO_AUTHENTICATED_USER", "alice@corp.example")
    # Pin the lock path explicitly so threads cannot be separated by stale paths-cache
    # state left by other tests in the full suite.
    lock_file = tmp_path / ".concurrent_test.lock"
    monkeypatch.setattr(run_lock, "lock_path", lambda: lock_file)
    # Treat all fake PIDs as alive so the stale-lock reclaim path cannot be triggered.
    monkeypatch.setattr(run_lock, "is_process_alive", lambda pid: True)

    results: dict[str, tuple] = {}
    barrier = threading.Barrier(2)

    def _try_acquire(pid: int, key: str, user: str) -> None:
        barrier.wait(timeout=5)
        start = time.monotonic()
        try:
            acquire_lock(pid, "StationA", run_id=f"run_{pid}", user=user)
            results[key] = ("ok", time.monotonic() - start)
        except PipelineLockError as exc:
            results[key] = ("locked", time.monotonic() - start, str(exc))

    threads = [
        threading.Thread(target=_try_acquire, args=(1001, "a", "alice@corp.example")),
        threading.Thread(target=_try_acquire, args=(1002, "b", "bob@corp.example")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)

    outcomes = [results["a"][0], results["b"][0]]
    assert outcomes.count("ok") == 1
    assert outcomes.count("locked") == 1

    locked_key = "a" if results["a"][0] == "locked" else "b"
    elapsed = results[locked_key][1]
    assert elapsed < 0.5, f"second caller should fail fast, took {elapsed:.3f}s"
    locked_message = results[locked_key][2]
    assert "alice@corp.example" in locked_message or "bob@corp.example" in locked_message

    winner_key = "a" if results["a"][0] == "ok" else "b"
    winner_pid = 1001 if winner_key == "a" else 1002
    lock_data = read_lock()
    assert lock_data is not None
    assert lock_data["user"] in {"alice@corp.example", "bob@corp.example"}
    assert lock_data["pid"] == winner_pid


def test_lock_is_scoped_per_station(monkeypatch, tmp_path) -> None:
    """P11-011: different stations get independent locks and can run concurrently,
    while the same station enforces exclusivity."""
    from docking_pro.paths import clear_paths_cache, set_active_station
    from docking_pro.workspace.manager import create_station, delete_station

    station_a = create_station("LockStationA")
    station_b = create_station("LockStationB")
    try:
        set_active_station(station_a)
        clear_paths_cache()
        acquire_lock(os.getpid(), station_a, run_id="run_a")

        set_active_station(station_b)
        clear_paths_cache()
        # Must not raise — different station, different lock file.
        acquire_lock(os.getpid() + 1, station_b, run_id="run_b")
        assert read_lock()["station_id"] == station_b

        set_active_station(station_a)
        clear_paths_cache()
        assert read_lock()["station_id"] == station_a
        with pytest.raises(PipelineLockError):
            acquire_lock(os.getpid() + 2, station_a, run_id="run_a2")
    finally:
        set_active_station(station_a)
        clear_paths_cache()
        release_lock(force=True)
        set_active_station(station_b)
        clear_paths_cache()
        release_lock(force=True)
        set_active_station(None)
        clear_paths_cache()
        delete_station(station_a)
        delete_station(station_b)

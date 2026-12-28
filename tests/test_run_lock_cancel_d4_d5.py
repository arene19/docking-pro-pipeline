"""Regression tests for review clusters D5 (run lock) and D4 (cancel state).

D5 — ``pipeline/run_lock.py``: 06#7 / 15#2 (same-pid re-acquire shares the
lock), 06#8 (in-place rewrite exposes an empty lock file), 06#9 (stale-lock
reclaim deletes a lock published after the check), 06#10 (``clear_stale_lock``
and ``release_lock()`` delete without an owner check). Reopens P3-001.

D4 — ``pipeline/cancel.py``: 02#4, 04#4, 04#8, 06#11 (one process-wide cancel
flag and one tracked subprocess shared by every job, batch queue and redock
request in the API / Streamlit process).

Every test here is portable except the ``api.server`` ones, which need
``fcntl`` (``api/job_store.py`` imports it at module level) and so run only on
POSIX: the container leg. None of them signal real
processes: subprocesses are fakes and ``terminate_subprocess_tree`` is
replaced by a recorder, because ``os.getpgid`` / ``os.killpg`` do not
exist on Windows.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from docking_pro.pipeline import run_lock
from docking_pro.pipeline.run_lock import (
    PipelineLockError,
    acquire_lock,
    clear_stale_lock,
    is_lock_active,
    lock_path,
    read_lock,
    release_lock,
    update_lock_run_id,
)

_HAS_FCNTL = "fcntl" in sys.modules or importlib.util.find_spec("fcntl") is not None
_needs_api_server = pytest.mark.skipif(
    not _HAS_FCNTL,
    reason=(
        "docking_pro.api.server imports api/job_store.py, which needs fcntl "
        "(POSIX only); runs in the Linux container"
    ),
)
_needs_rdkit = pytest.mark.skipif(
    importlib.util.find_spec("rdkit") is None,
    reason="rdkit required for station master config I/O",
)

_WAIT_S = 5.0


@pytest.fixture(autouse=True)
def _isolated_root(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    monkeypatch.delenv("DOCKING_PRO_RUN_LOCK_OWNER", raising=False)
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station
    from docking_pro.pipeline.cancel import clear_cancel

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(None)
    clear_cancel()
    yield tmp_path
    clear_cancel()
    set_active_station(None)
    clear_paths_cache()


class _FakeProc:
    """Stands in for a docking worker ``Popen``; records termination."""

    _next_pid = 70_000

    def __init__(self, label: str) -> None:
        _FakeProc._next_pid += 1
        self.pid = _FakeProc._next_pid
        self.label = label
        self.terminated = False

    def poll(self):
        return 0 if self.terminated else None


@pytest.fixture()
def terminated(monkeypatch) -> list[_FakeProc]:
    """Replace process-tree termination with a recorder (portable, no signals)."""
    from docking_pro.pipeline import cancel as cancel_mod

    killed: list[_FakeProc] = []

    def _record(proc, *, wait_timeout: float = 5) -> None:
        proc.terminated = True
        killed.append(proc)

    monkeypatch.setattr(cancel_mod, "terminate_subprocess_tree", _record)
    return killed


def _wait_for(predicate, what: str) -> None:
    deadline = time.monotonic() + _WAIT_S
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for {what}")


# ---------------------------------------------------------------------------
# D5 — 06#7 / 15#2: a second run in the same process (same pid) must not share
# the lock, and the first run's release must not free it under the second.
# ---------------------------------------------------------------------------


def test_second_acquire_with_same_pid_is_refused() -> None:
    """06#7: API worker and batch thread both call acquire_lock(os.getpid())."""
    acquire_lock(os.getpid(), "StationA", run_id="run_api")
    with pytest.raises(PipelineLockError):
        acquire_lock(os.getpid(), "StationA", run_id="run_batch")
    assert read_lock()["run_id"] == "run_api"


def test_threads_racing_for_station_lock_in_one_process_exactly_one_wins() -> None:
    """06#7 / 15#2: two batch queues (or API + batch) start at once, same pid."""
    barrier = threading.Barrier(4)
    outcomes: list[str] = []
    lock = threading.Lock()

    def _start(n: int) -> None:
        barrier.wait(timeout=_WAIT_S)
        try:
            acquire_lock(os.getpid(), "StationA", run_id=f"run_{n}")
            result = "ok"
        except PipelineLockError:
            result = "locked"
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=_start, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=_WAIT_S)
    assert sorted(outcomes) == ["locked", "locked", "locked", "ok"]


def test_two_in_process_run_pipeline_calls_cannot_both_hold_the_station_lock() -> None:
    """06#7 / 15#2 from the orchestrator: run_pipeline in two threads of one process.

    Before the fix the second run was granted the lock as an "idempotent
    re-acquire", both docked into the same station, and the first to finish
    deleted the lock under the other.
    """
    from docking_pro.pipeline import orchestrator as orch

    inside = threading.Event()
    release = threading.Event()
    entered: list[str] = []

    def _body(**_kwargs):
        entered.append(threading.current_thread().name)
        inside.set()
        assert release.wait(_WAIT_S)
        return {}

    errors: dict[str, BaseException] = {}

    def _run(name: str) -> None:
        try:
            orch.run_pipeline(config_path="does-not-matter.yaml")
        except BaseException as exc:  # noqa: BLE001 - recorded for the assertion
            errors[name] = exc

    with patch.object(orch, "_run_pipeline_locked", side_effect=_body):
        first = threading.Thread(target=_run, args=("first",), name="first")
        first.start()
        assert inside.wait(_WAIT_S)
        holder = read_lock()

        second = threading.Thread(target=_run, args=("second",), name="second")
        second.start()
        second.join(timeout=_WAIT_S)
        assert not second.is_alive()
        # The lock is still the first run's, untouched by the refused second run.
        assert read_lock() == holder
        assert is_lock_active()

        release.set()
        first.join(timeout=_WAIT_S)

    assert entered == ["first"]
    assert isinstance(errors.get("second"), PipelineLockError)
    assert "first" not in errors
    assert read_lock() is None


def test_run_pipeline_adopts_lock_handed_over_by_ui_parent() -> None:
    """The UI parent acquires for its subprocess's pid; the child must adopt it.

    Guards the one legitimate same-pid re-acquire that 06#7's fix must keep.
    """
    from docking_pro.pipeline import orchestrator as orch

    owner = acquire_lock(os.getpid(), None, user="alice@corp.example")
    seen: list[dict] = []

    def _body(**_kwargs):
        seen.append(read_lock())
        return {}

    with patch.object(orch, "_run_pipeline_locked", side_effect=_body):
        orch.run_pipeline(config_path="does-not-matter.yaml", lock_owner=owner)
    assert seen and seen[0]["owner"] == owner
    # The child releases the lock on exit, as before.
    assert read_lock() is None


# ---------------------------------------------------------------------------
# D5 — 06#8: the lock file is never rewritten in place, and an unparseable lock
# is treated as busy rather than stale.
# ---------------------------------------------------------------------------


def test_lock_rewrites_never_truncate_the_live_lock_file(monkeypatch) -> None:
    """06#8: update_lock_run_id and the user refresh used write_text on the live file.

    A truncating write leaves the file empty for a moment; a concurrent
    acquire_lock read it as unparseable, deleted it and took a live lock.
    """
    owner = acquire_lock(os.getpid(), "StationA", run_id=None)
    live = lock_path().resolve()
    in_place: list[Path] = []
    real_write_text = Path.write_text

    def _spy(self, *args, **kwargs):
        if self.resolve() == live:
            in_place.append(self)
        return real_write_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", _spy)
    update_lock_run_id(os.getpid(), "run_later")
    assert read_lock()["run_id"] == "run_later"
    assert in_place == [], "update_lock_run_id truncated the live lock file"
    acquire_lock(os.getpid(), "StationA", user="alice@corp.example", owner=owner)
    assert read_lock()["user"] == "alice@corp.example"
    assert in_place == [], "the re-acquire user refresh truncated the live lock file"


def test_unparseable_lock_file_is_busy_not_stale() -> None:
    """06#8: a reader that lands inside a rewrite must not steal the lock.

    The lock file is empty (mid-rewrite) and becomes the live holder's payload
    again 0.1 s later. The second caller must be refused, not granted the lock.
    """
    acquire_lock(os.getpid(), "StationA", run_id="run_live")
    path = lock_path()
    payload = path.read_bytes()
    path.write_bytes(b"")

    def _finish_rewrite() -> None:
        time.sleep(0.1)
        path.write_bytes(payload)

    writer = threading.Thread(target=_finish_rewrite)
    writer.start()
    try:
        with pytest.raises(PipelineLockError):
            acquire_lock(os.getpid() + 100_000, "StationA", run_id="run_thief")
    finally:
        writer.join(timeout=_WAIT_S)
    assert read_lock()["run_id"] == "run_live"


# ---------------------------------------------------------------------------
# D5 — 06#9 / 06#10: deleting a stale lock must not delete a lock someone
# published after the staleness check.
# ---------------------------------------------------------------------------


def _alive_only(monkeypatch, pids: set[int]) -> None:
    monkeypatch.setattr(run_lock, "is_process_alive", lambda pid: pid is not None and int(pid) in pids)


def test_two_stale_lock_reclaimers_cannot_both_hold_the_lock(monkeypatch) -> None:
    """06#9: A and B both judge a crashed run's lock stale. A reclaims it and
    publishes its own lock; B, still acting on its stale read, must not delete
    A's lock and win as well."""
    dead_pid, pid_a, pid_b = 999_991, 81_001, 81_002
    _alive_only(monkeypatch, {pid_a, pid_b})
    acquire_lock(dead_pid, "StationA", run_id="run_crashed")

    real_alive = run_lock._is_lock_owner_alive
    interleaved: list[bool] = []

    def _check_then_lose_race(lock):
        alive = real_alive(lock)
        if not interleaved and int(lock.get("pid", -1)) == dead_pid:
            interleaved.append(True)
            # A completes its whole reclaim between B's check and B's delete.
            acquire_lock(pid_a, "StationA", run_id="run_a")
        return alive

    monkeypatch.setattr(run_lock, "_is_lock_owner_alive", _check_then_lose_race)
    with pytest.raises(PipelineLockError):
        acquire_lock(pid_b, "StationA", run_id="run_b")
    assert interleaved == [True]
    assert read_lock()["pid"] == pid_a
    assert read_lock()["run_id"] == "run_a"


def test_clear_stale_lock_keeps_a_lock_acquired_after_its_check(monkeypatch) -> None:
    """06#10: clear_stale_lock judged the lock dead, then released with no pid."""
    dead_pid, live_pid = 999_992, 81_003
    _alive_only(monkeypatch, {live_pid})
    acquire_lock(dead_pid, "StationA", run_id="run_crashed")

    real_alive = run_lock._is_lock_owner_alive
    interleaved: list[bool] = []

    def _check_then_lose_race(lock):
        alive = real_alive(lock)
        if not interleaved and int(lock.get("pid", -1)) == dead_pid:
            interleaved.append(True)
            acquire_lock(live_pid, "StationA", run_id="run_new")
        return alive

    monkeypatch.setattr(run_lock, "_is_lock_owner_alive", _check_then_lose_race)
    clear_stale_lock()
    assert interleaved == [True]
    assert read_lock() is not None
    assert read_lock()["run_id"] == "run_new"


def test_release_lock_without_pid_or_owner_keeps_a_live_lock() -> None:
    """06#10: ``ui/app.py`` calls ``release_lock(getattr(proc, "pid", None))``."""
    acquire_lock(os.getpid(), "StationA", run_id="run_live")
    release_lock(None)
    assert read_lock()["run_id"] == "run_live"


def test_release_by_owner_only_releases_that_owners_lock(monkeypatch) -> None:
    _alive_only(monkeypatch, {81_004})
    mine = acquire_lock(81_004, "StationA", run_id="run_a")
    release_lock(owner="someone-else")
    assert read_lock()["owner"] == mine
    release_lock(owner=mine)
    assert read_lock() is None


# ---------------------------------------------------------------------------
# D4 — per-run cancel scopes (cancel.py API)
# ---------------------------------------------------------------------------


def test_cancelling_one_job_scope_leaves_another_running(terminated) -> None:
    """04#8 / 06#11 at the cancel layer: two docking runs in one process."""
    from docking_pro.pipeline.cancel import (
        is_cancelled,
        job_cancel_scope,
        register_subprocess,
        request_job_cancel,
    )

    ready = threading.Barrier(3)
    stop = threading.Event()
    seen: dict[str, bool] = {}
    procs: dict[str, _FakeProc] = {}

    def _job(job_id: str) -> None:
        with job_cancel_scope(job_id):
            procs[job_id] = _FakeProc(job_id)
            register_subprocess(procs[job_id])
            ready.wait(timeout=_WAIT_S)
            while not stop.is_set() and not is_cancelled():
                time.sleep(0.005)
            seen[job_id] = is_cancelled()

    threads = [threading.Thread(target=_job, args=(j,)) for j in ("A", "B")]
    for t in threads:
        t.start()
    ready.wait(timeout=_WAIT_S)
    assert request_job_cancel("A") is True
    threads[0].join(timeout=_WAIT_S)
    time.sleep(0.05)
    assert threads[1].is_alive(), "job B stopped when only job A was cancelled"
    stop.set()
    threads[1].join(timeout=_WAIT_S)

    assert seen == {"A": True, "B": False}
    assert terminated == [procs["A"]]
    assert request_job_cancel("A") is False  # finished: nothing to cancel


def test_clear_and_register_in_one_scope_do_not_touch_another(terminated) -> None:
    """06#11: a second run's clear_cancel / register / clear_subprocess used to
    reset the first run's flag and replace or wipe its tracked subprocess."""
    from docking_pro.pipeline.cancel import (
        clear_cancel,
        clear_subprocess,
        is_cancelled,
        job_cancel_scope,
        register_subprocess,
        request_job_cancel,
    )

    job_proc = _FakeProc("job")
    job_entered = threading.Event()
    other_done = threading.Event()
    result: dict[str, bool] = {}

    def _job() -> None:
        with job_cancel_scope("job"):
            register_subprocess(job_proc)
            job_entered.set()
            assert other_done.wait(_WAIT_S)
            result["cancelled"] = is_cancelled()

    t = threading.Thread(target=_job)
    t.start()
    assert job_entered.wait(_WAIT_S)
    assert request_job_cancel("job") is True
    assert terminated == [job_proc]

    def _other() -> None:  # e.g. a redock request thread
        with job_cancel_scope("redock:1"):
            clear_cancel()
            register_subprocess(_FakeProc("redock"))
            clear_subprocess()

    other = threading.Thread(target=_other)
    other.start()
    other.join(timeout=_WAIT_S)
    other_done.set()
    t.join(timeout=_WAIT_S)
    assert result == {"cancelled": True}


def test_shutdown_cancel_reaches_every_job_and_batch_cancel_every_batch(terminated) -> None:
    from docking_pro.pipeline.cancel import (
        batch_cancel_scope,
        is_cancelled,
        job_cancel_scope,
        register_subprocess,
        request_batch_cancel,
        request_cancel,
    )

    started = threading.Barrier(4)
    finish = threading.Event()
    seen: dict[str, bool] = {}

    def _run(kind: str, key: str) -> None:
        scope = job_cancel_scope(key) if kind == "job" else batch_cancel_scope(key)
        with scope:
            register_subprocess(_FakeProc(key))
            started.wait(timeout=_WAIT_S)
            assert finish.wait(_WAIT_S)
            seen[key] = is_cancelled()

    threads = [
        threading.Thread(target=_run, args=("job", "j1")),
        threading.Thread(target=_run, args=("job", "j2")),
        threading.Thread(target=_run, args=("batch", "S1")),
    ]
    for t in threads:
        t.start()
    started.wait(timeout=_WAIT_S)
    request_cancel()  # graceful shutdown: every docking job, no batch queue
    assert sorted(p.label for p in terminated) == ["j1", "j2"]
    assert request_batch_cancel() is True  # every batch queue
    assert sorted(p.label for p in terminated) == ["S1", "j1", "j2"]
    finish.set()
    for t in threads:
        t.join(timeout=_WAIT_S)
    assert seen == {"j1": True, "j2": True, "S1": True}


# ---------------------------------------------------------------------------
# D4 — 04#4 through the batch API: per-station batch cancel
# ---------------------------------------------------------------------------

_API_HEADERS = {"X-API-Key": "test-workspace-key"}


@pytest.fixture()
def batch_client(monkeypatch, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


def _batch_station(client, name: str) -> str:
    created = client.post("/stations", json={"name": name, "description": "t"}, headers=_API_HEADERS)
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]
    saved = client.put(
        f"/stations/{station_id}/config",
        json={"receptors": {"T1": {"pdb_id": "1ABC", "active": True}}},
        headers=_API_HEADERS,
    )
    assert saved.status_code == 200, saved.text
    return station_id


def _start_batch(client, station_id: str) -> None:
    started = client.post(
        f"/stations/{station_id}/batch/start",
        json={
            "receptor_name": "T1",
            "ligands": {"a": "CCO"},
            "cloud": False,
            "cloud_backend": "local",
            "skip_pre_dock_filter": True,
            "enable_plip": False,
        },
        headers=_API_HEADERS,
    )
    assert started.status_code == 200, started.text


def _batch_thread(station_id: str) -> threading.Thread:
    from docking_pro.api import batch_routes

    with batch_routes._workers_lock:
        return batch_routes._batch_workers[station_id].thread


def _finished_batch_status(client, station_id: str) -> dict:
    """Join the station's batch worker, then read its status once.

    Status is not polled while the worker runs: on Windows, reading
    batch_checkpoint.json while the worker os.replace()s it raises
    PermissionError in the existing checkpoint code (unrelated to D4).
    """
    thread = _batch_thread(station_id)
    thread.join(timeout=_WAIT_S)
    assert not thread.is_alive(), f"batch worker for {station_id} did not finish"
    res = client.get(f"/stations/{station_id}/batch/status", headers=_API_HEADERS)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body.get("done"), body
    return body


class _BatchPipelines:
    """Fake ``run_pipeline`` for batch chunks: one docking 'subprocess' per
    station, running until cancelled or released. The real ``run_batch_queue``
    (and its cancel scope) runs around it."""

    def __init__(self) -> None:
        self.started: dict[str, threading.Event] = {}
        self.gate: dict[str, threading.Event] = {}
        self.release = threading.Event()
        self.procs: dict[str, _FakeProc] = {}
        self.saw_cancel: dict[str, bool] = {}

    def expect(self, station_id: str, *, gated: bool = False) -> None:
        self.started[station_id] = threading.Event()
        self.gate[station_id] = threading.Event()
        if not gated:
            self.gate[station_id].set()

    def __call__(self, **_kwargs):
        from docking_pro.pipeline.cancel import (
            PipelineCancelledError,
            clear_subprocess,
            is_cancelled,
            register_subprocess,
        )

        station_id = threading.current_thread().name.removeprefix("batch-")
        proc = _FakeProc(station_id)
        self.procs[station_id] = proc
        register_subprocess(proc)
        self.started[station_id].set()
        assert self.gate[station_id].wait(_WAIT_S)
        try:
            while not self.release.is_set():
                if is_cancelled():
                    self.saw_cancel[station_id] = True
                    raise PipelineCancelledError("Docking run cancelled by user")
                time.sleep(0.005)
            self.saw_cancel[station_id] = False
            return {}
        finally:
            clear_subprocess()


@pytest.fixture()
def batch_pipelines(monkeypatch, tmp_path):
    from docking_pro.pipeline.dry_run import DryRunResult

    fake = _BatchPipelines()
    monkeypatch.setattr("docking_pro.batch.queue_runner.run_pipeline", fake)
    monkeypatch.setattr(
        "docking_pro.batch.queue_runner.validate_pipeline_config",
        lambda *a, **k: DryRunResult(messages=["ok"]),
    )
    yield fake
    fake.release.set()
    for gate in fake.gate.values():
        gate.set()


@_needs_rdkit
def test_cancelling_station_a_batch_does_not_cancel_station_b(batch_client, batch_pipelines, terminated) -> None:
    """04#4: POST /stations/A/batch/cancel set the one process-wide batch flag
    and killed the most recently registered batch subprocess, B's or A's."""
    station_a = _batch_station(batch_client, "Batch A")
    station_b = _batch_station(batch_client, "Batch B")
    batch_pipelines.expect(station_a)
    batch_pipelines.expect(station_b)
    _start_batch(batch_client, station_a)
    assert batch_pipelines.started[station_a].wait(_WAIT_S)
    _start_batch(batch_client, station_b)
    assert batch_pipelines.started[station_b].wait(_WAIT_S)

    cancel = batch_client.post(f"/stations/{station_a}/batch/cancel", headers=_API_HEADERS)
    assert cancel.status_code == 200, cancel.text
    assert _finished_batch_status(batch_client, station_a)["outcome"] == "cancelled"

    time.sleep(0.05)
    assert _batch_thread(station_b).is_alive(), "station B batch stopped too"
    assert station_b not in batch_pipelines.saw_cancel
    assert batch_pipelines.procs[station_b] not in terminated
    batch_pipelines.release.set()
    assert _finished_batch_status(batch_client, station_b)["outcome"] == "completed"
    assert batch_pipelines.saw_cancel == {station_a: True, station_b: False}


@_needs_rdkit
def test_starting_a_batch_does_not_clear_another_stations_pending_cancel(
    batch_client, batch_pipelines, terminated
) -> None:
    """04#4: B's run_batch_queue called clear_cancel() on the shared batch flag,
    so a cancel A had not observed yet was lost and A ran to completion."""
    station_a = _batch_station(batch_client, "Pending A")
    station_b = _batch_station(batch_client, "Pending B")
    batch_pipelines.expect(station_a, gated=True)
    batch_pipelines.expect(station_b)
    _start_batch(batch_client, station_a)
    assert batch_pipelines.started[station_a].wait(_WAIT_S)

    cancel = batch_client.post(f"/stations/{station_a}/batch/cancel", headers=_API_HEADERS)
    assert cancel.status_code == 200, cancel.text
    _start_batch(batch_client, station_b)
    assert batch_pipelines.started[station_b].wait(_WAIT_S)
    batch_pipelines.gate[station_a].set()  # A looks at its cancel flag only now

    _wait_for(lambda: station_a in batch_pipelines.saw_cancel, "station A to check its flag")
    # A finishes (and its status is read) while B is parked in its fake run,
    # then B finishes: the two workers never touch files at the same time.
    # Until D1 (PR #5) lands, a batch thread can resolve rel() into the other
    # station's workspace, and on Windows overlapping checkpoint I/O there
    # fails with a sharing violation unrelated to cancel state.
    assert _finished_batch_status(batch_client, station_a)["outcome"] == "cancelled"
    batch_pipelines.release.set()
    assert _finished_batch_status(batch_client, station_b)["outcome"] == "completed"
    assert batch_pipelines.saw_cancel == {station_a: True, station_b: False}


# ---------------------------------------------------------------------------
# D4 — 02#4, 04#8, 06#11 through the API job worker (needs fcntl: Linux container)
# ---------------------------------------------------------------------------


class _JobPipeline:
    """Fake ``run_pipeline`` for API jobs, run by the real ``_execute_job``."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.gate = threading.Event()
        self.gate.set()
        self.release = threading.Event()
        self.proc: _FakeProc | None = None
        self.saw_cancel: bool | None = None

    def __call__(self, **kwargs):
        from docking_pro.pipeline.cancel import (
            PipelineCancelledError,
            clear_subprocess,
            is_cancelled,
            register_subprocess,
        )

        self.proc = _FakeProc("job")
        register_subprocess(self.proc)
        self.started.set()
        assert self.gate.wait(_WAIT_S)
        try:
            while not self.release.is_set():
                if is_cancelled():
                    self.saw_cancel = True
                    raise PipelineCancelledError("Docking run cancelled by user")
                time.sleep(0.005)
            self.saw_cancel = False
            kwargs["outcome"].update({"status": "completed", "run_id": None})
            return {}
        finally:
            clear_subprocess()


@pytest.fixture()
def api_jobs(monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    from fastapi.testclient import TestClient

    from docking_pro.api import server

    server._reset_job_runtime()
    fake = _JobPipeline()
    monkeypatch.setattr(server, "run_pipeline", fake)
    client = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"})
    threads: list[threading.Thread] = []
    configs: list[str] = []

    def run_job(job_id: str) -> threading.Thread:
        server._jobs[job_id] = {"job_id": job_id, "status": "queued", "submitted_api_key": "secret-key"}
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write("project_name: t\n")
            configs.append(handle.name)
        t = threading.Thread(
            target=server._execute_job,
            args=(job_id, configs[-1], server.PipelineRunOptions(), None),
        )
        t.start()
        threads.append(t)
        assert fake.started.wait(_WAIT_S)
        return t

    yield server, client, fake, run_job
    fake.release.set()
    fake.gate.set()
    for t in threads:
        t.join(timeout=_WAIT_S)
    for cfg in configs:
        Path(cfg).unlink(missing_ok=True)
    server._reset_job_runtime()


@_needs_api_server
def test_cancelling_a_job_not_running_here_does_not_cancel_the_running_job(api_jobs, terminated) -> None:
    """02#4 path B: job X is queued in the store but not in this process's queue
    (reload with recover_jobs=False, or a second API process). cancel_queued()
    returns None, the route falls through, and request_cancel() used to cancel
    whatever job was running — job Y, possibly another user's."""
    server, client, fake, run_job = api_jobs
    running = run_job("job_y")
    server._jobs["job_x"] = {"job_id": "job_x", "status": "queued", "submitted_api_key": "secret-key"}

    response = client.post("/jobs/job_x/cancel")
    assert response.status_code == 200, response.text
    time.sleep(0.05)
    assert running.is_alive(), "job Y was cancelled by a cancel for job X"
    assert fake.proc not in terminated

    fake.release.set()
    running.join(timeout=_WAIT_S)
    assert fake.saw_cancel is False
    assert server._jobs["job_y"]["status"] == "completed"
    assert server._jobs["job_x"].get("cancel_requested") is True


@_needs_api_server
def test_cancel_of_a_job_that_finished_after_the_snapshot_keeps_it_finished(api_jobs, monkeypatch) -> None:
    """02#4 path A: the route read ``running``, the job then completed, and the
    route overwrote ``completed`` with ``cancelled`` and set the global flag."""
    server, client, _fake, _run_job = api_jobs
    from docking_pro.pipeline.cancel import is_cancelled

    server._jobs["job_b"] = {"job_id": "job_b", "status": "running", "submitted_api_key": "secret-key"}
    real_assert_owner = server._assert_job_owner

    def _owner_check_then_job_completes(job, **kwargs):
        real_assert_owner(job, **kwargs)
        # Relative: a fixed date ages past the job TTL, and a pruned job cannot show its status.
        finished = datetime.now(timezone.utc) - timedelta(hours=1)
        server._set_job_fields("job_b", status="completed", completed_at=finished.isoformat())

    monkeypatch.setattr(server, "_assert_job_owner", _owner_check_then_job_completes)
    response = client.post("/jobs/job_b/cancel")
    assert response.status_code == 409, response.text
    assert server._jobs["job_b"]["status"] == "completed"
    assert not server._jobs["job_b"].get("cancel_requested")
    assert not is_cancelled()


@_needs_api_server
def test_redock_after_a_job_cancel_does_not_lose_that_cancel(api_jobs, terminated) -> None:
    """04#8 / 06#11 (lost cancel): job cancelled, then a redock request on
    another thread called clear_cancel() on the shared flag before the job's
    next check, so the job kept docking into a run reported as cancelled."""
    server, client, fake, run_job = api_jobs
    fake.gate.clear()  # the job checks its flag only after the redock
    running = run_job("job_c")
    _wait_for(lambda: server._jobs["job_c"].get("status") == "running", "job C to be running")

    response = client.post("/jobs/job_c/cancel")
    assert response.status_code == 200, response.text
    from docking_pro.validation.receptor_validation import validate_target_redocking

    validate_target_redocking(
        "Missing_Target",
        {"pdb_id": "ZZZZ", "chain": "A", "native_ligand_resname": "LIG"},
        download_if_missing=False,
    )
    fake.gate.set()
    running.join(timeout=_WAIT_S)
    assert fake.saw_cancel is True
    assert server._jobs["job_c"]["status"] == "cancelled"


@_needs_api_server
def test_redock_does_not_detach_a_running_jobs_subprocess(api_jobs, terminated) -> None:
    """04#8 / 06#11 (detached subprocess): the redock request reset the single
    tracked-subprocess slot, so a later cancel could not kill the job's worker."""
    server, client, fake, run_job = api_jobs
    running = run_job("job_d")
    _wait_for(lambda: server._jobs["job_d"].get("status") == "running", "job D to be running")
    from docking_pro.validation.receptor_validation import validate_target_redocking

    validate_target_redocking(
        "Missing_Target",
        {"pdb_id": "ZZZZ", "chain": "A", "native_ligand_resname": "LIG"},
        download_if_missing=False,
    )
    response = client.post("/jobs/job_d/cancel")
    assert response.status_code == 200, response.text
    running.join(timeout=_WAIT_S)
    assert terminated == [fake.proc]
    assert server._jobs["job_d"]["status"] == "cancelled"

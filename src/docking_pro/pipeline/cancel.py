"""Cooperative cancellation for in-flight docking subprocesses.

Two cancellation paths exist:

1. **UI subprocess cancel** — ``ui/app.py`` launches the orchestrator with
   ``start_new_session=True``, putting it in its own POSIX process group.
   ``terminate_subprocess_tree()`` sends ``SIGTERM``/``SIGKILL`` to that group
   via ``os.killpg``, which propagates to Vina/GNINA worker children spawned
   inside the orchestrator session. The UI also calls ``release_lock()`` for
   the holder pid after termination.

2. **In-process cooperative cancel** — ``request_job_cancel()`` /
   ``request_batch_cancel()`` set the cancel flag of one run and terminate the
   worker subprocess that run registered (``docking_engine._run_python_worker``
   and the other engines call ``register_subprocess``). This only works inside
   the same OS process (batch queue thread, API worker thread). It does not
   cross the UI parent/subprocess boundary; tracked workers are terminated via
   process-group signals when possible so GNINA CLI children in the same group
   are included.

Cancel state is **per run, not per process** (review cluster D4). Each API
docking job, batch queue and redock validation runs inside its own cancel
scope (``job_cancel_scope`` / ``batch_cancel_scope``), bound to the current
execution context with a ``ContextVar`` (a new thread starts unbound).
``is_cancelled``, ``check_cancelled``, ``clear_cancel``, ``register_subprocess``
and ``clear_subprocess`` act only on the scope bound to the caller, so one
run's cancel, clear or subprocess never reaches another run. Code that runs
outside any scope — the CLI/UI orchestrator subprocess, which is one run per
process, and tests — uses one process-default scope, which behaves like the
old module-level flag.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING

from collections.abc import Iterator
from contextvars import ContextVar
from typing import Any

if TYPE_CHECKING:
    from subprocess import Popen

_JOB = "job"
_BATCH = "batch"

# Sentinel for "any station": request_batch_cancel() with no argument cancels
# every running batch queue (graceful shutdown), while
# request_batch_cancel(station_id) cancels only that station's queue.
_ANY: Any = object()


class _CancelScope:
    """Cancel flag and tracked worker subprocess of one run."""

    __slots__ = ("kind", "key", "event", "proc")

    def __init__(self, kind: str, key: Any) -> None:
        self.kind = kind
        self.key = key
        self.event = threading.Event()
        self.proc: Popen | None = None


# Used when no scope is bound: the CLI/UI orchestrator subprocess (one run per
# process) and direct callers such as tests. Same behaviour as the old
# module-level flag and subprocess slot.
_default_scope = _CancelScope(_JOB, None)
_current_scope: ContextVar[_CancelScope | None] = ContextVar("docking_pro_cancel_scope", default=None)
# Every scope opened by job_cancel_scope / batch_cancel_scope and not yet closed.
_open_scopes: list[_CancelScope] = []
# Guards _open_scopes and every scope's ``proc`` slot.
_proc_lock = threading.Lock()


class PipelineCancelledError(Exception):
    """Raised when a docking run is cancelled by the user."""


def _scope() -> _CancelScope:
    return _current_scope.get() or _default_scope


@contextmanager
def _bind_scope(kind: str, key: Any, *, reuse: bool) -> Iterator[None]:
    if reuse:
        yield
        return
    scope = _CancelScope(kind, key)
    with _proc_lock:
        _open_scopes.append(scope)
    token = _current_scope.set(scope)
    try:
        yield
    finally:
        _current_scope.reset(token)
        with _proc_lock:
            _open_scopes[:] = [s for s in _open_scopes if s is not scope]


@contextmanager
def job_cancel_scope(job_id: str) -> Iterator[None]:
    """Give one docking job its own cancel flag and subprocess slot.

    Inside the block, ``is_cancelled`` / ``check_cancelled`` / ``clear_cancel``
    / ``register_subprocess`` / ``clear_subprocess`` act on this job only, and
    ``request_job_cancel(job_id)`` reaches it. The scope starts uncancelled, so
    a cancel left over from an earlier job can never abort it.
    """
    current = _current_scope.get()
    reuse = current is not None and current.kind == _JOB and current.key == job_id
    with _bind_scope(_JOB, job_id, reuse=reuse):
        yield


@contextmanager
def batch_cancel_scope(station_id: Any = _ANY) -> Iterator[None]:
    """Give one batch queue its own cancel flag and subprocess slot.

    ``run_pipeline`` and the docking engines use ``is_cancelled`` /
    ``clear_cancel`` / ``register_subprocess``. On a batch worker those follow
    this batch's flag and subprocess, so they do not clear or observe a
    docking-job cancel or another station's batch cancel.

    ``station_id`` keys the scope for ``request_batch_cancel(station_id)``.
    Without it, an enclosing batch scope is reused (``run_batch_queue`` nests
    inside the worker's keyed scope); otherwise a new unkeyed scope is opened.
    """
    current = _current_scope.get()
    reuse = (
        current is not None
        and current.kind == _BATCH
        and (station_id is _ANY or current.key == station_id)
    )
    key = None if station_id is _ANY else station_id
    with _bind_scope(_BATCH, key, reuse=reuse):
        yield


def clear_cancel() -> None:
    """Reset the caller's cancellation state before starting a new run.

    Clears only the scope bound to the caller: a batch worker clears its own
    batch, a docking job its own job, and code outside any scope the process
    default. It never clears another run's pending cancel.
    """
    scope = _scope()
    scope.event.clear()
    with _proc_lock:
        scope.proc = None


def _matching_scopes(kind: str, key: Any) -> list[_CancelScope]:
    with _proc_lock:
        return [s for s in _open_scopes if s.kind == kind and (key is _ANY or s.key == key)]


def _cancel_scopes(scopes: list[_CancelScope]) -> bool:
    procs: list[Popen] = []
    with _proc_lock:
        for scope in scopes:
            scope.event.set()
            if scope.proc is not None:
                procs.append(scope.proc)
    for proc in procs:
        if proc.poll() is None:
            terminate_subprocess_tree(proc)
    return bool(scopes)


def _signal_process_tree(pid: int, sig: int) -> None:
    """Send a signal to ``pid`` and descendants via its process group when possible.

    If ``pid`` shares this process's process group (e.g. a worker spawned without
    ``start_new_session=True``), do **not** ``killpg`` — that would terminate the
    API / batch parent. Fall back to signaling only ``pid``.
    """
    if os.name == "nt":
        _signal_process_tree_windows(pid, sig)
        return
    try:
        pgid = os.getpgid(pid)
    except (ProcessLookupError, PermissionError, OSError):
        pgid = None
    if pgid is not None and pgid != os.getpgrp():
        try:
            os.killpg(pgid, sig)
            return
        except (ProcessLookupError, PermissionError, OSError):
            pass
    try:
        os.kill(pid, sig)
    except OSError:
        pass


def _signal_process_tree_windows(pid: int, sig: int) -> None:
    """Stop ``pid`` and its children on Windows, which has no process groups.

    ``os.getpgid``, ``os.killpg`` and ``signal.SIGKILL`` do not exist there, so the
    POSIX path raised ``AttributeError`` and a cancel or timeout never stopped the
    worker. ``taskkill /T`` ends the whole tree (Vina/GNINA children included);
    if it is unavailable, ``os.kill`` ends at least the worker itself.
    """
    try:
        result = subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            capture_output=True,
            timeout=15,
            check=False,
        )
        if result.returncode == 0:
            return
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        os.kill(pid, sig)
    except OSError:
        pass


# Windows has no SIGKILL; os.kill with SIGTERM already calls TerminateProcess there.
_KILL_SIGNAL = getattr(signal, "SIGKILL", signal.SIGTERM)


def terminate_subprocess_tree(proc: Popen, *, wait_timeout: float = 5) -> None:
    """Terminate a subprocess and its descendants (Vina/GNINA workers in the same session)."""
    if proc.poll() is not None:
        return
    _signal_process_tree(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=wait_timeout)
    except subprocess.TimeoutExpired:
        _signal_process_tree(proc.pid, _KILL_SIGNAL)
        proc.wait(timeout=wait_timeout)


def run_cancellable_subprocess(
    cmd: list[str],
    *,
    timeout: float,
    env: dict[str, str] | None = None,
    poll_interval: float = 0.2,
) -> subprocess.CompletedProcess[str]:
    """Run ``cmd`` to completion, honouring cancel requests and a deadline.

    stdout and stderr are read while the child runs. A child that writes more
    than the OS pipe buffer (64 KiB on Linux) before exiting would otherwise
    block in ``write()`` and never exit, so a finished job would be reported
    as a timeout and its output thrown away.

    Raises ``PipelineCancelledError`` on cancel and ``subprocess.TimeoutExpired``
    (carrying whatever output was read) after ``timeout`` seconds. In both
    cases the process tree is terminated and its pipes are closed.
    """
    check_cancelled()
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        start_new_session=True,
    )
    register_subprocess(proc)
    deadline = time.monotonic() + float(timeout)
    try:
        while True:
            try:
                # communicate() keeps reading both pipes while it waits, and on
                # TimeoutExpired it keeps what it has read for the next call.
                # A process that has already finished is collected before the
                # cancel and deadline checks, so finished work is never dropped.
                stdout, stderr = proc.communicate(timeout=poll_interval)
            except subprocess.TimeoutExpired:
                pass
            else:
                # request_cancel() kills the registered process itself, so a
                # cancelled worker usually shows up here as a non-zero exit.
                # Report that as a cancel, not as a failed job. A clean exit
                # is finished work and is returned even if a cancel arrived.
                if proc.returncode != 0 and is_cancelled():
                    raise PipelineCancelledError("Docking run cancelled by user")
                return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)
            if is_cancelled():
                _stop_and_drain(proc)
                raise PipelineCancelledError("Docking run cancelled by user")
            if time.monotonic() >= deadline:
                stdout, stderr = _stop_and_drain(proc)
                raise subprocess.TimeoutExpired(cmd, timeout, output=stdout, stderr=stderr)
    finally:
        clear_subprocess()


def _stop_and_drain(proc: Popen) -> tuple[str, str]:
    """Terminate ``proc`` and close its pipes; return what output could be read."""
    try:
        terminate_subprocess_tree(proc, wait_timeout=5)
    finally:
        try:
            stdout, stderr = proc.communicate(timeout=5)
        except Exception:
            stdout, stderr = "", ""
    return stdout or "", stderr or ""


def request_cancel() -> None:
    """Signal docking-job cancellation and terminate the docking subprocess.

    Does not set the batch-queue flag and does not terminate a batch worker's
    subprocess.
    """
    _cancel_scopes([_default_scope, *_matching_scopes(_JOB, _ANY)])


def request_job_cancel(job_id: str) -> bool:
    """Cancel one docking job and terminate only that job's worker subprocess.

    Returns False when no scope for ``job_id`` is open (the job has not started
    or has already finished); nothing else is touched in that case.
    """
    return _cancel_scopes(_matching_scopes(_JOB, job_id))


def request_batch_cancel(station_id: Any = _ANY) -> bool:
    """Signal batch-queue cancellation and terminate the batch subprocess.

    With ``station_id``, only that station's batch queue is cancelled. With no
    argument, every running batch queue is (graceful shutdown). Does not set a
    docking-job flag and does not terminate a docking job's subprocess. Returns
    False when no matching batch queue is running.
    """
    return _cancel_scopes(_matching_scopes(_BATCH, station_id))


def is_cancelled() -> bool:
    return _scope().event.is_set()


def is_batch_cancelled(station_id: Any = _ANY) -> bool:
    """True if a running batch queue (on ``station_id``, if given) was cancelled."""
    return any(s.event.is_set() for s in _matching_scopes(_BATCH, station_id))


def check_cancelled() -> None:
    if is_cancelled():
        raise PipelineCancelledError("Docking run cancelled by user")


def register_subprocess(proc: Popen) -> None:
    scope = _scope()
    with _proc_lock:
        scope.proc = proc


def clear_subprocess() -> None:
    scope = _scope()
    with _proc_lock:
        scope.proc = None

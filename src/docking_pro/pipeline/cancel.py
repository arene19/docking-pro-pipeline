"""Cooperative cancellation for in-flight docking subprocesses.

Two cancellation paths exist:

1. **UI subprocess cancel** — ``ui/app.py`` launches the orchestrator with
   ``start_new_session=True``, putting it in its own POSIX process group.
   ``terminate_subprocess_tree()`` sends ``SIGTERM``/``SIGKILL`` to that group
   via ``os.killpg``, which propagates to Vina/GNINA worker children spawned
   inside the orchestrator session. The UI also calls ``release_lock()`` for
   the holder pid after termination.

2. **In-process cooperative cancel** — ``request_cancel()`` sets a threading
   event and terminates the tracked Python worker subprocess registered by
   ``docking_engine._run_python_worker``. This only works inside the same OS
   process (batch queue thread, API worker thread). It does not cross the UI
   parent/subprocess boundary; tracked workers are terminated via process-group
   signals when possible so GNINA CLI children in the same group are included.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
from contextlib import contextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from subprocess import Popen

# Docking jobs and batch queues do not share a cancel flag. Each flag is
# process-wide for its own kind of work: cancelling a dock does not cancel a
# batch, and starting a batch does not clear a dock cancel.
_cancel_event = threading.Event()
_batch_cancel_event = threading.Event()
_scope = threading.local()
_active_proc: Popen | None = None
_batch_proc: Popen | None = None
_proc_lock = threading.Lock()


class PipelineCancelledError(Exception):
    """Raised when a docking run is cancelled by the user."""


def _in_batch_scope() -> bool:
    return bool(getattr(_scope, "batch", False))


@contextmanager
def batch_cancel_scope():
    """Bind this thread to the batch cancel flag.

    ``run_pipeline`` and the docking engines use ``is_cancelled`` /
    ``clear_cancel`` / ``register_subprocess``. On a batch worker those follow
    the batch flag and the batch subprocess, so they do not clear or observe
    a docking-job cancel.
    """
    previous = bool(getattr(_scope, "batch", False))
    _scope.batch = True
    try:
        yield
    finally:
        _scope.batch = previous


def clear_cancel() -> None:
    """Reset cancellation state before starting a new run.

    On a batch worker thread this clears only the batch flag. Docking-job
    callers still clear only the docking flag.
    """
    global _active_proc, _batch_proc
    if _in_batch_scope():
        _batch_cancel_event.clear()
        with _proc_lock:
            _batch_proc = None
        return
    _cancel_event.clear()
    with _proc_lock:
        _active_proc = None


def _signal_process_tree(pid: int, sig: int) -> None:
    """Send a signal to ``pid`` and descendants via its process group when possible.

    If ``pid`` shares this process's process group (e.g. a worker spawned without
    ``start_new_session=True``), do **not** ``killpg`` — that would terminate the
    API / batch parent. Fall back to signaling only ``pid``.
    """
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


def terminate_subprocess_tree(proc: Popen, *, wait_timeout: float = 5) -> None:
    """Terminate a subprocess and its descendants (Vina/GNINA workers in the same session)."""
    if proc.poll() is not None:
        return
    _signal_process_tree(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=wait_timeout)
    except subprocess.TimeoutExpired:
        _signal_process_tree(proc.pid, signal.SIGKILL)
        proc.wait(timeout=wait_timeout)


def request_cancel() -> None:
    """Signal docking-job cancellation and terminate the docking subprocess.

    Does not set the batch-queue flag and does not terminate a batch worker's
    subprocess.
    """
    _cancel_event.set()
    with _proc_lock:
        proc = _active_proc
    if proc is not None and proc.poll() is None:
        terminate_subprocess_tree(proc)


def request_batch_cancel() -> None:
    """Signal batch-queue cancellation and terminate the batch subprocess.

    Does not set the docking-job flag and does not terminate a docking job's
    subprocess.
    """
    _batch_cancel_event.set()
    with _proc_lock:
        proc = _batch_proc
    if proc is not None and proc.poll() is None:
        terminate_subprocess_tree(proc)


def is_cancelled() -> bool:
    if _in_batch_scope():
        return _batch_cancel_event.is_set()
    return _cancel_event.is_set()


def is_batch_cancelled() -> bool:
    return _batch_cancel_event.is_set()


def check_cancelled() -> None:
    if is_cancelled():
        raise PipelineCancelledError("Docking run cancelled by user")


def register_subprocess(proc: Popen) -> None:
    global _active_proc, _batch_proc
    with _proc_lock:
        if _in_batch_scope():
            _batch_proc = proc
        else:
            _active_proc = proc


def clear_subprocess() -> None:
    global _active_proc, _batch_proc
    with _proc_lock:
        if _in_batch_scope():
            _batch_proc = None
        else:
            _active_proc = None

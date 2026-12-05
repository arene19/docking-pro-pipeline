"""Filesystem lock for active pipeline subprocess (survives browser refresh).

The lock file path is resolved via :func:`docking_pro.paths.rel`, which scopes
paths to the active Docking Station workspace whenever one is selected
(``workspaces/<station>/runs/.active_pipeline.lock``), and to the project
root otherwise (``runs/.active_pipeline.lock``). This means the exclusive run
lock is naturally **scoped per station** (P11-011): two different stations
each get their own lock file and can run concurrently, while any single
station (or the default/global workspace, when no station is selected) only
ever allows one active pipeline run at a time.

All pipeline entry points — the CLI/UI subprocess, the REST API worker, and
the batch queue runner — funnel through :func:`docking_pro.pipeline.orchestrator.run_pipeline`,
which acquires this lock at entry and releases it on exit (P3-001). This
module is the single shared guard used by all of them.
"""

from __future__ import annotations

import json
import os
import threading
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docking_pro.identity import authenticated_user_from_env, resolve_run_user
from docking_pro.paths import rel

_LOCK_NAME = ".active_pipeline.lock"
_MAX_RECLAIM_ATTEMPTS = 5


def lock_path() -> Path:
    return rel("runs", _LOCK_NAME)


def format_pipeline_lock_holder(lock: dict[str, Any] | None) -> str:
    """User-facing summary of who holds the active pipeline lock."""
    if not lock:
        return "Another pipeline run is already active on this station."
    station = lock.get("station_id") or "default"
    run_id = lock.get("run_id") or "pending"
    pid = lock.get("pid") or "unknown"
    user = lock.get("user")
    # Plain text: shown verbatim in the React Run tab banner and in job errors.
    parts = [f"station {station}", f"run {run_id}", f"pid {pid}"]
    if user:
        parts.append(f"user {user}")
    return "Pipeline already running — " + ", ".join(parts) + "."


class PipelineLockError(RuntimeError):
    """Raised when a pipeline run is requested while the exclusive lock is held.

    Callers should treat this as a fast, non-retryable refusal — the lock is
    never blocked/waited on, it is checked once and either granted or denied.
    """

    def __init__(self, holder: dict[str, Any] | None) -> None:
        self.holder = holder or {}
        super().__init__(format_pipeline_lock_holder(self.holder))


def is_process_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _proc_stat_field(pid: int, index: int) -> int | None:
    """Return a numeric field (0-indexed *after* the ')' in comm) from /proc/<pid>/stat."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        remainder = raw.rsplit(")", 1)[-1].split()
        return int(remainder[index])
    except (IndexError, ValueError):
        return None


def _pid_start_time(pid: int) -> int | None:
    """Process start time in clock ticks since boot — stable identity across PID reuse."""
    return _proc_stat_field(pid, 19)


def _container_boot_token() -> str:
    """Best-effort fingerprint that changes whenever this container/host restarts.

    PID 1's start time (ticks since boot) changes whenever the container is
    recreated even though ordinary PIDs get reused, so it lets us tell apart a
    lock left behind by a *previous* container life from one held by a
    process that is genuinely still running in the *current* one (P3-007).
    The kernel boot_id is appended when available for extra entropy on bare
    metal / VM deployments where PID 1 may be long-lived.
    """
    parts: list[str] = []
    pid1_start = _proc_stat_field(1, 19)
    if pid1_start is not None:
        parts.append(f"pid1={pid1_start}")
    try:
        boot_id = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
        if boot_id:
            parts.append(f"boot={boot_id}")
    except OSError:
        pass
    if not parts:
        return "unknown"
    return "|".join(parts)


def read_lock() -> dict[str, Any] | None:
    path = lock_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def _is_lock_owner_alive(lock: dict[str, Any]) -> bool:
    """Validate that a lock's recorded owner is genuinely still running.

    Guards against two forms of false-positive "alive" from a bare
    ``os.kill(pid, 0)`` check (P3-007):

    1. Container restart — the pid on disk happens to be reused by an
       unrelated process in the *new* container life.
    2. Plain PID reuse within the same boot — the OS recycled the pid for a
       different process after the original one exited.
    """
    pid = lock.get("pid")
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return False
    if not is_process_alive(pid_int):
        return False

    lock_boot_token = lock.get("boot_token")
    if lock_boot_token and lock_boot_token != _container_boot_token():
        return False

    recorded_start = lock.get("pid_start_time")
    if recorded_start is not None:
        current_start = _pid_start_time(pid_int)
        if current_start is not None and int(recorded_start) != current_start:
            return False

    return True


def is_lock_active() -> bool:
    """Return True if a live process currently holds the pipeline lock."""
    lock = read_lock()
    return bool(lock) and _is_lock_owner_alive(lock)


def _resolve_lock_user(user: str | None = None) -> str | None:
    """Best-effort lock holder identity from explicit value or process env."""
    if user is not None:
        value = str(user).strip()
        return value or None
    authenticated = authenticated_user_from_env()
    if authenticated:
        return authenticated
    resolved = resolve_run_user()
    return resolved if resolved and resolved != "local" else None


def _write_lock_payload(payload: dict[str, Any]) -> None:
    lock_path().write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")


def acquire_lock(
    pid: int,
    station_id: str | None,
    run_id: str | None = None,
    *,
    user: str | None = None,
) -> None:
    """Atomically acquire the exclusive pipeline lock (P3-001).

    Raises :class:`PipelineLockError` immediately — with no blocking or
    retry — if another live process already holds the lock. A stale lock
    (dead pid, reused pid, or one left behind by a previous container boot)
    is reclaimed automatically.
    """
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    resolved_user = _resolve_lock_user(user)
    payload: dict[str, Any] = {
        "pid": int(pid),
        "station_id": station_id,
        "run_id": run_id,
        "boot_token": _container_boot_token(),
        "pid_start_time": _pid_start_time(int(pid)),
        "acquired_at": datetime.now(timezone.utc).isoformat(),
    }
    if resolved_user:
        payload["user"] = resolved_user
    data = json.dumps(payload, sort_keys=True).encode("utf-8")

    for _ in range(_MAX_RECLAIM_ATTEMPTS):
        # Write the payload to a private temp file *before* publishing it, then
        # publish with os.link — which atomically fails if the destination
        # already exists. This closes a TOCTOU window that existed when the
        # destination was created empty via O_CREAT|O_EXCL and written to
        # afterward: a concurrent caller could observe the empty/unparseable
        # file in between, mistake it for a stale lock, delete it, and create
        # its own — letting two callers both "win" the same lock.
        tmp_path = path.with_name(f"{path.name}.tmp-{os.getpid()}-{threading.get_ident()}")
        try:
            fd = os.open(str(tmp_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.link(str(tmp_path), str(path))
        except FileExistsError:
            current = read_lock()
            if current and int(current.get("pid", -1)) == int(pid) and _is_lock_owner_alive(current):
                # Idempotent re-acquire by the same process (e.g. UI parent + subprocess).
                # Refresh optional metadata when it becomes available in the child env.
                if resolved_user and current.get("user") != resolved_user:
                    current["user"] = resolved_user
                    _write_lock_payload(current)
                return
            if current and _is_lock_owner_alive(current):
                raise PipelineLockError(current) from None
            # Stale lock (or the momentarily-invisible target of another
            # in-flight publish) — reclaim it and retry the atomic create.
            try:
                path.unlink()
            except OSError:
                pass
            continue
        else:
            return
        finally:
            try:
                tmp_path.unlink()
            except OSError:
                pass

    raise PipelineLockError(read_lock())


def update_lock_run_id(pid: int, run_id: str | None) -> None:
    """Attach the run_id to an already-held lock once it becomes known.

    No-ops if the current lock is not held by ``pid`` (should not normally
    happen — defensive only).
    """
    current = read_lock()
    if not current or int(current.get("pid", -1)) != int(pid):
        return
    current["run_id"] = run_id
    lock_path().write_text(json.dumps(current, sort_keys=True), encoding="utf-8")


def release_lock(pid: int | None = None) -> None:
    path = lock_path()
    if not path.is_file():
        return
    if pid is not None:
        current = read_lock()
        if current and int(current.get("pid", -1)) != int(pid):
            return
    try:
        path.unlink()
    except OSError:
        pass


class PipelineHandle:
    """Lightweight handle for a running subprocess identified by PID."""

    def __init__(self, pid: int) -> None:
        self.pid = int(pid)

    def poll(self) -> int | None:
        return None if is_process_alive(self.pid) else 0

    def terminate(self) -> None:
        try:
            os.kill(self.pid, 15)
        except OSError:
            pass

    def kill(self) -> None:
        try:
            os.kill(self.pid, 9)
        except OSError:
            pass

    def wait(self, timeout: float | None = None) -> int | None:
        import time

        deadline = time.time() + (timeout or 30)
        while time.time() < deadline:
            if not is_process_alive(self.pid):
                return 0
            time.sleep(0.2)
        raise subprocess.TimeoutExpired(cmd=self.pid, timeout=timeout or 30)


def sync_session_pipeline_from_lock(station_id: str | None) -> Any | None:
    """Recover in-memory pipeline handle after browser refresh."""
    import streamlit as st

    clear_stale_lock()
    lock = read_lock()
    if not lock:
        return None
    lock_station = lock.get("station_id")
    if lock_station and station_id and lock_station != station_id:
        return None
    pid = int(lock.get("pid", 0))
    if not _is_lock_owner_alive(lock):
        release_lock(pid)
        return None
    handle = PipelineHandle(pid)
    st.session_state["pipeline_proc"] = handle
    return handle


def clear_stale_lock() -> None:
    current = read_lock()
    if not current:
        return
    if not _is_lock_owner_alive(current):
        release_lock()

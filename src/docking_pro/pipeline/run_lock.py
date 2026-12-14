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

Ownership is a per-run **owner token**, not the pid (review 06#7 / 15#2). The
API worker thread, batch queue threads and Streamlit batch threads all run in
one process with one pid, so a pid cannot tell two runs apart. Each
``acquire_lock`` call gets a fresh token unless the caller passes the token of
a lock it already holds; a re-acquire succeeds only with that exact token. The
UI parent, which acquires the lock for its orchestrator subprocess, hands the
token to the child in ``DOCKING_PRO_RUN_LOCK_OWNER`` so the child adopts it.

The lock file is only ever published whole (``os.link`` of a complete temp
file) or replaced whole (``os.replace``), so a reader never sees it empty
(06#8). Deleting a lock someone else wrote — stale-lock reclaim and
``clear_stale_lock`` — happens under a short OS file lock and only when the
file still holds the exact stale payload that was judged dead (06#9, 06#10).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import subprocess
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from docking_pro.identity import authenticated_user_from_env, resolve_run_user
from docking_pro.paths import rel

logger = logging.getLogger(__name__)

_LOCK_NAME = ".active_pipeline.lock"
_GUARD_NAME = ".active_pipeline.lock.guard"
_MAX_RECLAIM_ATTEMPTS = 5
# An unparseable lock file is treated as busy for this long before it is
# considered corrupt and reclaimed. Our own writers never expose a partial
# file, so this only matters for a foreign or truncated file.
_UNPARSEABLE_GRACE_S = 0.5
_UNPARSEABLE_POLL_S = 0.05
# Environment variable the UI parent uses to hand its lock token to the
# orchestrator subprocess it started (see ``ui/app.py``).
LOCK_OWNER_ENV = "DOCKING_PRO_RUN_LOCK_OWNER"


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


def new_lock_owner() -> str:
    """A fresh owner token for one pipeline run."""
    return uuid.uuid4().hex


def _read_lock_bytes() -> bytes | None:
    """Raw lock file bytes, ``None`` if there is no lock file.

    Any other read error (e.g. a Windows sharing violation while the file is
    being replaced) returns ``b""``, which callers treat as unparseable/busy.
    """
    try:
        return lock_path().read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        return b""


def _parse_lock(raw: bytes | None) -> dict[str, Any] | None:
    if not raw:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def read_lock() -> dict[str, Any] | None:
    return _parse_lock(_read_lock_bytes())


_guard_thread_lock = threading.Lock()


def _os_lock_fd(fd: int) -> None:
    try:
        import fcntl
    except ImportError:  # Windows (dev checkouts only; the backend ships on Linux)
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_EX)


def _os_unlock_fd(fd: int) -> None:
    try:
        import fcntl
    except ImportError:
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def _lock_file_guard() -> Iterator[None]:
    """Serialise every rewrite or delete of the station's lock file.

    Held only for a read-compare-write, never for a run. An OS file lock
    (``flock`` on Linux) covers other processes and is dropped by the kernel
    if the holder dies; the thread lock covers threads of this process.
    """
    guard = lock_path().with_name(_GUARD_NAME)
    guard.parent.mkdir(parents=True, exist_ok=True)
    with _guard_thread_lock:
        fd = os.open(str(guard), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            _os_lock_fd(fd)
            try:
                yield
            finally:
                _os_unlock_fd(fd)
        finally:
            os.close(fd)


def _replace_lock_payload(payload: dict[str, Any]) -> None:
    """Rewrite the lock file atomically (temp file + ``os.replace``), so a
    concurrent reader sees either the old payload or the new one, never an
    empty file (06#8). Call only under :func:`_lock_file_guard`."""
    path = lock_path()
    tmp_path = path.with_name(f"{path.name}.rewrite-{os.getpid()}-{uuid.uuid4().hex}")
    tmp_path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    try:
        for attempt in range(20):
            try:
                os.replace(str(tmp_path), str(path))
                return
            except PermissionError:
                # Windows refuses to replace a file another handle has open.
                if attempt == 19:
                    raise
                time.sleep(0.01)
    finally:
        try:
            tmp_path.unlink()
        except OSError:
            pass


def _unlink_if_unchanged(expected: bytes) -> bool:
    """Delete the lock file only if it still holds exactly ``expected``.

    Used to reclaim a lock judged stale. Between the judgement and the delete
    another caller may already have reclaimed it and published its own live
    lock; comparing the bytes under the guard keeps that new lock (06#9).
    """
    with _lock_file_guard():
        if _read_lock_bytes() != expected:
            return False
        try:
            lock_path().unlink()
        except FileNotFoundError:
            return False
        return True


def _wait_while_unchanged(raw: bytes) -> bool:
    """Poll a lock file that could not be parsed. True once it changes."""
    deadline = time.monotonic() + _UNPARSEABLE_GRACE_S
    while time.monotonic() < deadline:
        time.sleep(_UNPARSEABLE_POLL_S)
        if _read_lock_bytes() != raw:
            return True
    return False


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


def _refresh_lock_user(owner: str, user: str) -> None:
    with _lock_file_guard():
        current = read_lock()
        if not current or current.get("owner") != owner or current.get("user") == user:
            return
        current["user"] = user
        _replace_lock_payload(current)


def acquire_lock(
    pid: int,
    station_id: str | None,
    run_id: str | None = None,
    *,
    user: str | None = None,
    owner: str | None = None,
) -> str:
    """Atomically acquire the exclusive pipeline lock (P3-001) and return its owner token.

    Raises :class:`PipelineLockError` immediately — with no blocking or
    retry — if a live owner already holds the lock. A stale lock (dead pid,
    reused pid, or one left behind by a previous container boot) is reclaimed
    automatically.

    ``owner`` is the token of a lock the caller already holds (the UI parent
    acquires for its subprocess and hands the token over); with it the call is
    an idempotent re-acquire. Without it a fresh token is minted, so a second
    run in the same process — same pid — is refused like any other (06#7).
    Pass the returned token to :func:`release_lock` and
    :func:`update_lock_run_id`.
    """
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    owner = owner or new_lock_owner()
    resolved_user = _resolve_lock_user(user)
    payload: dict[str, Any] = {
        "pid": int(pid),
        "owner": owner,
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
        tmp_path = path.with_name(f"{path.name}.tmp-{os.getpid()}-{threading.get_ident()}-{uuid.uuid4().hex[:8]}")
        try:
            fd = os.open(str(tmp_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.link(str(tmp_path), str(path))
        except FileExistsError:
            raw = _read_lock_bytes()
            if raw is None:
                # Released between our link attempt and the read: retry.
                continue
            current = _parse_lock(raw)
            if current is None:
                # Unparseable. Our writers never expose a partial file, so treat
                # it as busy (06#8) and reclaim it only if it stays unchanged.
                if not _wait_while_unchanged(raw):
                    _unlink_if_unchanged(raw)
                continue
            if current.get("owner") == owner and _is_lock_owner_alive(current):
                # Idempotent re-acquire with the holder's own token (UI parent
                # + subprocess). Refresh optional metadata from the child env.
                if resolved_user and current.get("user") != resolved_user:
                    _refresh_lock_user(owner, resolved_user)
                return owner
            if _is_lock_owner_alive(current):
                raise PipelineLockError(current) from None
            # Stale lock: delete exactly this payload, never a lock another
            # caller published after we read it (06#9), then retry the create.
            _unlink_if_unchanged(raw)
            continue
        else:
            return owner
        finally:
            try:
                tmp_path.unlink()
            except OSError:
                pass

    raise PipelineLockError(read_lock())


def _lock_matches(current: dict[str, Any], pid: int | None, owner: str | None) -> bool:
    if owner is not None:
        return current.get("owner") == owner
    try:
        return int(current.get("pid", -1)) == int(pid)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


def update_lock_run_id(pid: int | None, run_id: str | None, *, owner: str | None = None) -> None:
    """Attach the run_id to an already-held lock once it becomes known.

    Matches the lock by ``owner`` token when given, else by ``pid``. No-ops if
    the current lock is not this holder's (should not normally happen —
    defensive only). The file is replaced atomically (06#8).
    """
    if (pid is None and owner is None) or _read_lock_bytes() is None:
        return
    with _lock_file_guard():
        current = read_lock()
        if not current or not _lock_matches(current, pid, owner):
            return
        current["run_id"] = run_id
        _replace_lock_payload(current)


def release_lock(pid: int | None = None, *, owner: str | None = None, force: bool = False) -> None:
    """Release the lock if it is held by ``owner`` (token) or, failing that, ``pid``.

    With neither, nothing is released unless ``force=True``: an unconditional
    delete would remove a lock acquired by another run in the meantime (06#10).
    """
    if pid is None and owner is None and not force:
        logger.warning("release_lock called without pid or owner; not releasing")
        return
    if _read_lock_bytes() is None:
        # Nothing to release; do not create runs/ or the guard file for it.
        return
    with _lock_file_guard():
        current = read_lock()
        if not force:
            if current is None:
                # No lock, or one we cannot read: it is not provably ours.
                return
            if not _lock_matches(current, pid, owner):
                return
        try:
            lock_path().unlink()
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
        clear_stale_lock()
        return None
    handle = PipelineHandle(pid)
    st.session_state["pipeline_proc"] = handle
    return handle


def clear_stale_lock() -> bool:
    """Delete the lock if its owner is dead. Returns True if it was deleted.

    The delete happens under the lock-file guard and only if the file still
    holds the exact payload that was found dead, so a lock acquired after the
    check survives (06#10).
    """
    raw = _read_lock_bytes()
    current = _parse_lock(raw)
    if raw is None or not current:
        return False
    if _is_lock_owner_alive(current):
        return False
    return _unlink_if_unchanged(raw)

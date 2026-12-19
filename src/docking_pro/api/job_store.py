"""Persistent API job records across process restarts."""

from __future__ import annotations

import fcntl
import json
import logging
import os
import threading
import time
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from docking_pro.paths import get_project_root, station_root

logger = logging.getLogger(__name__)

_STORE_LOCK = threading.Lock()
_STORE_FILENAME = ".api_jobs.json"
_DEFAULT_JOB_TTL_DAYS = 7


class CorruptJobStoreError(RuntimeError):
    """Raised when the on-disk job store is corrupt and must not be overwritten."""


class JobStoreWriteError(RuntimeError):
    """Raised when a station job store cannot be written in the station directory."""


def corrupt_store_message(path: Path, quarantined: Path | None = None) -> str:
    """User-facing sentence naming the corrupt job store."""
    moved = (
        f" It was set aside as {quarantined.name}."
        if quarantined is not None and quarantined != path
        else ""
    )
    return (
        f"The job store {path} is corrupt, so no job was started.{moved} "
        "Start the job again; ask an administrator to inspect the set-aside file."
    )


class _CorruptStoreSentinel(dict):
    """Empty-looking dict that marks a quarantined corrupt store (do not write)."""

    def __init__(self, path: Path | None = None, quarantined: Path | None = None) -> None:
        super().__init__()
        self.path = path
        self.quarantined = quarantined

    @property
    def is_corrupt(self) -> bool:
        return True

    def message(self) -> str:
        if self.path is None:
            return "The job store is corrupt, so no job was started."
        return corrupt_store_message(self.path, self.quarantined)


def _job_ttl_days() -> int:
    raw = os.environ.get("DOCKING_PRO_JOB_TTL_DAYS", str(_DEFAULT_JOB_TTL_DAYS))
    try:
        return max(0, int(raw))
    except ValueError:
        return _DEFAULT_JOB_TTL_DAYS


def _global_store_path() -> Path:
    path = get_project_root() / "workspaces" / _STORE_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _station_store_path(station_id: str) -> Path:
    path = station_root(station_id) / _STORE_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _store_path_for_job(job: dict[str, Any] | None, *, station_id: str | None = None) -> Path:
    resolved_station = station_id
    if resolved_station is None and job is not None:
        raw = job.get("station_id")
        resolved_station = str(raw).strip() if raw else None
    if resolved_station:
        return _station_store_path(resolved_station)
    return _global_store_path()


def _fallback_store_path(path: Path) -> Path:
    """When `workspaces/` is mounted read-only, keep job-store state in /tmp."""
    try:
        rel = path.relative_to(get_project_root() / "workspaces")
    except ValueError:
        rel = Path(path.name)
    root = Path(tempfile.gettempdir()) / "docking_pro_job_store"
    return root / rel


def _is_station_store(path: Path) -> bool:
    """True for ``workspaces/<station>/.api_jobs.json`` (not the global store or a /tmp copy)."""
    try:
        rel = path.relative_to(get_project_root() / "workspaces")
    except ValueError:
        return False
    return len(rel.parts) >= 2


def _all_store_paths() -> list[Path]:
    global_store = _global_store_path()
    paths = [global_store, _fallback_store_path(global_store)]
    workspaces = get_project_root() / "workspaces"
    if workspaces.is_dir():
        for child in sorted(workspaces.iterdir()):
            if not child.is_dir():
                continue
            store = child / _STORE_FILENAME
            if store.is_file():
                paths.append(store)
            paths.append(_fallback_store_path(store))
    return paths


def _parse_timestamp(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def prune_expired_jobs(jobs: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Public wrapper: the API server prunes its in-memory copy the same way (02#8)."""
    return _prune_expired_jobs(jobs)


def _prune_expired_jobs(jobs: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Drop completed/failed jobs older than the configured TTL."""
    ttl_days = _job_ttl_days()
    if ttl_days <= 0:
        return jobs
    cutoff = datetime.now(timezone.utc) - timedelta(days=ttl_days)
    pruned: dict[str, dict[str, Any]] = {}
    for job_id, job in jobs.items():
        completed_at = job.get("completed_at")
        if completed_at:
            ts = _parse_timestamp(str(completed_at))
            if ts is not None and ts < cutoff:
                continue
        pruned[job_id] = job
    return pruned


def _lock_path_for(store_path: Path) -> Path:
    return store_path.with_name(store_path.name + ".lock")


@contextmanager
def _store_file_lock(path: Path) -> Iterator[None]:
    """Exclusive fcntl lock for read-modify-write of a job store file."""
    lock_path = _lock_path_for(path)
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with open(lock_path, "a+", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
    except PermissionError:
        # Some test environments mount workspaces read-only / restricted.
        # Job-store correctness is still fine for unit tests; just skip locking.
        yield


def _quarantine_corrupt_store(path: Path) -> Path:
    stamp = time.strftime("%Y%m%d%H%M%S")
    dest = path.with_name(f"{path.name}.corrupt.{stamp}")
    try:
        path.replace(dest)
        logger.error(
            "Quarantined corrupt job store %s -> %s; refusing writes until repaired",
            path,
            dest,
        )
    except OSError as exc:
        logger.error("Failed to quarantine corrupt job store %s: %s", path, exc)
        dest = path
    return dest


def _is_corrupt_store(jobs: dict[str, dict[str, Any]]) -> bool:
    return isinstance(jobs, _CorruptStoreSentinel) or getattr(jobs, "is_corrupt", False)


def _read_store(path: Path, *, quarantine: bool = False) -> dict[str, dict[str, Any]]:
    """Read one store file. A corrupt file is moved aside only when ``quarantine``.

    Read-only callers (poll, active-job lookup) just skip a corrupt store, so the
    next submit still finds it and can tell the user which store is corrupt.
    """
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except PermissionError:
        logger.warning("Permission denied reading job store %s; skipping", path)
        return {}
    except (json.JSONDecodeError, OSError) as exc:
        logger.error("Corrupt or unreadable job store %s: %s", path, exc)
        dest = _quarantine_corrupt_store(path) if quarantine else None
        return _CorruptStoreSentinel(path, dest)
    jobs = data.get("jobs") if isinstance(data, dict) else data
    loaded = dict(jobs) if isinstance(jobs, dict) else {}
    return _sanitize_store(loaded)


def _job_for_storage(job: dict[str, Any]) -> dict[str, Any]:
    """Redact plaintext key material before disk write.

    `submitted_api_key` is expected to already be a SHA-256 hash at this stage, so we keep
    it, but we remove any plaintext API key that may be embedded under `request.*`.
    """
    cleaned = dict(job)
    request = cleaned.get("request")
    if isinstance(request, dict):
        request = dict(request)
        request.pop("submitted_api_key", None)
        cleaned["request"] = request
    return cleaned


def _sanitize_store(jobs: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {job_id: _job_for_storage(job) if isinstance(job, dict) else job for job_id, job in jobs.items()}


def _write_store(path: Path, jobs: dict[str, dict[str, Any]]) -> None:
    if _is_corrupt_store(jobs):
        raise CorruptJobStoreError(
            jobs.message() if isinstance(jobs, _CorruptStoreSentinel) else corrupt_store_message(path)
        )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        jobs = _sanitize_store(_prune_expired_jobs(jobs))
        tmp = path.with_suffix(".json.tmp")
        payload = {"jobs": jobs}
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        if _is_station_store(path):
            # A station's jobs must live with the station: a /tmp copy is lost on
            # restart and the poll then answers "Job not found".
            raise JobStoreWriteError(
                f"The job store {path} could not be written ({exc.strerror or exc}). "
                "Fix the permissions on the station directory, then start the job again."
            ) from exc
        if not isinstance(exc, PermissionError):
            raise
        fallback = _fallback_store_path(path)
        if fallback == path:
            raise
        logger.warning(
            "Permission denied writing job store %s; falling back to %s", path, fallback
        )
        _write_store(fallback, jobs)


def load_jobs() -> dict[str, dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for path in _all_store_paths():
        with _STORE_LOCK:
            with _store_file_lock(path):
                jobs = _read_store(path)
                if _is_corrupt_store(jobs):
                    continue
                merged.update(jobs)
    return merged


def save_jobs(jobs: dict[str, dict[str, Any]], *, station_id: str | None = None) -> None:
    path = _store_path_for_job(None, station_id=station_id)
    with _STORE_LOCK:
        with _store_file_lock(path):
            _write_store(path, jobs)


def upsert_job(job_id: str, job: dict[str, Any]) -> None:
    with _STORE_LOCK:
        path = _store_path_for_job(job)
        with _store_file_lock(path):
            jobs = _read_store(path, quarantine=True)
            if _is_corrupt_store(jobs):
                logger.error(
                    "Refusing upsert_job(%s): job store %s is corrupt/quarantined",
                    job_id,
                    path,
                )
                raise CorruptJobStoreError(
                    jobs.message()
                    if isinstance(jobs, _CorruptStoreSentinel)
                    else corrupt_store_message(path)
                )
            jobs[job_id] = job
            _write_store(path, jobs)


def update_job(job_id: str, **updates: Any) -> dict[str, Any] | None:
    with _STORE_LOCK:
        for path in _all_store_paths():
            with _store_file_lock(path):
                jobs = _read_store(path)
                if _is_corrupt_store(jobs):
                    logger.error(
                        "Skipping update_job(%s) on corrupt store %s",
                        job_id,
                        path,
                    )
                    continue
                if job_id not in jobs:
                    continue
                job = jobs[job_id]
                job.update(updates)
                jobs[job_id] = job
                _write_store(path, jobs)
                return dict(job)
    return None


def get_job(job_id: str) -> dict[str, Any] | None:
    with _STORE_LOCK:
        for path in _all_store_paths():
            with _store_file_lock(path):
                jobs = _read_store(path)
                if _is_corrupt_store(jobs):
                    continue
                job = jobs.get(job_id)
                if job is not None:
                    return dict(job)
    return None


def clear_jobs() -> None:
    with _STORE_LOCK:
        for path in _all_store_paths():
            with _store_file_lock(path):
                jobs = _read_store(path)
                if _is_corrupt_store(jobs):
                    logger.error("Refusing clear_jobs on corrupt store %s", path)
                    continue
                _write_store(path, {})

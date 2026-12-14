"""Portable path resolution for the Arene Docking project."""

from __future__ import annotations

import os
import re
from contextlib import contextmanager
from contextvars import ContextVar, Token
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Iterator

_active_station_var: ContextVar[str | None] = ContextVar("active_station", default=None)

_SAFE_STATION_ID_RE = re.compile(r"^[A-Za-z0-9_\-]+$")


@lru_cache(maxsize=1)
def get_project_root() -> Path:
    """Return the project root directory."""
    env_root = os.environ.get("DOCKING_PRO_ROOT")
    if env_root:
        return Path(env_root).resolve()

    cursor = Path.cwd().resolve()
    for candidate in [cursor, *cursor.parents]:
        if (candidate / "config" / "default.yaml").exists():
            return candidate

    return Path(__file__).resolve().parents[2]


def clear_paths_cache() -> None:
    """Clear cached path resolution (call when switching stations)."""
    get_project_root.cache_clear()


def set_active_station(station_id: str | None) -> None:
    """Set the active Docking Station for path resolution, process-wide.

    This sets both the per-context :data:`_active_station_var` and the
    ``DOCKING_PRO_STATION`` environment variable. The environment variable is
    what child processes (Vina/PLIP workers, cloud jobs, the Streamlit UI's
    subprocesses) inherit, so it must stay in step for single-station
    processes: the CLI, scripts and the single-user Streamlit UI.

    Server processes that handle several stations concurrently must use
    :func:`active_station_context` instead, which is per-context only.
    """
    _active_station_var.set(station_id)
    if station_id:
        os.environ["DOCKING_PRO_STATION"] = station_id
    else:
        os.environ.pop("DOCKING_PRO_STATION", None)


def get_active_station() -> str | None:
    """Return the active station id: the runtime context first, then the environment.

    The ContextVar is checked **before** ``DOCKING_PRO_STATION`` so that a
    request or task scoped with :func:`active_station_context` always resolves
    its own station, even while another thread in the same process has a
    different station in the environment (P3-019). The environment variable
    remains the fallback, because it is how a station reaches a child process
    that has no ContextVar of its own.
    """
    station = _active_station_var.get()
    if station:
        return station
    env_station = os.environ.get("DOCKING_PRO_STATION")
    if env_station:
        return env_station
    return None


@contextmanager
def active_station_context(station_id: str | None) -> Iterator[None]:
    """Temporarily scope path resolution to a station within the current task/thread.

    Scoping is per-context only: the process-wide ``DOCKING_PRO_STATION``
    environment variable is deliberately left untouched, so two threads (for
    example two sync FastAPI route handlers) can hold different stations at the
    same time without either seeing the other's. Child processes spawned inside
    this context still receive the station, because
    :func:`docking_pro.pipeline.pipeline_utils.python_worker_env` reads it from
    :func:`get_active_station` and passes it in the child's environment.
    """
    if station_id is None:
        yield
        return

    token: Token[str | None] = _active_station_var.set(station_id)
    try:
        yield
    finally:
        _active_station_var.reset(token)


def station_root(station_id: str) -> Path:
    """Return the root path for a specific station workspace."""
    return get_project_root() / "workspaces" / station_id


def validate_station_id(station_id: str) -> str:
    """Validate a station id is safe and confined to the workspaces tree.

    Rejects empty ids, path separators, traversal sequences (``..``), NUL
    bytes, and any characters outside the safe ``[A-Za-z0-9_-]`` charset.
    As a defense-in-depth check, also rejects ids whose resolved station
    root would fall outside ``<project_root>/workspaces``.

    Returns the validated (stripped) station id, unchanged otherwise.
    """
    candidate = (station_id or "").strip()
    if not candidate:
        raise ValueError("station_id is required")
    if any(token in candidate for token in ("..", "/", "\\", "\0")):
        raise ValueError(f"Invalid station_id: {station_id!r}")
    if not _SAFE_STATION_ID_RE.match(candidate):
        raise ValueError(f"Invalid station_id: {station_id!r}")

    workspaces = (get_project_root() / "workspaces").resolve()
    resolved = station_root(candidate).resolve()
    try:
        resolved.relative_to(workspaces)
    except ValueError as exc:
        raise ValueError(f"station_id escapes workspace root: {station_id!r}") from exc
    return candidate


def get_workspace_root() -> Path | None:
    """Return the active station workspace root, if a station is selected."""
    station_id = get_active_station()
    if not station_id:
        return None
    return station_root(station_id)


def rel(*parts: str) -> Path:
    """Build a path relative to the active station or project root."""
    workspace = get_workspace_root()
    if workspace is not None:
        return workspace.joinpath(*parts)
    return get_project_root().joinpath(*parts)


def rel_global(*parts: str) -> Path:
    """Build a path relative to the project root (never station-scoped)."""
    return get_project_root().joinpath(*parts)


def ensure_dirs(paths: Iterable[str | Path]) -> None:
    """Create directories if they do not exist."""
    for path in paths:
        Path(path).mkdir(parents=True, exist_ok=True)


def setup_runtime_directories() -> None:
    """Create the standard runtime directory tree for the active workspace."""
    dirs = [
        rel("ligands"),
        rel("pdbqt_ligands"),
        rel("pdbqt_receptors"),
        rel("proteins/raw"),
        rel("proteins/clean"),
        rel("proteins/protonated"),
        rel("proteins/custom"),
        rel("results/docked_poses"),
        rel("results/ligands"),
        rel("results/pdbqt_ligands"),
        rel("results/plots"),
        rel("results/vina_maps"),
        rel("runs"),
        rel("figures"),
        rel("logs"),
    ]
    ensure_dirs(dirs)

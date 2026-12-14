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


class UnsafePathError(ValueError):
    """A user-supplied name or path would leave the directory it belongs in."""


_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")


def validate_path_component(name: object, *, kind: str = "name") -> str:
    """Return ``name`` unchanged if it is safe to use as one file-name component.

    This is the one check for every user-controlled name that ends up in a
    file path: ligand ids, target / receptor names, uploaded filenames. It
    rejects only what can move a path out of its directory or is unusable as
    a file name on any platform the product ships on:

    * empty / whitespace-only names;
    * ``/`` or ``\\`` (POSIX and Windows separators);
    * a Windows drive prefix such as ``C:`` (``Path(d) / "C:x"`` drops ``d``);
    * names made only of dots (``.``, ``..``, ``...``);
    * NUL and other control characters.

    Spaces, inner dots, Unicode, brackets and the like are left alone, so
    names that worked before keep working. Glob metacharacters are allowed:
    callers that glob on a name must ``glob.escape`` it.
    """
    if not isinstance(name, str):
        raise UnsafePathError(f"Invalid {kind}: expected text, got {type(name).__name__}")
    stripped = name.strip()
    if not stripped:
        raise UnsafePathError(f"Invalid {kind}: name cannot be empty")
    if "/" in name or "\\" in name:
        raise UnsafePathError(f"Invalid {kind} {name!r}: path separators are not allowed")
    if _WINDOWS_DRIVE_RE.match(stripped):
        raise UnsafePathError(f"Invalid {kind} {name!r}: a drive prefix is not allowed")
    if set(stripped) == {"."}:
        raise UnsafePathError(f"Invalid {kind} {name!r}: not a file name")
    if _CONTROL_CHAR_RE.search(name):
        raise UnsafePathError(f"Invalid {kind} {name!r}: control characters are not allowed")
    return name


def is_safe_path_component(name: object) -> bool:
    """Return True when :func:`validate_path_component` would accept ``name``."""
    try:
        validate_path_component(name)
    except UnsafePathError:
        return False
    return True


def _normalised(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(str(path))))


def is_within(path: str | Path, root: str | Path) -> bool:
    """Return True when ``path`` is ``root`` or lies under it, compared lexically.

    The comparison normalises ``..`` and case (on Windows) but does not follow
    symlinks, so a workspace that is itself a symlink keeps working. Paths on
    different drives are never contained.
    """
    target = _normalised(path)
    base = _normalised(root)
    try:
        return os.path.commonpath([target, base]) == base
    except ValueError:
        return False


def ensure_within(path: str | Path, root: str | Path, *, what: str = "path") -> Path:
    """Return ``Path(path)`` if it lies under ``root``; raise :class:`UnsafePathError` otherwise."""
    if not is_within(path, root):
        raise UnsafePathError(f"{what} escapes {root}: {path}")
    return Path(path)


def contained_join(root: str | Path, *parts: str | Path) -> Path:
    """Join ``parts`` onto ``root`` and refuse a result outside ``root``.

    Catches ``..`` segments, absolute parts (POSIX ``/x`` and Windows
    ``C:\\x`` / ``\\\\server\\x``) and drive-relative parts (``C:x``), all of
    which ``Path.joinpath`` would otherwise follow.
    """
    base = Path(root)
    joined = base.joinpath(*parts)
    if not is_within(joined, base):
        raise UnsafePathError(f"Path escapes {base}: {joined}")
    return joined


def rel(*parts: str) -> Path:
    """Build a path relative to the active station or project root.

    The result must stay inside that root: a part carrying ``..``, an absolute
    path or a drive raises :class:`UnsafePathError` instead of silently
    resolving into another station or anywhere on disk.
    """
    workspace = get_workspace_root()
    if workspace is not None:
        return contained_join(workspace, *parts)
    return contained_join(get_project_root(), *parts)


def rel_global(*parts: str) -> Path:
    """Build a path relative to the project root (never station-scoped), contained like :func:`rel`."""
    return contained_join(get_project_root(), *parts)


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

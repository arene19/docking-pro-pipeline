"""YAML configuration helpers."""

from __future__ import annotations

import copy
import os
import tempfile
import threading
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Callable, Iterator

import yaml
from rdkit import Chem

from docking_pro.logging_config import get_logger
from docking_pro.paths import rel, rel_global

logger = get_logger(__name__)

_LOAD_FAILED_STATIONS: set[str] = set()

# 06#13. Editing a station's library is a read-modify-write: a route loads the
# whole master config, changes one entry and writes the whole document back.
# Two of those at once — a CSV ligand import and a receptor upload, say — used
# to end with whichever wrote second replacing the other's work, while both HTTP
# responses reported success.
#
# Two pieces are needed. ``_station_config_lock`` serialises writers, across
# processes as well as threads, since the Streamlit UI and the API are separate
# processes. And the snapshot below records what a loader actually saw, so a
# writer that finds the file changed underneath it can tell its own edits from
# the other writer's and keep both, rather than guessing or clobbering.
#
# The snapshot is a ContextVar, not a thread-local, because three of the
# handlers on this path (``upload_receptor``, ``upload_structures`` and
# ``import_ligand_csv``) are ``async def``: they share one event-loop thread, so
# a thread-local would hand one request another request's snapshot. A ContextVar
# is copied per task and per threadpool call, which is what this needs. Never
# mutate the mapping in place — the copies share it — always ``set`` a new one.
_CONFIG_SNAPSHOTS: ContextVar[dict[str, dict[str, Any]]] = ContextVar(
    "docking_pro_config_snapshots", default={}
)

_STATION_LOCKS: dict[str, threading.RLock] = {}
_STATION_LOCKS_GUARD = threading.Lock()
# How deep the current holder is nested in ``station_config_lock`` per
# station. Only ever read or written while that station's ``RLock`` is
# held, so the holder is alone in here for its own station.
_STATION_LOCK_DEPTH: dict[str, int] = {}


class MasterConfigLoadError(ValueError):
    """Raised when a station config file exists but cannot be read."""


class MasterConfigSaveBlockedError(ValueError):
    """Raised when disk master config could not be loaded and writes must be blocked."""


def station_load_failed(station_id: str) -> bool:
    return station_id in _LOAD_FAILED_STATIONS


def set_station_load_failed(station_id: str, failed: bool) -> None:
    if failed:
        _LOAD_FAILED_STATIONS.add(station_id)
    else:
        _LOAD_FAILED_STATIONS.discard(station_id)


def _require_writable_station(station_id: str) -> None:
    if station_load_failed(station_id):
        raise MasterConfigSaveBlockedError(
            "Cannot save — station config failed to load from disk. "
            "Fix config_master.yaml and refresh the page."
        )


def dry_run_marker_path(station_id: str) -> Path:
    return station_root(station_id) / ".dry_run_passed"


def read_dry_run_passed(station_id: str) -> bool:
    return dry_run_marker_path(station_id).is_file()


def write_dry_run_passed(station_id: str, passed: bool) -> None:
    path = dry_run_marker_path(station_id)
    if passed:
        from datetime import datetime, timezone

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(datetime.now(timezone.utc).isoformat(), encoding="utf-8")
    elif path.is_file():
        path.unlink(missing_ok=True)


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load a YAML configuration file from the active station or project template."""
    if path:
        config_path = Path(path)
    else:
        station_config = rel("config.yaml")
        if station_config.exists():
            config_path = station_config
        else:
            config_path = rel_global("config", "default.yaml")
    with open(config_path, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def save_config(path: str | Path, config: dict[str, Any]) -> None:
    """Persist configuration to YAML with an atomic same-directory replace."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = yaml.dump(config, default_flow_style=False, sort_keys=False)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, destination)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _station_lock_object(station_id: str) -> threading.RLock:
    with _STATION_LOCKS_GUARD:
        lock = _STATION_LOCKS.get(station_id)
        if lock is None:
            lock = threading.RLock()
            _STATION_LOCKS[station_id] = lock
        return lock


@contextmanager
def _cross_process_lock(lock_path: Path) -> Iterator[None]:
    """Hold an exclusive lock on ``lock_path`` for as long as the block runs.

    ``fcntl`` on POSIX, ``msvcrt`` on Windows — this product ships a Windows
    desktop build, so a POSIX-only lock would leave exactly the install that has
    both the UI and the API running unprotected.

    If the lock cannot be taken at all (a read-only or restricted workspace), the
    block still runs: the in-process lock is already held by the caller, so
    concurrent threads are still serialised, and refusing the edit outright would
    be worse than leaving the cross-process case to chance. That path is logged.
    """
    handle = None
    locked = False
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(lock_path, "a+", encoding="utf-8")
    except OSError as exc:
        logger.warning("Station config lock %s unavailable (%s) — in-process only", lock_path, exc)
        yield
        return

    try:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            locked = True
        except OSError as exc:
            logger.warning("Could not lock %s (%s) — in-process only", lock_path, exc)
        yield
    finally:
        if locked:
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()


@contextmanager
def station_config_lock(station_id: str) -> Iterator[None]:
    """Serialise station-config writes against other threads and other processes.

    Re-entrant, because this lock nests: ``save_library_config`` holds it and
    then calls ``save_master_config``, which takes it again. The in-process
    ``RLock`` lets the same thread back in, but ``flock`` is tied to the open
    file description, so re-opening ``.config.lock`` in the same process
    produces a *second* description that blocks against the lock this process
    is already holding — the thread deadlocks against itself.

    So the file lock belongs to the outermost block alone: inner blocks are
    already covered by it, and only the outermost one releases it. Without the
    count an inner block would unlock on exit and leave the rest of the
    outermost critical section running with no cross-process protection.
    """
    with _station_lock_object(station_id):
        depth = _STATION_LOCK_DEPTH.get(station_id, 0)
        _STATION_LOCK_DEPTH[station_id] = depth + 1
        try:
            with ExitStack() as stack:
                if depth == 0:
                    stack.enter_context(
                        _cross_process_lock(station_root(station_id) / ".config.lock")
                    )
                yield
        finally:
            remaining = _STATION_LOCK_DEPTH.get(station_id, 1) - 1
            if remaining > 0:
                _STATION_LOCK_DEPTH[station_id] = remaining
            else:
                _STATION_LOCK_DEPTH.pop(station_id, None)


def _remember_config_snapshot(station_id: str, config: dict[str, Any]) -> None:
    """Record what this loader saw, for the merge in :func:`save_master_config`."""
    snapshots = _CONFIG_SNAPSHOTS.get()
    _CONFIG_SNAPSHOTS.set({**snapshots, station_id: copy.deepcopy(config)})


def _merge_entry_sections(
    snapshot: dict[str, Any], mine: dict[str, Any], disk: dict[str, Any]
) -> dict[str, Any]:
    """Three-way merge of ``mine`` onto ``disk``, using ``snapshot`` for intent.

    A key I changed or added goes in; a key I deleted (in the snapshot, gone from
    mine) comes out; anything I did not touch keeps whatever is on disk now. So a
    ligand import and a receptor upload that overlap both land, instead of one
    silently replacing the other.

    Where both edited the *same* key, mine wins and the collision is logged. That
    is a genuine conflict and there is nothing in the data to resolve it with;
    what matters is that it is now one key rather than the whole document.
    """
    merged = dict(disk)
    for key, value in mine.items():
        if key in snapshot and snapshot[key] == value and key in disk and disk[key] != value:
            # Untouched by me, changed by them: keep theirs.
            continue
        if key in disk and disk[key] != value and snapshot.get(key) != disk[key]:
            logger.warning("Station config: concurrent edits to %r — keeping this request's", key)
        merged[key] = value
    for key in snapshot:
        if key not in mine and key in merged and merged[key] == snapshot[key]:
            # Deleted by me, untouched by them.
            del merged[key]
    return merged


def _merge_with_disk(config: dict[str, Any], station_id: str) -> dict[str, Any]:
    """Reconcile ``config`` with the master file as it stands right now.

    Called with the station lock held. With no snapshot — a caller that writes
    without having loaded, such as the demo loader or a station import — the
    document is written as given, because there is no way to tell which parts of
    it were meant as edits.
    """
    snapshot = _CONFIG_SNAPSHOTS.get().get(station_id)
    if snapshot is None:
        return config

    master_path = station_root(station_id) / "config_master.yaml"
    if not master_path.is_file():
        return config
    try:
        disk = _read_yaml_mapping(master_path)
    except MasterConfigLoadError:
        # Unreadable on disk: the caller's document is the only good copy.
        return config
    if disk == snapshot:
        return config

    merged = dict(disk)
    for key, value in config.items():
        if key in ("ligands", "receptors"):
            mine = value if isinstance(value, dict) else {}
            theirs = disk.get(key) if isinstance(disk.get(key), dict) else {}
            was = snapshot.get(key) if isinstance(snapshot.get(key), dict) else {}
            merged[key] = _merge_entry_sections(was, mine, theirs)
            continue
        merged[key] = value
    for key in snapshot:
        if key not in config and key in merged and merged[key] == snapshot[key]:
            del merged[key]
    logger.info(
        "Station %s config changed under this request — merged instead of overwriting", station_id
    )
    return merged


def _save_configs_together(*documents: tuple[Path, dict[str, Any]]) -> None:
    """Write several YAML files, staging every temp file before replacing any.

    ``save_master_config`` writes ``config_master.yaml`` and then ``config.yaml``,
    and a run reads the second. Writing them one at a time meant a failure while
    serialising or writing the second — a full disk, a crash — left the file a
    run actually loads describing a different library from the master. Staging
    both temps first moves every failure that can be anticipated to before the
    first replace. The two replaces themselves cannot be made one atomic step
    without changing the on-disk format; what is left is the microseconds
    between them, where before there was the whole of the second write.
    """
    staged: list[tuple[Path, Path]] = []
    try:
        for destination, document in documents:
            destination.parent.mkdir(parents=True, exist_ok=True)
            payload = yaml.dump(document, default_flow_style=False, sort_keys=False)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=destination.parent,
                prefix=f".{destination.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temp_path = Path(handle.name)
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            staged.append((temp_path, destination))
        for temp_path, destination in staged:
            os.replace(temp_path, destination)
    finally:
        for temp_path, _ in staged:
            temp_path.unlink(missing_ok=True)


def get_smiles(entry: Any) -> str | None:
    """Extract SMILES from flat string or ``{smiles, active}`` dict."""
    if isinstance(entry, dict):
        return entry.get("smiles")
    if isinstance(entry, str):
        return entry
    return None


def is_active(entry: Any, default: bool = True) -> bool:
    """Return whether a config entry is marked active."""
    if isinstance(entry, dict):
        return bool(entry.get("active", default))
    return default


def canonicalize_smiles(smiles: str) -> str | None:
    """Return canonical SMILES or None if invalid."""
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    return Chem.MolToSmiles(mol)


def ligands_to_smiles_dict(
    ligands: dict[str, Any], *, active_only: bool = False
) -> dict[str, str]:
    """Convert ligand config entries to a flat name → SMILES mapping."""
    output: dict[str, str] = {}
    for name, entry in (ligands or {}).items():
        if active_only and not is_active(entry):
            continue
        smi = get_smiles(entry)
        if smi:
            output[name] = smi
    return output


def active_ligand_names(ligands: dict[str, Any]) -> list[str]:
    """Return names of active ligands."""
    return [name for name, entry in (ligands or {}).items() if is_active(entry)]


def active_receptor_names(receptors: dict[str, Any]) -> list[str]:
    """Return names of active receptors."""
    return [name for name, entry in (receptors or {}).items() if is_active(entry, default=True)]


VKORC1_TARGET_NAME = "VKORC1_Human"
VKORC1_PDB_ID = "6WV3"


def is_vkorc1_target(target_name: str, target_info: dict[str, Any]) -> bool:
    """Return True when the receptor is VKORC1 (by name or PDB 6WV3)."""
    return target_name == VKORC1_TARGET_NAME or str(target_info.get("pdb_id", "")).upper() == VKORC1_PDB_ID


def receptor_prep_flags(
    target_name: str,
    target_info: dict[str, Any],
    *,
    warn_callback: Callable[[str], None] | None = None,
) -> tuple[bool, bool]:
    """Resolve strip_disulfides / relax_sterics for one target (VKORC1-only)."""
    strip = bool(target_info.get("strip_disulfides", False))
    relax = bool(target_info.get("relax_sterics", False))
    if not is_vkorc1_target(target_name, target_info):
        if (strip or relax) and warn_callback:
            warn_callback(
                f"strip_disulfides/relax_sterics ignored for {target_name} "
                "(VKORC1 / 6WV3 reduced-form testing only)."
            )
        return False, False
    return strip, relax


def build_active_config(master: dict[str, Any]) -> dict[str, Any]:
    """Filter master config to active receptors and ligands only."""
    active = {
        "project_name": master.get("project_name", "Arene Docking Run"),
        "docking_params": dict(master.get("docking_params", {})),
        "workflow": dict(master.get("workflow", {})),
        "receptors": {},
        "ligands": {},
    }
    for name, entry in (master.get("receptors") or {}).items():
        if is_active(entry, default=True):
            if isinstance(entry, dict):
                active["receptors"][name] = {**entry, "active": True}
    for name, entry in (master.get("ligands") or {}).items():
        if is_active(entry):
            if isinstance(entry, dict):
                active["ligands"][name] = {**entry, "active": True}
            elif isinstance(entry, str) and entry.strip():
                active["ligands"][name] = {"smiles": entry, "active": True}
    return active


def _read_yaml_mapping(path: Path) -> dict[str, Any]:
    """Load a YAML mapping, or raise MasterConfigLoadError if it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise MasterConfigLoadError(str(exc)) from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise MasterConfigLoadError(f"{path.name} is not a mapping")
    return data


def master_config_path(station_id: str | None = None) -> Path:
    """Return path to config_master.yaml for a station."""
    if station_id:
        return station_root(station_id) / "config_master.yaml"
    return rel("config_master.yaml")


def load_master_config(station_id: str | None = None) -> dict[str, Any]:
    """Load master config, falling back to config.yaml or project default."""
    from docking_pro.paths import get_active_station, station_root

    sid = station_id or get_active_station()
    if sid:
        master_path = station_root(sid) / "config_master.yaml"
        config_path = station_root(sid) / "config.yaml"
        chosen = master_path if master_path.exists() else config_path if config_path.exists() else None
        if chosen is not None:
            try:
                data = _read_yaml_mapping(chosen)
            except MasterConfigLoadError:
                set_station_load_failed(sid, True)
                raise
            set_station_load_failed(sid, False)
            _remember_config_snapshot(sid, data)
            return data
    return load_config()


def unsafe_library_names(config: dict[str, Any]) -> list[str]:
    """Return ligand and receptor names in ``config`` that are not safe file names.

    Library keys become file names (``<ligand>.sdf``, ``proteins/custom/<target>.pdb``,
    ``docked_poses/<target>/``), so each must pass
    :func:`docking_pro.paths.validate_path_component`.
    """
    from docking_pro.paths import is_safe_path_component

    bad: list[str] = []
    for section in ("ligands", "receptors"):
        entries = config.get(section) or {}
        if not isinstance(entries, dict):
            continue
        bad.extend(f"{section[:-1]} {name!r}" for name in entries if not is_safe_path_component(name))
    return bad


def _check_library_names(config: dict[str, Any], station_id: str) -> None:
    """Refuse to persist a new ligand/receptor name that is unsafe as a file name.

    Names already in the station's saved master config are let through so a
    station holding a legacy bad name can still be edited (and the name
    removed); the orchestrator refuses to dock such a name.
    """
    from docking_pro.paths import UnsafePathError

    bad = unsafe_library_names(config)
    if not bad:
        return
    on_disk: dict[str, Any] = {}
    master_path = station_root(station_id) / "config_master.yaml"
    if master_path.is_file():
        try:
            on_disk = _read_yaml_mapping(master_path)
        except MasterConfigLoadError:
            on_disk = {}
    legacy = set(unsafe_library_names(on_disk))
    new_bad = [item for item in bad if item not in legacy]
    if new_bad:
        raise UnsafePathError(
            "Invalid library name(s): "
            + ", ".join(new_bad)
            + ". Names cannot contain '/' or '\\', a drive prefix such as 'C:', control "
            "characters, or be '.' / '..'."
        )


def save_master_config(config: dict[str, Any], station_id: str | None = None) -> None:
    """Persist master config and sync active-only config.yaml.

    Raises :class:`docking_pro.paths.UnsafePathError` (a ``ValueError``) when
    a new ligand or receptor name is not a safe file name.
    """
    from docking_pro.paths import get_active_station, station_root

    sid = station_id or get_active_station()
    if not sid:
        raise ValueError("No active station selected.")
    _require_writable_station(sid)
    root = station_root(sid)
    root.mkdir(parents=True, exist_ok=True)

    with station_config_lock(sid):
        # 06#13: re-read under the lock, so an edit that raced with another
        # request keeps both sets of changes instead of replacing the document.
        merged = _merge_with_disk(config, sid)
        _check_library_names(merged, sid)
        master_path = root / "config_master.yaml"
        _save_configs_together(
            (master_path, merged),
            (root / "config.yaml", build_active_config(merged)),
        )
        # The caller's dict is what the response and the rest of the request use.
        if merged is not config:
            config.clear()
            config.update(merged)
        # The snapshot is deliberately NOT refreshed here. It is the common
        # ancestor for the merge, and that is the state the caller loaded, not
        # the state it last wrote. Refreshing it made a second save in the same
        # request read another writer's *addition* as this caller's deletion,
        # because the key was in the refreshed ancestor and absent from the
        # caller's older document. Keeping the load as the ancestor is what makes
        # repeated saves off one load behave.


def save_library_config(master: dict[str, Any], station_id: str | None = None) -> None:
    """Persist receptors/ligands only — does not overwrite run settings on disk."""
    sid = station_id
    from docking_pro.paths import get_active_station

    sid = sid or get_active_station()
    if not sid:
        raise ValueError("No active station selected.")
    _require_writable_station(sid)
    # 06#13: the re-read and the write are one critical section, so a concurrent
    # editor cannot slip between them.
    with station_config_lock(sid):
        disk = load_master_config(sid)
        if "receptors" in master:
            disk["receptors"] = master["receptors"]
        if "ligands" in master:
            disk["ligands"] = master["ligands"]
        save_master_config(disk, sid)


def station_root(station_id: str) -> Path:
    """Import-safe station root helper."""
    from docking_pro.paths import station_root as _station_root

    return _station_root(station_id)


def build_config_from_inputs(
    ligands: dict[str, str],
    receptor_name: str,
    receptor_info: dict[str, Any],
    docking_params: dict[str, Any] | None = None,
    project_name: str = "Arene Docking Run",
    workflow: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a runtime config dict from UI inputs."""
    ligand_entries = {
        name: {"active": True, "smiles": smiles} for name, smiles in ligands.items()
    }
    base = load_config()
    from docking_pro.pipeline.run_defaults import merge_run_defaults

    merged = merge_run_defaults(base)
    docking = docking_params or merged.get("docking_params", {})
    flow = workflow or merged.get("workflow", {})
    return {
        "project_name": project_name,
        "docking_params": docking,
        "workflow": flow,
        "receptors": {receptor_name: {**receptor_info, "active": True}},
        "ligands": ligand_entries,
    }

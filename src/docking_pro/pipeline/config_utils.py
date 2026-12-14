"""YAML configuration helpers."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any, Callable

import yaml
from rdkit import Chem

from docking_pro.paths import rel, rel_global

_LOAD_FAILED_STATIONS: set[str] = set()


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
    _check_library_names(config, sid)
    root = station_root(sid)
    root.mkdir(parents=True, exist_ok=True)
    master_path = root / "config_master.yaml"
    save_config(master_path, config)
    save_config(root / "config.yaml", build_active_config(config))


def save_library_config(master: dict[str, Any], station_id: str | None = None) -> None:
    """Persist receptors/ligands only — does not overwrite run settings on disk."""
    sid = station_id
    from docking_pro.paths import get_active_station

    sid = sid or get_active_station()
    if not sid:
        raise ValueError("No active station selected.")
    _require_writable_station(sid)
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

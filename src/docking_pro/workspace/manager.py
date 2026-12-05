"""Docking Station workspace management."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from docking_pro.db.workspace_db import delete_station_team_records
from docking_pro.logging_config import get_logger
from docking_pro.paths import get_project_root, station_root, validate_station_id

logger = get_logger(__name__)


def _atomic_dump_yaml(path: Path, value: dict[str, Any]) -> None:
    """Write YAML without exposing a partially truncated destination file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = yaml.dump(value, default_flow_style=False, sort_keys=False)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


STATION_DIRS = [
    "proteins/raw",
    "proteins/clean",
    "proteins/protonated",
    "proteins/custom",
    "pdbqt_ligands",
    "pdbqt_receptors",
    "results/docked_poses",
    "results/ligands",
    "results/plots",
    "results/archive",
    "runs",
    "ligands",
    "logs",
]


def sanitize_station_id(name: str) -> str:
    """Convert a human-readable name into a safe folder id."""
    cleaned = re.sub(r"[^A-Za-z0-9_\-]+", "_", name.strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "Station"


def workspaces_dir() -> Path:
    path = get_project_root() / "workspaces"
    path.mkdir(parents=True, exist_ok=True)
    return path


def list_stations() -> list[dict[str, str]]:
    """Return metadata for every station folder under ``workspaces/``.

    Never raises for one bad folder. Each entry has ``status``:

    * ``"ok"`` — ``station.yaml`` parsed.
    * ``"unreadable"`` — ``station.yaml`` exists but could not be read or
      parsed; ``error`` says why.
    * ``"incomplete"`` — the folder has no ``station.yaml`` (for example an
      interrupted import). The folder name is still taken.
    """
    stations: list[dict[str, str]] = []
    for path in sorted(workspaces_dir().iterdir()):
        if not path.is_dir() or path.name.startswith("."):
            continue
        meta_path = path / "station.yaml"
        status = "ok"
        error = ""
        meta: dict[str, Any] = {}
        if meta_path.is_file():
            try:
                with open(meta_path, encoding="utf-8") as handle:
                    loaded = yaml.safe_load(handle)
                if loaded is None:
                    loaded = {}
                if not isinstance(loaded, dict):
                    raise ValueError("station.yaml is not a mapping")
                meta = loaded
            except Exception as exc:  # noqa: BLE001 - surfaced to the caller
                status = "unreadable"
                error = f"{type(exc).__name__}: {exc}".splitlines()[0][:300]
                logger.warning("Unreadable station.yaml for %s: %s", path.name, exc)
        else:
            status = "incomplete"
        entry = {
            "id": path.name,
            "name": str(meta.get("name") or path.name),
            "description": str(meta.get("description") or ""),
            "created_at": str(meta.get("created_at") or ""),
            "status": status,
        }
        if error:
            entry["error"] = error
        stations.append(entry)
    return stations


def _default_station_config(station_name: str, description: str = "") -> dict[str, Any]:
    template_path = get_project_root() / "config" / "default.yaml"
    if template_path.exists():
        with open(template_path, encoding="utf-8") as handle:
            config = yaml.safe_load(handle) or {}
    else:
        config = {
            "docking_params": {
                "exhaustiveness": 16,
                "num_modes": 9,
                "num_conformers": 20,
                "min_rmsd": 1.0,
                "dock_timeout_s": 900,
            },
            "receptors": {},
            "ligands": {},
        }
    config["project_name"] = station_name
    return {
        "name": station_name,
        "description": description,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "config": config,
    }


def create_station(name: str, description: str = "") -> str:
    """Create a new station workspace and return its folder id."""
    station_id = sanitize_station_id(name)
    root = station_root(station_id)
    if root.exists():
        alternate = sanitize_station_id(f"{station_id}_{uuid.uuid4().hex[:8]}")
        if not (root / "station.yaml").is_file():
            raise ValueError(
                f"A folder named '{station_id}' already exists under workspaces/ but has no "
                f"station.yaml (an incomplete station). Remove or repair that folder, or use "
                f"'{alternate}' instead."
            )
        raise ValueError(
            f"A station named '{station_id}' already exists. Try '{alternate}' instead."
        )

    root.mkdir(parents=True, exist_ok=True)
    for subdir in STATION_DIRS:
        (root / subdir).mkdir(parents=True, exist_ok=True)

    meta = _default_station_config(name, description)
    save_station_meta(station_id, meta)

    config = meta.get("config", {})
    config_path = root / "config.yaml"
    master_path = root / "config_master.yaml"
    _atomic_dump_yaml(config_path, config)
    _atomic_dump_yaml(master_path, config)

    logger.info("Created station %s at %s", station_id, root)
    return station_id


def load_station_meta(station_id: str) -> dict[str, Any]:
    """Load station.yaml metadata for a station."""
    station_id = validate_station_id(station_id)
    meta_path = station_root(station_id) / "station.yaml"
    if not meta_path.exists():
        return {}
    with open(meta_path, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def save_station_meta(station_id: str, meta: dict[str, Any]) -> None:
    """Persist station.yaml metadata."""
    station_id = validate_station_id(station_id)
    meta_path = station_root(station_id) / "station.yaml"
    _atomic_dump_yaml(meta_path, meta)


def load_station_config(station_id: str) -> dict[str, Any]:
    """Load the run config.yaml for a station."""
    station_id = validate_station_id(station_id)
    config_path = station_root(station_id) / "config.yaml"
    if config_path.exists():
        with open(config_path, encoding="utf-8") as handle:
            return yaml.safe_load(handle) or {}
    meta = load_station_meta(station_id)
    return meta.get("config", {})


def save_station_config(station_id: str, config: dict[str, Any]) -> None:
    """Persist config.yaml and update embedded config in station.yaml."""
    station_id = validate_station_id(station_id)
    root = station_root(station_id)
    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.yaml"
    _atomic_dump_yaml(config_path, config)

    meta = load_station_meta(station_id)
    meta["config"] = config
    save_station_meta(station_id, meta)


class StationBusyError(RuntimeError):
    """Raised when a station cannot be deleted because work is still active."""


def _station_has_active_api_jobs(station_id: str) -> bool:
    """True when the API job store has a queued/running job for this station."""
    try:
        from docking_pro.api.job_store import load_jobs
    except Exception:
        return False
    active = {"queued", "running"}
    for job in load_jobs().values():
        if str(job.get("station_id") or "") != station_id:
            continue
        if str(job.get("status") or "") in active:
            return True
    return False


def _station_has_active_cloud_jobs(station_id: str) -> bool:
    """True when cloud-batch metadata shows a non-terminal job for this station.

    ``submitted_stub`` is a local dry-failure (AWS/Slurm not configured) — it is
    terminal and must not block station delete.
    """
    from docking_pro.paths import active_station_context, rel

    active_statuses = {
        "submitted",
        "queued",
        "pending",
        "running",
        "configuring",
        "completing",
    }
    terminal_statuses = {
        "submitted_stub",
        "completed",
        "failed",
        "cancelled",
        "canceled",
        "succeeded",
        "error",
    }
    with active_station_context(station_id):
        jobs_dir = rel("results", "cloud_jobs")
        if not jobs_dir.is_dir():
            return False
        for path in jobs_dir.glob("*.json"):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError, TypeError):
                continue
            poll = record.get("poll_status")
            status = ""
            if isinstance(poll, dict):
                status = str(poll.get("status") or "").strip().lower()
            if not status:
                status = str(record.get("status") or "").strip().lower()
            if not status or status in terminal_statuses:
                continue
            if status in active_statuses:
                return True
    return False


def station_delete_blockers(station_id: str) -> list[str]:
    """Return human-readable reasons this station must not be deleted yet."""
    station_id = validate_station_id(station_id)
    blockers: list[str] = []
    from docking_pro.paths import active_station_context
    from docking_pro.pipeline.run_lock import format_pipeline_lock_holder, is_lock_active, read_lock

    with active_station_context(station_id):
        if is_lock_active():
            blockers.append(format_pipeline_lock_holder(read_lock()))
    if _station_has_active_api_jobs(station_id):
        blockers.append(
            "An API job is still queued or running for this station. "
            "Wait for it to finish or cancel it first."
        )
    if _station_has_active_cloud_jobs(station_id):
        blockers.append(
            "A cloud batch job is still active for this station. "
            "Wait for it to finish before deleting."
        )
    return blockers


def delete_station(station_id: str) -> None:
    """Remove a station workspace and all its data.

    Refuses deletion while a pipeline lock, API job, or cloud batch job is
    still active for the station (N-004).
    """
    station_id = validate_station_id(station_id)
    blockers = station_delete_blockers(station_id)
    if blockers:
        raise StationBusyError(blockers[0])
    delete_station_team_records(station_id)
    root = station_root(station_id)
    if root.exists():
        shutil.rmtree(root)
        logger.info("Deleted station %s", station_id)


def station_exists(station_id: str) -> bool:
    try:
        validated = validate_station_id(station_id)
    except ValueError:
        return False
    root = station_root(validated)
    return root.is_dir() and (root / "station.yaml").is_file()

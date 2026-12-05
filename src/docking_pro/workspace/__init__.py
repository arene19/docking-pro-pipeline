"""Workspace / Docking Station management."""

from docking_pro.workspace.manager import (
    create_station,
    delete_station,
    list_stations,
    load_station_config,
    load_station_meta,
    save_station_config,
    station_exists,
)

__all__ = [
    "create_station",
    "delete_station",
    "list_stations",
    "load_station_config",
    "load_station_meta",
    "save_station_config",
    "station_exists",
]

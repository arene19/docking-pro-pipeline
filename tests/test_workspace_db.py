"""Tests for Enterprise team workspace database."""

from __future__ import annotations

import pytest


def test_wal_mode_enabled(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import SCHEMA_VERSION, _connect, init_team_db
    from docking_pro.paths import get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    init_team_db()

    with _connect() as conn:
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        busy_timeout = conn.execute("PRAGMA busy_timeout").fetchone()[0]
        user_version = conn.execute("PRAGMA user_version").fetchone()[0]

    assert journal_mode.lower() == "wal"
    assert busy_timeout == 5000
    assert user_version == SCHEMA_VERSION


def test_delete_station_team_records_is_idempotent(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import (
        delete_station_team_records,
        grant_station_access,
        init_team_db,
        list_station_grants,
        list_team_runs,
        upsert_run_record,
    )
    from docking_pro.paths import get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    init_team_db()

    grant_station_access("alice@example.com", "StationX", granted_by="admin@example.com")
    upsert_run_record(
        run_id="run_x",
        station_id="StationX",
        user_id="alice@example.com",
        project_name="X",
        status="completed",
        manifest_path="runs/run_x/manifest.json",
    )

    delete_station_team_records("StationX")
    delete_station_team_records("StationX")

    assert list_station_grants(station_id="StationX") == []
    assert list_team_runs(station_id="StationX", limit=10) == []

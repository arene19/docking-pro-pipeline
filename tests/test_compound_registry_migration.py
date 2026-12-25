"""Migration safety for the compound registry.

This file matters more than any other test here: a bad migration eats a
customer's project. Both versioned schemas in ``workspace_db`` are covered —
``_team.db`` going 1 → 2, and a station's ``compound_registry.db`` from nothing
to its current version — and both are checked for being re-runnable.
"""

from __future__ import annotations

import sqlite3

import pytest


@pytest.fixture
def tmp_root(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "workspaces" / "demo").mkdir(parents=True, exist_ok=True)
    yield tmp_path
    get_project_root.cache_clear()
    clear_paths_cache()


def _build_v1_team_db(path):
    """A ``_team.db`` exactly as schema version 1 shipped it, with real rows."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE runs (
            run_id TEXT PRIMARY KEY, station_id TEXT, user_id TEXT,
            project_name TEXT, status TEXT, started_at TEXT, manifest_path TEXT
        );
        CREATE TABLE users (
            email TEXT PRIMARY KEY, role TEXT NOT NULL, display_name TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, last_login_at TEXT
        );
        CREATE TABLE station_access (
            email TEXT NOT NULL, station_id TEXT NOT NULL, granted_by TEXT,
            granted_at TEXT NOT NULL, PRIMARY KEY (email, station_id)
        );
        CREATE TABLE audit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL,
            user TEXT NOT NULL, detail_json TEXT NOT NULL, created_at TEXT NOT NULL,
            hmac TEXT NOT NULL
        );
        CREATE TABLE user_api_keys (
            key_hash TEXT PRIMARY KEY, email TEXT NOT NULL, label TEXT,
            created_at TEXT NOT NULL, created_by TEXT NOT NULL, revoked_at TEXT,
            expires_at TEXT
        );
        """
    )
    conn.execute(
        "INSERT INTO runs VALUES ('run-2024-03', 'demo', 'chem@lab.test', 'FXIa', 'completed', '2024-03-01T00:00:00Z', '/p/manifest.json')"
    )
    conn.execute(
        "INSERT INTO users VALUES ('chem@lab.test', 'chemist', 'A Chemist', '2024-01-01', '2024-01-01', NULL)"
    )
    conn.execute(
        "INSERT INTO station_access VALUES ('chem@lab.test', 'demo', 'admin@lab.test', '2024-01-02')"
    )
    conn.execute(
        "INSERT INTO audit_events (event_type, user, detail_json, created_at, hmac)"
        " VALUES ('run.started', 'chem@lab.test', '{}', '2024-03-01T00:00:00Z', 'abc')"
    )
    conn.execute(
        "INSERT INTO user_api_keys VALUES ('hash1', 'chem@lab.test', 'laptop', '2024-01-03', 'admin@lab.test', NULL, NULL)"
    )
    conn.execute("PRAGMA user_version = 1")
    conn.commit()
    conn.close()


def _snapshot(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    data = {}
    for table in ("runs", "users", "station_access", "audit_events", "user_api_keys"):
        data[table] = [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY 1")]
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    tables = {
        str(row[0])
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    conn.close()
    return data, version, tables


def test_team_db_upgrades_from_v1_without_losing_a_row(tmp_root):
    from docking_pro.db import workspace_db

    db_path = tmp_root / "workspaces" / "_team.db"
    _build_v1_team_db(db_path)
    before, before_version, before_tables = _snapshot(db_path)
    assert before_version == 1
    assert "compound_station_index" not in before_tables

    workspace_db.init_team_db()

    after, after_version, after_tables = _snapshot(db_path)
    assert after_version == workspace_db.SCHEMA_VERSION == 2
    assert "compound_station_index" in after_tables
    assert after == before, "an existing row changed or disappeared during migration"


def test_team_db_migration_is_a_no_op_the_second_time(tmp_root):
    from docking_pro.db import workspace_db

    db_path = tmp_root / "workspaces" / "_team.db"
    _build_v1_team_db(db_path)
    workspace_db.init_team_db()
    workspace_db.upsert_team_compound_index(
        station_id="demo",
        inchikey="BSYNRYMUTXBXSQ-UHFFFAOYSA-N",
        skeleton="BSYNRYMUTXBXSQ",
        first_seen_at="2024-03-01T00:00:00Z",
    )
    first, first_version, first_tables = _snapshot(db_path)
    first_index = list(
        sqlite3.connect(db_path).execute("SELECT * FROM compound_station_index ORDER BY 1, 2")
    )

    workspace_db.init_team_db()

    second, second_version, second_tables = _snapshot(db_path)
    second_index = list(
        sqlite3.connect(db_path).execute("SELECT * FROM compound_station_index ORDER BY 1, 2")
    )
    assert (second, second_version, second_tables) == (first, first_version, first_tables)
    assert second_index == first_index


def test_team_db_at_current_version_is_left_alone(tmp_root):
    """A field install already on v2 must not be migrated backwards or re-created."""
    from docking_pro.db import workspace_db

    workspace_db.init_team_db()
    db_path = tmp_root / "workspaces" / "_team.db"
    workspace_db.upsert_team_compound_index(
        station_id="demo",
        inchikey="AAAAAAAAAAAAAA-BBBBBBBBBB-C",
        skeleton="AAAAAAAAAAAAAA",
        first_seen_at="2025-01-01T00:00:00Z",
    )
    workspace_db.init_team_db()
    rows = list(sqlite3.connect(db_path).execute("SELECT * FROM compound_station_index"))
    assert len(rows) == 1
    assert int(sqlite3.connect(db_path).execute("PRAGMA user_version").fetchone()[0]) == 2


def test_station_registry_creates_schema_and_is_re_runnable(tmp_root):
    from docking_pro.db import workspace_db

    path = workspace_db.init_station_registry_db("demo")
    assert path.is_file()

    def _state():
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        tables = {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','trigger','index')"
            ).fetchall()
        }
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        compounds = [dict(row) for row in conn.execute("SELECT * FROM compounds")]
        conn.close()
        return tables, version, compounds

    tables, version, _ = _state()
    assert version == workspace_db.REGISTRY_SCHEMA_VERSION == 1
    for expected in ("compounds", "compound_runs", "decisions", "registry_meta"):
        assert expected in tables
    assert "decisions_append_only_update" in tables
    assert "decisions_append_only_delete" in tables

    from docking_pro.registry.store import add_decision, record_observation

    record_observation(
        "demo",
        smiles="CCO",
        run_id="run-1",
        target="T1",
        ligand_name="eth",
        score=-4.2,
    )
    from docking_pro.registry.identity import compound_identity

    key = compound_identity("CCO").inchikey
    add_decision("demo", key, state="shortlisted", reason="cheap", decided_by="a@b.c")
    before = _state()

    # Second migration pass over a populated registry changes nothing.
    workspace_db.init_station_registry_db("demo")
    assert _state() == before


def test_registry_migration_does_not_touch_run_artefacts(tmp_root):
    """Migrations are additive: a workspace's existing files stay byte-identical."""
    from docking_pro.db import workspace_db

    run_dir = tmp_root / "workspaces" / "demo" / "runs" / "run-1"
    run_dir.mkdir(parents=True, exist_ok=True)
    artefact = run_dir / "manifest.json"
    artefact.write_text('{"run_id": "run-1"}', encoding="utf-8")
    before = artefact.read_bytes()

    workspace_db.init_station_registry_db("demo")
    workspace_db.init_station_registry_db("demo")

    assert artefact.read_bytes() == before

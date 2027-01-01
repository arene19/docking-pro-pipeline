"""SQLite index for Enterprise team workspaces.

Schema migration policy
-----------------------
``_team.db`` schema is versioned with SQLite ``PRAGMA user_version``. On every
``init_team_db()`` call we:

1. Ensure base tables exist (``CREATE TABLE IF NOT EXISTS``).
2. Read ``PRAGMA user_version``.
3. Apply incremental, idempotent migrations for versions ``current + 1 … TARGET``.
4. Bump ``PRAGMA user_version`` only after each migration succeeds.

New columns or tables must ship as a numbered migration function — never edit
historical DDL in place on deployed installs. Migrations must be safe to re-run
(``IF NOT EXISTS``, ``ALTER TABLE … ADD COLUMN`` guarded by pragma checks).

Two versioned schemas live here
------------------------------
* ``_team.db`` (:data:`SCHEMA_VERSION`) — the Enterprise team index.
* ``workspaces/<station_id>/compound_registry.db``
  (:data:`REGISTRY_SCHEMA_VERSION`) — the per-station compound registry. It is
  a **separate file per station** rather than a table in ``_team.db`` because
  ``_team.db`` only exists for Enterprise team workspaces, and the registry has
  to answer "have we docked this before?" on every tier, for the user's own
  station. Both follow the same policy above, each with its own
  ``PRAGMA user_version``.
"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from docking_pro.paths import get_project_root

SCHEMA_VERSION = 2
REGISTRY_SCHEMA_VERSION = 1


def team_db_path() -> Path:
    return get_project_root() / "workspaces" / "_team.db"


def _connect() -> sqlite3.Connection:
    path = team_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _migrate_team_2_compound_station_index(conn: sqlite3.Connection) -> None:
    """Migration 2: which station holds which registered compound.

    Only the ``(station_id, inchikey)`` edge, never the compound record itself:
    the record lives in that station's own ``compound_registry.db``, and
    duplicating it here would create a second copy to keep in step. This table
    exists so an Enterprise admin can ask "which project has this compound?"
    without opening every station's registry.
    """
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS compound_station_index (
            station_id TEXT NOT NULL,
            inchikey TEXT NOT NULL,
            skeleton TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (station_id, inchikey)
        );
        CREATE INDEX IF NOT EXISTS idx_compound_station_inchikey
            ON compound_station_index(inchikey);
        CREATE INDEX IF NOT EXISTS idx_compound_station_skeleton
            ON compound_station_index(skeleton);
        """
    )


def _apply_migrations(conn: sqlite3.Connection) -> None:
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if version < 1:
        # The base DDL in init_team_db() is schema version 1. A fresh database
        # is therefore at 1 here, and every later version is reached by its own
        # numbered migration below — not by jumping straight to SCHEMA_VERSION,
        # which would skip them.
        conn.execute("PRAGMA user_version = 1")
        version = 1
    # Column-presence migrations (idempotent, so they also repair a DB whose
    # user_version was bumped by an older build without the column).
    api_key_cols = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(user_api_keys)").fetchall()
    }
    if api_key_cols and "expires_at" not in api_key_cols:
        # 01#6: per-key expiry. NULL means the key never expires (every key
        # minted before this column existed).
        conn.execute("ALTER TABLE user_api_keys ADD COLUMN expires_at TEXT")
    if version < 2:
        _migrate_team_2_compound_station_index(conn)
        conn.execute("PRAGMA user_version = 2")
        version = 2
    # Future migrations: if version < 3: …; conn.execute("PRAGMA user_version = 3")


def init_team_db() -> None:
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
                station_id TEXT,
                user_id TEXT,
                project_name TEXT,
                status TEXT,
                started_at TEXT,
                manifest_path TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_runs_user ON runs(user_id);
            CREATE INDEX IF NOT EXISTS idx_runs_station ON runs(station_id);
            CREATE INDEX IF NOT EXISTS idx_runs_started ON runs(started_at);

            CREATE TABLE IF NOT EXISTS users (
                email TEXT PRIMARY KEY,
                role TEXT NOT NULL,
                display_name TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_login_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);

            CREATE TABLE IF NOT EXISTS station_access (
                email TEXT NOT NULL,
                station_id TEXT NOT NULL,
                granted_by TEXT,
                granted_at TEXT NOT NULL,
                PRIMARY KEY (email, station_id)
            );
            CREATE INDEX IF NOT EXISTS idx_station_access_email ON station_access(email);

            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                user TEXT NOT NULL,
                detail_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                hmac TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_audit_events_created ON audit_events(created_at);
            CREATE INDEX IF NOT EXISTS idx_audit_events_type ON audit_events(event_type);

            -- How far each run's audit.jsonl reached, kept OUTSIDE the run
            -- folder so that deleting the folder cannot erase the record that
            -- the run existed. Not an audit event: event retention must never
            -- purge it.
            CREATE TABLE IF NOT EXISTS audit_trail_heads (
                station_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                line_count INTEGER NOT NULL,
                head_hmac TEXT NOT NULL,
                signature TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (station_id, run_id)
            );

            CREATE TABLE IF NOT EXISTS desktop_auth_codes (
                code TEXT PRIMARY KEY,
                claims_json TEXT NOT NULL,
                expires_at REAL NOT NULL
            );

            -- 01#5: one row per id_token already spent at /desktop/auth, so the
            -- same token cannot be presented twice. Rows are dropped once the
            -- token they describe has expired and replay is moot.
            CREATE TABLE IF NOT EXISTS desktop_id_token_uses (
                token_id TEXT PRIMARY KEY,
                expires_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS desktop_session_tokens (
                token_hash TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                claims_json TEXT NOT NULL,
                expires_at REAL NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_desktop_session_expires
                ON desktop_session_tokens(expires_at);

            CREATE TABLE IF NOT EXISTS user_api_keys (
                key_hash TEXT PRIMARY KEY,
                email TEXT NOT NULL,
                label TEXT,
                created_at TEXT NOT NULL,
                created_by TEXT NOT NULL,
                revoked_at TEXT,
                expires_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_user_api_keys_email ON user_api_keys(email);
            """
        )
        _apply_migrations(conn)


def delete_station_team_records(station_id: str) -> None:
    """Remove team-db rows scoped to a deleted station workspace."""
    station_id = (station_id or "").strip()
    if not station_id:
        return
    init_team_db()
    with _connect() as conn:
        conn.execute("DELETE FROM station_access WHERE station_id = ?", (station_id,))
        conn.execute("DELETE FROM runs WHERE station_id = ?", (station_id,))
        conn.execute(
            "DELETE FROM compound_station_index WHERE station_id = ?", (station_id,)
        )


def upsert_run_record(
    *,
    run_id: str,
    station_id: str | None,
    user_id: str,
    project_name: str,
    status: str,
    manifest_path: str,
) -> None:
    init_team_db()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO runs (run_id, station_id, user_id, project_name, status, started_at, manifest_path)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                status=excluded.status,
                project_name=excluded.project_name,
                manifest_path=excluded.manifest_path
            """,
            (
                run_id,
                station_id or "",
                user_id,
                project_name,
                status,
                datetime.now(timezone.utc).isoformat(),
                manifest_path,
            ),
        )


def list_team_runs(
    *,
    user_id: str | None = None,
    station_id: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List team runs scoped to a user and/or station.

    Unscoped reads are rejected by default to prevent cross-tenant data leaks.
    """
    if not user_id and not station_id:
        raise ValueError("user_id or station_id is required")

    init_team_db()
    with _connect() as conn:
        if user_id and station_id:
            rows = conn.execute(
                """
                SELECT * FROM runs
                WHERE user_id = ? AND station_id = ?
                ORDER BY started_at DESC LIMIT ?
                """,
                (user_id, station_id, limit),
            ).fetchall()
        elif user_id:
            rows = conn.execute(
                "SELECT * FROM runs WHERE user_id = ? ORDER BY started_at DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM runs WHERE station_id = ? ORDER BY started_at DESC LIMIT ?",
                (station_id, limit),
            ).fetchall()
    return [dict(row) for row in rows]


def query_team_runs_unscoped(
    *,
    start: str | None = None,
    end: str | None = None,
    limit: int = 10_000,
) -> list[dict[str, Any]]:
    """Query all team runs without user/station scoping.

    Intended for admin dashboards gated on ``Permission.VIEW_AUDIT_TRAIL`` —
    not for implicit per-user reads (see :func:`list_team_runs`).
    """
    init_team_db()
    clauses: list[str] = []
    params: list[Any] = []
    if start:
        clauses.append("started_at >= ?")
        params.append(start)
    if end:
        clauses.append("started_at <= ?")
        params.append(end)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM runs {where} ORDER BY started_at DESC LIMIT ?",
            params,
        ).fetchall()
    return [dict(row) for row in rows]


def aggregate_runs_by_user(
    *,
    start: str | None = None,
    end: str | None = None,
) -> list[dict[str, Any]]:
    """Count completed team runs grouped by ``user_id``."""
    init_team_db()
    clauses: list[str] = []
    params: list[Any] = []
    if start:
        clauses.append("started_at >= ?")
        params.append(start)
    if end:
        clauses.append("started_at <= ?")
        params.append(end)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT user_id, COUNT(*) AS job_count,
                   SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_count,
                   SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed_count
            FROM runs
            {where}
            GROUP BY user_id
            ORDER BY job_count DESC
            """,
            params,
        ).fetchall()
    return [dict(row) for row in rows]


def aggregate_runs_by_station(
    *,
    start: str | None = None,
    end: str | None = None,
) -> list[dict[str, Any]]:
    """Count team runs grouped by ``station_id``."""
    init_team_db()
    clauses: list[str] = []
    params: list[Any] = []
    if start:
        clauses.append("started_at >= ?")
        params.append(start)
    if end:
        clauses.append("started_at <= ?")
        params.append(end)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT station_id, COUNT(*) AS job_count,
                   SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_count,
                   SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed_count
            FROM runs
            {where}
            GROUP BY station_id
            ORDER BY job_count DESC
            """,
            params,
        ).fetchall()
    return [dict(row) for row in rows]


def _normalize_email(email: str) -> str:
    normalized = (email or "").strip().lower()
    if not normalized:
        raise ValueError("email is required")
    return normalized


_LAST_ADMIN_MESSAGE = "Cannot demote the last Admin — promote another user to Admin first."

# SQL condition (one ``?`` = the new role) appended to a role-changing
# ``UPDATE users ... WHERE email = ?``. It matches only when the write keeps at
# least one Admin: the row is not an Admin, it stays an Admin, or another Admin
# exists. Evaluated inside the UPDATE, so no other writer can slip in between.
_KEEPS_AN_ADMIN_SQL = """(
    role != 'admin'
    OR ? = 'admin'
    OR (SELECT COUNT(*) FROM users WHERE role = 'admin') > 1
)"""


def upsert_user(
    *,
    email: str,
    role: str,
    display_name: str | None = None,
    touch_login: bool = False,
) -> None:
    """Create or update a user's row.

    Used both for first-login provisioning (bootstrap-admin or PENDING — see
    ``docking_pro.licensing.rbac.resolve_login_role``) and for recording
    subsequent logins of an already-provisioned user. Pass ``touch_login=True``
    on every successful SSO login so ``last_login_at`` reflects real logins;
    admin-only role edits (see ``set_user_role``) should not touch it.

    Email is case-insensitively normalized to the primary key so
    ``Alice@Example.com`` and ``alice@example.com`` are always the same row.
    """
    normalized_email = _normalize_email(email)
    init_team_db()
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        existing = conn.execute(
            "SELECT email FROM users WHERE email = ?", (normalized_email,)
        ).fetchone()
        if existing is None:
            conn.execute(
                """
                INSERT INTO users (email, role, display_name, created_at, updated_at, last_login_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (normalized_email, role, display_name, now, now, now if touch_login else None),
            )
        elif touch_login:
            # Login-only: refresh last_login_at / display_name, but do NOT bump
            # updated_at — that field is the remember-me / session-version stamp
            # and must only change on role or profile mutations (set_user_role).
            conn.execute(
                """
                UPDATE users SET display_name = COALESCE(?, display_name),
                    last_login_at = ?
                WHERE email = ?
                """,
                (display_name, now, normalized_email),
            )
        else:
            # D9: this raw role write must honour the last-Admin guard too.
            # The condition is evaluated inside the UPDATE, so it is atomic.
            cursor = conn.execute(
                """
                UPDATE users SET role = ?, display_name = COALESCE(?, display_name), updated_at = ?
                WHERE email = ? AND """
                + _KEEPS_AN_ADMIN_SQL,
                (role, display_name, now, normalized_email, role),
            )
            if cursor.rowcount == 0:
                raise ValueError(_LAST_ADMIN_MESSAGE)


def provision_user_checking_seats(
    *,
    email: str,
    role: str,
    display_name: str | None = None,
    consumes_seat: bool,
) -> None:
    """Upsert a user, taking a billable seat atomically when one is consumed.

    01#7: SCIM provisioning used to call ``assert_scim_can_add_seat()`` and then
    ``upsert_user()`` as two separate transactions. Okta and Entra provision in
    parallel, so N concurrent ``POST /Users`` at limit-1 each counted seats on
    their own connection, each saw room, and all N then wrote — putting the
    install over the seat entitlement it is licensed for.

    Counting and writing happen here in one ``BEGIN IMMEDIATE`` transaction, on
    one connection, so concurrent provisioning serialises: the second caller
    counts the first caller's row and is refused.

    ``consumes_seat`` is the caller's judgement about whether this change takes a
    new billable seat (a new billable user, or a non-billable user becoming
    billable). When it is false the seat check is skipped entirely, exactly as
    before.

    Raises ``PermissionError`` with metering's own message when the quota is
    exhausted; the metering module staying absent or unimplemented is a no-op,
    as in ``docking_pro.identity_gov.scim.assert_scim_can_add_seat``.
    """
    normalized_email = _normalize_email(email)
    init_team_db()
    now = datetime.now(timezone.utc).isoformat()

    seat_limit: int | None = None
    billable_roles: frozenset[str] = frozenset()
    if consumes_seat:
        try:
            from docking_pro.identity_gov.metering import (
                BILLABLE_ROLES,
                load_entitlements,
                metering_enforcement_active,
            )
        except ImportError:
            pass
        else:
            try:
                if metering_enforcement_active():
                    entitlements = load_entitlements()
                    if entitlements.limits_unknown:
                        # An unreadable quota is unknown, not unlimited: the same
                        # refusal metering.assert_can_add_seat makes.
                        raise PermissionError(
                            "License seat limit cannot be determined: "
                            f"{entitlements.error}. Fix the entitlements configuration "
                            "(or unset it for an unlimited licence) before approving "
                            "another billable user."
                        )
                    seat_limit = entitlements.seats
                    billable_roles = frozenset(BILLABLE_ROLES)
            except NotImplementedError:
                seat_limit = None

    with _connect() as conn:
        # One writer at a time: everything from here to the commit is serialised
        # against other provisioning, which is the whole point of the fix.
        conn.execute("BEGIN IMMEDIATE")
        if seat_limit is not None and billable_roles:
            placeholders = ",".join("?" for _ in billable_roles)
            used_row = conn.execute(
                f"SELECT COUNT(*) AS c FROM users WHERE role IN ({placeholders})",
                tuple(sorted(billable_roles)),
            ).fetchone()
            used = int(used_row["c"] if used_row else 0)
            # An existing billable user keeps the seat it already holds.
            if used >= int(seat_limit):
                conn.rollback()
                raise PermissionError(
                    f"License seat limit reached ({used}/{seat_limit} seats in use). "
                    "Demote or remove a billable user (admin/manager/chemist), or raise "
                    "DOCKING_PRO_LICENSE_SEATS / entitlements JSON, before approving another."
                )
        existing = conn.execute(
            "SELECT email FROM users WHERE email = ?", (normalized_email,)
        ).fetchone()
        if existing is None:
            conn.execute(
                """
                INSERT INTO users (email, role, display_name, created_at, updated_at, last_login_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (normalized_email, role, display_name, now, now, None),
            )
        else:
            conn.execute(
                """
                UPDATE users SET role = ?, display_name = COALESCE(?, display_name), updated_at = ?
                WHERE email = ?
                """,
                (role, display_name, now, normalized_email),
            )
        conn.commit()


def set_user_role(email: str, role: str) -> dict[str, int] | None:
    """Admin action (user-management panel): change a user's role without
    touching login metadata. Raises ``ValueError`` if no such user exists —
    role changes only make sense for a user who has logged in at least once.

    Refuses any change that would leave zero Admin users (N-006).
    When the new role is ``pending``, also revokes API keys and desktop
    remember-me tokens (N-010) so demotion cannot leave live credentials.

    When promoting a non-billable user into ``admin`` / ``manager`` / ``chemist``,
    raises ``PermissionError`` if Enterprise seat metering is exhausted.

    Returns the revoke counts dict when credentials were revoked, else ``None``.
    """
    from docking_pro.identity_gov.metering import BILLABLE_ROLES, assert_can_add_seat

    normalized_email = _normalize_email(email)
    new_role = str(role or "").strip().lower()
    init_team_db()
    with _connect() as conn:
        # D9 (05#5 / 15#6): take the write lock before reading the Admin count.
        # In sqlite3's default deferred mode two concurrent demotions both read
        # "2 Admins" and both commit, leaving none. BEGIN IMMEDIATE serialises
        # the whole check-then-act; the conditional UPDATE below re-checks the
        # count in the same statement as a second line of defence.
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT role FROM users WHERE email = ?", (normalized_email,)
        ).fetchone()
        if row is None:
            raise ValueError(f"No user found with email {email!r}")
        current_role = str(row["role"] or "").strip().lower()
        if current_role == "admin" and new_role != "admin":
            admin_count = conn.execute(
                "SELECT COUNT(*) AS c FROM users WHERE role = ?", ("admin",)
            ).fetchone()
            if int(admin_count["c"] if admin_count else 0) <= 1:
                raise ValueError(_LAST_ADMIN_MESSAGE)
        # Seat metering: only when a promotion consumes a new billable seat.
        if new_role in BILLABLE_ROLES and current_role not in BILLABLE_ROLES:
            assert_can_add_seat()
        cursor = conn.execute(
            "UPDATE users SET role = ?, updated_at = ? WHERE email = ? AND "
            + _KEEPS_AN_ADMIN_SQL,
            (new_role, datetime.now(timezone.utc).isoformat(), normalized_email, new_role),
        )
        if cursor.rowcount == 0:
            raise ValueError(_LAST_ADMIN_MESSAGE)
    # N-010: pending demotion must revoke credentials at the DB layer so
    # non-UI callers (API, scripts) cannot leave live keys behind.
    if new_role == "pending" and current_role != "pending":
        return revoke_access_credentials_for_user(normalized_email)
    return None


def get_user(email: str) -> dict[str, Any] | None:
    normalized_email = _normalize_email(email)
    init_team_db()
    with _connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (normalized_email,)).fetchone()
    return dict(row) if row else None


def list_users(*, role: str | None = None) -> list[dict[str, Any]]:
    init_team_db()
    with _connect() as conn:
        if role:
            rows = conn.execute(
                "SELECT * FROM users WHERE role = ? ORDER BY created_at ASC", (role,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM users ORDER BY created_at ASC").fetchall()
    return [dict(row) for row in rows]


def count_users_by_role(role: str) -> int:
    init_team_db()
    with _connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = ?", (role,)).fetchone()
    return int(row["c"]) if row else 0


# ── Per-station access grants (Task 1: per-station RBAC) ──────────────────────
#
# Additive to the four global roles in ``licensing/rbac.py`` — Admins bypass
# this table entirely (see ``rbac.can_access_station``); Manager/Chemist rows
# here are an explicit allowlist that defaults to empty (no access) for a
# user who has never been granted anything, matching the PENDING-role
# philosophy of "default to zero access, not broad access".


def grant_station_access(email: str, station_id: str, *, granted_by: str) -> None:
    """Grant a user access to a station. Idempotent — re-granting an
    already-granted (email, station_id) pair just refreshes granted_by/at."""
    normalized_email = _normalize_email(email)
    station_id = (station_id or "").strip()
    if not station_id:
        raise ValueError("station_id is required")
    init_team_db()
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO station_access (email, station_id, granted_by, granted_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(email, station_id) DO UPDATE SET
                granted_by = excluded.granted_by,
                granted_at = excluded.granted_at
            """,
            (normalized_email, station_id, granted_by, now),
        )


def revoke_station_access(email: str, station_id: str) -> None:
    """Revoke a user's access to a station. No-op if the grant doesn't exist."""
    normalized_email = _normalize_email(email)
    station_id = (station_id or "").strip()
    init_team_db()
    with _connect() as conn:
        conn.execute(
            "DELETE FROM station_access WHERE email = ? AND station_id = ?",
            (normalized_email, station_id),
        )


def list_granted_station_ids(email: str) -> frozenset[str]:
    """All station ids explicitly granted to this user (empty for a never-
    granted user — the safe default)."""
    normalized_email = _normalize_email(email)
    init_team_db()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT station_id FROM station_access WHERE email = ?", (normalized_email,)
        ).fetchall()
    return frozenset(row["station_id"] for row in rows)


def list_station_grants(*, email: str | None = None, station_id: str | None = None) -> list[dict[str, Any]]:
    """List grant rows, optionally scoped to a user and/or station — used by
    the admin station-access panel to render the current grant table."""
    init_team_db()
    with _connect() as conn:
        if email and station_id:
            rows = conn.execute(
                "SELECT * FROM station_access WHERE email = ? AND station_id = ? ORDER BY granted_at ASC",
                (_normalize_email(email), station_id),
            ).fetchall()
        elif email:
            rows = conn.execute(
                "SELECT * FROM station_access WHERE email = ? ORDER BY granted_at ASC",
                (_normalize_email(email),),
            ).fetchall()
        elif station_id:
            rows = conn.execute(
                "SELECT * FROM station_access WHERE station_id = ? ORDER BY granted_at ASC",
                (station_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM station_access ORDER BY granted_at ASC").fetchall()
    return [dict(row) for row in rows]


# ── Per-user REST API keys (Enterprise SSO) ───────────────────────────────────
#
# Maps hashed X-API-Key values to SSO user emails so the REST API inherits the
# same role + station_access grants as the Streamlit UI. Plaintext keys are
# returned exactly once at mint time; only SHA-256 hashes are stored.


def hash_user_api_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def mint_user_api_key(
    email: str,
    *,
    label: str | None = None,
    created_by: str,
    expires_days: int | None = None,
) -> str:
    """Create a new per-user API key. Returns the plaintext key once.

    ``expires_days`` (01#6) stores an ``expires_at`` timestamp that
    :func:`lookup_user_api_key` enforces. ``None`` mints a key that never expires.
    """
    if expires_days is not None:
        if isinstance(expires_days, bool) or not isinstance(expires_days, int):
            raise ValueError("expires_days must be a whole number of days")
        if expires_days < 1:
            raise ValueError("expires_days must be at least 1")
    normalized_email = _normalize_email(email)
    user = get_user(normalized_email)
    if user is None:
        raise ValueError(f"No user found with email {email!r}")
    if str(user.get("role") or "").strip().lower() == "pending":
        raise ValueError(
            f"Cannot mint API key for {email!r}: user role is pending approval"
        )
    init_team_db()
    plaintext = f"adp_{secrets.token_urlsafe(32)}"
    key_hash = hash_user_api_key(plaintext)
    created = datetime.now(timezone.utc)
    expires_at = (
        (created + timedelta(days=expires_days)).isoformat() if expires_days is not None else None
    )
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO user_api_keys
                (key_hash, email, label, created_at, created_by, revoked_at, expires_at)
            VALUES (?, ?, ?, ?, ?, NULL, ?)
            """,
            (
                key_hash,
                normalized_email,
                (label or "").strip() or None,
                created.isoformat(),
                _normalize_email(created_by),
                expires_at,
            ),
        )
    return plaintext


def revoke_user_api_key(key_hash: str) -> bool:
    """Revoke a per-user API key by its stored hash. Returns True if updated."""
    init_team_db()
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        cursor = conn.execute(
            """
            UPDATE user_api_keys SET revoked_at = ?
            WHERE key_hash = ? AND revoked_at IS NULL
            """,
            (now, key_hash),
        )
    return cursor.rowcount > 0


def lookup_user_api_key(api_key: str) -> dict[str, Any] | None:
    """Resolve an active (non-revoked, unexpired) per-user API key to its row."""
    if not api_key:
        return None
    init_team_db()
    key_hash = hash_user_api_key(api_key)
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT * FROM user_api_keys
            WHERE key_hash = ? AND revoked_at IS NULL
            """,
            (key_hash,),
        ).fetchone()
    if row is None or _api_key_expired(row["expires_at"]):
        return None
    return dict(row)


def has_live_user_api_keys() -> bool:
    """Whether this install holds any usable per-user API key.

    The discriminator for :func:`docking_pro.api.auth.api_identity_enforced`:
    per-user keys can only have been minted by an install that had Enterprise,
    so their existence is proof of that history where the tier and the licence
    both say otherwise. "Live" means what :func:`lookup_user_api_key` means by
    it — not revoked and not expired — so a key this returns True for is a key
    that still authenticates.

    **Never creates the database.** An install with no workspace has no users
    and nothing to protect, and a read on the authentication path must not
    leave a database behind for every install that never had one.

    Fails **closed**: an unreadable or corrupt workspace returns True, so a
    database problem cannot switch access control off. Enforcement refuses the
    shared key with a 403 the admin can see and undo by clearing
    ``DOCKING_PRO_SSO_ENABLED``; the other direction is silent unrestricted
    access, which is the failure this whole path exists to prevent.
    """
    path = team_db_path()
    if not path.is_file():
        return False
    try:
        with _connect() as conn:
            if not conn.execute("PRAGMA table_info(user_api_keys)").fetchall():
                return False
            rows = conn.execute(
                "SELECT expires_at FROM user_api_keys WHERE revoked_at IS NULL"
            ).fetchall()
    except sqlite3.Error:
        # This module keeps no logger of its own; the one call that needs one
        # takes it locally rather than adding module-wide logging config here.
        import logging

        logging.getLogger("docking_pro.db.workspace_db").warning(
            "Could not read %s to check for per-user API keys, so identity "
            "enforcement stays on. Clear DOCKING_PRO_SSO_ENABLED to use the "
            "shared key while the workspace is repaired.",
            path,
        )
        return True
    return any(not _api_key_expired(row["expires_at"]) for row in rows)


def _api_key_expired(expires_at: str | None) -> bool:
    """True when ``expires_at`` is set and in the past. Unparseable fails closed."""
    if not expires_at:
        return False
    try:
        when = datetime.fromisoformat(str(expires_at))
    except ValueError:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) >= when


def lookup_revoked_user_api_key_owner(api_key: str) -> str | None:
    """Return the owner email of a per-user API key that exists but was revoked.

    Lets the REST layer tell a key holder that their account was moved back to
    pending (the demotion revokes keys) instead of a bare "Invalid API key".
    """
    if not api_key:
        return None
    init_team_db()
    key_hash = hash_user_api_key(api_key)
    with _connect() as conn:
        row = conn.execute(
            "SELECT email FROM user_api_keys WHERE key_hash = ? AND revoked_at IS NOT NULL",
            (key_hash,),
        ).fetchone()
    return str(row["email"]) if row else None


def list_user_api_keys(email: str, *, include_revoked: bool = False) -> list[dict[str, Any]]:
    """List per-user API key metadata for a user (never includes plaintext)."""
    normalized_email = _normalize_email(email)
    init_team_db()
    with _connect() as conn:
        if include_revoked:
            rows = conn.execute(
                """
                SELECT key_hash, email, label, created_at, created_by, revoked_at, expires_at
                FROM user_api_keys WHERE email = ?
                ORDER BY created_at DESC
                """,
                (normalized_email,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT key_hash, email, label, created_at, created_by, revoked_at, expires_at
                FROM user_api_keys
                WHERE email = ? AND revoked_at IS NULL
                ORDER BY created_at DESC
                """,
                (normalized_email,),
            ).fetchall()
    return [dict(row) for row in rows]


def revoke_user_api_keys_with_label(email: str, label: str) -> int:
    """Revoke active per-user API keys matching ``label`` for ``email``."""
    normalized_email = _normalize_email(email)
    wanted = (label or "").strip()
    if not wanted:
        return 0
    init_team_db()
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        cursor = conn.execute(
            """
            UPDATE user_api_keys SET revoked_at = ?
            WHERE email = ? AND label = ? AND revoked_at IS NULL
            """,
            (now, normalized_email, wanted),
        )
    return int(cursor.rowcount or 0)


# ── Centralized audit event stream (Task 2: SIEM-ready export) ────────────────
#
# Distinct from ``compliance/audit_trail.py``'s per-run ``audit.jsonl`` (left
# untouched). See ``compliance/audit_events.py`` for the signing/business
# logic that sits on top of this raw CRUD layer.


def insert_audit_event(
    *,
    event_type: str,
    user: str,
    detail_json: str,
    created_at: str,
    hmac: str,
) -> int:
    init_team_db()
    with _connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO audit_events (event_type, user, detail_json, created_at, hmac)
            VALUES (?, ?, ?, ?, ?)
            """,
            (event_type, user, detail_json, created_at, hmac),
        )
    return int(cursor.lastrowid)


def upsert_audit_trail_head(
    *,
    station_id: str,
    run_id: str,
    line_count: int,
    head_hmac: str,
    signature: str,
    updated_at: str,
) -> None:
    """Record how far a run's audit log reached, outside that run's folder.

    Keyed on (station_id, run_id) and replaced in place, so the row tracks the
    log's current end rather than accumulating one row per append.
    """
    init_team_db()
    with _connect() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO audit_trail_heads
                (station_id, run_id, line_count, head_hmac, signature, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (station_id, run_id, int(line_count), head_hmac, signature, updated_at),
        )


def get_audit_trail_head(*, station_id: str, run_id: str) -> dict[str, Any] | None:
    """The anchor row for one run, or ``None`` when there is no team DB at all.

    An install with no ``_team.db`` pays nothing for this feature: the file is
    never created just to answer a read.
    """
    if not team_db_path().is_file():
        return None
    init_team_db()
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT station_id, run_id, line_count, head_hmac, signature, updated_at
            FROM audit_trail_heads WHERE station_id = ? AND run_id = ?
            """,
            (station_id, run_id),
        ).fetchone()
    return dict(row) if row is not None else None


def list_audit_trail_heads(*, station_id: str | None = None) -> list[dict[str, Any]]:
    """Every anchor row, newest first; optionally for one station only.

    This is what makes a deleted run folder visible: the row outlives the
    folder, so a caller can list the runs this install says it wrote and
    compare that against what is on disk.
    """
    if not team_db_path().is_file():
        return []
    init_team_db()
    sql = (
        "SELECT station_id, run_id, line_count, head_hmac, signature, updated_at "
        "FROM audit_trail_heads"
    )
    params: tuple[Any, ...] = ()
    if station_id is not None:
        sql += " WHERE station_id = ?"
        params = (station_id,)
    sql += " ORDER BY updated_at DESC, run_id DESC"
    with _connect() as conn:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]


def query_audit_events(
    *,
    start: str | None = None,
    end: str | None = None,
    event_type: str | None = None,
    limit: int = 10_000,
) -> list[dict[str, Any]]:
    """Query the central audit-event log, optionally scoped by an ISO-8601
    ``created_at`` date range and/or event type. Unscoped calls (no start,
    end, or event_type) are allowed here — unlike ``list_team_runs`` — since
    this is an explicit admin export action gated on
    ``Permission.VIEW_AUDIT_TRAIL``, not an implicit per-user data read."""
    init_team_db()
    clauses: list[str] = []
    params: list[Any] = []
    if start:
        clauses.append("created_at >= ?")
        params.append(start)
    if end:
        clauses.append("created_at <= ?")
        params.append(end)
    if event_type:
        clauses.append("event_type = ?")
        params.append(event_type)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM audit_events {where} ORDER BY created_at ASC LIMIT ?",
            params,
        ).fetchall()
    return [dict(row) for row in rows]


def query_audit_events_before(cutoff_iso: str) -> list[dict[str, Any]]:
    """Return audit_events rows with ``created_at`` strictly before ``cutoff_iso``."""
    init_team_db()
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM audit_events
            WHERE created_at < ?
            ORDER BY created_at ASC
            """,
            (cutoff_iso,),
        ).fetchall()
    return [dict(row) for row in rows]


def delete_audit_events_before(cutoff_iso: str) -> int:
    """Delete audit_events with ``created_at`` strictly before ``cutoff_iso``.

    Returns the number of rows deleted. Callers (compliance pack retention)
    are responsible for exporting a snapshot before invoking this.
    """
    init_team_db()
    with _connect() as conn:
        cursor = conn.execute(
            "DELETE FROM audit_events WHERE created_at < ?",
            (cutoff_iso,),
        )
        return int(cursor.rowcount)


def delete_audit_events_by_ids(ids: list[int], *, chunk_size: int = 500) -> int:
    """Delete exactly the audit_events rows whose ``id`` is in ``ids``.

    Used by the compliance-pack purge, which deletes only rows it has already
    written to an archive, never "everything before a date". All chunks run in
    one transaction. Returns the number of rows deleted.
    """
    init_team_db()
    unique = sorted({int(item) for item in ids})
    if not unique:
        return 0
    deleted = 0
    with _connect() as conn:
        for start in range(0, len(unique), chunk_size):
            chunk = unique[start : start + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            cursor = conn.execute(
                f"DELETE FROM audit_events WHERE id IN ({placeholders})",
                chunk,
            )
            deleted += int(cursor.rowcount)
    return deleted


# ── Desktop OAuth auth-code store (ADR-001 Model C) ───────────────────────────

import json as _json
import time as _time


def store_desktop_auth_code(code: str, claims: dict[str, Any], ttl_secs: int = 60) -> None:
    """Persist a short-lived desktop_auth_code → claims mapping."""
    init_team_db()
    expires_at = _time.time() + ttl_secs
    with _connect() as conn:
        # Purge expired codes opportunistically.
        conn.execute("DELETE FROM desktop_auth_codes WHERE expires_at < ?", (_time.time(),))
        conn.execute(
            "INSERT OR REPLACE INTO desktop_auth_codes (code, claims_json, expires_at) VALUES (?, ?, ?)",
            (code, _json.dumps(claims), expires_at),
        )


def claim_desktop_id_token(token_id: str, expires_at: float) -> bool:
    """Record an id_token as spent. ``False`` if it was already spent (01#5).

    ``POST /desktop/auth`` is unauthenticated apart from a rate limit, and the
    nonce it checks the token against is supplied by the caller in the same
    request — the server never issued it, so the "possible replay attack" branch
    could not fire for the caller presenting the token. Anyone holding a still
    valid id_token for this client_id (from a log, a proxy, or a shared web SSO
    client) could therefore exchange it for a desktop auth code and a 30-day
    remember-me token, long outliving the token's own ~1 h lifetime.

    Issuing the nonce server-side would need a protocol change and a new desktop
    build. Spending each token once needs neither and closes the replay: the
    desktop's own exchange consumes the token, so a captured copy is refused.

    ``token_id`` identifies the token itself — ``jti`` where the IdP sends one,
    otherwise issuer, subject and issued-at together — not the nonce, which the
    caller controls.
    """
    init_team_db()
    now = _time.time()
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM desktop_id_token_uses WHERE expires_at <= ?", (now,))
        already = conn.execute(
            "SELECT 1 FROM desktop_id_token_uses WHERE token_id = ?", (token_id,)
        ).fetchone()
        if already is not None:
            conn.commit()
            return False
        conn.execute(
            "INSERT INTO desktop_id_token_uses (token_id, expires_at) VALUES (?, ?)",
            (token_id, float(expires_at)),
        )
        conn.commit()
    return True


def consume_desktop_auth_code(code: str) -> dict[str, Any] | None:
    """Retrieve and delete a desktop_auth_code.  Returns claims or None."""
    init_team_db()
    now = _time.time()
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT claims_json, expires_at FROM desktop_auth_codes WHERE code = ?", (code,)
        ).fetchone()
        if row is None:
            return None
        if now > row["expires_at"]:
            conn.execute("DELETE FROM desktop_auth_codes WHERE code = ?", (code,))
            conn.commit()
            return None
        conn.execute("DELETE FROM desktop_auth_codes WHERE code = ?", (code,))
        conn.commit()
    return _json.loads(row["claims_json"])


def store_desktop_session_token(
    token_hash: str,
    *,
    provider: str,
    claims: dict[str, Any],
    expires_at: float,
) -> None:
    """Persist a hashed desktop session token for remember-me login."""
    init_team_db()
    now = _time.time()
    with _connect() as conn:
        conn.execute("DELETE FROM desktop_session_tokens WHERE expires_at < ?", (now,))
        conn.execute(
            """
            INSERT OR REPLACE INTO desktop_session_tokens
                (token_hash, provider, claims_json, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (token_hash, provider, _json.dumps(claims), expires_at, now),
        )


def get_desktop_session_token(token_hash: str) -> dict[str, Any] | None:
    """Return stored session claims for a token hash, or None if missing/expired."""
    init_team_db()
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT claims_json, expires_at
            FROM desktop_session_tokens
            WHERE token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
    if row is None:
        return None
    if _time.time() > row["expires_at"]:
        return None
    return _json.loads(row["claims_json"])


def revoke_desktop_session_token(token_hash: str) -> bool:
    """Delete a desktop session token. Returns True if a row was removed."""
    init_team_db()
    with _connect() as conn:
        cur = conn.execute(
            "DELETE FROM desktop_session_tokens WHERE token_hash = ?",
            (token_hash,),
        )
    return cur.rowcount > 0


def revoke_all_user_api_keys(email: str) -> int:
    """Revoke every active API key for a user. Returns number revoked."""
    normalized_email = _normalize_email(email)
    init_team_db()
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        cursor = conn.execute(
            """
            UPDATE user_api_keys SET revoked_at = ?
            WHERE email = ? AND revoked_at IS NULL
            """,
            (now, normalized_email),
        )
    return int(cursor.rowcount)


def revoke_desktop_sessions_for_email(email: str) -> int:
    """Delete all remember-me desktop session tokens whose claims email matches."""
    normalized_email = _normalize_email(email)
    init_team_db()
    removed = 0
    with _connect() as conn:
        rows = conn.execute(
            "SELECT token_hash, claims_json FROM desktop_session_tokens"
        ).fetchall()
        for row in rows:
            try:
                claims = _json.loads(row["claims_json"])
            except Exception:
                continue
            claim_email = str(claims.get("email") or "").strip().lower()
            if claim_email == normalized_email:
                conn.execute(
                    "DELETE FROM desktop_session_tokens WHERE token_hash = ?",
                    (row["token_hash"],),
                )
                removed += 1
    return removed


def revoke_access_credentials_for_user(email: str) -> dict[str, int]:
    """Revoke API keys and desktop remember-me tokens for a user (e.g. demotion)."""
    return {
        "api_keys": revoke_all_user_api_keys(email),
        "desktop_sessions": revoke_desktop_sessions_for_email(email),
    }


# ---------------------------------------------------------------------------
# Per-station compound registry (every tier)
# ---------------------------------------------------------------------------
#
# ``workspaces/<station_id>/compound_registry.db``. See the module docstring for
# why this is its own file rather than a table in ``_team.db``.


def station_registry_db_path(station_id: str) -> Path:
    """Path of a station's compound-registry database."""
    from docking_pro.paths import station_root, validate_station_id

    return station_root(validate_station_id(station_id)) / "compound_registry.db"


def _connect_station_registry(station_id: str) -> sqlite3.Connection:
    path = station_registry_db_path(station_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _migrate_registry_1_base(conn: sqlite3.Connection) -> None:
    """Migration 1: compounds, their per-run observations, and the decision log.

    ``decisions`` is append-only and says so in SQL: the two triggers make an
    UPDATE or DELETE on that table fail, so "why did we drop this in March" is
    still answerable after any later code — ours or a customer's script — tries
    to tidy the log up. Correcting a decision means appending the correction.
    """
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS compounds (
            inchikey TEXT PRIMARY KEY,
            skeleton TEXT NOT NULL,
            canonical_smiles TEXT NOT NULL,
            input_smiles TEXT,
            normalisation TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            properties_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE INDEX IF NOT EXISTS idx_compounds_skeleton ON compounds(skeleton);
        CREATE INDEX IF NOT EXISTS idx_compounds_smiles ON compounds(canonical_smiles);

        CREATE TABLE IF NOT EXISTS compound_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            inchikey TEXT NOT NULL REFERENCES compounds(inchikey),
            run_id TEXT NOT NULL,
            target TEXT NOT NULL DEFAULT '',
            ligand_name TEXT NOT NULL DEFAULT '',
            score REAL,
            cnn_affinity REAL,
            pose_path TEXT,
            recorded_at TEXT NOT NULL,
            UNIQUE (inchikey, run_id, target, ligand_name)
        );
        CREATE INDEX IF NOT EXISTS idx_compound_runs_key ON compound_runs(inchikey);
        CREATE INDEX IF NOT EXISTS idx_compound_runs_run ON compound_runs(run_id);
        CREATE INDEX IF NOT EXISTS idx_compound_runs_target ON compound_runs(target);

        CREATE TABLE IF NOT EXISTS decisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            inchikey TEXT NOT NULL,
            state TEXT NOT NULL,
            reason TEXT,
            decided_by TEXT NOT NULL,
            decided_at TEXT NOT NULL,
            run_id TEXT,
            source TEXT NOT NULL DEFAULT 'api'
        );
        CREATE INDEX IF NOT EXISTS idx_decisions_key ON decisions(inchikey);
        CREATE INDEX IF NOT EXISTS idx_decisions_at ON decisions(decided_at);

        CREATE TRIGGER IF NOT EXISTS decisions_append_only_update
        BEFORE UPDATE ON decisions
        BEGIN
            SELECT RAISE(ABORT, 'decisions is append-only: append a new decision instead');
        END;

        CREATE TRIGGER IF NOT EXISTS decisions_append_only_delete
        BEFORE DELETE ON decisions
        BEGIN
            SELECT RAISE(ABORT, 'decisions is append-only: it cannot be deleted');
        END;

        -- Backfill checkpoints and other registry bookkeeping. Keyed strings so
        -- a later migration need not touch this table's shape.
        CREATE TABLE IF NOT EXISTS registry_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )


_REGISTRY_MIGRATIONS = {
    1: _migrate_registry_1_base,
}


def _apply_registry_migrations(conn: sqlite3.Connection) -> None:
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    for target in range(version + 1, REGISTRY_SCHEMA_VERSION + 1):
        migration = _REGISTRY_MIGRATIONS.get(target)
        if migration is None:
            raise RuntimeError(f"No compound-registry migration for version {target}")
        migration(conn)
        conn.execute(f"PRAGMA user_version = {target}")


def init_station_registry_db(station_id: str) -> Path:
    """Create / upgrade a station's compound registry. Returns its path."""
    with _connect_station_registry(station_id) as conn:
        _apply_registry_migrations(conn)
    return station_registry_db_path(station_id)


@contextmanager
def station_registry_connection(station_id: str) -> Iterator[sqlite3.Connection]:
    """Open a station's registry, upgrading the schema first."""
    init_station_registry_db(station_id)
    conn = _connect_station_registry(station_id)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def upsert_team_compound_index(
    *,
    station_id: str,
    inchikey: str,
    skeleton: str,
    first_seen_at: str,
) -> None:
    """Record that ``station_id`` holds ``inchikey`` in the team index.

    Enterprise only: ``_team.db`` does not exist on Academic/Pro, and the
    station's own registry is the record of truth either way. Failure here is
    logged by the caller and never blocks registration.
    """
    init_team_db()
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO compound_station_index
                (station_id, inchikey, skeleton, first_seen_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(station_id, inchikey) DO UPDATE SET
                skeleton=excluded.skeleton,
                updated_at=excluded.updated_at
            """,
            (station_id, inchikey, skeleton, first_seen_at, now),
        )


def team_compound_stations(inchikey: str) -> list[dict[str, Any]]:
    """Stations known to hold a compound, newest first (Enterprise cross-project view)."""
    init_team_db()
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT station_id, skeleton, first_seen_at, updated_at
            FROM compound_station_index
            WHERE inchikey = ?
            ORDER BY updated_at DESC
            """,
            (inchikey,),
        ).fetchall()
    return [dict(row) for row in rows]

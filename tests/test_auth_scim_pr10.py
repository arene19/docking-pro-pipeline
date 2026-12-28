"""Review summary PR 10 (Auth and SCIM): 01#2, 01#3, 01#4, 01#6 and D9 (05#5, 15#6).

The DB-level tests (last-Admin guard, API-key expiry) run anywhere. The SCIM
and admin-route tests build FastAPI apps; the SCIM ones go through
``api.server``, which imports ``fcntl`` and so runs only on Linux: the container
leg, never a Windows host.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

HEADERS = {"X-API-Key": "k"}
SCIM_TOKEN = "test-scim-bearer-token"


@pytest.fixture
def team_db(tmp_path, monkeypatch):
    from docking_pro.db.workspace_db import init_team_db
    from docking_pro.paths import get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    init_team_db()
    yield tmp_path
    get_project_root.cache_clear()


# ── D9 (05#5, 15#6): the last-Admin guard must be atomic ─────────────────────


class _PauseAfterAdminCount:
    """Connection wrapper that parks each caller right after it reads the Admin
    count, until the other caller has read it too (or 1 s passes).

    This forces the interleaving from 05#5: on the old deferred-transaction
    code both demotions read "2 Admins" before either writes. With the fix the
    second caller blocks on the write lock before it can read the count, so
    the barrier times out and the calls run one after the other.
    """

    def __init__(self, conn: sqlite3.Connection, barrier: threading.Barrier) -> None:
        self._conn = conn
        self._barrier = barrier

    def execute(self, sql, *args):
        result = self._conn.execute(sql, *args)
        if "COUNT(*)" in sql and "role" in sql and sql.lstrip().upper().startswith("SELECT"):
            rows = result.fetchall()
            try:
                self._barrier.wait()
            except threading.BrokenBarrierError:
                pass

            class _Rows:
                def fetchone(self_inner):
                    return rows[0] if rows else None

                def fetchall(self_inner):
                    return rows

            return _Rows()
        return result

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __enter__(self):
        self._conn.__enter__()
        return self

    def __exit__(self, *exc):
        return self._conn.__exit__(*exc)


def test_concurrent_demotions_leave_one_admin(team_db, monkeypatch) -> None:
    from docking_pro.db import workspace_db
    from docking_pro.db.workspace_db import count_users_by_role, set_user_role, upsert_user

    upsert_user(email="a@example.com", role="admin", touch_login=True)
    upsert_user(email="b@example.com", role="admin", touch_login=True)

    barrier = threading.Barrier(2, timeout=1.0)
    real_connect = workspace_db._connect
    monkeypatch.setattr(
        workspace_db, "_connect", lambda: _PauseAfterAdminCount(real_connect(), barrier)
    )

    outcomes: dict[str, str] = {}

    def demote(email: str) -> None:
        try:
            set_user_role(email, "manager")
            outcomes[email] = "demoted"
        except ValueError as exc:
            outcomes[email] = f"refused: {exc}"

    threads = [threading.Thread(target=demote, args=(e,)) for e in ("a@example.com", "b@example.com")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert count_users_by_role("admin") == 1, outcomes
    assert sorted(v.split(":")[0] for v in outcomes.values()) == ["demoted", "refused"]


def test_upsert_user_role_write_cannot_remove_last_admin(team_db) -> None:
    """The raw upsert path (used by SCIM before this fix) must honour the guard."""
    from docking_pro.db.workspace_db import get_user, upsert_user

    upsert_user(email="sole@example.com", role="admin", touch_login=True)
    with pytest.raises(ValueError, match="last Admin"):
        upsert_user(email="sole@example.com", role="chemist", touch_login=False)
    assert get_user("sole@example.com")["role"] == "admin"


def test_upsert_user_still_updates_name_and_non_admin_roles(team_db) -> None:
    from docking_pro.db.workspace_db import get_user, upsert_user

    upsert_user(email="sole@example.com", role="admin", touch_login=True)
    upsert_user(email="c@example.com", role="chemist", touch_login=True)
    upsert_user(email="sole@example.com", role="admin", display_name="Sole", touch_login=False)
    upsert_user(email="c@example.com", role="manager", touch_login=False)
    assert get_user("sole@example.com")["display_name"] == "Sole"
    assert get_user("c@example.com")["role"] == "manager"


# ── 01#6: expires_days on API keys ────────────────────────────────────────────


def _set_expires_at(email: str, when: datetime) -> None:
    from docking_pro.db.workspace_db import _connect

    with _connect() as conn:
        conn.execute(
            "UPDATE user_api_keys SET expires_at = ? WHERE email = ?",
            (when.isoformat(), email),
        )


def test_minted_key_with_expires_days_stops_working_after_expiry(team_db) -> None:
    from docking_pro.db.workspace_db import (
        list_user_api_keys,
        lookup_user_api_key,
        mint_user_api_key,
        upsert_user,
    )

    upsert_user(email="bot@example.com", role="chemist", touch_login=True)
    key = mint_user_api_key("bot@example.com", label="ci", created_by="a@example.com", expires_days=30)
    row = list_user_api_keys("bot@example.com")[0]
    expires = datetime.fromisoformat(row["expires_at"])
    assert timedelta(days=29) < expires - datetime.now(timezone.utc) <= timedelta(days=30)
    assert lookup_user_api_key(key) is not None

    _set_expires_at("bot@example.com", datetime.now(timezone.utc) - timedelta(seconds=1))
    assert lookup_user_api_key(key) is None


def test_key_without_expires_days_never_expires(team_db) -> None:
    from docking_pro.db.workspace_db import (
        list_user_api_keys,
        lookup_user_api_key,
        mint_user_api_key,
        upsert_user,
    )

    upsert_user(email="bot@example.com", role="chemist", touch_login=True)
    key = mint_user_api_key("bot@example.com", label="ci", created_by="a@example.com")
    assert list_user_api_keys("bot@example.com")[0]["expires_at"] is None
    assert lookup_user_api_key(key) is not None


@pytest.mark.parametrize("bad", [0, -5, True, 1.5])
def test_mint_rejects_bad_expires_days(team_db, bad) -> None:
    from docking_pro.db.workspace_db import list_user_api_keys, mint_user_api_key, upsert_user

    upsert_user(email="bot@example.com", role="chemist", touch_login=True)
    with pytest.raises(ValueError, match="expires_days"):
        mint_user_api_key("bot@example.com", created_by="a@example.com", expires_days=bad)
    assert list_user_api_keys("bot@example.com") == []


def test_existing_team_db_gains_expires_at_column(tmp_path, monkeypatch) -> None:
    """A team DB from an older build (no expires_at) is migrated in place; its
    keys keep working and never expire."""
    from docking_pro.db.workspace_db import (
        hash_user_api_key,
        init_team_db,
        lookup_user_api_key,
        team_db_path,
    )
    from docking_pro.paths import get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    path = team_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE user_api_keys (
            key_hash TEXT PRIMARY KEY, email TEXT NOT NULL, label TEXT,
            created_at TEXT NOT NULL, created_by TEXT NOT NULL, revoked_at TEXT
        );
        PRAGMA user_version = 1;
        """
    )
    conn.execute(
        "INSERT INTO user_api_keys VALUES (?, 'old@example.com', 'legacy', '2026-01-01', 'a', NULL)",
        (hash_user_api_key("adp_legacy"),),
    )
    conn.commit()
    conn.close()

    init_team_db()
    cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(user_api_keys)")}
    assert "expires_at" in cols
    assert lookup_user_api_key("adp_legacy")["email"] == "old@example.com"
    get_project_root.cache_clear()


# ── 01#2: SCIM roles echo must not demote Admins ──────────────────────────────


def test_scim_roles_admin_echo_names_no_assignable_role() -> None:
    from docking_pro.identity_gov.scim import assignable_role_from_scim_roles

    assert assignable_role_from_scim_roles([{"value": "admin", "primary": True}]) is None
    assert assignable_role_from_scim_roles([{"value": "superuser"}]) is None
    assert assignable_role_from_scim_roles([{"value": "manager"}]) == "manager"


@pytest.fixture
def scim_client(tmp_path, monkeypatch):
    pytest.importorskip("fcntl")  # api.server needs it; runs in the Linux container
    from fastapi.testclient import TestClient

    from docking_pro.db.workspace_db import init_team_db
    from docking_pro.paths import get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "api-secret-for-startup")
    monkeypatch.setenv("DOCKING_PRO_SCIM_TOKEN", SCIM_TOKEN)
    monkeypatch.delenv("DOCKING_PRO_SCIM_PATH_PREFIX", raising=False)
    monkeypatch.delenv("DOCKING_PRO_SCIM_DEFAULT_ROLE", raising=False)
    monkeypatch.delenv("DOCKING_PRO_SSO_BOOTSTRAP_ADMINS", raising=False)
    get_project_root.cache_clear()
    init_team_db()
    from docking_pro.api import server

    yield TestClient(server.create_app())
    get_project_root.cache_clear()


def _scim_auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {SCIM_TOKEN}"}


def _roles_patch(value: str) -> dict:
    return {"Operations": [{"op": "replace", "path": "roles", "value": [{"value": value}]}]}


def test_scim_patch_echoing_admin_role_keeps_ui_promoted_admin(scim_client) -> None:
    from docking_pro.db.workspace_db import get_user, upsert_user

    upsert_user(email="boss@example.com", role="admin", touch_login=True)
    upsert_user(email="other@example.com", role="admin", touch_login=True)
    res = scim_client.patch("/scim/v2/Users/boss@example.com", headers=_scim_auth(), json=_roles_patch("admin"))
    assert res.status_code == 200, res.text
    assert get_user("boss@example.com")["role"] == "admin"


def test_scim_patch_cannot_demote_last_admin(scim_client) -> None:
    from docking_pro.db.workspace_db import get_user, upsert_user

    upsert_user(email="sole@example.com", role="admin", touch_login=True)
    res = scim_client.patch("/scim/v2/Users/sole@example.com", headers=_scim_auth(), json=_roles_patch("chemist"))
    assert res.status_code == 409, res.text
    assert "last Admin" in res.json()["detail"]
    assert get_user("sole@example.com")["role"] == "admin"


def test_scim_patch_demotes_admin_when_another_admin_remains(scim_client) -> None:
    from docking_pro.db.workspace_db import get_user, upsert_user

    upsert_user(email="a@example.com", role="admin", touch_login=True)
    upsert_user(email="b@example.com", role="admin", touch_login=True)
    res = scim_client.patch("/scim/v2/Users/a@example.com", headers=_scim_auth(), json=_roles_patch("chemist"))
    assert res.status_code == 200, res.text
    assert get_user("a@example.com")["role"] == "chemist"


@pytest.mark.parametrize("how", ["delete", "patch_inactive"])
def test_scim_deprovision_last_admin_is_409_and_revokes_credentials(scim_client, how) -> None:
    from docking_pro.db.workspace_db import (
        get_user,
        list_user_api_keys,
        mint_user_api_key,
        query_audit_events,
        upsert_user,
    )

    upsert_user(email="sole@example.com", role="admin", touch_login=True)
    mint_user_api_key("sole@example.com", label="ci", created_by="sole@example.com")
    if how == "delete":
        res = scim_client.delete("/scim/v2/Users/sole@example.com", headers=_scim_auth())
    else:
        res = scim_client.patch(
            "/scim/v2/Users/sole@example.com",
            headers=_scim_auth(),
            json={"Operations": [{"op": "replace", "path": "active", "value": False}]},
        )
    assert res.status_code == 409, res.text
    assert "last Admin" in res.json()["detail"]
    assert get_user("sole@example.com")["role"] == "admin"
    assert list_user_api_keys("sole@example.com") == []
    assert query_audit_events(event_type="scim_deactivate_refused_last_admin")


# ── 01#3: station-restricted callers must name a station ─────────────────────


@pytest.fixture
def admin_env(tmp_path, monkeypatch):
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    from docking_pro.api.admin_routes import register_admin_routes
    from docking_pro.api.auth import ApiCaller
    from docking_pro.licensing.rbac import Role
    from docking_pro.paths import clear_paths_cache
    from docking_pro.workspace.manager import create_station

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    clear_paths_cache()
    alpha = create_station("alpha")

    current: dict[str, ApiCaller] = {}
    router = APIRouter()
    register_admin_routes(router, auth_fn=lambda _key: current["caller"])
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    def as_(role, granted):
        current["caller"] = ApiCaller(
            email=f"{role.value}@example.com",
            role=role,
            granted_station_ids=frozenset(granted),
            api_key="k",
            rbac_enforced=True,
        )
        return client

    yield {
        "manager": lambda: as_(Role.MANAGER, {alpha}),
        "admin": lambda: as_(Role.ADMIN, set()),
        "alpha": alpha,
    }
    clear_paths_cache()


@pytest.mark.parametrize(
    "path",
    [
        "/admin/audit/runs/run_x",
        "/admin/audit/runs/run_x/certificate.pdf",
        "/admin/audit/runs/run_x/certificate.txt",
    ],
)
def test_scoped_manager_must_name_station_for_audit_reads(admin_env, path) -> None:
    with (
        patch("docking_pro.compliance.audit_trail.load_audit_trail", return_value=[{"e": 1}]) as load,
        patch(
            "docking_pro.compliance.audit_trail.audit_certificate_unavailable_reason",
            return_value=None,
        ),
        patch("docking_pro.compliance.audit_trail.export_audit_certificate_bytes", return_value=b"t"),
        patch("docking_pro.compliance.audit_trail.export_audit_certificate_pdf_bytes", return_value=b"p"),
    ):
        res = admin_env["manager"]().get(path, headers=HEADERS)
        assert res.status_code == 400, res.text
        assert "station_id is required" in res.text
        load.assert_not_called()
        # With a granted station, and for an Admin without one, the route still works.
        ok = admin_env["manager"]().get(f"{path}?station_id={admin_env['alpha']}", headers=HEADERS)
        assert ok.status_code == 200, ok.text
        assert admin_env["admin"]().get(path, headers=HEADERS).status_code == 200


def test_scoped_manager_must_name_station_to_esign(admin_env) -> None:
    body = {"run_id": "run_x", "fmt": "txt"}
    with patch(
        "docking_pro.compliance.pack.esign.sign_audit_certificate", return_value=(b"x", {"ok": True})
    ) as sign:
        res = admin_env["manager"]().post("/admin/audit/esign", headers=HEADERS, json=body)
        assert res.status_code == 400, res.text
        sign.assert_not_called()
        res = admin_env["admin"]().post("/admin/audit/esign", headers=HEADERS, json=body)
        assert res.status_code == 200, res.text


def test_mint_api_key_route_stores_expiry_and_rejects_nonsense(admin_env) -> None:
    from docking_pro.db.workspace_db import init_team_db, list_user_api_keys, upsert_user

    init_team_db()
    upsert_user(email="bot@example.com", role="chemist", touch_login=True)
    client = admin_env["admin"]()
    res = client.post("/admin/users/bot@example.com/api-keys", headers=HEADERS, json={"expires_days": 7})
    assert res.status_code == 200, res.text
    assert list_user_api_keys("bot@example.com")[0]["expires_at"] is not None
    bad = client.post("/admin/users/bot@example.com/api-keys", headers=HEADERS, json={"expires_days": 0})
    assert bad.status_code == 422

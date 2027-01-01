"""Per-station access on the Enterprise admin REST routes.

Admins see every station; Managers and Chemists only stations they hold a
``station_access`` grant for (deny by default, ``rbac.can_access_station``).
Each admin route that takes or iterates a ``station_id`` must answer 403, or
a filtered list, for a caller without a grant.
"""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from docking_pro.api.auth import ApiCaller
from docking_pro.licensing.rbac import Role

HEADERS = {"X-API-Key": "k"}


def _caller(role: Role, granted: set[str]) -> ApiCaller:
    return ApiCaller(
        email=f"{role.value}@example.com",
        role=role,
        granted_station_ids=frozenset(granted),
        api_key="k",
        rbac_enforced=True,
    )


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    from docking_pro.paths import active_station_context, clear_paths_cache, rel

    clear_paths_cache()
    from docking_pro.db.workspace_db import upsert_run_record
    from docking_pro.workspace.manager import create_station

    alpha = create_station("alpha")
    beta = create_station("beta")
    for sid in (alpha, beta):
        upsert_run_record(
            run_id=f"run_{sid}",
            station_id=sid,
            user_id=f"user_{sid}@example.com",
            project_name=sid,
            status="completed",
            manifest_path="",
        )
        with active_station_context(sid):
            clear_paths_cache()
            jobs = rel("results", "cloud_jobs")
            jobs.mkdir(parents=True, exist_ok=True)
            (jobs / f"job_{sid}.json").write_text(
                json.dumps({"job_id": f"job_{sid}", "status": "completed", "last_polled_at": 9e12}),
                encoding="utf-8",
            )
    clear_paths_cache()

    current: dict[str, ApiCaller] = {}
    router = APIRouter()
    from docking_pro.api.admin_routes import register_admin_routes

    register_admin_routes(router, auth_fn=lambda _key: current["caller"])
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    def as_(caller: ApiCaller) -> TestClient:
        current["caller"] = caller
        return client

    yield {"alpha": alpha, "beta": beta, "as": as_}
    clear_paths_cache()


ADMIN = _caller(Role.ADMIN, set())


def _manager(env):
    return _caller(Role.MANAGER, {env["alpha"]})


def _chemist(env):
    return _caller(Role.CHEMIST, {env["alpha"]})


# ── /admin/runs/history ──────────────────────────────────────────────────────


def test_run_history_requires_grant(env) -> None:
    client = env["as"](_chemist(env))
    assert client.get(f"/admin/runs/history?station_id={env['beta']}", headers=HEADERS).status_code == 403
    ok = client.get(f"/admin/runs/history?station_id={env['alpha']}", headers=HEADERS)
    assert ok.status_code == 200, ok.text
    assert "history" in ok.json()


def test_run_history_unscoped_requires_station_for_non_admin(env) -> None:
    res = env["as"](_manager(env)).get("/admin/runs/history", headers=HEADERS)
    assert res.status_code == 400
    assert env["as"](ADMIN).get("/admin/runs/history", headers=HEADERS).status_code == 200


def test_run_history_pending_forbidden_and_admin_any_station(env) -> None:
    pending = _caller(Role.PENDING, {env["alpha"]})
    assert (
        env["as"](pending).get(f"/admin/runs/history?station_id={env['alpha']}", headers=HEADERS).status_code
        == 403
    )
    res = env["as"](ADMIN).get(f"/admin/runs/history?station_id={env['beta']}", headers=HEADERS)
    assert res.status_code == 200, res.text


def test_run_history_rejects_malformed_station(env) -> None:
    res = env["as"](ADMIN).get("/admin/runs/history?station_id=../etc", headers=HEADERS)
    assert res.status_code == 400


# ── /admin/team-runs ─────────────────────────────────────────────────────────


def test_team_runs_scoped_requires_grant(env) -> None:
    client = env["as"](_manager(env))
    assert client.get(f"/admin/team-runs?station_id={env['beta']}", headers=HEADERS).status_code == 403
    ok = client.get(f"/admin/team-runs?station_id={env['alpha']}", headers=HEADERS)
    assert ok.status_code == 200
    assert {r["station_id"] for r in ok.json()["runs"]} == {env["alpha"]}


def test_team_runs_unscoped_filtered_for_manager_not_admin(env) -> None:
    rows = env["as"](_manager(env)).get("/admin/team-runs", headers=HEADERS).json()["runs"]
    assert {r["station_id"] for r in rows} == {env["alpha"]}

    ungranted = _caller(Role.MANAGER, set())
    assert env["as"](ungranted).get("/admin/team-runs", headers=HEADERS).json()["runs"] == []

    rows = env["as"](ADMIN).get("/admin/team-runs", headers=HEADERS).json()["runs"]
    assert {r["station_id"] for r in rows} == {env["alpha"], env["beta"]}


# ── /admin/audit/runs/{run_id} and /admin/audit/esign ────────────────────────


def test_audit_trail_requires_grant(env) -> None:
    client = env["as"](_manager(env))
    res = client.get(f"/admin/audit/runs/run_x?station_id={env['beta']}", headers=HEADERS)
    assert res.status_code == 403
    # Granted station gets past the check (no trail on disk → 404).
    res = client.get(f"/admin/audit/runs/run_x?station_id={env['alpha']}", headers=HEADERS)
    assert res.status_code == 404
    res = env["as"](ADMIN).get(f"/admin/audit/runs/run_x?station_id={env['beta']}", headers=HEADERS)
    assert res.status_code == 404


def test_esign_requires_grant(env) -> None:
    body = {"run_id": "run_x", "station_id": env["beta"], "fmt": "txt"}
    with patch(
        "docking_pro.compliance.pack.esign.sign_audit_certificate", return_value=(b"x", {"ok": True})
    ) as sign:
        res = env["as"](_manager(env)).post("/admin/audit/esign", headers=HEADERS, json=body)
        assert res.status_code == 403
        sign.assert_not_called()

        res = env["as"](ADMIN).post("/admin/audit/esign", headers=HEADERS, json=body)
        assert res.status_code == 200, res.text
        assert sign.call_args.kwargs["station_id"] == env["beta"]


# ── /admin/compliance/legal-holds ────────────────────────────────────────────


def test_legal_holds_create_list_delete_respect_grants(env) -> None:
    alpha, beta = env["alpha"], env["beta"]
    admin = env["as"](ADMIN)
    for sid in (alpha, beta):
        res = admin.post("/admin/compliance/legal-holds", headers=HEADERS, json={"station_id": sid})
        assert res.status_code == 200, res.text

    manager = env["as"](_manager(env))
    res = manager.post("/admin/compliance/legal-holds", headers=HEADERS, json={"station_id": beta})
    assert res.status_code == 403
    assert manager.get(f"/admin/compliance/legal-holds?station_id={beta}", headers=HEADERS).status_code == 403
    holds = manager.get("/admin/compliance/legal-holds", headers=HEADERS).json()["holds"]
    assert {h["station_id"] for h in holds} == {alpha}
    res = manager.delete(f"/admin/compliance/legal-holds?station_id={beta}", headers=HEADERS)
    assert res.status_code == 403

    holds = env["as"](ADMIN).get("/admin/compliance/legal-holds", headers=HEADERS).json()["holds"]
    assert {h["station_id"] for h in holds} == {alpha, beta}

    res = env["as"](_manager(env)).delete(f"/admin/compliance/legal-holds?station_id={alpha}", headers=HEADERS)
    assert res.status_code == 200
    assert res.json()["cleared"] is True


# ── /admin/usage/dashboard ───────────────────────────────────────────────────


def test_usage_dashboard_filtered_for_manager(env) -> None:
    alpha, beta = env["alpha"], env["beta"]
    body = env["as"](_manager(env)).get("/admin/usage/dashboard", headers=HEADERS).json()
    assert body["total_runs"] == 1
    assert {r["station_id"] for r in body["runs_by_station"]} == {alpha}
    assert {r["user_id"] for r in body["runs_by_user"]} == {f"user_{alpha}@example.com"}
    queue = body["cloud_queue"]
    assert set(queue["by_station"]) == {alpha}
    assert {j["job_id"] for j in queue["jobs"]} == {f"job_{alpha}"}
    assert queue["totals"]["completed"] == 1

    body = env["as"](ADMIN).get("/admin/usage/dashboard", headers=HEADERS).json()
    assert body["total_runs"] == 2
    assert {r["station_id"] for r in body["runs_by_station"]} == {alpha, beta}
    assert set(body["cloud_queue"]["by_station"]) == {alpha, beta}
    assert body["cloud_queue"]["totals"]["completed"] == 2


# ── backup_routes.filter_stations_for_caller ─────────────────────────────────


def test_backup_filter_uses_rbac_rule() -> None:
    from docking_pro.api.backup_routes import filter_stations_for_caller

    stations = [{"id": "a"}, {"id": "b"}]
    manager = ApiCaller(
        email="", role=Role.MANAGER, granted_station_ids=frozenset({"a"}), api_key="k", rbac_enforced=True
    )
    assert filter_stations_for_caller(stations, manager) == [{"id": "a"}]
    admin = ApiCaller(email="", role=Role.ADMIN, granted_station_ids=frozenset(), api_key="k", rbac_enforced=True)
    assert filter_stations_for_caller(stations, admin) == stations
    assert filter_stations_for_caller(stations, None) == stations


def test_run_history_lists_runs_whose_audit_log_has_gone(env) -> None:
    """KNOWN-PROBLEMS #54: a deleted run folder is no longer invisible to an admin."""
    gone = [{"station_id": env["alpha"], "run_id": "run_deleted"}]
    with patch(
        "docking_pro.compliance.audit_trail.audit_runs_missing_their_log", return_value=gone
    ):
        res = env["as"](ADMIN).get(
            f"/admin/runs/history?station_id={env['alpha']}", headers=HEADERS
        )
    assert res.status_code == 200, res.text
    assert res.json()["runs_missing_audit_log"] == [
        {"run_id": "run_deleted", "station_id": env["alpha"]}
    ]

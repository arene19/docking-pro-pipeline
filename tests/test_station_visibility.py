"""One station-visibility rule for GET /stations, station routes and ZIP export."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from docking_pro.api.auth import ApiCaller
from docking_pro.licensing.rbac import Role


def _route(router, path: str, method: str):
    for route in router.routes:
        if getattr(route, "path", None) == path and method in getattr(route, "methods", set()):
            return route.endpoint
    raise AssertionError(f"No {method} {path}")


def _caller(email: str, role: Role, granted: set[str]) -> ApiCaller:
    return ApiCaller(
        email=email,
        role=role,
        granted_station_ids=frozenset(granted),
        api_key="k",
        rbac_enforced=True,
    )


@pytest.fixture()
def install(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.db.workspace_db import init_team_db
    from docking_pro.workspace.manager import create_station

    init_team_db()
    create_station("Alpha")
    create_station("Beta")
    yield tmp_path
    clear_paths_cache()


def _list(caller):
    from docking_pro.api import workspace_routes as wr

    fn = _route(wr.create_workspace_router(), "/stations", "GET")
    with patch.object(wr, "_auth", return_value=caller):
        return fn(x_api_key="k")


def test_manager_list_and_zip_agree(install) -> None:
    from docking_pro.db.workspace_db import grant_station_access, list_granted_station_ids
    from docking_pro.workflow.station_io import export_station_zip

    grant_station_access("mgr@example.com", "Alpha", granted_by="admin@example.com")
    mgr = _caller("mgr@example.com", Role.MANAGER, set(list_granted_station_ids("mgr@example.com")))

    listed = _list(mgr)
    ids = [s["id"] for s in listed["stations"]]
    assert ids == ["Alpha"]
    assert listed["hidden_count"] == 1

    with patch("docking_pro.workflow.station_io.get_tier_manager") as tm:
        tm.return_value.is_feature_enabled.return_value = True
        for sid in ids:
            assert export_station_zip(sid, caller_email="mgr@example.com", caller_role=Role.MANAGER)
        with pytest.raises(PermissionError):
            export_station_zip("Beta", caller_email="mgr@example.com", caller_role=Role.MANAGER)


def test_install_without_grants_denies_chemist_list_and_zip(install) -> None:
    """No grant rows anywhere: an approved Chemist still sees and exports nothing."""
    from docking_pro.db.workspace_db import list_station_grants
    from docking_pro.workflow.station_io import export_station_zip

    assert list_station_grants() == []
    chem = _caller("chem@example.com", Role.CHEMIST, set())
    listed = _list(chem)
    assert listed["stations"] == []
    assert listed["hidden_count"] == 2
    with patch("docking_pro.workflow.station_io.get_tier_manager") as tm:
        tm.return_value.is_feature_enabled.return_value = True
        for sid in ("Alpha", "Beta"):
            with pytest.raises(PermissionError):
                export_station_zip(sid, caller_email="chem@example.com", caller_role=Role.CHEMIST)


def test_install_without_grants_denies_manager_list(install) -> None:
    mgr = _caller("mgr@example.com", Role.MANAGER, set())
    assert _list(mgr)["stations"] == []


def test_admin_without_grant_rows_sees_every_station(install) -> None:
    """Admins ignore station_access: no rows for anyone, every station listed and exportable."""
    from docking_pro.api.auth import assert_station_access
    from docking_pro.db.workspace_db import list_station_grants
    from docking_pro.workflow.station_io import export_station_zip

    assert list_station_grants() == []
    admin = _caller("admin@example.com", Role.ADMIN, set())
    listed = _list(admin)
    assert [s["id"] for s in listed["stations"]] == ["Alpha", "Beta"]
    assert listed["hidden_count"] == 0
    for sid in ("Alpha", "Beta"):
        assert_station_access(admin, sid)
    with patch("docking_pro.workflow.station_io.get_tier_manager") as tm:
        tm.return_value.is_feature_enabled.return_value = True
        for sid in ("Alpha", "Beta"):
            assert export_station_zip(sid, caller_email="admin@example.com", caller_role=Role.ADMIN)


def test_api_create_station_auto_grants_creator(install) -> None:
    """POST /stations writes a station_access row for the creator."""
    from unittest.mock import MagicMock

    from docking_pro.api import workspace_routes as wr
    from docking_pro.db.workspace_db import list_granted_station_ids, list_station_grants

    creator = _caller("creator@example.com", Role.ADMIN, set())
    body = MagicMock()
    body.name = "Gamma"
    body.description = ""
    create_fn = _route(wr.create_workspace_router(), "/stations", "POST")
    with patch.object(wr, "_auth", return_value=creator):
        out = create_fn(body=body, x_api_key="k")
    new_id = out["id"]
    assert new_id in list_granted_station_ids("creator@example.com")
    assert [g["email"] for g in list_station_grants(station_id=new_id)] == ["creator@example.com"]


def test_ui_created_station_is_visible_to_its_chemist_creator_only(install) -> None:
    """A Chemist who creates a station in the UI gets a grant for it and nothing else."""
    from docking_pro.db.workspace_db import list_granted_station_ids
    from docking_pro.licensing.rbac import UserIdentity
    from docking_pro.ui.components import station_selector
    from docking_pro.workflow.station_io import export_station_zip
    from docking_pro.workspace.manager import create_station

    new_id = create_station("Gamma")
    identity = UserIdentity(email="chem@example.com", role=Role.CHEMIST)
    with patch.object(station_selector, "current_identity", return_value=identity):
        station_selector._auto_grant_own_station(new_id)

    granted = set(list_granted_station_ids("chem@example.com"))
    assert granted == {new_id}
    listed = _list(_caller("chem@example.com", Role.CHEMIST, granted))
    assert [s["id"] for s in listed["stations"]] == [new_id]
    assert _list(_caller("other@example.com", Role.CHEMIST, set()))["stations"] == []
    with patch("docking_pro.workflow.station_io.get_tier_manager") as tm:
        tm.return_value.is_feature_enabled.return_value = True
        assert export_station_zip(new_id, caller_email="chem@example.com", caller_role=Role.CHEMIST)


def test_chemist_without_grant_gets_reason_not_empty_disk(install) -> None:
    from docking_pro.db.workspace_db import grant_station_access

    grant_station_access("other@example.com", "Alpha", granted_by="admin@example.com")
    listed = _list(_caller("chem@example.com", Role.CHEMIST, set()))
    assert listed["stations"] == []
    assert listed["on_disk"] == 2
    assert listed["hidden_count"] == 2
    assert listed["can_create"] is False


def test_unreadable_and_incomplete_folders_are_reported(install) -> None:
    from docking_pro.workspace.manager import create_station

    ws = install / "workspaces"
    (ws / "Alpha" / "station.yaml").write_text("name: [unclosed\n", encoding="utf-8")
    (ws / "Orphan").mkdir()

    listed = _list(_caller("admin@example.com", Role.ADMIN, set()))
    assert [s["id"] for s in listed["stations"]] == ["Beta"]
    assert [u["id"] for u in listed["unreadable"]] == ["Alpha"]
    assert listed["unreadable"][0]["error"]
    assert listed["incomplete"] == [{"id": "Orphan"}]
    assert "Orphan" in listed["taken_ids"]

    with pytest.raises(ValueError, match="no station.yaml"):
        create_station("Orphan")


def test_the_compliance_folder_is_not_listed_as_a_broken_project(install) -> None:
    """IQ/OQ and legal holds create workspaces/_compliance; it is not a project (tier test 8.16)."""
    ws = install / "workspaces"
    (ws / "_compliance" / "iqoq").mkdir(parents=True)
    (ws / "Orphan").mkdir()  # control: a real incomplete project is still reported

    listed = _list(_caller("admin@example.com", Role.ADMIN, set()))
    assert [s["id"] for s in listed["stations"]] == ["Alpha", "Beta"]
    assert listed["incomplete"] == [{"id": "Orphan"}]
    assert "_compliance" in listed["taken_ids"]  # the name stays reserved
    assert listed["on_disk"] == 4  # Alpha, Beta, Orphan, _compliance


def test_zip_route_succeeds_for_every_station_the_list_shows(install) -> None:
    """GET /stations/{id}/export.zip as a manager, for each id GET /stations returned."""
    from fastapi import APIRouter

    from docking_pro.api import results_export_routes as rer
    from docking_pro.db.workspace_db import grant_station_access, list_granted_station_ids

    grant_station_access("mgr@example.com", "Beta", granted_by="admin@example.com")
    mgr = _caller("mgr@example.com", Role.MANAGER, set(list_granted_station_ids("mgr@example.com")))
    listed_ids = [s["id"] for s in _list(mgr)["stations"]]
    assert listed_ids == ["Beta"]

    router = APIRouter()
    rer.register_results_export_routes(router, auth_fn=lambda _k: mgr)
    zip_fn = _route(router, "/stations/{station_id}/export.zip", "GET")
    with patch.object(rer, "api_rbac_active", return_value=True), patch(
        "docking_pro.workflow.station_io.get_tier_manager"
    ) as tm:
        tm.return_value.is_feature_enabled.return_value = True
        for sid in listed_ids:
            resp = zip_fn(station_id=sid, x_api_key="k")
            assert resp.status_code == 200
            # 11#15: the archive is streamed from disk now, so the response
            # carries a path rather than the bytes themselves.
            assert Path(resp.path).read_bytes()[:2] == b"PK"

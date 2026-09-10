"""API station create/delete RBAC (BETA-API-001 / BETA-API-003)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from docking_pro.api.auth import ApiCaller
from docking_pro.licensing.rbac import Role


def _caller(role: Role, *, rbac: bool = True) -> ApiCaller:
    return ApiCaller(
        email=f"{role.value}@example.com",
        role=role,
        granted_station_ids=frozenset({"demo"}),
        api_key="k",
        rbac_enforced=rbac,
    )


def _route(router, path: str, method: str):
    method = method.upper()
    for route in router.routes:
        if getattr(route, "path", None) == path and method in getattr(route, "methods", set()):
            return route.endpoint
    raise AssertionError(f"No {method} {path}")


def test_stations_delete_chemist_forbidden_admin_ok() -> None:
    from docking_pro.api import workspace_routes as wr

    chemist = _caller(Role.CHEMIST)
    admin = _caller(Role.ADMIN)
    router = wr.create_workspace_router()
    delete_fn = _route(router, "/stations/{station_id}", "DELETE")

    with patch.object(wr, "_auth", return_value=chemist), patch.object(
        wr, "validate_station_id", side_effect=lambda s: s
    ), patch.object(wr, "station_exists", return_value=True), patch.object(
        wr, "assert_station_access"
    ), patch.object(wr, "delete_station") as delete_mock:
        with pytest.raises(HTTPException) as exc:
            delete_fn(station_id="demo", x_api_key="k")
        assert exc.value.status_code == 403
        delete_mock.assert_not_called()

    with patch.object(wr, "_auth", return_value=admin), patch.object(
        wr, "validate_station_id", side_effect=lambda s: s
    ), patch.object(wr, "station_exists", return_value=True), patch.object(
        wr, "assert_station_access"
    ), patch.object(wr, "delete_station") as delete_mock:
        out = delete_fn(station_id="demo", x_api_key="k")
        assert out["deleted"] == "demo"
        delete_mock.assert_called_once_with("demo")


def test_stations_create_chemist_forbidden_when_rbac() -> None:
    from docking_pro.api import workspace_routes as wr

    chemist = _caller(Role.CHEMIST)
    body = MagicMock()
    body.name = "New"
    body.description = ""
    router = wr.create_workspace_router()
    create_fn = _route(router, "/stations", "POST")

    with patch.object(wr, "_auth", return_value=chemist), patch.object(
        wr, "create_station"
    ) as create_mock:
        with pytest.raises(HTTPException) as exc:
            create_fn(body=body, x_api_key="k")
        assert exc.value.status_code == 403
        create_mock.assert_not_called()

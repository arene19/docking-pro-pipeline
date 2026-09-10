"""SCIM 2.0 Users API — TestClient against tmp team DB (no live IdP)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from docking_pro.db.workspace_db import (
    get_user,
    init_team_db,
    list_user_api_keys,
    mint_user_api_key,
    query_audit_events,
    upsert_user,
)
from docking_pro.paths import get_project_root


SCIM_TOKEN = "test-scim-bearer-token"


@pytest.fixture
def scim_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "api-secret-for-startup")
    monkeypatch.setenv("DOCKING_PRO_SCIM_TOKEN", SCIM_TOKEN)
    monkeypatch.delenv("DOCKING_PRO_SCIM_PATH_PREFIX", raising=False)
    monkeypatch.delenv("DOCKING_PRO_SCIM_DEFAULT_ROLE", raising=False)
    monkeypatch.delenv("DOCKING_PRO_SSO_BOOTSTRAP_ADMINS", raising=False)
    get_project_root.cache_clear()
    init_team_db()
    yield tmp_path
    get_project_root.cache_clear()


@pytest.fixture
def client(scim_env):
    from docking_pro.api import server

    return TestClient(server.create_app())


def _auth(**extra) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {SCIM_TOKEN}"}
    headers.update(extra)
    return headers


def test_scim_not_mounted_without_token(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "api-secret-for-startup")
    monkeypatch.delenv("DOCKING_PRO_SCIM_TOKEN", raising=False)
    get_project_root.cache_clear()
    from docking_pro.api import server

    c = TestClient(server.create_app())
    assert c.get("/scim/v2/ServiceProviderConfig").status_code == 404
    get_project_root.cache_clear()


def test_scim_not_mounted_without_feature(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "api-secret-for-startup")
    monkeypatch.setenv("DOCKING_PRO_SCIM_TOKEN", SCIM_TOKEN)
    get_project_root.cache_clear()
    from docking_pro.api import server

    c = TestClient(server.create_app())
    assert c.get("/scim/v2/ServiceProviderConfig", headers=_auth()).status_code == 404
    get_project_root.cache_clear()


def test_bearer_required(client):
    assert client.get("/scim/v2/ServiceProviderConfig").status_code == 401
    assert client.get("/scim/v2/Users", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_service_provider_config(client):
    r = client.get("/scim/v2/ServiceProviderConfig", headers=_auth())
    assert r.status_code == 200
    body = r.json()
    assert body["patch"]["supported"] is True
    assert body["bulk"]["supported"] is False


def test_create_get_list_user(client, scim_env):
    payload = {
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
        "userName": "alice@example.com",
        "name": {"formatted": "Alice Chemist"},
        "emails": [{"value": "alice@example.com", "primary": True}],
        "active": True,
    }
    created = client.post("/scim/v2/Users", headers=_auth(), json=payload)
    assert created.status_code == 201
    body = created.json()
    assert body["id"] == "alice@example.com"
    assert body["active"] is True
    assert body["displayName"] == "Alice Chemist"
    assert body["roles"][0]["value"] == "chemist"

    row = get_user("alice@example.com")
    assert row is not None
    assert row["role"] == "chemist"
    assert row["display_name"] == "Alice Chemist"

    got = client.get("/scim/v2/Users/alice@example.com", headers=_auth())
    assert got.status_code == 200
    assert got.json()["userName"] == "alice@example.com"

    listed = client.get("/scim/v2/Users", headers=_auth())
    assert listed.status_code == 200
    assert listed.json()["totalResults"] == 1

    filtered = client.get(
        '/scim/v2/Users',
        headers=_auth(),
        params={"filter": 'userName eq "alice@example.com"'},
    )
    assert filtered.status_code == 200
    assert filtered.json()["totalResults"] == 1

    events = query_audit_events(event_type="scim_user_created")
    assert len(events) >= 1


def test_create_conflict(client):
    payload = {
        "userName": "bob@example.com",
        "emails": [{"value": "bob@example.com", "primary": True}],
        "active": True,
    }
    assert client.post("/scim/v2/Users", headers=_auth(), json=payload).status_code == 201
    assert client.post("/scim/v2/Users", headers=_auth(), json=payload).status_code == 409


def test_default_role_env(scim_env, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_SCIM_DEFAULT_ROLE", "manager")
    from docking_pro.api import server

    c = TestClient(server.create_app())
    r = c.post(
        "/scim/v2/Users",
        headers=_auth(),
        json={
            "userName": "mgr@example.com",
            "emails": [{"value": "mgr@example.com"}],
            "active": True,
        },
    )
    assert r.status_code == 201
    assert get_user("mgr@example.com")["role"] == "manager"


def test_roles_extension_and_no_auto_admin(client, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_SSO_BOOTSTRAP_ADMINS", "")
    r = client.post(
        "/scim/v2/Users",
        headers=_auth(),
        json={
            "userName": "wanna-admin@example.com",
            "emails": [{"value": "wanna-admin@example.com"}],
            "active": True,
            "roles": [{"value": "admin", "primary": True}],
        },
    )
    assert r.status_code == 201
    # Admin via roles is ignored → fallback default chemist
    assert get_user("wanna-admin@example.com")["role"] == "chemist"

    r2 = client.post(
        "/scim/v2/Users",
        headers=_auth(),
        json={
            "userName": "lead@example.com",
            "emails": [{"value": "lead@example.com"}],
            "active": True,
            "roles": [{"value": "manager"}],
        },
    )
    assert r2.status_code == 201
    assert get_user("lead@example.com")["role"] == "manager"


def test_bootstrap_admin_on_create(scim_env, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_SSO_BOOTSTRAP_ADMINS", "boss@example.com")
    from docking_pro.api import server

    c = TestClient(server.create_app())
    r = c.post(
        "/scim/v2/Users",
        headers=_auth(),
        json={
            "userName": "boss@example.com",
            "emails": [{"value": "boss@example.com"}],
            "active": True,
        },
    )
    assert r.status_code == 201
    assert get_user("boss@example.com")["role"] == "admin"


def test_patch_name_preserves_role(client):
    client.post(
        "/scim/v2/Users",
        headers=_auth(),
        json={
            "userName": "pat@example.com",
            "emails": [{"value": "pat@example.com"}],
            "active": True,
            "roles": [{"value": "manager"}],
        },
    )
    r = client.patch(
        "/scim/v2/Users/pat@example.com",
        headers=_auth(),
        json={
            "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
            "Operations": [
                {"op": "replace", "path": "name.formatted", "value": "Pat Manager"},
            ],
        },
    )
    assert r.status_code == 200
    assert r.json()["displayName"] == "Pat Manager"
    assert get_user("pat@example.com")["role"] == "manager"
    assert query_audit_events(event_type="scim_user_updated")


def test_deactivate_via_patch_and_delete_revokes_keys(client):
    client.post(
        "/scim/v2/Users",
        headers=_auth(),
        json={
            "userName": "gone@example.com",
            "emails": [{"value": "gone@example.com"}],
            "active": True,
        },
    )
    mint_user_api_key("gone@example.com", label="ci", created_by="admin@example.com")
    assert list_user_api_keys("gone@example.com")

    r = client.patch(
        "/scim/v2/Users/gone@example.com",
        headers=_auth(),
        json={
            "Operations": [{"op": "replace", "path": "active", "value": False}],
        },
    )
    assert r.status_code == 200
    assert r.json()["active"] is False
    assert get_user("gone@example.com")["role"] == "pending"
    assert list_user_api_keys("gone@example.com") == []
    assert query_audit_events(event_type="scim_user_deactivated")

    # Reactivate
    r2 = client.patch(
        "/scim/v2/Users/gone@example.com",
        headers=_auth(),
        json={"Operations": [{"op": "replace", "path": "active", "value": True}]},
    )
    assert r2.status_code == 200
    assert r2.json()["active"] is True
    assert get_user("gone@example.com")["role"] == "chemist"

    # Soft-delete
    mint_user_api_key("gone@example.com", label="again", created_by="admin@example.com")
    deleted = client.delete("/scim/v2/Users/gone@example.com", headers=_auth())
    assert deleted.status_code == 204
    assert get_user("gone@example.com") is not None  # row kept
    assert get_user("gone@example.com")["role"] == "pending"
    assert list_user_api_keys("gone@example.com") == []


def test_custom_path_prefix(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "api-secret-for-startup")
    monkeypatch.setenv("DOCKING_PRO_SCIM_TOKEN", SCIM_TOKEN)
    monkeypatch.setenv("DOCKING_PRO_SCIM_PATH_PREFIX", "/id/scim/v2")
    get_project_root.cache_clear()
    init_team_db()
    from docking_pro.api import server

    c = TestClient(server.create_app())
    assert c.get("/scim/v2/ServiceProviderConfig", headers=_auth()).status_code == 404
    assert c.get("/id/scim/v2/ServiceProviderConfig", headers=_auth()).status_code == 200
    get_project_root.cache_clear()


def test_scim_create_blocked_at_seat_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "api-secret-for-startup")
    monkeypatch.setenv("DOCKING_PRO_SCIM_TOKEN", SCIM_TOKEN)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SEATS", "1")
    monkeypatch.delenv("DOCKING_PRO_SCIM_PATH_PREFIX", raising=False)
    get_project_root.cache_clear()
    init_team_db()
    upsert_user(email="admin@example.com", role="admin", touch_login=True)
    from docking_pro.api import server

    client = TestClient(server.create_app())
    blocked = client.post(
        "/scim/v2/Users",
        headers=_auth(),
        json={
            "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
            "userName": "extra@example.com",
            "active": True,
            "name": {"formatted": "Extra"},
            "emails": [{"value": "extra@example.com", "primary": True}],
        },
    )
    assert blocked.status_code == 403
    assert "seat" in blocked.json()["detail"].lower()
    assert get_user("extra@example.com") is None
    get_project_root.cache_clear()


def test_helper_mapping_unit():
    from docking_pro.identity_gov.scim import (
        internal_user_to_scim,
        parse_scim_user_payload,
        resolve_provision_role,
        scim_base_path,
    )

    parsed = parse_scim_user_payload(
        {
            "userName": "X@Y.com",
            "name": {"formatted": "X Y"},
            "active": True,
        }
    )
    assert parsed["email"] == "x@y.com"
    assert parsed["display_name"] == "X Y"
    assert resolve_provision_role("x@y.com", {}) == "chemist"
    scim = internal_user_to_scim(
        {"email": "x@y.com", "role": "chemist", "display_name": "X Y", "created_at": "t"}
    )
    assert scim["active"] is True
    assert scim["meta"]["location"].endswith("/Users/x@y.com")
    assert scim_base_path() == "/scim/v2"

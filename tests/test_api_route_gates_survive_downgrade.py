"""Route gates must not loosen when Enterprise is downgraded or lapses.

#140 and #160 kept per-user identity enforced after a lapse or a downgrade:
``verify_and_resolve_api_caller`` still resolves a per-user key to a caller with
``rbac_enforced=True``. They changed ``auth.py`` only. A handful of route sites
still decide "is this caller restricted?" with ``api_rbac_active()``, which
follows the *tier*, so on a Pro install that was Enterprise, or one whose key no
longer verifies, they read a resolved chemist as unrestricted:

* ``POST /stations/import-zip`` (Admin only) restored a project zip for a chemist;
* ``POST /stations/{id}/archive/start-fresh`` (Manager/Admin) moved a station's
  results into an archive for a chemist;
* ``GET /stations/{id}/results/capabilities`` offered the import to that chemist;
* the compound registry recorded the host's run user, not the chemist, as the
  author of a triage decision.

One qualification on ``lapsed``: Academic has no station zip import, so the
restore itself is refused by the tier there (403 "requires Pro or Enterprise")
and ``import-zip`` leaks nothing in that state. Its ``lapsed`` cases pin only
that the gate answers with its own Admin-only message; the leak is the ``pro``
downgrade, where the restore is reached.

``licence`` below is the state of the install when the request arrives:
``enterprise`` is the licensed control (the gates already held), ``pro`` is the
downgrade, ``lapsed`` is a key that no longer verifies, which drops the tier to
Academic. The Academic / Pro-without-per-user-keys controls at the end must not
change: no keys, no enforced identity, no new restriction.
"""

from __future__ import annotations

import io
import zipfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from test_api_identity_survives_license_lapse import (
    REFUSED,
    SHARED_KEY,
    VALID,
    _downgrade_to_pro,
    _enterprise_pack,
)

LICENCES = ("enterprise", "pro", "lapsed")
STATION = "station-a"
IMPORT_ADMIN_ONLY = "Station zip import requires Admin role"
START_FRESH_MANAGER_UP = "Start Fresh requires Manager or Admin role"


@pytest.fixture(autouse=True)
def _no_baked_build_marker(monkeypatch):
    from docking_pro.licensing import license_manager

    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: ())


def _client() -> TestClient:
    # The workspace router alone, as tests/test_workspace_routes.py mounts it.
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


def _empty_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w"):
        pass
    return buf.getvalue()


def _install(monkeypatch, tmp_path, licence: str) -> dict[str, str]:
    """An install that minted per-user keys under Enterprise, now in ``licence``.

    Returns one API key per role. Users, grants and keys are written while the
    licence still verifies where it does, exactly as the lab would have.
    """
    chemist_key = _enterprise_pack(
        monkeypatch, tmp_path, expiry=REFUSED if licence == "lapsed" else VALID
    )
    keys = {"chemist": chemist_key}
    from docking_pro.db import workspace_db
    from docking_pro.workspace.manager import create_station

    assert create_station(STATION) == STATION
    for role in ("manager", "admin"):
        email = f"{role}@lab.example"
        workspace_db.upsert_user(email=email, role=role, display_name=role)
        workspace_db.grant_station_access(email, STATION, granted_by="admin@lab.example")
        keys[role] = workspace_db.mint_user_api_key(email, created_by="admin@lab.example")
    if licence == "pro":
        _downgrade_to_pro(monkeypatch)
    return keys


def _premise(licence: str) -> None:
    """Each licence is the state it claims, and identity is enforced in all three."""
    from docking_pro.api import auth

    assert auth.api_identity_enforced() is True
    assert auth.api_rbac_active() is (licence == "enterprise"), (
        "only the licensed Enterprise control has tier-driven RBAC on; the other two "
        "are the states api_rbac_active() cannot see"
    )


def _import_zip(client: TestClient, key: str):
    return client.post(
        "/stations/import-zip",
        headers={"X-API-Key": key},
        files={"file": ("backup.zip", _empty_zip(), "application/zip")},
    )


# ── POST /stations/import-zip ────────────────────────────────────────────────


@pytest.mark.parametrize("role", ["chemist", "manager"])
@pytest.mark.parametrize("licence", LICENCES)
def test_import_zip_is_admin_only_whatever_the_licence(monkeypatch, tmp_path, licence, role):
    keys = _install(monkeypatch, tmp_path, licence)
    _premise(licence)

    response = _import_zip(_client(), keys[role])

    assert response.status_code == 403, response.text
    assert response.json()["detail"] == IMPORT_ADMIN_ONLY


@pytest.mark.parametrize("licence", ["enterprise", "pro"])
def test_import_zip_still_reaches_the_restore_for_an_admin(monkeypatch, tmp_path, licence):
    """The control: the gate refuses non-admins, it does not refuse everyone.

    An empty archive is the cheapest upload that gets *past* the gate and is then
    refused by the restore itself (400), so a 400 here means the Admin was let in.
    """
    keys = _install(monkeypatch, tmp_path, licence)
    _premise(licence)

    response = _import_zip(_client(), keys["admin"])

    assert response.status_code == 400, response.text
    assert response.json()["detail"] == "Zip archive is empty."


@pytest.mark.parametrize("licence", ["enterprise", "pro"])
def test_capabilities_do_not_offer_the_import_to_a_chemist(monkeypatch, tmp_path, licence):
    """The UI reads this flag to show the button; it must agree with the route."""
    keys = _install(monkeypatch, tmp_path, licence)
    _premise(licence)
    client = _client()
    url = f"/stations/{STATION}/results/capabilities"

    chemist = client.get(url, headers={"X-API-Key": keys["chemist"]})
    admin = client.get(url, headers={"X-API-Key": keys["admin"]})

    assert chemist.status_code == admin.status_code == 200, (chemist.text, admin.text)
    assert chemist.json()["permissions"]["station_zip_import"] is False
    assert admin.json()["permissions"]["station_zip_import"] is True


# ── POST /stations/{id}/archive/start-fresh ──────────────────────────────────


@pytest.mark.parametrize("licence", LICENCES)
def test_start_fresh_refuses_a_chemist_whatever_the_licence(monkeypatch, tmp_path, licence):
    keys = _install(monkeypatch, tmp_path, licence)
    _premise(licence)

    response = _client().post(
        f"/stations/{STATION}/archive/start-fresh", headers={"X-API-Key": keys["chemist"]}
    )

    assert response.status_code == 403, response.text
    assert response.json()["detail"] == START_FRESH_MANAGER_UP


@pytest.mark.parametrize("role", ["manager", "admin"])
@pytest.mark.parametrize("licence", LICENCES)
def test_start_fresh_still_runs_for_manager_and_admin(monkeypatch, tmp_path, licence, role):
    keys = _install(monkeypatch, tmp_path, licence)
    _premise(licence)

    response = _client().post(
        f"/stations/{STATION}/archive/start-fresh", headers={"X-API-Key": keys[role]}
    )

    assert response.status_code == 200, response.text
    assert response.json()["station_id"] == STATION


# ── compound registry: who authored a triage decision ────────────────────────


@pytest.mark.parametrize("licence", LICENCES)
def test_registry_author_is_the_resolved_caller_whatever_the_licence(
    monkeypatch, tmp_path, licence
):
    from docking_pro.api.auth import verify_and_resolve_api_caller
    from docking_pro.api.compound_registry_routes import _actor
    from docking_pro.identity import resolve_run_user

    keys = _install(monkeypatch, tmp_path, licence)
    _premise(licence)
    caller = verify_and_resolve_api_caller(keys["chemist"])
    assert caller is not None and caller.rbac_enforced is True

    assert _actor(caller) == "chemist@lab.example"
    assert resolve_run_user() != "chemist@lab.example", "premise: the fallback is a different name"


# ── controls: no per-user keys, nothing enforced, nothing changes ────────────


def _keyless(monkeypatch, tmp_path, tier: str) -> TestClient:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_SSO_ENABLED", raising=False)
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", SHARED_KEY)
    from docking_pro.paths import clear_paths_cache
    from docking_pro.workspace.manager import create_station

    clear_paths_cache()
    assert create_station(STATION) == STATION
    from docking_pro.api import auth

    assert auth.api_identity_enforced() is False, "premise: this install enforces nothing"
    return _client()


@pytest.mark.parametrize("tier", ["academic", "pro"])
def test_a_keyless_install_still_starts_fresh_and_resolves_no_caller(monkeypatch, tmp_path, tier):
    """Academic and Pro without per-user keys: the shared key is the identity."""
    client = _keyless(monkeypatch, tmp_path, tier)
    from docking_pro.api.auth import verify_and_resolve_api_caller
    from docking_pro.api.compound_registry_routes import _actor
    from docking_pro.identity import resolve_run_user

    assert verify_and_resolve_api_caller(SHARED_KEY) is None
    assert _actor(None) == resolve_run_user()
    response = client.post(
        f"/stations/{STATION}/archive/start-fresh", headers={"X-API-Key": SHARED_KEY}
    )
    assert response.status_code == 200, response.text


def test_pro_without_keys_still_reaches_the_restore(monkeypatch, tmp_path):
    client = _keyless(monkeypatch, tmp_path, "pro")

    response = _import_zip(client, SHARED_KEY)

    assert response.status_code == 400, response.text
    assert response.json()["detail"] == "Zip archive is empty."


def test_academic_without_keys_is_still_refused_by_the_tier_not_by_a_role(monkeypatch, tmp_path):
    """Academic has no station zip import; that is a feature gate and says so."""
    client = _keyless(monkeypatch, tmp_path, "academic")

    response = _import_zip(client, SHARED_KEY)

    assert response.status_code == 403, response.text
    assert response.json()["detail"] != IMPORT_ADMIN_ONLY
    assert "Pro or Enterprise" in response.json()["detail"]

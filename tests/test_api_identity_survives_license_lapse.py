"""Licence expiry must not loosen access control (F2).

With a valid Enterprise licence and SSO on, the shared ``DOCKING_PRO_API_KEY``
is refused with 403 and callers must present a per-user key. One day after
expiry the tier fell to Academic, ``api_rbac_active()`` went False, and the
shared key started being accepted with ``caller = None`` — which every
``rbac_enforced`` gate reads as *unrestricted*. The per-user keys stopped
working at the same moment, so an expired licence made an Enterprise deployment
**less** restricted than a licensed one and locked its users out.

Paid features may lapse with the tier. Who may do what may not.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from license_test_keys import install_test_keypair

SHARED_KEY = "shared-env-key-for-automation"


@pytest.fixture(autouse=True)
def _no_baked_build_marker(monkeypatch):
    from docking_pro.licensing import license_manager

    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: ())


def _enterprise_pack(monkeypatch, tmp_path, *, expiry: str) -> str:
    """A customer Enterprise pack whose licence key expires on ``expiry``.

    The key grants the tier; ``DOCKING_PRO_TIER`` stays at its shipped default so
    an expired key does not block startup (P4-003). That is the configuration the
    install docs describe, and the one in which the API keeps serving after a
    lapse.
    """
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    monkeypatch.delenv("DOCKING_PRO_FORCE_DOWNGRADE", raising=False)
    monkeypatch.setenv("DOCKING_PRO_SSO_ENABLED", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", SHARED_KEY)
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()

    install_test_keypair(monkeypatch)
    from docking_pro.licensing.license_manager import generate_license_key
    from docking_pro.licensing.tier_manager import ProductTier

    key = generate_license_key(ProductTier.ENTERPRISE, expiry=expiry)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    # A customer box never holds the signing key — only the vendor mints.
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)

    from docking_pro.db import workspace_db

    workspace_db.upsert_user(email="chemist@lab.example", role="chemist", display_name="C")
    workspace_db.grant_station_access(
        "chemist@lab.example", "station-a", granted_by="admin@lab.example"
    )
    return workspace_db.mint_user_api_key("chemist@lab.example", created_by="admin@lab.example")


VALID = "2099-12-31"
EXPIRED = "2020-01-01"


@pytest.mark.parametrize("expiry", [VALID, EXPIRED])
def test_shared_env_key_is_refused_licensed_or_lapsed(monkeypatch, tmp_path, expiry) -> None:
    from docking_pro.api.auth import verify_and_resolve_api_caller

    _enterprise_pack(monkeypatch, tmp_path, expiry=expiry)

    with pytest.raises(HTTPException) as excinfo:
        verify_and_resolve_api_caller(SHARED_KEY)
    assert excinfo.value.status_code == 403


@pytest.mark.parametrize("expiry", [VALID, EXPIRED])
def test_per_user_key_keeps_working_licensed_or_lapsed(monkeypatch, tmp_path, expiry) -> None:
    from docking_pro.api.auth import verify_and_resolve_api_caller

    per_user_key = _enterprise_pack(monkeypatch, tmp_path, expiry=expiry)

    caller = verify_and_resolve_api_caller(per_user_key)
    assert caller is not None
    assert caller.email == "chemist@lab.example"
    assert caller.rbac_enforced is True
    assert caller.granted_station_ids == frozenset({"station-a"})


def test_expiry_still_withdraws_paid_features(monkeypatch, tmp_path) -> None:
    """The fix must not keep paid features alive — only access control."""
    from docking_pro.licensing.tier_manager import Feature, ProductTier, TierManager

    _enterprise_pack(monkeypatch, tmp_path, expiry=EXPIRED)

    tier = TierManager.resolve_tier()
    assert tier is ProductTier.ACADEMIC
    manager = TierManager(tier)
    assert not manager.is_feature_enabled(Feature.GNINA)
    assert not manager.is_feature_enabled(Feature.CLOUD_BATCH)
    assert not manager.is_feature_enabled(Feature.AUDIT_TRAIL)


def test_unresolved_caller_is_not_treated_as_unrestricted(monkeypatch, tmp_path) -> None:
    """``caller is None`` must stop meaning "no restrictions" under enforcement."""
    from docking_pro.api import auth

    _enterprise_pack(monkeypatch, tmp_path, expiry=EXPIRED)
    assert auth.api_rbac_active() is False
    assert auth.api_identity_enforced() is True

    for call in (
        lambda: auth.assert_station_access(None, "station-zzz"),
        lambda: auth.assert_api_caller_can_run(None),
        lambda: auth.assert_api_caller_can_export(None),
        lambda: auth.visible_station_ids(None, ["station-a", "station-zzz"]),
        lambda: auth.assert_job_readable(None, {"station_id": "station-zzz"}, api_key=SHARED_KEY),
    ):
        with pytest.raises(HTTPException) as excinfo:
            call()
        assert excinfo.value.status_code == 403


def test_lapse_does_not_block_startup_for_want_of_a_shared_key(monkeypatch, tmp_path) -> None:
    """An install that authenticates per user has no shared key to be missing."""
    from docking_pro.api.auth import startup_api_security_error

    _enterprise_pack(monkeypatch, tmp_path, expiry=EXPIRED)
    monkeypatch.delenv("DOCKING_PRO_API_KEY", raising=False)

    assert startup_api_security_error() is None


def test_pro_install_without_sso_is_unchanged(monkeypatch, tmp_path) -> None:
    """Pro / SSO-off keeps the shared key and the key-scoped job semantics."""
    from docking_pro.api import auth

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.delenv("DOCKING_PRO_SSO_ENABLED", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_API_KEY", SHARED_KEY)
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()

    assert auth.api_identity_enforced() is False
    assert auth.verify_and_resolve_api_caller(SHARED_KEY) is None
    auth.assert_api_caller_can_run(None)
    auth.assert_station_access(None, "station-zzz")
    assert auth.visible_station_ids(None, ["station-a"]) == ["station-a"]


def test_unlicensed_install_is_not_locked_out_of_its_own_shared_key(monkeypatch, tmp_path) -> None:
    """SSO opted in but no licence ever installed: the flag alone must not enforce.

    Such an install cannot mint per-user keys, so treating the opt-in as identity
    enforcement would lock the admin out of their own API.
    """
    from docking_pro.api import auth

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_SSO_ENABLED", "1")
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_API_KEY", SHARED_KEY)
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()

    assert auth.api_identity_enforced() is False
    assert auth.verify_and_resolve_api_caller(SHARED_KEY) is None

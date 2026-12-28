"""Licence expiry must not loosen access control (F2).

With a valid Enterprise licence and SSO on, the shared ``DOCKING_PRO_API_KEY``
is refused with 403 and callers must present a per-user key. One day after
expiry the tier fell to Academic, ``api_rbac_active()`` went False, and the
shared key started being accepted with ``caller = None`` — which every
``rbac_enforced`` gate reads as *unrestricted*. The per-user keys stopped
working at the same moment, so an expired licence made an Enterprise deployment
**less** restricted than a licensed one and locked its users out.

Paid features may lapse with the tier. Who may do what may not.

Since tier hardening (2026-12-28, perpetual licence with paid updates) a past
date no longer drops the tier at all: an out-of-maintenance key keeps
Enterprise. The tier now lapses only when the installed key stops verifying —
an edited key, a foreign-signed key, or one of the old HMAC keys that are no
longer accepted anywhere. ``REFUSED`` below is that case, and it is the one the
access-control assertions now exercise; ``EXPIRED`` checks that a past date
changes nothing.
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

    key = generate_license_key(ProductTier.ENTERPRISE, expiry=VALID if expiry == REFUSED else expiry)
    if expiry == REFUSED:
        # The key was signed by a pair this install does not trust any more:
        # it is installed, and it does not verify.
        install_test_keypair(monkeypatch)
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
REFUSED = "refused"


@pytest.mark.parametrize("expiry", [VALID, EXPIRED, REFUSED])
def test_shared_env_key_is_refused_licensed_or_lapsed(monkeypatch, tmp_path, expiry) -> None:
    from docking_pro.api.auth import verify_and_resolve_api_caller

    _enterprise_pack(monkeypatch, tmp_path, expiry=expiry)

    with pytest.raises(HTTPException) as excinfo:
        verify_and_resolve_api_caller(SHARED_KEY)
    assert excinfo.value.status_code == 403


@pytest.mark.parametrize("expiry", [VALID, EXPIRED, REFUSED])
def test_per_user_key_keeps_working_licensed_or_lapsed(monkeypatch, tmp_path, expiry) -> None:
    from docking_pro.api.auth import verify_and_resolve_api_caller

    per_user_key = _enterprise_pack(monkeypatch, tmp_path, expiry=expiry)

    caller = verify_and_resolve_api_caller(per_user_key)
    assert caller is not None
    assert caller.email == "chemist@lab.example"
    assert caller.rbac_enforced is True
    assert caller.granted_station_ids == frozenset({"station-a"})


def test_expiry_no_longer_withdraws_paid_features(monkeypatch, tmp_path) -> None:
    """INVERTED 2026-12-28, deliberately. This was
    ``test_expiry_still_withdraws_paid_features`` and asserted that one day past
    the key's date the tier fell to Academic and GNINA, cloud batch and the audit
    trail went away.

    The owner chose a perpetual licence with paid annual updates: a valid
    signature grants its tier for ever, and the key's date is the end of the
    maintenance window — whether *new versions* may be installed — not a kill
    switch. Under that model the old assertion is the bug. The window is now
    enforced in the update path only (``docking_pro.updates.maintenance``).
    What still withdraws paid features is a key that does not verify, checked
    in ``test_unverifiable_key_still_withdraws_paid_features`` below.
    """
    from docking_pro.licensing.tier_manager import Feature, ProductTier, TierManager

    _enterprise_pack(monkeypatch, tmp_path, expiry=EXPIRED)

    tier = TierManager.resolve_tier()
    assert tier is ProductTier.ENTERPRISE
    manager = TierManager(tier)
    assert manager.is_feature_enabled(Feature.GNINA)
    assert manager.is_feature_enabled(Feature.CLOUD_BATCH)
    assert manager.is_feature_enabled(Feature.AUDIT_TRAIL)


def test_unverifiable_key_still_withdraws_paid_features(monkeypatch, tmp_path) -> None:
    """The half of the old assertion that is still true: no verified key, no paid tier."""
    from docking_pro.licensing.tier_manager import Feature, ProductTier, TierManager

    _enterprise_pack(monkeypatch, tmp_path, expiry=REFUSED)

    tier = TierManager.resolve_tier()
    assert tier is ProductTier.ACADEMIC
    manager = TierManager(tier)
    assert not manager.is_feature_enabled(Feature.GNINA)
    assert not manager.is_feature_enabled(Feature.CLOUD_BATCH)
    assert not manager.is_feature_enabled(Feature.AUDIT_TRAIL)


def test_unresolved_caller_is_not_treated_as_unrestricted(monkeypatch, tmp_path) -> None:
    """``caller is None`` must stop meaning "no restrictions" under enforcement."""
    from docking_pro.api import auth

    _enterprise_pack(monkeypatch, tmp_path, expiry=REFUSED)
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

    _enterprise_pack(monkeypatch, tmp_path, expiry=REFUSED)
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


@pytest.mark.parametrize("expiry", [EXPIRED, REFUSED])
def test_identity_stays_enforced_through_either_route(monkeypatch, tmp_path, expiry) -> None:
    """#140's protection under perpetual licensing, raised by the trust-tests chat.

    ``license_lapsed()`` is still "a key is installed and does not verify", so a
    past date no longer makes it True. That does not switch enforcement off: an
    out-of-maintenance key keeps Enterprise, so ``api_rbac_active()`` stays True
    and enforcement never needs the lapse branch. A key that stops verifying
    drops the tier and takes the lapse branch instead. Either way, enforced.
    """
    from docking_pro.api import auth
    from docking_pro.licensing.license_manager import license_lapsed

    _enterprise_pack(monkeypatch, tmp_path, expiry=expiry)
    if expiry == EXPIRED:
        assert license_lapsed() is False
        assert auth.api_rbac_active() is True
    else:
        assert license_lapsed() is True
        assert auth.api_rbac_active() is False
    assert auth.api_identity_enforced() is True


def test_an_out_of_date_pro_key_enforces_exactly_what_a_current_one_does(monkeypatch, tmp_path) -> None:
    """Raised by the trust-tests chat. Pro has no SSO/RBAC (``sso_active`` needs
    Enterprise), so ``api_identity_enforced()`` falls to ``license_lapsed()``.

    Before perpetual licensing an out-of-date Pro key dropped to Academic, the
    lapse branch fired, and the install enforced identity *more* than a current
    Pro key does. After it, the out-of-date key keeps Pro and enforces exactly
    what a current Pro key enforces. #140's rule is that expiry must not loosen
    access relative to the licensed state; equality is that rule, met.
    """
    from docking_pro.api import auth
    from docking_pro.licensing.license_manager import generate_license_key
    from docking_pro.licensing.tier_manager import ProductTier, TierManager

    _enterprise_pack(monkeypatch, tmp_path, expiry=VALID)
    results = {}
    for expiry in (VALID, EXPIRED):
        install_test_keypair(monkeypatch)
        monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", generate_license_key(ProductTier.PRO, expiry=expiry))
        monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
        assert TierManager.resolve_tier() is ProductTier.PRO
        results[expiry] = (auth.api_rbac_active(), auth.api_identity_enforced())
    assert results[EXPIRED] == results[VALID]


# ── F2 by downgrade rather than by expiry ────────────────────────────────────
#
# The docstring of ``api_identity_enforced`` describes the expiry inversion and
# requires a *lapse* so that an install which never held a licence keeps its
# shared key. A downgraded install did hold one, and did mint per-user keys, so
# that reasoning does not reach it — and ``license_lapsed()`` cannot tell the
# two apart, because the Pro key verifies.


def _downgrade_to_pro(monkeypatch, *, expiry: str = VALID) -> None:
    """Replace the Enterprise key with a current Pro one, as a renewal would."""
    install_test_keypair(monkeypatch)
    from docking_pro.licensing.license_manager import generate_license_key
    from docking_pro.licensing.tier_manager import ProductTier

    monkeypatch.setenv(
        "DOCKING_PRO_LICENSE_KEY", generate_license_key(ProductTier.PRO, expiry=expiry)
    )
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)


def test_a_downgrade_from_enterprise_keeps_identity_enforced(monkeypatch, tmp_path):
    """The gap: Enterprise -> Pro reaches the inversion #140 closed through expiry.

    The install was Enterprise, minted per-user keys, and still has the admin's
    own ``DOCKING_PRO_SSO_ENABLED`` opt-in set. Its licence is now a *current*
    Pro key, so nothing has lapsed: ``api_rbac_active()`` is False because it
    follows the tier, and ``license_lapsed()`` is False because the key
    verifies. Identity enforcement therefore switched off while the per-user
    keys it was protecting still exist.
    """
    from docking_pro.api.auth import api_identity_enforced, api_rbac_active
    from docking_pro.licensing.license_manager import license_lapsed

    _enterprise_pack(monkeypatch, tmp_path, expiry=VALID)
    _downgrade_to_pro(monkeypatch)

    # The premise, so a later change to any of these shows up here as a premise
    # failure rather than as a silent pass.
    assert api_rbac_active() is False, "Pro is not Enterprise, so tier-driven RBAC is off"
    assert license_lapsed() is False, "a current Pro key has not lapsed"

    assert api_identity_enforced() is True


def test_a_downgrade_does_not_start_accepting_the_shared_key(monkeypatch, tmp_path):
    """The consequence: the shared key must not become a valid caller.

    ``resolve_api_caller`` returning ``None`` is what every ``caller is None``
    gate reads as unrestricted, so this is the inversion itself rather than a
    proxy for it.
    """
    from docking_pro.api.auth import verify_and_resolve_api_caller

    _enterprise_pack(monkeypatch, tmp_path, expiry=VALID)
    _downgrade_to_pro(monkeypatch)

    with pytest.raises(HTTPException) as refused:
        verify_and_resolve_api_caller(SHARED_KEY)
    assert refused.value.status_code == 403


def test_a_downgrade_does_not_lock_out_the_per_user_keys(monkeypatch, tmp_path):
    """The other half: the keys the lab already issued keep working.

    An install that loses Enterprise features should not also lose the ability
    to say who its users are; the two failures in F2 were a pair and so are
    these.
    """
    from docking_pro.api.auth import verify_and_resolve_api_caller

    user_key = _enterprise_pack(monkeypatch, tmp_path, expiry=VALID)
    _downgrade_to_pro(monkeypatch)

    caller = verify_and_resolve_api_caller(user_key)
    assert caller is not None
    assert caller.email == "chemist@lab.example"
    assert caller.rbac_enforced is True


def test_an_install_that_never_held_a_licence_still_keeps_its_shared_key(monkeypatch, tmp_path):
    """The property the lapse requirement was protecting, kept intact.

    No per-user key was ever minted here, so there is no identity to enforce and
    the shared key is all the install has. This is the case the docstring's
    lines about never having held a licence exist for, and the discriminator
    must not break it.
    """
    from docking_pro.api.auth import api_identity_enforced

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_SSO_ENABLED", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", SHARED_KEY)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()

    assert api_identity_enforced() is False


# ── the discriminator itself ─────────────────────────────────────────────────


def _bare_install(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()


def test_the_check_does_not_create_a_workspace_database(monkeypatch, tmp_path):
    """A read on the authentication path must leave nothing behind.

    Every install that never had Enterprise would otherwise grow a ``_team.db``
    the first time anything touched the API, which is both a surprise on disk
    and a false signal to anyone later asking whether this was a team install.
    """
    from docking_pro.db.workspace_db import has_live_user_api_keys, team_db_path

    _bare_install(monkeypatch, tmp_path)
    assert has_live_user_api_keys() is False
    assert not team_db_path().exists(), "the check created a database"


def test_a_revoked_key_does_not_keep_enforcement_alive(monkeypatch, tmp_path):
    """Revoked keys are not keys: a lab that revoked them all may go back.

    Otherwise an install could never leave enforcement, which would turn a
    security property into a trap.
    """
    from docking_pro.db import workspace_db

    _bare_install(monkeypatch, tmp_path)
    workspace_db.upsert_user(email="c@lab.example", role="chemist", display_name="C")
    key = workspace_db.mint_user_api_key("c@lab.example", created_by="a@lab.example")
    assert workspace_db.has_live_user_api_keys() is True

    workspace_db.revoke_user_api_key(workspace_db.hash_user_api_key(key))
    assert workspace_db.has_live_user_api_keys() is False


def test_an_expired_key_does_not_keep_enforcement_alive(monkeypatch, tmp_path):
    """"Live" means what lookup_user_api_key means by it, expiry included."""
    from docking_pro.db import workspace_db

    _bare_install(monkeypatch, tmp_path)
    workspace_db.upsert_user(email="c@lab.example", role="chemist", display_name="C")
    key = workspace_db.mint_user_api_key(
        "c@lab.example", created_by="a@lab.example", expires_days=30
    )
    assert workspace_db.has_live_user_api_keys() is True
    assert workspace_db.lookup_user_api_key(key) is not None

    with workspace_db._connect() as conn:
        conn.execute("UPDATE user_api_keys SET expires_at = ?", ("2020-01-01T00:00:00+00:00",))
        conn.commit()

    assert workspace_db.lookup_user_api_key(key) is None, "premise: the key no longer resolves"
    assert workspace_db.has_live_user_api_keys() is False


def test_an_unreadable_workspace_keeps_enforcement_on(monkeypatch, tmp_path):
    """Fails closed, like the build marker: a broken database cannot open access.

    The file exists, so the absent-database shortcut does not apply, and it is
    not a database, so opening it raises. Returning False there would switch
    access control off for exactly the install that cannot be inspected.
    """
    import sqlite3

    from docking_pro.db import workspace_db

    _bare_install(monkeypatch, tmp_path)
    path = workspace_db.team_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"this is not a database")

    with pytest.raises(sqlite3.Error):  # premise: it really is unreadable
        with workspace_db._connect() as conn:
            conn.execute("SELECT * FROM user_api_keys").fetchall()

    assert workspace_db.has_live_user_api_keys() is True


def test_a_workspace_without_the_key_table_is_not_a_team_install(monkeypatch, tmp_path):
    """An older or partial workspace with no ``user_api_keys`` table minted none."""
    from docking_pro.db import workspace_db

    _bare_install(monkeypatch, tmp_path)
    path = workspace_db.team_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    import sqlite3 as _sq

    with _sq.connect(path) as conn:
        conn.execute("CREATE TABLE runs (run_id TEXT)")
        conn.commit()

    assert workspace_db.has_live_user_api_keys() is False

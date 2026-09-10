"""Tests for the pure RBAC module (Permission/Role/RBACManager).

No Streamlit and no network/database dependency — see docking_pro.ui.auth
and tests/test_workspace_manager.py for the Streamlit-glue and
users-table-backed coverage respectively.
"""

from __future__ import annotations

import pytest

from docking_pro.licensing.rbac import (
    Permission,
    RBACManager,
    Role,
    UserIdentity,
    can_access_station,
    display_name,
    filter_accessible_stations,
    has_permission,
    parse_bootstrap_admin_emails,
    permissions_for,
    resolve_login_role,
)

ALL_ROLES = list(Role)
ALL_PERMISSIONS = list(Permission)


def test_pending_role_has_zero_permissions() -> None:
    assert permissions_for(Role.PENDING) == frozenset()
    for permission in ALL_PERMISSIONS:
        assert has_permission(Role.PENDING, permission) is False


def test_admin_has_every_permission() -> None:
    assert permissions_for(Role.ADMIN) == frozenset(Permission)
    for permission in ALL_PERMISSIONS:
        assert has_permission(Role.ADMIN, permission) is True


def test_role_permission_mapping_is_total_and_exhaustive() -> None:
    """Every Role must have an explicit (possibly empty) entry — the mapping
    must never fall back to a default via .get()."""
    from docking_pro.licensing.rbac import _ROLE_PERMISSIONS

    assert set(_ROLE_PERMISSIONS.keys()) == set(Role)
    for role in Role:
        assert isinstance(_ROLE_PERMISSIONS[role], frozenset)


@pytest.mark.parametrize(
    "role,permission,expected",
    [
        (Role.CHEMIST, Permission.RUN_JOBS, True),
        (Role.CHEMIST, Permission.VIEW_REPORTS, True),
        (Role.CHEMIST, Permission.EXPORT_DATA, True),
        (Role.CHEMIST, Permission.MANAGE_USERS, False),
        (Role.CHEMIST, Permission.DELETE_STATIONS, False),
        (Role.CHEMIST, Permission.MANAGE_AWS_CREDENTIALS, False),
        (Role.CHEMIST, Permission.MANAGE_CLOUD_BATCH, False),
        (Role.CHEMIST, Permission.VIEW_AUDIT_TRAIL, False),
        (Role.MANAGER, Permission.RUN_JOBS, True),
        (Role.MANAGER, Permission.MANAGE_CLOUD_BATCH, True),
        (Role.MANAGER, Permission.MANAGE_AWS_CREDENTIALS, True),
        (Role.MANAGER, Permission.VIEW_AUDIT_TRAIL, True),
        (Role.MANAGER, Permission.MANAGE_USERS, False),
        (Role.MANAGER, Permission.DELETE_STATIONS, False),
        (Role.ADMIN, Permission.MANAGE_USERS, True),
        (Role.ADMIN, Permission.DELETE_STATIONS, True),
        (Role.PENDING, Permission.RUN_JOBS, False),
        (Role.PENDING, Permission.VIEW_REPORTS, False),
    ],
)
def test_has_permission_matrix(role: Role, permission: Permission, expected: bool) -> None:
    assert has_permission(role, permission) is expected
    assert RBACManager(role).has_permission(permission) is expected


def test_has_permission_covers_every_role_permission_combination() -> None:
    """Exhaustive sweep: every (role, permission) pair must resolve without
    raising, and PENDING must be False for all of them."""
    for role in ALL_ROLES:
        for permission in ALL_PERMISSIONS:
            result = has_permission(role, permission)
            assert isinstance(result, bool)
            if role is Role.PENDING:
                assert result is False


def test_rbac_manager_mirrors_tier_manager_shape() -> None:
    manager = RBACManager(Role.CHEMIST)
    assert manager.role == Role.CHEMIST
    assert manager.has_permission(Permission.RUN_JOBS) is True
    assert manager.has_permission(Permission.MANAGE_USERS) is False


def test_rbac_manager_require_permission_raises_with_context() -> None:
    manager = RBACManager(Role.CHEMIST)
    with pytest.raises(PermissionError, match="manage_users"):
        manager.require_permission(Permission.MANAGE_USERS, "User management")


def test_rbac_manager_require_permission_passes_silently_when_permitted() -> None:
    RBACManager(Role.ADMIN).require_permission(Permission.MANAGE_USERS, "User management")


def test_display_name_covers_all_roles() -> None:
    for role in Role:
        label = display_name(role)
        assert isinstance(label, str)
        assert label


def test_user_identity_delegates_to_role_permissions() -> None:
    identity = UserIdentity(email="chemist@example.com", role=Role.CHEMIST)
    assert identity.has_permission(Permission.RUN_JOBS) is True
    assert identity.has_permission(Permission.MANAGE_USERS) is False

    pending = UserIdentity(email="new@example.com", role=Role.PENDING)
    for permission in ALL_PERMISSIONS:
        assert pending.has_permission(permission) is False


# ── Bootstrap-admin login logic ──────────────────────────────────────────────


def test_parse_bootstrap_admin_emails_normalizes() -> None:
    assert parse_bootstrap_admin_emails(None) == frozenset()
    assert parse_bootstrap_admin_emails("") == frozenset()
    assert parse_bootstrap_admin_emails("  ") == frozenset()
    assert parse_bootstrap_admin_emails("Admin@Example.com, ops@example.com ,") == frozenset(
        {"admin@example.com", "ops@example.com"}
    )


def test_first_login_from_bootstrap_email_is_admin() -> None:
    bootstrap = parse_bootstrap_admin_emails("admin@example.com")
    role = resolve_login_role("Admin@Example.com", existing_role=None, bootstrap_admin_emails=bootstrap)
    assert role == Role.ADMIN


def test_first_login_from_non_bootstrap_email_is_pending() -> None:
    bootstrap = parse_bootstrap_admin_emails("admin@example.com")
    role = resolve_login_role("someone-else@example.com", existing_role=None, bootstrap_admin_emails=bootstrap)
    assert role == Role.PENDING


def test_first_login_never_defaults_to_chemist_or_manager() -> None:
    """Decision #2 — a non-bootstrap first login must be Role.PENDING and
    nothing else (not CHEMIST, not any default capability)."""
    bootstrap = parse_bootstrap_admin_emails("admin@example.com")
    role = resolve_login_role("rando@example.com", existing_role=None, bootstrap_admin_emails=bootstrap)
    assert role is Role.PENDING
    assert role is not Role.CHEMIST
    assert role is not Role.MANAGER
    assert role is not Role.ADMIN


def test_second_login_persists_role_regardless_of_bootstrap_list() -> None:
    """A returning user's persisted role wins even if their email is now (or
    still) in the bootstrap-admin list — bootstrap logic only ever applies to
    a brand-new user's very first login."""
    bootstrap = parse_bootstrap_admin_emails("admin@example.com")

    role = resolve_login_role("admin@example.com", existing_role=Role.CHEMIST, bootstrap_admin_emails=bootstrap)
    assert role == Role.CHEMIST

    role = resolve_login_role("someone-else@example.com", existing_role=Role.PENDING, bootstrap_admin_emails=bootstrap)
    assert role == Role.PENDING

    role = resolve_login_role("someone-else@example.com", existing_role=Role.MANAGER, bootstrap_admin_emails=bootstrap)
    assert role == Role.MANAGER


def test_resolve_login_role_handles_empty_email_safely() -> None:
    bootstrap = parse_bootstrap_admin_emails("admin@example.com")
    assert resolve_login_role("", existing_role=None, bootstrap_admin_emails=bootstrap) == Role.PENDING
    assert resolve_login_role("   ", existing_role=None, bootstrap_admin_emails=bootstrap) == Role.PENDING


# ── Per-station access control (Task 1) ──────────────────────────────────────


def test_admin_can_access_any_station_with_no_grants() -> None:
    assert can_access_station(Role.ADMIN, "StationA", []) is True
    assert can_access_station(Role.ADMIN, "StationB", ["StationC"]) is True


def test_chemist_without_grant_sees_nothing() -> None:
    assert can_access_station(Role.CHEMIST, "StationA", []) is False
    assert can_access_station(Role.CHEMIST, "StationA", ["StationB"]) is False


def test_chemist_with_grant_sees_only_that_station() -> None:
    assert can_access_station(Role.CHEMIST, "StationA", ["StationA"]) is True
    assert can_access_station(Role.CHEMIST, "StationB", ["StationA"]) is False
    assert can_access_station(Role.CHEMIST, "StationA", ["StationA", "StationB"]) is True


def test_manager_is_also_restrictable_like_chemist() -> None:
    """Design decision: Manager is restrictable (not blanket-access like
    Admin) — only Admin is exempt from station grants."""
    assert can_access_station(Role.MANAGER, "StationA", []) is False
    assert can_access_station(Role.MANAGER, "StationA", ["StationA"]) is True
    assert can_access_station(Role.MANAGER, "StationB", ["StationA"]) is False


def test_pending_follows_the_same_restrictable_path() -> None:
    assert can_access_station(Role.PENDING, "StationA", []) is False
    assert can_access_station(Role.PENDING, "StationA", ["StationA"]) is True


def test_filter_accessible_stations_admin_sees_everything() -> None:
    all_ids = ["StationA", "StationB", "StationC"]
    assert filter_accessible_stations(Role.ADMIN, all_ids, []) == all_ids


def test_filter_accessible_stations_chemist_without_grant_is_empty() -> None:
    all_ids = ["StationA", "StationB", "StationC"]
    assert filter_accessible_stations(Role.CHEMIST, all_ids, []) == []


def test_filter_accessible_stations_chemist_with_grants_is_scoped_and_ordered() -> None:
    all_ids = ["StationA", "StationB", "StationC"]
    granted = ["StationC", "StationA"]
    assert filter_accessible_stations(Role.CHEMIST, all_ids, granted) == ["StationA", "StationC"]


def test_filter_accessible_stations_ignores_grants_for_stations_not_in_the_list() -> None:
    """A stale grant for a since-deleted station must not show up."""
    all_ids = ["StationA"]
    granted = ["StationA", "StationDeleted"]
    assert filter_accessible_stations(Role.CHEMIST, all_ids, granted) == ["StationA"]

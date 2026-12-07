"""Centralized role-based access control — single source of truth for permission
gating, mirroring the ``tier_manager.py`` pattern (``Feature`` enum +
``TierManager`` + a lookup table) so tier gating and role gating stay
architecturally consistent.

Tier (``docking_pro.licensing.tier_manager``) answers "what can this
*installation* do" (Academic / Pro / Enterprise). RBAC answers "what can this
*user* do" within an Enterprise installation that has SSO turned on. The two
are orthogonal: a feature gate can require a tier, a permission, or both (see
``ui/components/user_management.py`` for an example that requires both
``Feature.TEAM_WORKSPACE`` and ``Permission.MANAGE_USERS``).

This module has zero dependency on Streamlit — it must stay importable and
testable without a Streamlit runtime, exactly like ``tier_manager.py``. All
``st.*`` glue (reading ``st.user``, rendering role badges, the "pending
approval" screen) lives in ``docking_pro.ui.auth`` and calls into this module.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum


class Permission(str, Enum):
    """A capability, not a role. Adding a new gated action later is adding one
    enum value here plus one entry per role in ``_ROLE_PERMISSIONS`` — never a
    trawl through UI call sites for string comparisons."""

    RUN_JOBS = "run_jobs"
    VIEW_REPORTS = "view_reports"
    EXPORT_DATA = "export_data"
    VIEW_AUDIT_TRAIL = "view_audit_trail"
    MANAGE_CLOUD_BATCH = "manage_cloud_batch"
    MANAGE_AWS_CREDENTIALS = "manage_aws_credentials"
    DELETE_STATIONS = "delete_stations"
    MANAGE_USERS = "manage_users"


class Role(str, Enum):
    """The four roles the product recognizes today. ``PENDING`` is a
    first-class role (not ``None``/a null state) so the permission table below
    stays total and exhaustive — every role, including ``PENDING``, has an
    explicit (possibly empty) entry."""

    ADMIN = "admin"
    MANAGER = "manager"
    CHEMIST = "chemist"
    PENDING = "pending"


# Simple, total lookup table — exactly mirrors tier_manager.py's
# _PRO_FEATURES / _ENTERPRISE_FEATURES pattern. Adding a 5th role later is one
# new dict entry; adding a new Permission is one entry per existing role.
_ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.MANAGER: frozenset(
        {
            Permission.RUN_JOBS,
            Permission.VIEW_REPORTS,
            Permission.EXPORT_DATA,
            Permission.VIEW_AUDIT_TRAIL,
            Permission.MANAGE_CLOUD_BATCH,
            Permission.MANAGE_AWS_CREDENTIALS,
        }
    ),
    Role.CHEMIST: frozenset(
        {
            Permission.RUN_JOBS,
            Permission.VIEW_REPORTS,
            Permission.EXPORT_DATA,
        }
    ),
    Role.PENDING: frozenset(),
}

_DISPLAY_NAMES: dict[Role, str] = {
    Role.ADMIN: "Admin",
    Role.MANAGER: "Manager",
    Role.CHEMIST: "Chemist",
    Role.PENDING: "Pending approval",
}


class RBACManager:
    """Resolve and enforce permissions for a bound role — mirrors
    ``TierManager``'s constructor-binds-the-tier, ``is_feature_enabled()``
    pattern exactly, but for roles and permissions."""

    def __init__(self, role: Role) -> None:
        self._role = role

    @property
    def role(self) -> Role:
        return self._role

    def has_permission(self, permission: Permission) -> bool:
        return permission in _ROLE_PERMISSIONS[self._role]

    def require_permission(self, permission: Permission, action: str) -> None:
        if not self.has_permission(permission):
            raise PermissionError(
                f"{action} requires the '{permission.value}' permission "
                f"(current role: {self._role.value})"
            )

    def display_name(self) -> str:
        return _DISPLAY_NAMES[self._role]


def has_permission(role: Role, permission: Permission) -> bool:
    """Stateless convenience for a bare ``Role`` value — used by call sites
    (e.g. the admin user-management panel) that check permissions for a role
    other than the current session's, where instantiating an ``RBACManager``
    would be needless ceremony."""
    return RBACManager(role).has_permission(permission)


def permissions_for(role: Role) -> frozenset[Permission]:
    return _ROLE_PERMISSIONS[role]


def display_name(role: Role) -> str:
    return _DISPLAY_NAMES[role]


@dataclass(frozen=True)
class UserIdentity:
    """A resolved SSO identity bound to a persisted role. Built once per
    session by ``docking_pro.ui.auth`` after a successful login + users-table
    lookup, then threaded through the rest of the app (audit trail, run
    records, sidebar, admin panel) as the single source of truth for "who is
    this and what can they do"."""

    email: str
    role: Role
    display_name: str | None = None

    def has_permission(self, permission: Permission) -> bool:
        return has_permission(self.role, permission)


def parse_bootstrap_admin_emails(raw: str | None) -> frozenset[str]:
    """Parse ``DOCKING_PRO_SSO_BOOTSTRAP_ADMINS`` (comma-separated emails) into
    a normalized (trimmed, lowercased) set for case-insensitive comparison."""
    if not raw:
        return frozenset()
    return frozenset(email.strip().lower() for email in raw.split(",") if email.strip())


def sees_all_stations(role: Role) -> bool:
    """True when ``role`` sees every station regardless of grants (Admins only).

    The single place that decides who bypasses ``station_access`` grants; used
    by :func:`can_access_station` and by listings that must not filter at all
    for such a role (so rows for deleted or unassigned stations stay visible).
    """
    return role == Role.ADMIN


def can_access_station(
    role: Role,
    station_id: str,
    granted_station_ids: Iterable[str],
) -> bool:
    """Per-station access decision — the one rule shared by the station list,
    station routes, station ZIP export and the Streamlit selector.

    Deny by default:

    * ``Role.ADMIN`` always sees every station (grant rows are ignored).
    * ``Role.MANAGER`` and ``Role.CHEMIST`` see only the stations in
      ``granted_station_ids``. With no grant rows they see nothing, even on
      an install that has no ``station_access`` rows at all.
    * ``Role.PENDING`` sees nothing unless explicitly granted.

    Grants come from ``station_access`` (Admin → User Management → Station
    access); creating a station auto-grants its creator.
    """
    if sees_all_stations(role):
        return True
    return station_id in set(granted_station_ids)


def filter_accessible_stations(
    role: Role,
    all_station_ids: Iterable[str],
    granted_station_ids: Iterable[str],
) -> list[str]:
    """Order-preserving filter built on :func:`can_access_station`."""
    granted = frozenset(granted_station_ids)
    return [sid for sid in all_station_ids if can_access_station(role, sid, granted)]


def resolve_login_role(
    email: str,
    *,
    existing_role: Role | None,
    bootstrap_admin_emails: frozenset[str],
) -> Role:
    """Decide the role to assign on a login attempt.

    This is decision #2 from the product spec, made pure and exhaustively
    testable:

    - A returning user (``existing_role`` is not ``None``, i.e. there is
      already a ``users`` table row for this email) always keeps their
      persisted role. Bootstrap-admin status is evaluated **only** on a
      user's very first login — logging in again from a bootstrap email does
      not re-grant Admin if an Admin has since changed that user's role.
    - A brand-new user (``existing_role`` is ``None``) logging in from a
      ``DOCKING_PRO_SSO_BOOTSTRAP_ADMINS`` email is auto-assigned
      ``Role.ADMIN`` — this is the cold-start bootstrap path so the very
      first login always has someone who can administer the system.
    - Every other brand-new user gets ``Role.PENDING`` (zero permissions).
      This is the *only* non-configurable default for first-time logins —
      there is intentionally no env var to change it, so a stray or
      misconfigured login can never silently grant real access.
    """
    if existing_role is not None:
        return existing_role
    normalized = (email or "").strip().lower()
    if normalized and normalized in bootstrap_admin_emails:
        return Role.ADMIN
    return Role.PENDING

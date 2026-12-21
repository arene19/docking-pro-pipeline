"""SCIM 2.0 user mapping helpers (IdP provision / deprovision into RBAC).

HTTP routes and bearer-token auth live in ``docking_pro.api.scim_router``.

Deactivation policy
-------------------
SCIM ``active: false`` and ``DELETE /Users/{id}`` soft-deactivate the user:
set role to ``pending`` and revoke API keys + desktop sessions via
``set_user_role``. Rows are kept (email remains primary key) so re-activate /
re-provision can restore access without orphaning audit history. There is no
hard delete of the users table row.
"""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import unquote

from docking_pro.licensing.rbac import Role, parse_bootstrap_admin_emails

SCIM_USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
SCIM_LIST_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
SCIM_ERROR_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:Error"
SCIM_PATCH_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
SCIM_SP_CONFIG_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"

_ASSIGNABLE_ROLES = frozenset(
    {
        Role.MANAGER.value,
        Role.CHEMIST.value,
        Role.PENDING.value,
    }
)

_BILLABLE_ROLES = frozenset(
    {
        Role.ADMIN.value,
        Role.MANAGER.value,
        Role.CHEMIST.value,
    }
)


def role_is_billable(role: str | None) -> bool:
    """True when ``role`` consumes a named license seat."""
    return str(role or "").strip().lower() in _BILLABLE_ROLES


def scim_enabled() -> bool:
    """True when a SCIM bearer token env is configured (no value returned)."""
    return bool(os.environ.get("DOCKING_PRO_SCIM_TOKEN", "").strip())


def scim_token() -> str:
    return os.environ.get("DOCKING_PRO_SCIM_TOKEN", "").strip()


def scim_base_path() -> str:
    """Relative API path where SCIM mounts (no trailing slash)."""
    raw = os.environ.get("DOCKING_PRO_SCIM_PATH_PREFIX", "").strip() or "/scim/v2"
    if not raw.startswith("/"):
        raw = f"/{raw}"
    return raw.rstrip("/") or "/scim/v2"


def scim_default_role() -> str:
    """Default role for newly provisioned users (never admin via this alone)."""
    raw = os.environ.get("DOCKING_PRO_SCIM_DEFAULT_ROLE", "chemist").strip().lower()
    if raw == Role.ADMIN.value:
        return Role.CHEMIST.value
    if raw in {r.value for r in Role}:
        return raw
    return Role.CHEMIST.value


def assert_scim_can_add_seat() -> None:
    """Refuse SCIM billable provisioning when seat quota is exhausted.

    Soft-imports Chat 3 metering so this module works if metering is absent;
    ``NotImplementedError`` / missing helper is a no-op. When present, raises
    ``PermissionError`` with a clear message.
    """
    try:
        from docking_pro.identity_gov.metering import assert_can_add_seat
    except ImportError:
        return
    try:
        assert_can_add_seat()
    except NotImplementedError:
        return


def normalize_scim_user_id(user_id: str) -> str:
    """SCIM external id is the normalized email (users table PK)."""
    return unquote(user_id or "").strip().lower()


def _primary_email(payload: dict[str, Any]) -> str | None:
    emails = payload.get("emails")
    if isinstance(emails, list):
        primary: str | None = None
        first: str | None = None
        for entry in emails:
            if not isinstance(entry, dict):
                continue
            value = str(entry.get("value") or "").strip().lower()
            if not value:
                continue
            if first is None:
                first = value
            if entry.get("primary"):
                primary = value
                break
        if primary or first:
            return primary or first
    user_name = str(payload.get("userName") or "").strip().lower()
    return user_name or None


def _display_name_from_scim(payload: dict[str, Any]) -> str | None:
    name = payload.get("name")
    if isinstance(name, dict):
        formatted = str(name.get("formatted") or "").strip()
        if formatted:
            return formatted
        given = str(name.get("givenName") or "").strip()
        family = str(name.get("familyName") or "").strip()
        joined = " ".join(p for p in (given, family) if p)
        if joined:
            return joined
    display = str(payload.get("displayName") or "").strip()
    return display or None


def _role_from_scim_roles_field(payload: dict[str, Any]) -> str | None:
    """Optional SCIM ``roles`` array (enterprise/custom extension)."""
    roles = payload.get("roles")
    if not isinstance(roles, list):
        return None
    primary: str | None = None
    first: str | None = None
    for entry in roles:
        if isinstance(entry, str):
            value = entry.strip().lower()
        elif isinstance(entry, dict):
            value = str(entry.get("value") or "").strip().lower()
        else:
            continue
        if not value:
            continue
        if value == Role.ADMIN.value:
            # Admin must come from bootstrap list — never from roles alone.
            continue
        if value not in _ASSIGNABLE_ROLES:
            continue
        if first is None:
            first = value
        if isinstance(entry, dict) and entry.get("primary"):
            primary = value
            break
    return primary or first


def assignable_role_from_scim_roles(roles: Any) -> str | None:
    """The manager/chemist/pending role a SCIM ``roles`` value names, if any.

    ``None`` when the value names no assignable role: absent, empty, unknown
    values, or only ``admin`` (which SCIM may never grant). Callers must then
    keep the user's current role rather than fall back to a default, because
    our own GET emits ``roles: [{"value": "admin"}]`` and an IdP that echoes it
    back would otherwise demote every Admin (01#2).
    """
    return _role_from_scim_roles_field({"roles": roles})


def resolve_provision_role(email: str, payload: dict[str, Any] | None = None) -> str:
    """Map SCIM create/update payload to an internal RBAC role.

    Rules:
    - Optional SCIM ``roles`` extension may set manager/chemist/pending
    - ``admin`` via roles alone is ignored
    - Bootstrap admins (``DOCKING_PRO_SSO_BOOTSTRAP_ADMINS``) become admin when
      no assignable role was provided
    - Otherwise ``DOCKING_PRO_SCIM_DEFAULT_ROLE`` (default chemist)
    """
    email_norm = (email or "").strip().lower()
    payload = payload or {}
    from_roles = _role_from_scim_roles_field(payload)
    if from_roles:
        return from_roles
    bootstrap = parse_bootstrap_admin_emails(
        os.environ.get("DOCKING_PRO_SSO_BOOTSTRAP_ADMINS", "")
    )
    if email_norm in bootstrap:
        return Role.ADMIN.value
    return scim_default_role()


def is_active_scim_user(row: dict[str, Any]) -> bool:
    role = str(row.get("role") or "").strip().lower()
    return role != Role.PENDING.value


def internal_user_to_scim(
    row: dict[str, Any],
    *,
    base_path: str | None = None,
) -> dict[str, Any]:
    """Map a ``users`` table row to a SCIM 2.0 User resource."""
    email = str(row.get("email") or "").strip().lower()
    role = str(row.get("role") or "").strip().lower()
    active = is_active_scim_user(row)
    path = base_path or scim_base_path()
    display = str(row.get("display_name") or "").strip() or None
    resource: dict[str, Any] = {
        "schemas": [SCIM_USER_SCHEMA],
        "id": email,
        "userName": email,
        "active": active,
        "emails": [{"value": email, "primary": True, "type": "work"}],
        "meta": {
            "resourceType": "User",
            "location": f"{path}/Users/{email}",
        },
        "roles": [{"value": role or Role.PENDING.value, "primary": True}],
    }
    if display:
        resource["displayName"] = display
        resource["name"] = {"formatted": display}
    created = row.get("created_at")
    updated = row.get("updated_at")
    if created:
        resource["meta"]["created"] = created
    if updated:
        resource["meta"]["lastModified"] = updated
    return resource


def parse_scim_user_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Extract email / display_name / active / role hints from a SCIM User body."""
    if not isinstance(payload, dict):
        raise ValueError("SCIM User payload must be an object")
    email = _primary_email(payload)
    if not email:
        raise ValueError("SCIM User requires userName or emails[].value")
    active_raw = payload.get("active", True)
    if isinstance(active_raw, bool):
        active = active_raw
    else:
        active = str(active_raw).strip().lower() in {"1", "true", "yes", "on"}
    display_name = _display_name_from_scim(payload)
    role = resolve_provision_role(email, payload)
    return {
        "email": email,
        "display_name": display_name,
        "active": active,
        "role": role,
    }


def apply_patch_ops(existing: dict[str, Any], patch_body: dict[str, Any]) -> dict[str, Any]:
    """Apply a minimal SCIM PatchOp set onto a synthetic SCIM user dict.

    Supports replace/add on ``active``, ``name.formatted`` / ``displayName``,
    and ``roles``. Pathless replace with an object merges top-level attributes.
    ``remove`` clears displayName / name.
    """
    if not isinstance(patch_body, dict):
        raise ValueError("PatchOp payload must be an object")
    result = dict(existing)
    if "name" in result and isinstance(result["name"], dict):
        result["name"] = dict(result["name"])
    ops = patch_body.get("Operations")
    if ops is None:
        ops = patch_body.get("operations")
    if ops is None:
        ops = []
    if not isinstance(ops, list):
        raise ValueError("PatchOp Operations must be a list")

    for op in ops:
        if not isinstance(op, dict):
            continue
        op_name = str(op.get("op") or "").strip().lower()
        path = str(op.get("path") or "").strip()
        path_l = path.lower()
        value = op.get("value")

        if op_name == "remove":
            if path_l in {"displayname", "name", "name.formatted"}:
                result.pop("displayName", None)
                result["name"] = {}
            continue

        if op_name not in {"add", "replace"}:
            continue

        if not path:
            if isinstance(value, dict):
                if "active" in value:
                    result["active"] = bool(value["active"]) if isinstance(
                        value["active"], bool
                    ) else str(value["active"]).strip().lower() in {
                        "1",
                        "true",
                        "yes",
                        "on",
                    }
                if "displayName" in value:
                    dn = str(value.get("displayName") or "").strip()
                    result["displayName"] = dn
                    result["name"] = {"formatted": dn}
                if "name" in value and isinstance(value["name"], dict):
                    formatted = str(value["name"].get("formatted") or "").strip()
                    if formatted:
                        result["displayName"] = formatted
                        result["name"] = {"formatted": formatted}
                if "roles" in value:
                    result["roles"] = value["roles"]
            continue

        if path_l == "active":
            if isinstance(value, bool):
                result["active"] = value
            else:
                result["active"] = str(value).strip().lower() in {
                    "1",
                    "true",
                    "yes",
                    "on",
                }
        elif path_l in {"displayname", "name.formatted"}:
            dn = str(value or "").strip()
            result["displayName"] = dn
            result["name"] = {"formatted": dn}
        elif path_l == "name" and isinstance(value, dict):
            formatted = str(value.get("formatted") or "").strip()
            result["name"] = {"formatted": formatted} if formatted else dict(value)
            if formatted:
                result["displayName"] = formatted
        elif path_l == "roles":
            result["roles"] = value
    return result


def parse_user_filter(filter_expr: str | None) -> str | None:
    """Parse a minimal ``userName eq "..."`` / ``emails.value eq "..."`` filter.

    Returns the email to look up, or ``None`` when the filter is empty / unsupported.
    """
    if filter_expr is None:
        return None
    text = str(filter_expr).strip()
    if not text:
        return None
    lowered = text.lower()
    for prefix in ("username eq ", "emails.value eq "):
        if lowered.startswith(prefix):
            rest = text[len(prefix) :].strip()
            if len(rest) >= 2 and rest[0] == rest[-1] and rest[0] in {'"', "'"}:
                return rest[1:-1].strip().lower()
            return rest.strip().lower() or None
    return None


def list_response(
    resources: list[dict[str, Any]],
    *,
    start_index: int = 1,
) -> dict[str, Any]:
    return {
        "schemas": [SCIM_LIST_SCHEMA],
        "totalResults": len(resources),
        "startIndex": max(1, int(start_index)),
        "itemsPerPage": len(resources),
        "Resources": resources,
    }


def service_provider_config(*, base_path: str | None = None) -> dict[str, Any]:
    """Minimal SCIM ServiceProviderConfig for Okta / Entra discovery."""
    _ = base_path  # reserved for future meta.location
    return {
        "schemas": [SCIM_SP_CONFIG_SCHEMA],
        "patch": {"supported": True},
        "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
        "filter": {"supported": True, "maxResults": 200},
        "changePassword": {"supported": False},
        "sort": {"supported": False},
        "etag": {"supported": False},
        "authenticationSchemes": [
            {
                "type": "oauthbearertoken",
                "name": "OAuth Bearer Token",
                "description": (
                    "Authentication via Authorization: Bearer <DOCKING_PRO_SCIM_TOKEN>"
                ),
                "specUri": "http://www.rfc-editor.org/info/rfc6750",
                "primary": True,
            }
        ],
    }

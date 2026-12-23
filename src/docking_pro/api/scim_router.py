"""Minimal SCIM 2.0 Users API for Okta / Entra provisioning.

Mounted from ``docking_pro.api.server.create_app`` when
``Feature.IDENTITY_METERING`` is enabled and ``DOCKING_PRO_SCIM_TOKEN`` is set.
"""

from __future__ import annotations

import hmac
import logging
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response

from docking_pro.compliance.audit_events import record_audit_event
from docking_pro.db.workspace_db import (
    get_user,
    list_users,
    provision_user_checking_seats,
    revoke_access_credentials_for_user,
    set_user_role,
    upsert_user,
)
from docking_pro.identity_gov.scim import (
    apply_patch_ops,
    assignable_role_from_scim_roles,
    internal_user_to_scim,
    normalize_scim_user_id,
    parse_scim_user_payload,
    parse_user_filter,
    resolve_provision_role,
    role_is_billable,
    scim_base_path,
    scim_token,
    service_provider_config,
)
from docking_pro.licensing.rbac import Role
from docking_pro.licensing.tier_manager import Feature, get_tier_manager

logger = logging.getLogger(__name__)

_AUDIT_USER = "scim"


def scim_routes_available() -> bool:
    """True when SCIM should be mounted and served."""
    if not scim_token():
        return False
    return get_tier_manager().is_feature_enabled(Feature.IDENTITY_METERING)


def verify_scim_bearer(authorization: str | None = Header(default=None)) -> None:
    """Require ``Authorization: Bearer <DOCKING_PRO_SCIM_TOKEN>`` (constant-time)."""
    if not scim_routes_available():
        raise HTTPException(status_code=404, detail="SCIM is not enabled")
    expected = scim_token()
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=401,
            detail="Bearer token required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    presented = authorization[7:].strip()
    if not presented or not hmac.compare_digest(presented, expected):
        raise HTTPException(
            status_code=401,
            detail="Invalid SCIM bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _safe_audit(event_type: str, detail: dict[str, Any]) -> None:
    try:
        # _AUDIT_USER is a fixed service-principal label, not a user name, and this
        # runs only after the SCIM bearer token has been validated: nothing here is
        # taken from the spoofable env hint.
        record_audit_event(event_type, _AUDIT_USER, detail, user_source="authenticated")
    except Exception:
        logger.exception("Failed to record SCIM audit event %s", event_type)


def _patch_ops_touch_roles(patch_body: dict[str, Any]) -> bool:
    ops = patch_body.get("Operations") or patch_body.get("operations") or []
    if not isinstance(ops, list):
        return False
    for op in ops:
        if not isinstance(op, dict):
            continue
        path = str(op.get("path") or "").strip().lower()
        if path == "roles":
            return True
        value = op.get("value")
        if not path and isinstance(value, dict) and "roles" in value:
            return True
    return False


def _set_role_or_http_error(email: str, role: str) -> None:
    """Change a role through ``set_user_role`` (last-Admin guard, seat metering,
    credential revocation on pending), mapping refusals to SCIM status codes."""
    try:
        set_user_role(email, role)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _deactivate_user(email: str, *, display_name: str | None = None) -> dict[str, Any]:
    """Soft-deactivate: role=pending + revoke credentials (see scim.py docstring)."""
    row = get_user(email)
    if row is None:
        raise HTTPException(status_code=404, detail=f"User {email!r} not found")
    current_role = str(row.get("role") or "").strip().lower()
    if current_role != Role.PENDING.value:
        # set_user_role revokes API keys / desktop sessions on pending demotion.
        try:
            set_user_role(email, Role.PENDING.value)
        except ValueError as exc:
            # 01#4: the IdP deprovisioned the last Admin. Keep the role (zero
            # Admins locks everyone out of user management), but the person has
            # left: revoke their API keys and desktop sessions, record an alert,
            # and answer 409 so the IdP shows the cause instead of retrying a 500.
            revoked = revoke_access_credentials_for_user(email)
            _safe_audit(
                "scim_deactivate_refused_last_admin",
                {"email": email, "reason": str(exc), "revoked": revoked},
            )
            logger.warning(
                "SCIM deactivate of %s refused: last Admin. Credentials revoked; "
                "promote another Admin, then retry the deprovisioning.",
                email,
            )
            raise HTTPException(
                status_code=409,
                detail=(
                    f"{exc} The user's API keys and desktop sessions were revoked, "
                    "but the account stays Admin until another Admin exists."
                ),
            ) from exc
    if display_name is not None:
        upsert_user(
            email=email,
            role=Role.PENDING.value,
            display_name=display_name,
            touch_login=False,
        )
    updated = get_user(email)
    assert updated is not None
    _safe_audit("scim_user_deactivated", {"email": email})
    return updated


def _create_user(*, email: str, display_name: str | None, role: str) -> dict[str, Any]:
    if get_user(email) is not None:
        raise HTTPException(status_code=409, detail=f"User {email!r} already exists")
    # 01#7: the seat check and the write used to be two transactions, so N
    # concurrent provisions at limit-1 all passed the check and all wrote.
    try:
        provision_user_checking_seats(
            email=email,
            role=role,
            display_name=display_name,
            consumes_seat=role_is_billable(role),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    _safe_audit("scim_user_created", {"email": email, "role": role})
    row = get_user(email)
    assert row is not None
    return row


def _update_user(*, email: str, display_name: str | None, role: str) -> dict[str, Any]:
    existing = get_user(email)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"User {email!r} not found")
    current_role = str(existing.get("role") or "").strip().lower()
    if role == Role.PENDING.value and current_role != Role.PENDING.value:
        return _deactivate_user(email, display_name=display_name)

    becoming_billable = role_is_billable(role) and not role_is_billable(current_role)
    if role != current_role:
        # 01#2 (PR 10): role changes go through set_user_role so the last-Admin
        # guard applies.
        _set_role_or_http_error(email, role)
    # 01#7: the seat check and the write in one transaction. consumes_seat is
    # False when set_user_role already took the seat above, so the seat is
    # counted once.
    try:
        provision_user_checking_seats(
            email=email,
            role=role,
            display_name=display_name,
            consumes_seat=becoming_billable and role == current_role,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    _safe_audit(
        "scim_user_updated",
        {"email": email, "role": role, "display_name": display_name},
    )
    row = get_user(email)
    assert row is not None
    return row


def create_scim_router() -> APIRouter:
    """Build the SCIM router (prefix applied by caller via include_router)."""
    router = APIRouter(dependencies=[Depends(verify_scim_bearer)])

    @router.get("/ServiceProviderConfig")
    def get_service_provider_config() -> dict[str, Any]:
        return service_provider_config(base_path=scim_base_path())

    @router.get("/Users")
    def list_scim_users(
        filter: str | None = Query(default=None),
        startIndex: int = Query(default=1, ge=1),
        count: int = Query(default=100, ge=0),
    ) -> dict[str, Any]:
        email_filter = parse_user_filter(filter)
        if email_filter is not None:
            row = get_user(email_filter)
            rows = [row] if row else []
        else:
            rows = list_users()
        start = max(1, int(startIndex))
        limit = max(0, min(int(count), 200))
        sliced = rows[start - 1 : start - 1 + limit] if limit else []
        path = scim_base_path()
        resources = [internal_user_to_scim(r, base_path=path) for r in sliced]
        return {
            "schemas": ["urn:ietf:params:scim:api:messages:2.0:ListResponse"],
            "totalResults": len(rows),
            "startIndex": start,
            "itemsPerPage": len(resources),
            "Resources": resources,
        }

    @router.get("/Users/{user_id}")
    def get_scim_user(user_id: str) -> dict[str, Any]:
        email = normalize_scim_user_id(user_id)
        row = get_user(email)
        if row is None:
            raise HTTPException(status_code=404, detail=f"User {email!r} not found")
        return internal_user_to_scim(row, base_path=scim_base_path())

    @router.post("/Users", status_code=201)
    def create_scim_user(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            parsed = parse_scim_user_payload(payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        email = parsed["email"]
        role = Role.PENDING.value if not parsed["active"] else parsed["role"]
        row = _create_user(email=email, display_name=parsed["display_name"], role=role)
        return internal_user_to_scim(row, base_path=scim_base_path())

    @router.patch("/Users/{user_id}")
    def patch_scim_user(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        email = normalize_scim_user_id(user_id)
        row = get_user(email)
        if row is None:
            raise HTTPException(status_code=404, detail=f"User {email!r} not found")
        current = internal_user_to_scim(row, base_path=scim_base_path())
        try:
            merged = apply_patch_ops(current, payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        active = merged.get("active", True)
        if not isinstance(active, bool):
            active = str(active).strip().lower() in {"1", "true", "yes"}

        display_name = None
        if isinstance(merged.get("name"), dict) and merged["name"].get("formatted"):
            display_name = str(merged["name"]["formatted"]).strip() or None
        elif merged.get("displayName"):
            display_name = str(merged["displayName"]).strip() or None

        if not active:
            updated = _deactivate_user(email, display_name=display_name)
            return internal_user_to_scim(updated, base_path=scim_base_path())

        current_role = str(row.get("role") or "").strip().lower()
        was_pending = current_role == Role.PENDING.value

        # Role resolution: explicit SCIM roles win; on reactivation from pending
        # use default/bootstrap; otherwise preserve the existing role (name-only
        # patches must not overwrite chemist→default).
        explicit_role = (
            assignable_role_from_scim_roles(merged.get("roles"))
            if _patch_ops_touch_roles(payload)
            else None
        )
        if explicit_role:
            role = explicit_role
        elif was_pending:
            role = resolve_provision_role(email, {})
        else:
            role = current_role or resolve_provision_role(email, {})

        updated = _update_user(email=email, display_name=display_name, role=role)
        return internal_user_to_scim(updated, base_path=scim_base_path())

    @router.delete("/Users/{user_id}", status_code=204)
    def delete_scim_user(user_id: str) -> Response:
        email = normalize_scim_user_id(user_id)
        _deactivate_user(email)
        return Response(status_code=204)

    return router


def mount_scim_routes(app: Any) -> bool:
    """Include SCIM routes on ``app`` when feature + token allow. Returns True if mounted."""
    if not scim_routes_available():
        return False
    prefix = scim_base_path()
    app.include_router(create_scim_router(), prefix=prefix, tags=["scim"])
    logger.info("SCIM 2.0 Users API mounted at %s", prefix)
    return True

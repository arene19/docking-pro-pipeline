"""Admin-only user management: approve ``Role.PENDING`` sign-ins and change
user roles.

Gated on ``Permission.MANAGE_USERS`` (only ``Role.ADMIN`` holds it by
default — see ``licensing/rbac.py``'s ``_ROLE_PERMISSIONS`` table). Without
this panel, a ``PENDING`` user would be a dead end with no way to ever get
real access — this is the only place role promotion happens, by design (no
self-service role changes).
"""

from __future__ import annotations

import streamlit as st

from docking_pro.compliance.audit_events import is_audit_strict, record_audit_event
from docking_pro.db.workspace_db import (
    count_users_by_role,
    grant_station_access,
    list_granted_station_ids,
    list_user_api_keys,
    list_users,
    mint_user_api_key,
    revoke_station_access,
    revoke_user_api_key,
    set_user_role,
)
from docking_pro.licensing.rbac import Permission, Role
from docking_pro.licensing.rbac import display_name as role_display_name
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.ui.auth import can, current_identity
from docking_pro.workspace.manager import list_stations

logger = get_logger(__name__)

_ASSIGNABLE_ROLES = [Role.ADMIN, Role.MANAGER, Role.CHEMIST, Role.PENDING]
_ASSIGNABLE_ROLE_VALUES = [role.value for role in _ASSIGNABLE_ROLES]
_USER_MGMT_REV_KEY = "_user_mgmt_widget_rev"
_RESTRICTABLE_ROLES = {Role.MANAGER.value, Role.CHEMIST.value}
_CONFIRM_REVOKE_API_KEY_PREFIX = "_confirm_revoke_api_key"
_CONFIRM_ROLE_PENDING_PREFIX = "_confirm_role_pending"
_LAST_ADMIN_MSG = (
    "Cannot demote the last Admin — promote another user to Admin first."
)


def _would_remove_last_admin(email: str, current_role: Role, new_role: str) -> bool:
    """True when demoting this Admin would leave zero Admins (N-006)."""
    if current_role != Role.ADMIN or new_role == Role.ADMIN.value:
        return False
    return count_users_by_role(Role.ADMIN.value) <= 1


def _revoke_credentials_on_pending(email: str, actor: str, counts: dict[str, int] | None = None) -> None:
    """Record audit for pending demotion credential revocation (N-010).

    Actual revocation happens inside ``set_user_role`` when the new role is
    ``pending``. Pass the returned counts so the audit event stays accurate
    without a second revoke call.
    """
    resolved = counts or {}
    _record_admin_event(
        "access_credentials_revoked",
        actor,
        {
            "target_user": email,
            "api_keys": resolved.get("api_keys", 0),
            "desktop_sessions": resolved.get("desktop_sessions", 0),
            "reason": "role_set_to_pending",
        },
    )


def _confirm_revoke_api_key(email: str, key_hash: str) -> str:
    return f"{_CONFIRM_REVOKE_API_KEY_PREFIX}_{email}_{key_hash[:8]}"


def _confirm_role_pending(email: str) -> str:
    return f"{_CONFIRM_ROLE_PENDING_PREFIX}_{email}"


def _user_mgmt_widget_key(prefix: str, email: str) -> str:
    """Versioned widget keys so role changes don't leave stale selectbox state."""
    rev = int(st.session_state.get(_USER_MGMT_REV_KEY, 0))
    return f"{prefix}_{email}_v{rev}"


def _refresh_user_management_widgets() -> None:
    st.session_state[_USER_MGMT_REV_KEY] = int(st.session_state.get(_USER_MGMT_REV_KEY, 0)) + 1
    st.rerun()


def _record_admin_event(event_type: str, actor_email: str, detail: dict) -> None:
    """Best-effort central audit event for an admin action (Task 2) — never
    lets a bookkeeping failure block the role/access change it's recording."""
    if not get_tier_manager().is_feature_enabled(Feature.AUDIT_TRAIL):
        return
    try:
        # Every caller passes identity.email from current_identity(), i.e. the signed-in
        # admin session rather than the env hint.
        record_audit_event(event_type, actor_email, detail, user_source="authenticated")
    except Exception as exc:
        if is_audit_strict():
            raise
        logger.warning("Could not record audit event %s for %s: %s", event_type, actor_email, exc)


def pending_user_count() -> int:
    return count_users_by_role(Role.PENDING.value)


def render_sidebar_pending_badge() -> None:
    """Small sidebar nudge so an Admin notices new signups needing approval —
    a no-op for anyone else, and a no-op entirely when SSO/RBAC isn't active."""
    identity = current_identity()
    if identity is None or not can(Permission.MANAGE_USERS):
        return
    count = pending_user_count()
    if count:
        plural = "s" if count != 1 else ""
        st.warning(f"⏳ {count} user{plural} pending approval — see **6. Admin** tab.")


def render_user_management_panel() -> None:
    """Full admin panel: pending queue up top, full user/role table below."""
    identity = current_identity()
    if identity is None:
        st.info("Sign in with SSO to manage users. This panel is only available on Enterprise installs with SSO enabled.")
        return
    if not can(Permission.MANAGE_USERS):
        st.error("You don't have permission to manage users — this requires the Admin role.")
        return

    st.header("User Management")
    st.caption("Approve pending sign-ins and manage roles for this Enterprise install.")

    users = list_users()
    pending = [user for user in users if user["role"] == Role.PENDING.value]

    st.subheader(f"Pending approval ({len(pending)})")
    if not pending:
        st.caption("No pending sign-ins.")
    for user in pending:
        email = user["email"]
        cols = st.columns([3, 2, 2])
        cols[0].markdown(f"**{email}**")
        promotable = [role.value for role in _ASSIGNABLE_ROLES if role != Role.PENDING]
        chosen = cols[1].selectbox(
            "Assign role",
            options=promotable,
            key=_user_mgmt_widget_key("_pending_role_choice", email),
            label_visibility="collapsed",
        )
        if cols[2].button(
            "Approve",
            key=_user_mgmt_widget_key("_pending_approve", email),
            use_container_width=True,
        ):
            try:
                set_user_role(email, chosen)
            except PermissionError as exc:
                st.error(str(exc))
            except ValueError as exc:
                st.error(str(exc))
            else:
                _record_admin_event(
                    "role_changed",
                    identity.email,
                    {"target_user": email, "from_role": Role.PENDING.value, "to_role": chosen},
                )
                st.success(f"{email} is now {role_display_name(Role(chosen))}.")
                _refresh_user_management_widgets()

    st.divider()
    st.subheader(f"All users ({len(users)})")
    if not users:
        st.caption("No users have logged in yet.")
        return

    for user in users:
        email = user["email"]
        current_role = Role(user["role"])
        cols = st.columns([3, 2, 3, 1])
        cols[0].markdown(email)
        selected_value = cols[1].selectbox(
            "Role",
            options=_ASSIGNABLE_ROLE_VALUES,
            index=_ASSIGNABLE_ROLE_VALUES.index(current_role.value),
            key=_user_mgmt_widget_key("_role_choice", email),
            label_visibility="collapsed",
        )
        cols[2].caption(f"Last login: {user.get('last_login_at') or 'never'}")
        unchanged = selected_value == current_role.value
        confirm_pending_key = _confirm_role_pending(email)
        if cols[3].button(
            "Save",
            key=_user_mgmt_widget_key("_role_save", email),
            disabled=unchanged,
            use_container_width=True,
        ):
            if email == identity.email and selected_value != Role.ADMIN.value:
                st.warning("You can't demote your own account — ask another Admin to change your role.")
            elif _would_remove_last_admin(email, current_role, selected_value):
                st.error(_LAST_ADMIN_MSG)
            elif selected_value == Role.PENDING.value and current_role != Role.PENDING:
                st.session_state[confirm_pending_key] = True
            else:
                try:
                    set_user_role(email, selected_value)
                except (PermissionError, ValueError) as exc:
                    st.error(str(exc))
                else:
                    _record_admin_event(
                        "role_changed",
                        identity.email,
                        {"target_user": email, "from_role": current_role.value, "to_role": selected_value},
                    )
                    st.success(f"Updated {email} to {role_display_name(Role(selected_value))}.")
                    _refresh_user_management_widgets()

        if st.session_state.get(confirm_pending_key):
            st.error(f"Set **{email}** to Pending? They will lose access until an Admin approves them.")
            col_yes, col_no = st.columns(2)
            with col_yes:
                if st.button(
                    "Yes, set to Pending",
                    key=_user_mgmt_widget_key("_role_pending_confirm", email),
                    type="primary",
                    use_container_width=True,
                ):
                    if _would_remove_last_admin(email, current_role, Role.PENDING.value):
                        st.error(_LAST_ADMIN_MSG)
                        st.session_state.pop(confirm_pending_key, None)
                    else:
                        try:
                            revoke_counts = set_user_role(email, Role.PENDING.value)
                        except ValueError as exc:
                            st.error(str(exc))
                            st.session_state.pop(confirm_pending_key, None)
                        else:
                            _revoke_credentials_on_pending(email, identity.email, revoke_counts)
                            _record_admin_event(
                                "role_changed",
                                identity.email,
                                {
                                    "target_user": email,
                                    "from_role": current_role.value,
                                    "to_role": Role.PENDING.value,
                                },
                            )
                            st.session_state.pop(confirm_pending_key, None)
                            st.success(f"Updated {email} to {role_display_name(Role.PENDING)}.")
                            _refresh_user_management_widgets()
            with col_no:
                if st.button(
                    "Cancel",
                    key=_user_mgmt_widget_key("_role_pending_cancel", email),
                    use_container_width=True,
                ):
                    st.session_state.pop(confirm_pending_key, None)
                    _refresh_user_management_widgets()


def render_station_access_panel() -> None:
    """Admin panel for Task 1's per-station RBAC: grant/revoke which
    stations a Manager or Chemist may see. Follows the exact conventions of
    :func:`render_user_management_panel` above (same permission gate, same
    versioned-widget-key + rerun-after-mutation pattern) since this is
    conceptually part of the same "who can do what" admin surface — no new
    UI paradigm, no new permission (``MANAGE_USERS`` already governs who can
    change what any other user can access).

    Admins are never listed here — they always see every station (see
    ``rbac.can_access_station``), so a grant row for them would be a no-op.
    """
    identity = current_identity()
    if identity is None:
        st.info(
            "Sign in with SSO to manage station access. This panel is only available on "
            "Enterprise installs with SSO enabled."
        )
        return
    if not can(Permission.MANAGE_USERS):
        st.error("You don't have permission to manage station access — this requires the Admin role.")
        return

    st.header("Station Access")
    st.caption(
        "Admins always see every station. Managers and Chemists only see stations they've "
        "been explicitly granted here — a user with no grants sees none by default."
    )

    all_station_ids = [item["id"] for item in list_stations()]
    restrictable_users = [user for user in list_users() if user["role"] in _RESTRICTABLE_ROLES]

    if not all_station_ids:
        st.caption("No stations exist yet.")
        return
    if not restrictable_users:
        st.caption("No Manager or Chemist users yet — station access only applies to those roles.")
        return

    for user in restrictable_users:
        email = user["email"]
        granted = sorted(list_granted_station_ids(email))
        widget_key = _user_mgmt_widget_key("_station_access", email)
        # 15#3: a keyed multiselect keeps its own value across reruns, so a
        # fresh read of the grants is not a diff base — a grant added since this
        # widget was created (another admin, the REST API, or the auto-grant
        # when the user creates a station) would look like a deselection and be
        # revoked on the next rerun, with no button pressed. Diff against what
        # the widget was created with, and only on an explicit Save.
        snapshot_key = f"{widget_key}__snapshot"
        if snapshot_key not in st.session_state:
            st.session_state[snapshot_key] = list(granted)
        snapshot = sorted(st.session_state[snapshot_key])
        cols = st.columns([2, 4, 1])
        cols[0].markdown(f"**{email}**  \n*{role_display_name(Role(user['role']))}*")
        selected = cols[1].multiselect(
            "Accessible stations",
            options=all_station_ids,
            default=snapshot,
            key=widget_key,
            label_visibility="collapsed",
        )
        added_elsewhere = sorted(set(granted) - set(snapshot))
        if added_elsewhere:
            cols[1].caption(
                "Granted since this panel loaded, and left alone here: "
                + ", ".join(added_elsewhere)
                + ". Reload the page to edit them."
            )
        if not cols[2].button("Save", key=f"{widget_key}__save"):
            continue
        added = set(selected) - set(snapshot)
        removed = set(snapshot) - set(selected)
        if not added and not removed:
            cols[1].caption("No changes to save.")
            continue
        for station_id in sorted(added):
            grant_station_access(email, station_id, granted_by=identity.email)
            _record_admin_event(
                "station_access_granted",
                identity.email,
                {"target_user": email, "station_id": station_id},
            )
        for station_id in sorted(removed):
            revoke_station_access(email, station_id)
            _record_admin_event(
                "station_access_revoked",
                identity.email,
                {"target_user": email, "station_id": station_id},
            )
        st.success(f"Updated station access for {email}.")
        _refresh_user_management_widgets()


def render_api_keys_panel() -> None:
    """Admin panel for per-user REST API keys (Enterprise SSO only).

    Keys inherit the user's role and station_access grants. Plaintext is shown
    exactly once at mint time — only metadata is listed afterward.
    """
    identity = current_identity()
    if identity is None:
        st.info(
            "Sign in with SSO to manage API keys. This panel is only available on "
            "Enterprise installs with SSO enabled."
        )
        return
    if not can(Permission.MANAGE_USERS):
        st.error("You don't have permission to manage API keys — this requires the Admin role.")
        return
    if not get_tier_manager().is_feature_enabled(Feature.TEAM_WORKSPACE):
        st.info("Per-user API keys require the Enterprise team workspace feature.")
        return

    st.header("API Keys")
    st.caption(
        "Mint per-user REST API keys for automation. Each key inherits the user's role and "
        "station access grants. On Enterprise installs with SSO enabled, the shared "
        "DOCKING_PRO_API_KEY is rejected — callers must use a per-user key."
    )

    users = list_users()
    if not users:
        st.caption("No users have logged in yet.")
        return

    minted_key = st.session_state.pop("_api_key_minted_plaintext", None)
    if minted_key:
        st.success("New API key created — copy it now; it won't be shown again.")
        st.code(minted_key, language=None)

    for user in users:
        email = user["email"]
        st.subheader(email, divider=True)
        keys = list_user_api_keys(email)
        if keys:
            for key_row in keys:
                label = key_row.get("label") or "(no label)"
                created = key_row.get("created_at") or "unknown"
                cols = st.columns([4, 2, 1])
                cols[0].caption(f"**{label}** — created {created}")
                cols[1].caption(f"by {key_row.get('created_by') or 'unknown'}")
                revoke_confirm_key = _confirm_revoke_api_key(email, key_row["key_hash"])
                if cols[2].button(
                    "Revoke",
                    key=_user_mgmt_widget_key("_api_key_revoke", f"{email}_{key_row['key_hash'][:8]}"),
                    use_container_width=True,
                ):
                    st.session_state[revoke_confirm_key] = key_row["key_hash"]

                if st.session_state.get(revoke_confirm_key) == key_row["key_hash"]:
                    st.warning(f"Revoke API key **{label}** for {email}?")
                    col_yes, col_no = st.columns(2)
                    with col_yes:
                        if st.button(
                            "Yes, revoke",
                            key=_user_mgmt_widget_key("_api_key_revoke_confirm", f"{email}_{key_row['key_hash'][:8]}"),
                            type="primary",
                            use_container_width=True,
                        ):
                            revoke_user_api_key(key_row["key_hash"])
                            _record_admin_event(
                                "api_key_revoked",
                                identity.email,
                                {"target_user": email, "label": label},
                            )
                            st.session_state.pop(revoke_confirm_key, None)
                            st.success(f"Revoked API key for {email}.")
                            _refresh_user_management_widgets()
                    with col_no:
                        if st.button(
                            "Cancel",
                            key=_user_mgmt_widget_key("_api_key_revoke_cancel", f"{email}_{key_row['key_hash'][:8]}"),
                            use_container_width=True,
                        ):
                            st.session_state.pop(revoke_confirm_key, None)
                            _refresh_user_management_widgets()
        else:
            st.caption("No active API keys.")

        label_input = st.text_input(
            "Label (optional)",
            key=_user_mgmt_widget_key("_api_key_label", email),
            placeholder="CI pipeline, LIMS integration, …",
        )
        if st.button(
            "Mint API key",
            key=_user_mgmt_widget_key("_api_key_mint", email),
        ):
            try:
                plaintext = mint_user_api_key(
                    email,
                    label=label_input or None,
                    created_by=identity.email,
                )
            except ValueError as exc:
                st.error(str(exc))
            else:
                _record_admin_event(
                    "api_key_minted",
                    identity.email,
                    {"target_user": email, "label": label_input or None},
                )
                st.session_state["_api_key_minted_plaintext"] = plaintext
                _refresh_user_management_widgets()

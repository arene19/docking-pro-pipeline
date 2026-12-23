"""Docking Station selector sidebar component."""

from __future__ import annotations

import os

import streamlit as st

from docking_pro.compliance.audit_events import record_audit_event
from docking_pro.db.workspace_db import grant_station_access
from docking_pro.licensing.rbac import Permission, Role
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import clear_paths_cache, set_active_station
from docking_pro.ui.auth import accessible_station_ids, can, can_access_station, current_identity
from docking_pro.ui.components.help_text import GLOSSARY_MARKDOWN, HELP
from docking_pro.ui.session_keys import batch_csv_path_key, batch_csv_upload_id_key, station_key
from docking_pro.workspace.manager import (
    StationBusyError,
    create_station,
    delete_station,
    list_stations,
    load_station_config,
    load_station_meta,
    station_delete_blockers,
)

logger = get_logger(__name__)


def _record_station_event(event_type: str, station_id: str) -> None:
    """Best-effort central audit event for a station lifecycle action (Task 2)."""
    if not get_tier_manager().is_feature_enabled(Feature.AUDIT_TRAIL):
        return
    identity = current_identity()
    actor = identity.email if identity is not None else "local"
    try:
        # Conditional on purpose: with no session this records the literal "local",
        # which is exactly the unverified case the provenance field exists to mark.
        record_audit_event(
            event_type,
            actor,
            {"station_id": station_id},
            user_source="authenticated" if identity is not None else "env_fallback",
        )
    except Exception as exc:
        logger.warning("Could not record audit event %s for %s: %s", event_type, station_id, exc)


def _auto_grant_own_station(station_id: str) -> None:
    """A brand-new station has zero station_access grants by default. Without
    a corollary grant, a non-Admin creator would immediately lose access to
    the station they just made — so the creator is auto-granted access to
    their own new station. Admins are exempt (they already see everything;
    see ``rbac.can_access_station``), and this is a no-op when SSO/RBAC
    isn't active (``current_identity()`` is ``None``)."""
    identity = current_identity()
    if identity is None or identity.role == Role.ADMIN:
        return
    grant_station_access(identity.email, station_id, granted_by=identity.email)


def _clear_station_ephemeral_state(station_id: str | None) -> None:
    """Drop batch-CSV temp files and legacy global upload keys when leaving a station."""
    if not station_id:
        return
    path_key = batch_csv_path_key(station_id)
    temp_path = st.session_state.pop(path_key, None)
    st.session_state.pop(batch_csv_upload_id_key(station_id), None)
    if temp_path and os.path.exists(temp_path):
        try:
            os.remove(temp_path)
        except OSError:
            pass
    # Pre-P5-006 global keys (safe no-op when absent).
    for legacy in ("ligand_csv_legacy_path", "ligand_csv_legacy_upload_id", "_batch_csv_path"):
        legacy_path = st.session_state.pop(legacy, None)
        if legacy_path and isinstance(legacy_path, str) and os.path.exists(legacy_path):
            try:
                os.remove(legacy_path)
            except OSError:
                pass


def _load_station_into_session(station_id: str) -> None:
    """Populate session state from a station workspace.

    Every navigation path (sidebar select, both create-station forms, demo
    onboarding, and the zip-import handler) funnels through this function,
    so this is the defense-in-depth checkpoint for Task 1's per-station
    RBAC: a user who guesses/knows a station id they weren't granted can't
    navigate to it here even if it slipped past a filtered list elsewhere.
    """
    if not can_access_station(station_id):
        st.error(f"You don't have access to station '{station_id}'. Ask an Admin to grant it.")
        return
    config = load_station_config(station_id)
    receptors = config.get("receptors", {})
    default_receptor = next(iter(receptors.values()), {})
    default_target = next(iter(receptors.keys()), "Custom_Target")

    st.session_state.active_station = station_id
    st.session_state.target_name = default_target
    st.session_state.receptor_info = default_receptor
    st.session_state.single_ligand = {}
    st.session_state.batch_ligands = {}
    st.session_state.last_ligand_id = None
    st.session_state.pop("pipeline_proc", None)
    for suffix in ("job", "status", "auto_poll"):
        st.session_state.pop(station_key(station_id, f"cloud_batch_{suffix}"), None)
    set_active_station(station_id)
    clear_paths_cache()


def switch_to_station(station_id: str) -> None:
    """Grant the current user access to a station just created for them and open it.

    The same two steps the create-station form takes, so a caller that creates
    a station outside this module (the demo onboarding does, 05#3) does not
    have to reach for the private helpers or lose access to what it made.
    """
    _auto_grant_own_station(station_id)
    _load_station_into_session(station_id)


def _render_create_station_form(key_prefix: str) -> None:
    """Render name/description fields and create button."""
    new_name = st.text_input(
        "Station name",
        placeholder="e.g. VKORC1 Screening",
        help=HELP["station"],
        key=f"{key_prefix}_new_station_name",
    )
    new_desc = st.text_input(
        "Description (optional)",
        placeholder="Coumarin analogues vs VKORC1",
        key=f"{key_prefix}_new_station_desc",
    )
    if st.button(
        "Create Docking Station",
        type="primary",
        use_container_width=True,
        key=f"{key_prefix}_create_station_btn",
    ):
        if not new_name.strip():
            st.error("Enter a station name first.")
        else:
            try:
                station_id = create_station(new_name.strip(), new_desc.strip())
                _auto_grant_own_station(station_id)
                _load_station_into_session(station_id)
                st.session_state["_show_onboarding_wizard"] = True
                st.success(f"Created station: {station_id}")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))


def render_station_setup_main() -> str | None:
    """Large main-page setup panel when no station exists yet (or none are
    accessible to the current identity — see Task 1 per-station RBAC)."""
    stations = list_stations()
    accessible_ids = accessible_station_ids([item["id"] for item in stations])
    if accessible_ids:
        return st.session_state.get("active_station")

    st.subheader("Create your first Docking Station")
    if stations:
        st.caption(
            "There are existing stations on this server, but you haven't been granted access "
            "to any of them yet. Create your own below, or ask an Admin for access."
        )
    st.markdown(
        "A **Docking Station** is a separate project folder. Use one station per target or "
        "screening campaign so proteins, ligands, and results never get mixed together."
    )
    _render_create_station_form("main")
    st.info(
        "After you create a station, tabs **1. Setup** through **6. Admin** will unlock. "
        "You can add more stations later from the left sidebar."
    )
    return None


def render_station_selector() -> str | None:
    """Render station picker in the sidebar. Returns active station id or None.

    Station listing is filtered to what the current identity may see (Task 1
    per-station RBAC) — Admins and SSO-off installs see everything
    unrestricted; Manager/Chemist see only their explicit ``station_access``
    grants. All logic below (auto-select-first, stale-selection reset, the
    selectbox itself) operates on this already-filtered ``station_ids``, so
    a restricted user never even sees an inaccessible station's name.
    """
    st.header("Docking Station")
    stations = list_stations()
    accessible_ids = set(accessible_station_ids([item["id"] for item in stations]))
    stations = [item for item in stations if item["id"] in accessible_ids]
    station_ids = [item["id"] for item in stations]

    if "active_station" not in st.session_state:
        st.session_state.active_station = station_ids[0] if station_ids else None
        if st.session_state.active_station:
            set_active_station(st.session_state.active_station)

    if not station_ids:
        st.caption("No stations yet — use the form on the main page to create one.")
        with st.expander("Or create here", expanded=False):
            _render_create_station_form("sidebar")
        return None

    current = st.session_state.get("active_station")
    if current not in station_ids:
        current = station_ids[0]

    selected = st.selectbox(
        "Active station",
        station_ids,
        index=station_ids.index(current),
        format_func=lambda sid: next(
            (f"{s['name']} ({s['id']})" for s in stations if s["id"] == sid),
            sid,
        ),
        help=HELP["station"],
    )

    if selected != st.session_state.get("active_station"):
        _clear_station_ephemeral_state(st.session_state.get("active_station"))
        _load_station_into_session(selected)
        st.rerun()

    meta = load_station_meta(selected)
    if meta.get("description"):
        st.caption(meta["description"])
    st.caption(f"Data folder: `workspaces/{selected}/`")

    with st.expander("Create another station", expanded=False):
        _render_create_station_form("sidebar_extra")

    with st.expander("Quick glossary"):
        st.markdown(GLOSSARY_MARKDOWN)

    if can(Permission.DELETE_STATIONS):
        delete_blockers = station_delete_blockers(selected)
        if delete_blockers:
            st.caption("Station delete is blocked while a job is active.")
            for reason in delete_blockers:
                st.warning(reason)
        if st.button(
            "Delete this station",
            type="secondary",
            use_container_width=True,
            disabled=bool(delete_blockers),
        ):
            st.session_state["_confirm_delete_station"] = selected

        if st.session_state.get("_confirm_delete_station") == selected:
            if delete_blockers:
                st.session_state.pop("_confirm_delete_station", None)
            else:
                st.error(f"Delete station '{selected}' and ALL its data?")
                col_yes, col_no = st.columns(2)
                with col_yes:
                    if st.button("Yes, delete", type="primary"):
                        try:
                            delete_station(selected)
                        except StationBusyError as exc:
                            st.error(str(exc))
                        else:
                            _record_station_event("station_deleted", selected)
                            st.session_state.pop("_confirm_delete_station", None)
                            st.session_state.active_station = None
                            set_active_station(None)
                            clear_paths_cache()
                            st.rerun()
                with col_no:
                    if st.button("Cancel"):
                        st.session_state.pop("_confirm_delete_station", None)
                        st.rerun()

    # Re-sync every rerun — session_state survives refresh but ContextVar/env may not.
    set_active_station(selected)
    return selected

"""Scope-aware results view scope controls."""

from __future__ import annotations

import streamlit as st

from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.ui.components.help_text import HELP
from docking_pro.workflow.results_view import VIEW_SCOPES, latest_run_id
from docking_pro.workflow.run_manager import list_run_history


def render_results_scope_controls(key_prefix: str = "results") -> tuple[str, str | None]:
    """Return (view_scope, selected_run_id)."""
    run_history_enabled = get_tier_manager().is_feature_enabled(Feature.RUN_HISTORY)
    scope_options = ["comparable", "all", "latest"] + (["selected"] if run_history_enabled else [])
    scope = st.radio(
        "Results view",
        options=scope_options,
        format_func=lambda value: {
            "comparable": "Comparable setup",
            "all": "All runs (inspection only)",
            "latest": "Latest run only",
            "selected": "Selected run",
        }[value],
        horizontal=True,
        key=f"{key_prefix}_view_scope",
        help=HELP.get(
            "results_scope",
            "All: full campaign table. Latest: most recent run only. Selected: pick a run folder.",
        ),
    )

    selected_run_id = None
    if scope == "selected" and run_history_enabled:
        history = list_run_history(limit=30)
        run_ids = [item.get("run_id", "") for item in history if item.get("run_id")]
        if run_ids:
            selected_run_id = st.selectbox("Run folder", run_ids, key=f"{key_prefix}_selected_run")
        else:
            st.caption("No run history yet.")
    elif scope == "latest":
        selected_run_id = latest_run_id()
    return scope, selected_run_id


def resolve_scope_from_session(key_prefix: str = "results") -> tuple[str, str | None]:
    """Read results view scope from session state (for tabs without the scope widgets)."""
    scope = st.session_state.get(f"{key_prefix}_view_scope", "comparable")
    if scope == "selected":
        return scope, st.session_state.get(f"{key_prefix}_selected_run")
    if scope == "latest":
        return scope, latest_run_id()
    return scope, None

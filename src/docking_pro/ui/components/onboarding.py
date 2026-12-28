"""First-run onboarding checklist."""

from __future__ import annotations

from typing import Any, Callable

import streamlit as st

from docking_pro.paths import rel
from docking_pro.pipeline.config_utils import (
    active_ligand_names,
    active_receptor_names,
    is_active,
    read_dry_run_passed,
)
from docking_pro.shared.onboarding import (  # noqa: F401 — re-export for Streamlit / tests
    is_onboarding_wizard_pending,
    mark_onboarding_wizard_pending,
    mark_onboarding_wizard_resolved,
)


_SETUP_LABELS = frozenset(
    {
        "Create a Docking Station",
        "Add at least one ligand",
        "Enable an active ligand",
        "Configure a target protein",
        "Enable an active target",
        "Run validation or dry-run",
    }
)


def _checklist_items(master: dict[str, Any], active_station: str | None) -> list[tuple[str, bool, str]]:
    ligands = master.get("ligands") or {}
    receptors = master.get("receptors") or {}
    has_station = bool(active_station)
    has_ligand = len(ligands) > 0
    has_active_ligand = bool(active_ligand_names(ligands))
    has_target = len(receptors) > 0
    has_active_target = bool(active_receptor_names(receptors))
    has_summary = rel("results", "docking_summary_report.txt").is_file() or rel(
        "results", "summary_report.txt"
    ).is_file()
    has_export = rel("results", "docking_pro_export.csv").is_file() or rel(
        "results", "docking_pro_report.pdf"
    ).is_file()
    dry_run_ok = read_dry_run_passed(active_station) if active_station else False

    return [
        ("Create a Docking Station", has_station, "Sidebar → Create Docking Station"),
        ("Add at least one ligand", has_ligand, "Tab 2 · Ligands library"),
        ("Enable an active ligand", has_active_ligand, "Check Active in ligand table"),
        ("Configure a target protein", has_target, "Tab 1 · Target registry"),
        ("Enable an active target", has_active_target, "Check Active in receptor table"),
        ("Run validation or dry-run", dry_run_ok, "Tab 3 · Dry-run validation"),
        ("Complete a docking run", has_summary, "Tab 3 · Start Docking"),
        ("Export CSV or PDF report", has_export, "Tab 5 · Export"),
    ]


def _split_checklist_sections(
    items: list[tuple[str, bool, str]],
) -> tuple[list[tuple[str, bool, str]], list[tuple[str, bool, str]]]:
    """Split checklist into Setup vs After first run (P5-015)."""
    setup = [item for item in items if item[0] in _SETUP_LABELS]
    after = [item for item in items if item[0] not in _SETUP_LABELS]
    return setup, after


def render_onboarding_checklist(master: dict[str, Any], active_station: str | None) -> None:
    """Render a compact getting-started checklist in the sidebar."""
    st.markdown("**What's next?**")
    items = _checklist_items(master, active_station)
    setup, after = _split_checklist_sections(items)
    done_count = 0
    for section_title, section_items in (("Setup", setup), ("After first run", after)):
        st.caption(section_title)
        for label, complete, hint in section_items:
            icon = "✅" if complete else "⬜"
            if complete:
                done_count += 1
            st.markdown(f"{icon} {label}")
            if not complete:
                st.caption(hint)
    total = len(items)
    st.progress(done_count / total if total else 0.0, text=f"{done_count}/{total} complete")

def render_demo_onboarding_wizard(on_demo_loaded: Callable[[], None] | None = None) -> bool:
    """
    Show demo vs empty project choice after station creation.

    Returns True when the wizard should block the rest of the UI this run.
    """
    station_id = st.session_state.get("active_station")
    session_flag = st.session_state.pop("_show_onboarding_wizard", False)
    if session_flag:
        # First time the wizard is triggered this session — persist it to the
        # workspace so it survives a browser refresh before a choice is made.
        mark_onboarding_wizard_pending(station_id)
    elif not is_onboarding_wizard_pending(station_id):
        return False

    st.info("Welcome — choose how to start this Docking Station.")
    col_demo, col_empty = st.columns(2)
    with col_demo:
        st.markdown("**Load demo project**")
        st.caption("VKORC1 with warfarin and aspirin, set up and ready to dock. Run it to see results.")
        if st.button("Load demo project", type="primary", use_container_width=True, key="onboard_demo_btn"):
            if station_id:
                from docking_pro.licensing.rbac import Permission
                from docking_pro.ui.auth import can
                from docking_pro.workspace.demo_loader import (
                    DemoStationNeeded,
                    resolve_demo_target,
                )

                # 05#3: loading the demo used to replace this station's whole
                # library and copy the sample pack over its results. If the
                # station already holds work, the demo goes to a station of its
                # own instead and we switch to it.
                from docking_pro.ui.auth import can_access_station

                try:
                    target_id, created = resolve_demo_target(
                        station_id,
                        include_sample_results=True,
                        allow_create=can(Permission.MANAGE_USERS),
                        can_use=can_access_station,
                    )
                except DemoStationNeeded as exc:
                    st.error(str(exc))
                    return True
                st.session_state["_onboarding_complete"] = True
                mark_onboarding_wizard_resolved(station_id)
                moved = target_id != station_id
                if moved:
                    from docking_pro.ui.components.station_selector import (
                        switch_to_station,
                    )

                    mark_onboarding_wizard_resolved(target_id)
                    switch_to_station(target_id)
                if on_demo_loaded:
                    on_demo_loaded()
                if moved:
                    opened = "a new station" if created else "the example station"
                    st.success(
                        f"Demo project loaded into {opened} ('{target_id}') and opened it, so "
                        "your other station's targets, compounds and results are untouched."
                    )
                else:
                    st.success("Demo project loaded — explore Results, then run your own docking.")
                st.rerun()
    with col_empty:
        st.markdown("**Empty project**")
        st.caption("Start from scratch with your own targets and compounds.")
        if st.button("Start empty", use_container_width=True, key="onboard_empty_btn"):
            st.session_state["_onboarding_complete"] = True
            mark_onboarding_wizard_resolved(station_id)
            st.rerun()
    return True

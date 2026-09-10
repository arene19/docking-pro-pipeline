"""Ligands-tab loader for Library screening presets (Pro+)."""

from __future__ import annotations

from typing import Any

import streamlit as st

from docking_pro.library_presets import DISCLAIMER, list_presets, load_preset_ligands
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.shared.library_presets import merge_preset_into_library  # noqa: F401 — re-export
from docking_pro.ui.components.upgrade_panel import render_upgrade_panel
from docking_pro.ui.session_keys import station_key


def render_library_presets_loader(
    master: dict[str, Any],
    *,
    station_id: str | None = None,
) -> dict[str, Any] | None:
    """Chooser → confirm → add preset ligands to the station library.

    Academic (feature off): short teaser + upgrade CTA; no load.
    Pro+: select a preset, show disclaimer, confirm to merge into ``master["ligands"]``.

    Returns the updated master dict when ligands were added, else ``None``.
    """
    if not get_tier_manager().is_feature_enabled(Feature.LIBRARY_PRESETS):
        st.caption(
            "Academic tier: one-click demo mini-libraries (fragment-like, "
            "drug-like, diversity POC) are available on Pro for workflow setup "
            "and sales demos — not validated screening collections."
        )
        render_upgrade_panel(
            "Library screening presets",
            "Load a named demo mini-library into the station ligand library "
            "in two clicks — useful for POCs and first screens.",
        )
        return None

    presets = list_presets()
    if not presets:
        st.warning("No screening presets are packaged in this install.")
        return None

    labels = {f"{p.title} ({p.n_ligands})": p for p in presets}
    choice = st.selectbox(
        "Screening preset",
        options=list(labels.keys()),
        key=station_key(station_id, "library_preset_sel"),
        help="Demo / example mini-libraries for workflow setup only.",
    )
    meta = labels[choice]

    st.caption(meta.description)
    st.info(DISCLAIMER)

    confirm = st.button(
        f"Add {meta.n_ligands} ligands to library",
        type="primary",
        key=station_key(station_id, "library_preset_add_btn"),
    )
    if not confirm:
        return None

    try:
        rows = load_preset_ligands(meta.id)
    except PermissionError as exc:
        st.error(str(exc))
        return None
    except (KeyError, FileNotFoundError, ValueError) as exc:
        st.error(f"Could not load preset: {exc}")
        return None

    updated = dict(master)
    ligands = dict(updated.get("ligands") or {})
    merged, n_added, n_skipped = merge_preset_into_library(ligands, rows)
    updated["ligands"] = merged

    if n_added == 0 and n_skipped > 0:
        st.warning(
            f"No new ligands added — all {n_skipped} preset ID(s) already in the library."
        )
        return None

    if n_skipped:
        st.success(
            f"Added {n_added} ligand(s) from **{meta.title}**; "
            f"skipped {n_skipped} duplicate ID(s)."
        )
    else:
        st.success(f"Added {n_added} ligand(s) from **{meta.title}**.")

    st.caption(
        f"Library now has {len(merged)} ligand(s) "
        f"(+{n_added} new, {n_skipped} skipped)."
    )
    return updated

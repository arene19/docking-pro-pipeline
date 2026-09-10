"""Receptor prep-quality badges (Meeko / ADFR / OpenBabel) for Run + Results tabs.

Reads only plain JSON (manifest.json / results/receptor_prep.json) — no
dependency on ``docking_pro.pipeline`` internals, so this stays a thin
presentation layer over data already written by the orchestrator.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from docking_pro.shared.receptor_prep import load_receptor_prep_sidecar  # noqa: F401 — re-export

# (icon, label, blurb) — blurb is a terse "what this means" caption, ordered
# best-to-worst fidelity to match the docs/VALIDATION_CHECKLIST.md guidance.
_BADGES: dict[str, tuple[str, str, str]] = {
    "meeko": ("🟢", "Meeko", "Primary toolchain — best atom typing/charges."),
    "adfr": ("🟡", "ADFR", "Secondary fallback — atom typing/charges may differ slightly."),
    "openbabel": (
        "🟠",
        "OpenBabel",
        "Last-resort fallback — lower-fidelity charges, treat scores with extra caution.",
    ),
}
_UNKNOWN_BADGE = ("⚪", "Unknown", "Prep tool not recorded for this run.")


def _target_requires_cofactors(target_name: str, receptors_config: dict[str, Any] | None) -> bool:
    if not receptors_config:
        return False
    entry = receptors_config.get(target_name) or {}
    return bool(entry.get("require_cofactors"))


def render_receptor_prep_badges(
    receptor_prep: dict[str, Any] | None,
    *,
    title: str | None = "Receptor prep quality",
    receptors_config: dict[str, Any] | None = None,
) -> None:
    """Render a terse per-target prep-tool badge line.

    No-ops silently when ``receptor_prep`` is missing/empty so old runs (or
    workspaces where this feature hasn't recorded anything yet) never crash
    the Run/Results tabs — this is purely additive UI.
    """
    if not receptor_prep:
        return

    if title:
        st.markdown(f"**{title}**")

    cofactor_conflicts: list[str] = []

    for target_name in sorted(receptor_prep):
        entry = receptor_prep.get(target_name) or {}
        if not isinstance(entry, dict):
            continue
        tool = str(entry.get("tool", "")).lower()
        icon, label, blurb = _BADGES.get(tool, _UNKNOWN_BADGE)
        st.caption(f"{icon} **{target_name}** — {label} · {blurb}")

        heterogens = entry.get("heterogens_stripped") or []
        if heterogens:
            heterogen_text = ", ".join(str(item) for item in heterogens)
            st.warning(
                f"**{target_name}:** cofactors/metals removed during prep ({heterogen_text}). "
                "Pocket geometry may differ from the crystal structure."
            )
            if _target_requires_cofactors(target_name, receptors_config):
                cofactor_conflicts.append(
                    f"{target_name}: require_cofactors is enabled but {heterogen_text} was stripped"
                )

    for conflict in cofactor_conflicts:
        st.error(
            f"**Cofactor conflict — {conflict}.** "
            "Upload a custom receptor retaining the metal/cofactor, or disable "
            "**Require cofactors/metals** in Setup before docking."
        )

    if any(str((receptor_prep.get(t) or {}).get("tool", "")).lower() != "meeko" for t in receptor_prep):
        st.caption(
            "See `docs/VALIDATION_CHECKLIST.md` for when to trust these scores as-is "
            "vs. re-prep the receptor."
        )

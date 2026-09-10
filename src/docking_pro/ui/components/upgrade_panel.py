"""Customer-facing tier upgrade panels."""

from __future__ import annotations

import streamlit as st

from docking_pro.licensing.tier_manager import ProductTier, get_tier_manager
from docking_pro.shared.upgrade import (  # noqa: F401 — re-export for Streamlit / tests
    TIER_COMPARISON_ROWS,
    UPGRADE_CONTACT_URL,
)


def render_upgrade_panel(feature_name: str, description: str) -> None:
    """Show a Pro upgrade call-to-action with a real contact destination (not a dead end)."""
    manager = get_tier_manager()
    if manager.tier == ProductTier.ENTERPRISE:
        st.info(
            f"**{feature_name}** is unavailable on this Enterprise install. "
            "Contact your administrator if you expected this feature to be enabled."
        )
        return
    st.info(
        f"**{feature_name}** is available on **Arene Docking Pro**. "
        f"{description} "
        "Contact your administrator, or reach out to sales for a license key."
    )
    st.link_button("Upgrade to Pro — contact sales", UPGRADE_CONTACT_URL)


def render_tier_comparison_table() -> None:
    """Compact Academic vs Pro vs Enterprise comparison (sidebar-safe layout)."""
    body = "".join(
        f"<tr><td>{name}</td><td>{aca}</td><td>{pro}</td><td>{ent}</td></tr>"
        for name, aca, pro, ent, _feature in TIER_COMPARISON_ROWS
    )
    st.markdown(
        '<div class="tier-compare-wrap">'
        '<table class="tier-compare-table">'
        "<thead><tr><th>Feature</th><th>Aca</th><th>Pro</th><th>Ent</th></tr></thead>"
        f"<tbody>{body}</tbody>"
        "</table></div>",
        unsafe_allow_html=True,
    )


def render_academic_limits_caption() -> None:
    """Explain Academic tier limits near Run settings."""
    manager = get_tier_manager()
    if manager.tier != ProductTier.ACADEMIC:
        return
    st.caption(
        "Academic tier: Vina scoring only, fpocket pocket detection. "
        "Upgrade to Pro for GNINA, PLIP, batch CSV screening, ensemble docking, and deeper analysis."
    )

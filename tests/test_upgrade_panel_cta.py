"""Tests for upgrade panel CTA destination (deferred audit item #4)."""

from __future__ import annotations

from unittest.mock import patch

from docking_pro.ui.components.upgrade_panel import UPGRADE_CONTACT_URL, render_upgrade_panel


def test_upgrade_contact_url_is_a_real_destination() -> None:
    assert UPGRADE_CONTACT_URL
    assert UPGRADE_CONTACT_URL.startswith("mailto:") or UPGRADE_CONTACT_URL.startswith("http")


@patch("docking_pro.ui.components.upgrade_panel.st")
def test_render_upgrade_panel_renders_link_button_with_destination(mock_st, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    render_upgrade_panel("Run comparison", "Compare two runs.")
    mock_st.info.assert_called_once()
    mock_st.link_button.assert_called_once()
    args, _kwargs = mock_st.link_button.call_args
    assert args[1] == UPGRADE_CONTACT_URL
    assert args[1], "Upgrade CTA must not be a dead end (empty URL)"

"""Tests for onboarding wizard persistence across a browser refresh (deferred audit item #6)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from docking_pro.ui.components.onboarding import (
    is_onboarding_wizard_pending,
    mark_onboarding_wizard_pending,
    mark_onboarding_wizard_resolved,
    render_demo_onboarding_wizard,
)
from docking_pro.workspace.manager import create_station


class _FakeSessionState(dict):
    """Minimal stand-in for st.session_state (attribute access not needed here)."""


def _setup_station(tmp_path, monkeypatch) -> str:
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    station_id = create_station("Refresh Station")
    clear_paths_cache()
    return station_id


def test_mark_pending_then_resolved_round_trip(tmp_path, monkeypatch) -> None:
    station_id = _setup_station(tmp_path, monkeypatch)
    assert is_onboarding_wizard_pending(station_id) is False

    mark_onboarding_wizard_pending(station_id)
    assert is_onboarding_wizard_pending(station_id) is True

    mark_onboarding_wizard_resolved(station_id)
    assert is_onboarding_wizard_pending(station_id) is False


def test_pending_flag_survives_reload_from_disk(tmp_path, monkeypatch) -> None:
    """Simulates a browser refresh: a fresh read from station.yaml (not session_state)
    must still report the wizard as pending until a choice is made."""
    station_id = _setup_station(tmp_path, monkeypatch)
    mark_onboarding_wizard_pending(station_id)

    # A "refresh" only re-reads from disk; it does not carry over session_state.
    assert is_onboarding_wizard_pending(station_id) is True


@patch("docking_pro.ui.components.onboarding.st")
def test_wizard_reappears_after_refresh_when_unresolved(mock_st, tmp_path, monkeypatch) -> None:
    station_id = _setup_station(tmp_path, monkeypatch)

    # First render: station creation sets the session flag.
    mock_st.session_state = _FakeSessionState(active_station=station_id, _show_onboarding_wizard=True)
    mock_st.columns.return_value = (MagicMock(), MagicMock())
    mock_st.button.return_value = False
    shown_first = render_demo_onboarding_wizard()
    assert shown_first is True
    assert is_onboarding_wizard_pending(station_id) is True

    # Simulate a browser refresh: brand new session_state, no _show_onboarding_wizard flag.
    mock_st.session_state = _FakeSessionState(active_station=station_id)
    shown_after_refresh = render_demo_onboarding_wizard()
    assert shown_after_refresh is True, "Onboarding wizard must reappear after a refresh mid-choice"


@patch("docking_pro.ui.components.onboarding.st")
def test_wizard_does_not_reappear_once_resolved(mock_st, tmp_path, monkeypatch) -> None:
    station_id = _setup_station(tmp_path, monkeypatch)
    mark_onboarding_wizard_pending(station_id)
    mark_onboarding_wizard_resolved(station_id)

    mock_st.session_state = _FakeSessionState(active_station=station_id)
    shown = render_demo_onboarding_wizard()
    assert shown is False


@patch("docking_pro.ui.components.onboarding.st")
def test_choosing_empty_project_resolves_wizard(mock_st, tmp_path, monkeypatch) -> None:
    station_id = _setup_station(tmp_path, monkeypatch)

    mock_st.session_state = _FakeSessionState(active_station=station_id, _show_onboarding_wizard=True)
    mock_st.columns.return_value = (MagicMock(), MagicMock())

    def _button_side_effect(label, **kwargs):
        return label == "Start empty"

    mock_st.button.side_effect = _button_side_effect
    render_demo_onboarding_wizard()

    assert is_onboarding_wizard_pending(station_id) is False
    assert mock_st.session_state.get("_onboarding_complete") is True

"""Part A verification — tab nav state + overlay CSS present (no browser required)."""

from __future__ import annotations

from pathlib import Path

from docking_pro.ui.session_keys import station_key
from docking_pro.ui.tab_nav import MAIN_TAB_LABELS, active_main_tab, main_tab_session_key


def test_part_a_styles_suppress_status_widget() -> None:
    css = (Path(__file__).resolve().parents[1] / "src/docking_pro/ui/styles.css").read_text(
        encoding="utf-8"
    )
    assert "stStatusWidget" in css
    assert "opacity: 1 !important" in css


def test_part_a_streamlit_config_minimal_toolbar() -> None:
    cfg = (Path(__file__).resolve().parents[1] / ".streamlit/config.toml").read_text(encoding="utf-8")
    assert 'toolbarMode = "minimal"' in cfg


def test_part_a_tab_labels_cover_workflow() -> None:
    assert MAIN_TAB_LABELS[:4] == ("1. Setup", "2. Ligands", "3. Run", "4. Results")


def test_part_a_tab_switch_state_model() -> None:
    """Simulate Setup → Ligands without index/key fight (radio key owns value)."""

    class _State(dict):
        def get(self, key, default=None):
            return super().get(key, default)

    import docking_pro.ui.tab_nav as tab_nav

    station = "VerifyStation"
    persist = main_tab_session_key(station)
    radio = station_key(station, "main_tab_radio")
    state = _State({persist: "1. Setup", radio: "1. Setup"})
    original = tab_nav.st.session_state
    tab_nav.st.session_state = state
    try:
        assert active_main_tab(station) == "1. Setup"
        state[radio] = "2. Ligands"
        state[persist] = "2. Ligands"
        assert active_main_tab(station) == "2. Ligands"
        state[radio] = "3. Run"
        state[persist] = "3. Run"
        assert active_main_tab(station) == "3. Run"
        state[radio] = "4. Results"
        state[persist] = "4. Results"
        assert active_main_tab(station) == "4. Results"
    finally:
        tab_nav.st.session_state = original

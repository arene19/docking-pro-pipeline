"""Import smoke tests for UI tab navigation helpers."""

from __future__ import annotations

from docking_pro.ui.session_keys import station_key


def test_tab_nav_exports_main_labels() -> None:
    from docking_pro.ui.tab_nav import MAIN_TAB_LABELS, MAIN_TAB_RUN, is_active_main_tab

    assert MAIN_TAB_RUN == "3. Run"
    assert "6. Admin" in MAIN_TAB_LABELS
    assert callable(is_active_main_tab)


def test_main_tab_session_key_is_station_scoped() -> None:
    from docking_pro.ui.tab_nav import active_main_tab, main_tab_session_key

    class _State(dict):
        def get(self, key, default=None):
            return super().get(key, default)

    state = _State()
    state[station_key("Alpha", "main_tab")] = "4. Results"
    state[station_key("Beta", "main_tab")] = "2. Ligands"

    import docking_pro.ui.tab_nav as tab_nav

    original = tab_nav.st.session_state
    tab_nav.st.session_state = state
    try:
        assert active_main_tab("Alpha") == "4. Results"
        assert active_main_tab("Beta") == "2. Ligands"
        assert main_tab_session_key("Alpha") == station_key("Alpha", "main_tab")
    finally:
        tab_nav.st.session_state = original


def test_main_tab_migrates_legacy_global_key() -> None:
    from docking_pro.ui.tab_nav import active_main_tab

    class _State(dict):
        def get(self, key, default=None):
            return super().get(key, default)

    state = _State({"main_tab": "5. Export"})

    import docking_pro.ui.tab_nav as tab_nav

    original = tab_nav.st.session_state
    tab_nav.st.session_state = state
    try:
        assert active_main_tab("LegacyStation") == "5. Export"
        assert state[station_key("LegacyStation", "main_tab")] == "5. Export"
    finally:
        tab_nav.st.session_state = original

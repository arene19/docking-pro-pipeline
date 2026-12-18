"""Tests for the admin-only user management panel (ui/components/user_management.py)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from docking_pro.licensing.rbac import Role, UserIdentity


def _cols(n: int) -> list[MagicMock]:
    return [MagicMock() for _ in range(n)]


@patch("docking_pro.ui.components.user_management.can")
@patch("docking_pro.ui.components.user_management.current_identity")
@patch("docking_pro.ui.components.user_management.st")
def test_sidebar_badge_noop_when_no_identity(mock_st, mock_identity, mock_can) -> None:
    from docking_pro.ui.components.user_management import render_sidebar_pending_badge

    mock_identity.return_value = None

    render_sidebar_pending_badge()

    mock_st.warning.assert_not_called()
    mock_can.assert_not_called()


@patch("docking_pro.ui.components.user_management.can", return_value=False)
@patch("docking_pro.ui.components.user_management.current_identity")
@patch("docking_pro.ui.components.user_management.st")
def test_sidebar_badge_noop_when_not_permitted(mock_st, mock_identity, _mock_can) -> None:
    from docking_pro.ui.components.user_management import render_sidebar_pending_badge

    mock_identity.return_value = UserIdentity(email="chemist@example.com", role=Role.CHEMIST)

    render_sidebar_pending_badge()

    mock_st.warning.assert_not_called()


@patch("docking_pro.ui.components.user_management.count_users_by_role", return_value=3)
@patch("docking_pro.ui.components.user_management.can", return_value=True)
@patch("docking_pro.ui.components.user_management.current_identity")
@patch("docking_pro.ui.components.user_management.st")
def test_sidebar_badge_shows_pending_count_for_admin(mock_st, mock_identity, _mock_can, _mock_count) -> None:
    from docking_pro.ui.components.user_management import render_sidebar_pending_badge

    mock_identity.return_value = UserIdentity(email="admin@example.com", role=Role.ADMIN)

    render_sidebar_pending_badge()

    mock_st.warning.assert_called_once()
    message = mock_st.warning.call_args[0][0]
    assert "3" in message
    assert "6. Admin" in message


@patch("docking_pro.ui.components.user_management.count_users_by_role", return_value=0)
@patch("docking_pro.ui.components.user_management.can", return_value=True)
@patch("docking_pro.ui.components.user_management.current_identity")
@patch("docking_pro.ui.components.user_management.st")
def test_sidebar_badge_silent_when_zero_pending(mock_st, mock_identity, _mock_can, _mock_count) -> None:
    from docking_pro.ui.components.user_management import render_sidebar_pending_badge

    mock_identity.return_value = UserIdentity(email="admin@example.com", role=Role.ADMIN)

    render_sidebar_pending_badge()

    mock_st.warning.assert_not_called()


@patch("docking_pro.ui.components.user_management.current_identity", return_value=None)
@patch("docking_pro.ui.components.user_management.st")
def test_panel_shows_signin_prompt_when_no_identity(mock_st, _mock_identity) -> None:
    from docking_pro.ui.components.user_management import render_user_management_panel

    render_user_management_panel()

    mock_st.info.assert_called_once()
    mock_st.header.assert_not_called()


@patch("docking_pro.ui.components.user_management.can", return_value=False)
@patch("docking_pro.ui.components.user_management.current_identity")
@patch("docking_pro.ui.components.user_management.st")
def test_panel_shows_error_when_not_admin(mock_st, mock_identity, _mock_can) -> None:
    from docking_pro.ui.components.user_management import render_user_management_panel

    mock_identity.return_value = UserIdentity(email="chemist@example.com", role=Role.CHEMIST)

    render_user_management_panel()

    mock_st.error.assert_called_once()
    mock_st.header.assert_not_called()


@patch("docking_pro.ui.components.user_management.list_users")
@patch("docking_pro.ui.components.user_management.can", return_value=True)
@patch("docking_pro.ui.components.user_management.current_identity")
@patch("docking_pro.ui.components.user_management.st")
def test_panel_renders_empty_state_for_admin(mock_st, mock_identity, _mock_can, mock_list_users) -> None:
    from docking_pro.ui.components.user_management import render_user_management_panel

    mock_identity.return_value = UserIdentity(email="admin@example.com", role=Role.ADMIN)
    mock_list_users.return_value = []

    render_user_management_panel()

    mock_st.header.assert_called_once_with("User Management")
    assert any("No pending" in str(call.args[0]) for call in mock_st.caption.call_args_list)


@patch("docking_pro.ui.components.user_management.set_user_role")
@patch("docking_pro.ui.components.user_management.list_users")
@patch("docking_pro.ui.components.user_management.can", return_value=True)
@patch("docking_pro.ui.components.user_management.current_identity")
@patch("docking_pro.ui.components.user_management.st")
def test_panel_approves_pending_user(mock_st, mock_identity, _mock_can, mock_list_users, mock_set_role) -> None:
    from docking_pro.ui.components.user_management import render_user_management_panel

    mock_st.session_state = {"_user_mgmt_widget_rev": 0}
    mock_identity.return_value = UserIdentity(email="admin@example.com", role=Role.ADMIN)
    mock_list_users.return_value = [
        {"email": "newhire@example.com", "role": "pending", "last_login_at": "2026-01-01T00:00:00+00:00"}
    ]
    pending_cols = _cols(3)
    pending_cols[1].selectbox.return_value = "chemist"
    pending_cols[2].button.return_value = True
    all_users_cols = _cols(4)
    all_users_cols[1].selectbox.return_value = "pending"
    all_users_cols[3].button.return_value = False
    mock_st.columns.side_effect = [pending_cols, all_users_cols]

    render_user_management_panel()

    mock_set_role.assert_called_once_with("newhire@example.com", "chemist")
    assert mock_st.session_state["_user_mgmt_widget_rev"] == 1
    mock_st.rerun.assert_called_once()
    pending_cols[1].selectbox.assert_called_once()
    assert pending_cols[1].selectbox.call_args.kwargs["key"].endswith("_v0")


@patch("docking_pro.ui.components.user_management.set_user_role")
@patch("docking_pro.ui.components.user_management.list_users")
@patch("docking_pro.ui.components.user_management.can", return_value=True)
@patch("docking_pro.ui.components.user_management.current_identity")
@patch("docking_pro.ui.components.user_management.st")
def test_panel_save_role_bumps_widget_revision(mock_st, mock_identity, _mock_can, mock_list_users, mock_set_role) -> None:
    from docking_pro.ui.components.user_management import render_user_management_panel

    mock_st.session_state = {"_user_mgmt_widget_rev": 2}
    mock_identity.return_value = UserIdentity(email="admin@example.com", role=Role.ADMIN)
    mock_list_users.return_value = [
        {"email": "chemist@example.com", "role": "chemist", "last_login_at": "2026-01-01T00:00:00+00:00"}
    ]
    cols = _cols(4)
    cols[1].selectbox.return_value = "manager"
    cols[3].button.return_value = True
    mock_st.columns.return_value = cols

    render_user_management_panel()

    mock_set_role.assert_called_once_with("chemist@example.com", "manager")
    assert mock_st.session_state["_user_mgmt_widget_rev"] == 3
    mock_st.rerun.assert_called_once()
    assert cols[1].selectbox.call_args.kwargs["key"].endswith("_v2")


@patch("docking_pro.ui.components.user_management.set_user_role")
@patch("docking_pro.ui.components.user_management.list_users")
@patch("docking_pro.ui.components.user_management.can", return_value=True)
@patch("docking_pro.ui.components.user_management.current_identity")
@patch("docking_pro.ui.components.user_management.st")
def test_panel_blocks_admin_self_demotion(mock_st, mock_identity, _mock_can, mock_list_users, mock_set_role) -> None:
    from docking_pro.ui.components.user_management import render_user_management_panel

    mock_st.session_state = {"_user_mgmt_widget_rev": 0}
    mock_identity.return_value = UserIdentity(email="admin@example.com", role=Role.ADMIN)
    mock_list_users.return_value = [
        {"email": "admin@example.com", "role": "admin", "last_login_at": "2026-01-01T00:00:00+00:00"}
    ]
    mock_st.columns.return_value = _cols(4)
    mock_st.selectbox.return_value = "chemist"
    mock_st.button.return_value = True

    render_user_management_panel()

    mock_set_role.assert_not_called()
    mock_st.warning.assert_called_once()


@patch("docking_pro.ui.components.user_management.count_users_by_role", return_value=1)
@patch("docking_pro.ui.components.user_management.set_user_role")
@patch("docking_pro.ui.components.user_management.list_users")
@patch("docking_pro.ui.components.user_management.can", return_value=True)
@patch("docking_pro.ui.components.user_management.current_identity")
@patch("docking_pro.ui.components.user_management.st")
def test_panel_blocks_demoting_last_admin(
    mock_st, mock_identity, _mock_can, mock_list_users, mock_set_role, _mock_count
) -> None:
    """N-006: demoting another user who is the sole Admin must fail in the UI."""
    from docking_pro.ui.components.user_management import render_user_management_panel

    mock_st.session_state = {"_user_mgmt_widget_rev": 0}
    mock_identity.return_value = UserIdentity(email="operator@example.com", role=Role.ADMIN)
    mock_list_users.return_value = [
        {"email": "sole@example.com", "role": "admin", "last_login_at": "2026-01-01T00:00:00+00:00"}
    ]
    cols = _cols(4)
    cols[1].selectbox.return_value = "manager"
    cols[3].button.return_value = True
    mock_st.columns.return_value = cols

    render_user_management_panel()

    mock_set_role.assert_not_called()
    mock_st.error.assert_called()
    assert any("last Admin" in str(c.args[0]) for c in mock_st.error.call_args_list if c.args)


@patch("docking_pro.ui.components.user_management.set_user_role")
@patch("docking_pro.ui.components.user_management.list_users")
@patch("docking_pro.ui.components.user_management.can", return_value=True)
@patch("docking_pro.ui.components.user_management.current_identity")
@patch("docking_pro.ui.components.user_management.st")
def test_panel_approve_records_role_changed_audit_event(
    mock_st, mock_identity, _mock_can, mock_list_users, mock_set_role, tmp_path, monkeypatch
) -> None:
    from docking_pro.db.workspace_db import init_team_db, query_audit_events
    from docking_pro.paths import get_project_root
    from docking_pro.ui.components.user_management import render_user_management_panel

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    get_project_root.cache_clear()
    init_team_db()

    mock_st.session_state = {"_user_mgmt_widget_rev": 0}
    mock_identity.return_value = UserIdentity(email="admin@example.com", role=Role.ADMIN)
    mock_list_users.return_value = [
        {"email": "newhire@example.com", "role": "pending", "last_login_at": "2026-01-01T00:00:00+00:00"}
    ]
    pending_cols = _cols(3)
    pending_cols[1].selectbox.return_value = "chemist"
    pending_cols[2].button.return_value = True
    all_users_cols = _cols(4)
    all_users_cols[1].selectbox.return_value = "pending"
    all_users_cols[3].button.return_value = False
    mock_st.columns.side_effect = [pending_cols, all_users_cols]

    render_user_management_panel()

    events = query_audit_events(event_type="role_changed")
    assert len(events) == 1


@patch("docking_pro.ui.components.user_management.revoke_station_access")
@patch("docking_pro.ui.components.user_management.grant_station_access")
@patch("docking_pro.ui.components.user_management.list_stations")
@patch("docking_pro.ui.components.user_management.list_granted_station_ids", return_value=frozenset())
@patch("docking_pro.ui.components.user_management.list_users")
@patch("docking_pro.ui.components.user_management.can", return_value=True)
@patch("docking_pro.ui.components.user_management.current_identity")
@patch("docking_pro.ui.components.user_management.st")
def test_station_access_panel_grant_records_audit_event(
    mock_st,
    mock_identity,
    _mock_can,
    mock_list_users,
    _mock_granted,
    mock_list_stations,
    mock_grant,
    _mock_revoke,
    tmp_path,
    monkeypatch,
) -> None:
    from docking_pro.db.workspace_db import init_team_db, query_audit_events
    from docking_pro.paths import get_project_root
    from docking_pro.ui.components.user_management import render_station_access_panel

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    get_project_root.cache_clear()
    init_team_db()

    mock_st.session_state = {"_user_mgmt_widget_rev": 0}
    mock_identity.return_value = UserIdentity(email="admin@example.com", role=Role.ADMIN)
    mock_list_stations.return_value = [{"id": "StationA", "name": "Station A"}]
    mock_list_users.return_value = [
        {"email": "chemist@example.com", "role": "chemist", "last_login_at": "2026-01-01T00:00:00+00:00"}
    ]
    cols = _cols(3)
    cols[1].multiselect.return_value = ["StationA"]
    # 15#3: grants are applied on Save, not on the rerun that renders the panel.
    cols[2].button.return_value = True
    mock_st.columns.return_value = cols

    render_station_access_panel()

    mock_grant.assert_called_once_with("chemist@example.com", "StationA", granted_by="admin@example.com")
    events = query_audit_events(event_type="station_access_granted")
    assert len(events) == 1
    assert "StationA" in events[0]["detail_json"]

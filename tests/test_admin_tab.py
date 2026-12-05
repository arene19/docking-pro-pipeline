"""Smoke tests for the Enterprise Admin tab."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from docking_pro.licensing.rbac import Role, UserIdentity


def _columns_side_effect(spec):
    """Mimic real st.columns(spec): return one MagicMock per requested column,
    whether spec is an int or a list of relative widths — several admin_tab
    sections request different column counts on the same mocked st."""
    count = spec if isinstance(spec, int) else len(spec)
    return [MagicMock() for _ in range(count)]


@patch("docking_pro.ui.components.admin_tab.get_tier_manager")
@patch("docking_pro.ui.components.admin_tab.st")
def test_render_admin_tab_requires_station(mock_st, mock_tier) -> None:
    from docking_pro.ui.components.admin_tab import render_admin_tab

    render_admin_tab(active_station=None, sso_identity=None)

    mock_st.warning.assert_called_once()


@patch("docking_pro.ui.components.admin_tab.list_run_history", return_value=[])
@patch("docking_pro.ui.components.admin_tab.get_tier_manager")
@patch("docking_pro.ui.components.admin_tab.st")
def test_render_admin_tab_shows_compliance_upgrade_on_non_enterprise(
    mock_st,
    mock_tier,
    _mock_history,
) -> None:
    from docking_pro.ui.components.admin_tab import render_admin_tab

    mock_tier.return_value.is_feature_enabled.return_value = False
    mock_st.columns.side_effect = _columns_side_effect

    render_admin_tab(
        active_station="TestStation",
        sso_identity=UserIdentity(email="admin@example.com", role=Role.ADMIN),
    )

    mock_st.info.assert_called()
    assert any("Audit trail" in str(call.args[0]) for call in mock_st.info.call_args_list)


@patch("docking_pro.db.workspace_db.list_team_runs", return_value=[])
@patch("docking_pro.ui.components.admin_tab.render_user_management_panel")
@patch("docking_pro.ui.components.admin_tab.can", return_value=True)
@patch("docking_pro.ui.components.admin_tab.list_run_history", return_value=[])
@patch("docking_pro.ui.components.admin_tab.get_tier_manager")
@patch("docking_pro.ui.components.admin_tab.st")
def test_render_admin_tab_includes_user_management_for_admin(
    mock_st,
    mock_tier,
    _mock_history,
    _mock_can,
    mock_user_panel,
    _mock_team_runs,
) -> None:
    from docking_pro.licensing.tier_manager import Feature
    from docking_pro.ui.components.admin_tab import render_admin_tab

    mock_tier.return_value.is_feature_enabled.side_effect = lambda feature: feature in {
        Feature.AUDIT_TRAIL,
        Feature.RUN_HISTORY,
    }
    mock_st.columns.side_effect = _columns_side_effect
    mock_st.button.return_value = False

    render_admin_tab(
        active_station="TestStation",
        sso_identity=UserIdentity(email="admin@example.com", role=Role.ADMIN),
    )

    mock_user_panel.assert_called_once()
    mock_st.divider.assert_called()


@patch("docking_pro.compliance.audit_trail.load_audit_trail")
@patch("docking_pro.compliance.audit_trail.export_audit_certificate_pdf_bytes", return_value=b"")
@patch("docking_pro.compliance.audit_trail.export_audit_certificate_bytes", return_value=b"")
@patch("docking_pro.db.workspace_db.list_team_runs", return_value=[])
@patch("docking_pro.ui.components.admin_tab.list_run_history")
@patch("docking_pro.ui.components.admin_tab.can", return_value=True)
@patch("docking_pro.ui.components.admin_tab.get_tier_manager")
@patch("docking_pro.ui.components.admin_tab.st")
def test_audit_hashes_hidden_in_expander(
    mock_st,
    mock_tier,
    _mock_can,
    mock_history,
    _mock_team_runs,
    _mock_export_text,
    _mock_export_pdf,
    mock_load_audit,
) -> None:
    from docking_pro.licensing.tier_manager import Feature
    from docking_pro.ui.components.admin_tab import render_admin_tab

    mock_tier.return_value.is_feature_enabled.side_effect = lambda feature: feature == Feature.AUDIT_TRAIL
    mock_tier.return_value.is_enterprise_accessible.return_value = False
    mock_history.return_value = [{"run_id": "run_001"}]
    mock_load_audit.return_value = {
        "hashes": {
            "config_sha256": "abc123",
            "smiles_sha256": "def456",
            "docking_params_sha256": "ghi789",
        }
    }
    expander = MagicMock()
    expander.__enter__ = MagicMock(return_value=expander)
    expander.__exit__ = MagicMock(return_value=False)
    mock_st.expander.return_value = expander
    mock_st.columns.side_effect = _columns_side_effect
    mock_st.button.return_value = False
    mock_st.selectbox.return_value = "run_001"

    render_admin_tab(active_station="TestStation", sso_identity=None)

    mock_st.expander.assert_called_once_with("Integrity hashes (SHA-256)", expanded=False)
    mock_st.json.assert_called_once_with(
        {
            "config_sha256": "abc123",
            "smiles_sha256": "def456",
            "docking_params_sha256": "ghi789",
        }
    )


@patch("docking_pro.db.workspace_db.list_team_runs")
@patch("docking_pro.ui.components.admin_tab.list_run_history", return_value=[])
@patch("docking_pro.ui.components.admin_tab.get_tier_manager")
@patch("docking_pro.ui.components.admin_tab.st")
def test_team_runs_heading_includes_help_popover(
    mock_st,
    mock_tier,
    _mock_history,
    mock_team_runs,
) -> None:
    from docking_pro.licensing.tier_manager import Feature
    from docking_pro.ui.components.admin_tab import render_admin_tab

    mock_tier.return_value.is_feature_enabled.side_effect = lambda feature: feature == Feature.AUDIT_TRAIL
    mock_team_runs.return_value = [
        {
            "run_id": "run_001",
            "station_id": "Beta",
            "user_id": "chemist@example.com",
            "project_name": "Test",
            "status": "completed",
            "started_at": "2026-01-01T00:00:00+00:00",
            "manifest_path": "workspaces/Beta/runs/run_001/manifest.json",
        }
    ]
    mock_st.columns.side_effect = _columns_side_effect
    mock_st.button.return_value = False
    popover = MagicMock()
    popover.__enter__ = MagicMock(return_value=popover)
    popover.__exit__ = MagicMock(return_value=False)
    mock_st.popover.return_value = popover

    render_admin_tab(active_station="TestStation", sso_identity=None)

    # Both "Team runs" and the newer "Audit event export" heading use the
    # same "?" help-popover convention, so this now fires at least twice.
    assert mock_st.popover.call_count >= 1
    for call in mock_st.popover.call_args_list:
        assert call.args == ("?",)
    help_calls = [str(call.args[0]) for call in mock_st.markdown.call_args_list if call.args]
    assert any("run_id" in text for text in help_calls)


# ── Audit event export section (Task 2) ──────────────────────────────────────


@patch("docking_pro.db.workspace_db.list_team_runs", return_value=[])
@patch("docking_pro.ui.components.admin_tab.list_run_history", return_value=[])
@patch("docking_pro.ui.components.admin_tab.can", return_value=False)
@patch("docking_pro.ui.components.admin_tab.get_tier_manager")
@patch("docking_pro.ui.components.admin_tab.st")
def test_audit_export_section_hidden_without_permission(
    mock_st, mock_tier, _mock_can, _mock_history, _mock_team_runs
) -> None:
    from docking_pro.licensing.tier_manager import Feature
    from docking_pro.ui.components.admin_tab import render_admin_tab

    mock_tier.return_value.is_feature_enabled.side_effect = lambda feature: feature == Feature.AUDIT_TRAIL
    mock_st.columns.side_effect = _columns_side_effect

    render_admin_tab(active_station="TestStation", sso_identity=None)

    caption_calls = [str(c.args[0]) for c in mock_st.caption.call_args_list if c.args]
    assert any("Manager or Admin role" in c for c in caption_calls)
    mock_st.date_input.assert_not_called()


@patch("docking_pro.compliance.audit_trail.export_audit_certificate_pdf_bytes", return_value=b"%PDF")
@patch("docking_pro.compliance.audit_trail.export_audit_certificate_bytes", return_value=b"cert")
@patch("docking_pro.compliance.audit_trail.load_audit_trail")
@patch("docking_pro.db.workspace_db.list_team_runs", return_value=[])
@patch("docking_pro.ui.components.admin_tab.list_run_history")
@patch("docking_pro.ui.components.admin_tab.can", return_value=False)
@patch("docking_pro.ui.components.admin_tab.get_tier_manager")
@patch("docking_pro.ui.components.admin_tab.st")
def test_audit_certificate_hidden_for_chemist(
    mock_st,
    mock_tier,
    _mock_can,
    mock_history,
    _mock_team_runs,
    mock_load_audit,
    _mock_export_text,
    _mock_export_pdf,
) -> None:
    """N-005: Chemist without VIEW_AUDIT_TRAIL sees caption only — no download."""
    from docking_pro.licensing.tier_manager import Feature
    from docking_pro.ui.components.admin_tab import render_admin_tab

    mock_tier.return_value.is_feature_enabled.side_effect = lambda feature: feature == Feature.AUDIT_TRAIL
    mock_history.return_value = [{"run_id": "run_001"}]
    mock_load_audit.return_value = {"hashes": {"config_sha256": "abc"}}
    mock_st.columns.side_effect = _columns_side_effect

    render_admin_tab(
        active_station="TestStation",
        sso_identity=UserIdentity(email="chemist@example.com", role=Role.CHEMIST),
    )

    caption_calls = [str(c.args[0]) for c in mock_st.caption.call_args_list if c.args]
    assert any("per-run audit certificates" in c for c in caption_calls)
    mock_st.selectbox.assert_not_called()
    mock_st.download_button.assert_not_called()
    mock_load_audit.assert_not_called()


@patch("docking_pro.compliance.audit_trail.export_audit_certificate_pdf_bytes", return_value=b"%PDF")
@patch("docking_pro.compliance.audit_trail.export_audit_certificate_bytes", return_value=b"cert")
@patch("docking_pro.compliance.audit_trail.load_audit_trail")
@patch("docking_pro.db.workspace_db.list_team_runs", return_value=[])
@patch("docking_pro.ui.components.admin_tab.list_run_history")
@patch("docking_pro.ui.components.admin_tab.can", return_value=True)
@patch("docking_pro.ui.components.admin_tab.get_tier_manager")
@patch("docking_pro.ui.components.admin_tab.st")
def test_audit_certificate_download_for_manager(
    mock_st,
    mock_tier,
    _mock_can,
    mock_history,
    _mock_team_runs,
    mock_load_audit,
    _mock_export_text,
    _mock_export_pdf,
) -> None:
    """N-005: Manager/Admin with VIEW_AUDIT_TRAIL can select and download."""
    from docking_pro.licensing.tier_manager import Feature
    from docking_pro.ui.components.admin_tab import render_admin_tab

    mock_tier.return_value.is_feature_enabled.side_effect = lambda feature: feature == Feature.AUDIT_TRAIL
    mock_tier.return_value.is_enterprise_accessible.return_value = False
    mock_history.return_value = [{"run_id": "run_001"}]
    mock_load_audit.return_value = {"hashes": {}}
    mock_st.columns.side_effect = _columns_side_effect
    mock_st.selectbox.return_value = "run_001"
    mock_st.button.return_value = False

    render_admin_tab(
        active_station="TestStation",
        sso_identity=UserIdentity(email="manager@example.com", role=Role.MANAGER),
    )

    assert any(
        call.args and call.args[0] == "Audit certificate run"
        for call in mock_st.selectbox.call_args_list
    )
    download_labels = [str(c.args[0]) for c in mock_st.download_button.call_args_list if c.args]
    assert any("audit certificate" in label.lower() for label in download_labels)


@patch("docking_pro.compliance.audit_events.summarize_audit_events_integrity", return_value=(1, 1, None))
@patch("docking_pro.compliance.audit_events.export_audit_events_bytes")
@patch("docking_pro.db.workspace_db.list_team_runs", return_value=[])
@patch("docking_pro.ui.components.admin_tab.list_run_history", return_value=[])
@patch("docking_pro.ui.components.admin_tab.can", return_value=True)
@patch("docking_pro.ui.components.admin_tab.get_tier_manager")
@patch("docking_pro.ui.components.admin_tab.st")
def test_audit_export_section_builds_download_when_permitted(
    mock_st, mock_tier, _mock_can, _mock_history, _mock_team_runs, mock_export, _mock_integrity
) -> None:
    from datetime import date

    from docking_pro.licensing.tier_manager import Feature
    from docking_pro.ui.components.admin_tab import render_admin_tab

    mock_tier.return_value.is_feature_enabled.side_effect = lambda feature: feature == Feature.AUDIT_TRAIL
    mock_st.columns.side_effect = _columns_side_effect
    mock_st.date_input.side_effect = [date(2026, 7, 1), date(2026, 7, 8)]
    mock_st.selectbox.return_value = "jsonl"
    mock_st.button.return_value = True
    mock_export.return_value = b'{"event_type": "login_success"}\n'

    render_admin_tab(active_station="TestStation", sso_identity=None)

    mock_export.assert_called_once()
    _, kwargs = mock_export.call_args
    assert kwargs["fmt"] == "jsonl"
    assert "2026-07-01" in kwargs["start"]
    assert "2026-07-08" in kwargs["end"]
    mock_st.download_button.assert_called_once()


# ── Data retention section (Task 1) ──────────────────────────────────────────


@patch("docking_pro.db.workspace_db.list_team_runs", return_value=[])
@patch("docking_pro.ui.components.admin_tab.list_run_history", return_value=[])
@patch("docking_pro.ui.components.admin_tab.can", return_value=False)
@patch("docking_pro.ui.components.admin_tab.get_tier_manager")
@patch("docking_pro.ui.components.admin_tab.st")
def test_retention_section_hidden_without_delete_permission(
    mock_st, mock_tier, _mock_can, _mock_history, _mock_team_runs
) -> None:
    from docking_pro.licensing.tier_manager import Feature
    from docking_pro.ui.components.admin_tab import render_admin_tab

    mock_tier.return_value.is_feature_enabled.side_effect = lambda feature: feature in {
        Feature.AUDIT_TRAIL,
        Feature.RUN_HISTORY,
    }
    mock_st.columns.side_effect = _columns_side_effect

    render_admin_tab(active_station="TestStation", sso_identity=None)

    caption_calls = [str(c.args[0]) for c in mock_st.caption.call_args_list if c.args]
    assert any("delete-stations permission" in c.lower() for c in caption_calls)
    mock_st.number_input.assert_not_called()


@patch("docking_pro.compliance.retention.get_retention_days", return_value=90)
@patch("docking_pro.compliance.retention.preview_retention")
@patch("docking_pro.db.workspace_db.list_team_runs", return_value=[])
@patch("docking_pro.ui.components.admin_tab.list_run_history", return_value=[])
@patch("docking_pro.ui.components.admin_tab.can", return_value=True)
@patch("docking_pro.ui.components.admin_tab.get_tier_manager")
@patch("docking_pro.ui.components.admin_tab.st")
def test_retention_preview_before_confirm_flow(
    mock_st,
    mock_tier,
    _mock_can,
    _mock_history,
    _mock_team_runs,
    mock_preview,
    _mock_retention_days,
) -> None:
    from pathlib import Path

    from docking_pro.compliance.retention import RetentionCandidate, RetentionPreview
    from docking_pro.licensing.tier_manager import Feature
    from docking_pro.ui.components.admin_tab import render_admin_tab

    mock_tier.return_value.is_feature_enabled.side_effect = lambda feature: feature in {
        Feature.AUDIT_TRAIL,
        Feature.RUN_HISTORY,
    }
    mock_st.columns.side_effect = _columns_side_effect
    mock_st.session_state = {}
    mock_st.number_input.return_value = 90
    mock_st.radio.return_value = "All stations"

    def _button_side_effect(*args, **kwargs):
        return kwargs.get("key") == "retention_preview_btn"

    mock_st.button.side_effect = _button_side_effect
    mock_preview.return_value = RetentionPreview(
        retention_days=90,
        candidates=[
            RetentionCandidate(
                station_id="TestStation",
                run_id="run_old",
                run_dir=Path("/tmp/run_old"),
                age_days=95.0,
                status="completed",
                user="alice@example.com",
                project_name="Old project",
                purgeable_bytes=1024,
            )
        ],
    )

    render_admin_tab(active_station="TestStation", sso_identity=None)

    mock_preview.assert_called_once_with(90, station_id=None)
    mock_st.dataframe.assert_called()
    confirm_calls = [
        call
        for call in mock_st.button.call_args_list
        if call.kwargs.get("key") == "retention_confirm_btn"
    ]
    assert confirm_calls

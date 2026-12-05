"""Tests for admin usage dashboard aggregation."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from docking_pro.cloud.usage_stats import (
    build_usage_dashboard,
    collect_cloud_queue_stats,
    compute_average_run_duration_seconds,
)
from docking_pro.db.workspace_db import aggregate_runs_by_user, init_team_db, upsert_run_record
from docking_pro.paths import active_station_context, get_project_root
from docking_pro.workspace.manager import create_station


@pytest.fixture
def usage_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    init_team_db()
    station_a = create_station("UsageA")
    station_b = create_station("UsageB")
    yield station_a, station_b, tmp_path


def test_aggregate_runs_by_user_counts_jobs(usage_workspace) -> None:
    _, _, _ = usage_workspace
    now = datetime.now(timezone.utc)
    upsert_run_record(
        run_id="run_1",
        station_id="UsageA",
        user_id="alice@example.com",
        project_name="P1",
        status="completed",
        manifest_path="workspaces/UsageA/runs/run_1/manifest.json",
    )
    upsert_run_record(
        run_id="run_2",
        station_id="UsageA",
        user_id="alice@example.com",
        project_name="P2",
        status="failed",
        manifest_path="workspaces/UsageA/runs/run_2/manifest.json",
    )
    upsert_run_record(
        run_id="run_3",
        station_id="UsageB",
        user_id="bob@example.com",
        project_name="P3",
        status="completed",
        manifest_path="workspaces/UsageB/runs/run_3/manifest.json",
    )

    rows = aggregate_runs_by_user(
        start=(now - timedelta(days=1)).isoformat(),
        end=(now + timedelta(days=1)).isoformat(),
    )
    by_user = {row["user_id"]: row for row in rows}
    assert by_user["alice@example.com"]["job_count"] == 2
    assert by_user["alice@example.com"]["completed_count"] == 1
    assert by_user["alice@example.com"]["failed_count"] == 1
    assert by_user["bob@example.com"]["job_count"] == 1


def test_collect_cloud_queue_depth_from_metadata(usage_workspace) -> None:
    import time

    station_a, station_b, root = usage_workspace
    now = time.time()
    with active_station_context(station_a):
        jobs_dir = root / "workspaces" / station_a / "results" / "cloud_jobs"
        jobs_dir.mkdir(parents=True, exist_ok=True)
        (jobs_dir / "job_running.json").write_text(
            json.dumps(
                {
                    "job_id": "job_running",
                    "status": "submitted",
                    "poll_status": {"status": "running"},
                    "last_polled_at": now,
                }
            ),
            encoding="utf-8",
        )
        (jobs_dir / "job_queued.json").write_text(
            json.dumps(
                {
                    "job_id": "job_queued",
                    "status": "submitted",
                    "last_polled_at": now,
                }
            ),
            encoding="utf-8",
        )
    with active_station_context(station_b):
        jobs_dir = root / "workspaces" / station_b / "results" / "cloud_jobs"
        jobs_dir.mkdir(parents=True, exist_ok=True)
        (jobs_dir / "job_done.json").write_text(
            json.dumps({"job_id": "job_done", "status": "submitted", "poll_status": {"status": "completed"}}),
            encoding="utf-8",
        )

    stats = collect_cloud_queue_stats()
    assert stats["queue_depth"] == 2
    assert stats["totals"]["running"] == 1
    assert stats["totals"]["queued"] == 1
    assert stats["totals"]["completed"] == 1


def test_compute_average_run_duration_from_manifests(usage_workspace, tmp_path) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "status": "completed",
                "started_at": "2026-07-01T10:00:00+00:00",
                "completed_at": "2026-07-01T11:30:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    avg = compute_average_run_duration_seconds([{"manifest_path": str(manifest_path)}])
    assert avg == pytest.approx(5400.0)


def _columns_side_effect(spec):
    count = spec if isinstance(spec, int) else len(spec)
    return [MagicMock() for _ in range(count)]


@patch("docking_pro.cloud.usage_stats.build_usage_dashboard")
@patch("docking_pro.db.workspace_db.list_team_runs", return_value=[])
@patch("docking_pro.ui.components.admin_tab.list_run_history", return_value=[])
@patch("docking_pro.ui.components.admin_tab.can", return_value=True)
@patch("docking_pro.ui.components.admin_tab.get_tier_manager")
@patch("docking_pro.ui.components.admin_tab.st")
def test_usage_dashboard_renders_with_data(
    mock_st,
    mock_tier,
    _mock_can,
    _mock_history,
    _mock_team_runs,
    mock_build_dashboard,
) -> None:
    from datetime import date

    from docking_pro.licensing.tier_manager import Feature
    from docking_pro.ui.components.admin_tab import render_admin_tab

    mock_tier.return_value.is_feature_enabled.side_effect = lambda feature: feature in {
        Feature.AUDIT_TRAIL,
        Feature.CLOUD_BATCH,
        Feature.RUN_HISTORY,
    }
    mock_st.columns.side_effect = _columns_side_effect
    mock_st.button.return_value = False
    mock_st.date_input.side_effect = lambda *args, **kwargs: {
        "audit_export_start": date(2026, 7, 1),
        "audit_export_end": date(2026, 7, 8),
        "usage_dashboard_start": date(2026, 7, 1),
        "usage_dashboard_end": date(2026, 7, 8),
    }.get(kwargs.get("key"), date(2026, 7, 8))
    mock_build_dashboard.return_value = {
        "total_runs": 5,
        "average_duration_seconds": 120.0,
        "runs_by_user": [{"user_id": "alice@example.com", "job_count": 3}],
        "runs_by_station": [{"station_id": "UsageA", "job_count": 5}],
        "cloud_queue": {"queue_depth": 2, "by_station": {"UsageA": {"queued": 1, "running": 1}}},
        "cost_estimate_note": "No dollar estimates.",
    }

    render_admin_tab(active_station="UsageA", sso_identity=None)

    mock_build_dashboard.assert_called_once()
    mock_st.metric.assert_any_call("Total docking runs", 5)
    mock_st.metric.assert_any_call("Cloud queue depth", 2)
    assert mock_st.dataframe.call_count >= 2


@patch("docking_pro.cloud.usage_stats.build_usage_dashboard")
@patch("docking_pro.db.workspace_db.list_team_runs", return_value=[])
@patch("docking_pro.ui.components.admin_tab.list_run_history", return_value=[])
@patch("docking_pro.ui.components.admin_tab.can", return_value=True)
@patch("docking_pro.ui.components.admin_tab.get_tier_manager")
@patch("docking_pro.ui.components.admin_tab.st")
def test_usage_dashboard_empty_state(
    mock_st,
    mock_tier,
    _mock_can,
    _mock_history,
    _mock_team_runs,
    mock_build_dashboard,
) -> None:
    from datetime import date

    from docking_pro.licensing.tier_manager import Feature
    from docking_pro.ui.components.admin_tab import render_admin_tab

    mock_tier.return_value.is_feature_enabled.side_effect = lambda feature: feature in {
        Feature.AUDIT_TRAIL,
        Feature.CLOUD_BATCH,
        Feature.RUN_HISTORY,
    }
    mock_st.columns.side_effect = _columns_side_effect
    mock_st.button.return_value = False
    mock_st.date_input.side_effect = lambda *args, **kwargs: {
        "audit_export_start": date(2026, 7, 1),
        "audit_export_end": date(2026, 7, 8),
        "usage_dashboard_start": date(2026, 7, 1),
        "usage_dashboard_end": date(2026, 7, 8),
    }.get(kwargs.get("key"), date(2026, 7, 8))
    mock_build_dashboard.return_value = {
        "total_runs": 0,
        "average_duration_seconds": None,
        "runs_by_user": [],
        "runs_by_station": [],
        "cloud_queue": {"queue_depth": 0, "by_station": {}},
        "cost_estimate_note": "No dollar estimates.",
    }

    render_admin_tab(active_station="UsageA", sso_identity=None)

    caption_calls = [str(call.args[0]) for call in mock_st.caption.call_args_list if call.args]
    assert any("No team runs recorded" in text for text in caption_calls)


def test_build_usage_dashboard_integration(usage_workspace) -> None:
    _, _, _ = usage_workspace
    now = datetime.now(timezone.utc)
    upsert_run_record(
        run_id="run_int",
        station_id="UsageA",
        user_id="alice@example.com",
        project_name="Integration",
        status="completed",
        manifest_path="workspaces/UsageA/runs/run_int/manifest.json",
    )
    dashboard = build_usage_dashboard(
        start=(now - timedelta(days=1)).isoformat(),
        end=(now + timedelta(days=1)).isoformat(),
    )
    assert dashboard["total_runs"] == 1
    assert dashboard["cost_estimate_available"] is False
    assert dashboard["runs_by_user"][0]["user_id"] == "alice@example.com"

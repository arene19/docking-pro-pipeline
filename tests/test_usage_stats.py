"""Tests for cloud queue usage statistics."""

from __future__ import annotations

import json
import time

import pytest

from docking_pro.cloud.usage_stats import collect_cloud_queue_stats
from docking_pro.paths import active_station_context, get_project_root
from docking_pro.workspace.manager import create_station


@pytest.fixture
def usage_stats_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    station_id = create_station("StaleStation")
    yield station_id, tmp_path


def test_stale_job_metadata_classified(usage_stats_workspace) -> None:
    station_id, root = usage_stats_workspace
    with active_station_context(station_id):
        jobs_dir = root / "workspaces" / station_id / "results" / "cloud_jobs"
        jobs_dir.mkdir(parents=True, exist_ok=True)
        (jobs_dir / "fresh.json").write_text(
            json.dumps(
                {
                    "job_id": "fresh",
                    "status": "submitted",
                    "poll_status": {"status": "running"},
                    "last_polled_at": time.time(),
                }
            ),
            encoding="utf-8",
        )
        (jobs_dir / "stale.json").write_text(
            json.dumps(
                {
                    "job_id": "stale",
                    "status": "submitted",
                    "poll_status": {"status": "running"},
                    "last_polled_at": time.time() - (25 * 3600),
                }
            ),
            encoding="utf-8",
        )
        (jobs_dir / "never_polled.json").write_text(
            json.dumps({"job_id": "never_polled", "status": "submitted"}),
            encoding="utf-8",
        )

    stats = collect_cloud_queue_stats()
    assert stats["totals"]["running"] == 1
    assert stats["totals"]["stale"] == 2
    jobs = {row["job_id"]: row for row in stats["jobs"]}
    assert jobs["fresh"]["stale"] is False
    assert jobs["stale"]["stale"] is True
    assert jobs["never_polled"]["stale"] is True
    assert jobs["stale"]["last_polled_at"] is not None

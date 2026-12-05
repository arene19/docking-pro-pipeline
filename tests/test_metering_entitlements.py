"""Seat / job entitlements — parse + enforce (Feature.IDENTITY_METERING)."""

from __future__ import annotations

import json

import pytest

from docking_pro.db.workspace_db import init_team_db, set_user_role, upsert_run_record, upsert_user
from docking_pro.identity_gov.entitlements import load_entitlements
from docking_pro.identity_gov.metering import (
    assert_can_add_seat,
    assert_can_start_job,
    count_billable_seats,
    count_jobs_this_utc_month,
    metering_summary,
)
from docking_pro.paths import get_project_root


@pytest.fixture
def team_root(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SEATS", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_JOBS_PER_MONTH", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    get_project_root.cache_clear()
    init_team_db()
    yield tmp_path
    get_project_root.cache_clear()


def test_unlimited_default(team_root, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    entitlements = load_entitlements()
    assert entitlements.seats is None
    assert entitlements.jobs_per_month is None
    assert entitlements.metering_enabled is False
    assert_can_add_seat()
    assert_can_start_job()
    summary = metering_summary()
    assert summary["seats_limit"] is None
    assert summary["jobs_limit"] is None
    assert summary["enforcement_active"] is False


def test_load_entitlements_from_scalar_env(team_root, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SEATS", "5")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_JOBS_PER_MONTH", "100")
    entitlements = load_entitlements()
    assert entitlements.seats == 5
    assert entitlements.jobs_per_month == 100
    assert entitlements.metering_enabled is True


def test_load_entitlements_from_json_blob_and_file(team_root, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv(
        "DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON",
        json.dumps({"seats": 3, "jobs_per_month": 10, "metering": True}),
    )
    assert load_entitlements().seats == 3

    path = tmp_path / "ents.json"
    path.write_text(json.dumps({"seats": 7, "jobs_per_month": 0}), encoding="utf-8")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", str(path))
    ents = load_entitlements()
    assert ents.seats == 7
    assert ents.jobs_per_month is None  # 0 = unlimited


def test_zero_env_means_unlimited(team_root, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SEATS", "0")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_JOBS_PER_MONTH", "0")
    ents = load_entitlements()
    assert ents.seats is None
    assert ents.jobs_per_month is None


def test_feature_off_skips_enforcement(team_root, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SEATS", "1")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_JOBS_PER_MONTH", "1")
    upsert_user(email="a@example.com", role="admin", touch_login=True)
    upsert_user(email="b@example.com", role="chemist", touch_login=True)
    # Two billable seats + 1 job already beyond limit — but Pro has no IDENTITY_METERING.
    assert count_billable_seats() == 2
    assert_can_add_seat()
    upsert_run_record(
        run_id="r1",
        station_id="S",
        user_id="a@example.com",
        project_name="P",
        status="completed",
        manifest_path="m.json",
    )
    assert count_jobs_this_utc_month() == 1
    assert_can_start_job()


def test_seat_block_on_promote(team_root, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SEATS", "1")
    upsert_user(email="admin@example.com", role="admin", touch_login=True)
    upsert_user(email="pending@example.com", role="pending", touch_login=True)
    assert count_billable_seats() == 1
    with pytest.raises(PermissionError, match="seat limit"):
        assert_can_add_seat()
    with pytest.raises(PermissionError, match="seat limit"):
        set_user_role("pending@example.com", "chemist")
    assert get_user_role("pending@example.com") == "pending"


def test_seat_allows_lateral_billable_change(team_root, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SEATS", "1")
    upsert_user(email="only@example.com", role="chemist", touch_login=True)
    set_user_role("only@example.com", "manager")  # no new seat
    assert get_user_role("only@example.com") == "manager"


def test_job_block(team_root, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_JOBS_PER_MONTH", "2")
    for i in range(2):
        upsert_run_record(
            run_id=f"run_{i}",
            station_id="S",
            user_id="u@example.com",
            project_name="P",
            status="in_progress",
            manifest_path=f"m{i}.json",
        )
    assert count_jobs_this_utc_month() == 2
    with pytest.raises(PermissionError, match="Monthly job limit"):
        assert_can_start_job()


def test_metering_summary_and_usage_dashboard(team_root, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SEATS", "10")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_JOBS_PER_MONTH", "50")
    upsert_user(email="a@example.com", role="admin", touch_login=True)
    upsert_user(email="c@example.com", role="chemist", touch_login=True)
    upsert_run_record(
        run_id="run_x",
        station_id="S",
        user_id="a@example.com",
        project_name="P",
        status="completed",
        manifest_path="m.json",
    )
    summary = metering_summary()
    assert summary["seats_used"] == 2
    assert summary["seats_limit"] == 10
    assert summary["jobs_used"] == 1
    assert summary["jobs_limit"] == 50
    assert summary["enforcement_active"] is True

    from docking_pro.cloud.usage_stats import build_usage_dashboard

    dash = build_usage_dashboard()
    assert dash["seats_used"] == 2
    assert dash["seats_limit"] == 10
    assert dash["jobs_used"] == 1
    assert dash["jobs_limit"] == 50


def get_user_role(email: str) -> str:
    from docking_pro.db.workspace_db import get_user

    row = get_user(email)
    assert row is not None
    return str(row["role"])

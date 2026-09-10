"""Seat / job metering counters and enforce helpers.

Extends Admin usage signals; does not replace ``cloud/usage_stats.py``.
Enforcement runs only when ``Feature.IDENTITY_METERING`` is enabled (Enterprise)
and a seat and/or jobs quota is configured.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from docking_pro.identity_gov.entitlements import LicenseEntitlements, load_entitlements

logger = logging.getLogger(__name__)

BILLABLE_ROLES: frozenset[str] = frozenset({"admin", "manager", "chemist"})


def _metering_feature_on() -> bool:
    from docking_pro.licensing.tier_manager import Feature, get_tier_manager

    return get_tier_manager().is_feature_enabled(Feature.IDENTITY_METERING)


def metering_enforcement_active() -> bool:
    """True when Enterprise Identity metering may refuse seats/jobs."""
    if not _metering_feature_on():
        return False
    entitlements = load_entitlements()
    return entitlements.metering_enabled or (
        entitlements.seats is not None or entitlements.jobs_per_month is not None
    )


def count_billable_seats() -> int:
    """Count users with role in {admin, manager, chemist}."""
    from docking_pro.db.workspace_db import count_users_by_role

    return sum(count_users_by_role(role) for role in sorted(BILLABLE_ROLES))


def count_jobs_this_utc_month() -> int:
    """Count pipeline starts recorded in the team ``runs`` table this UTC month.

    A start is any row with ``started_at`` in ``[month_start, now]`` — including
    in-progress, completed, and failed runs (successful *starts*, not outcomes).
    """
    from docking_pro.db.workspace_db import query_team_runs_unscoped

    now = datetime.now(timezone.utc)
    month_start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
    runs = query_team_runs_unscoped(
        start=month_start.isoformat(),
        end=now.isoformat(),
    )
    return len(runs)


def assert_can_add_seat() -> None:
    """Raise PermissionError when adding a billable seat would exceed quota.

    No-op when ``Feature.IDENTITY_METERING`` is off or seats are unlimited.
    """
    if not metering_enforcement_active():
        return
    entitlements = load_entitlements()
    limit = entitlements.seats
    if limit is None:
        return
    used = count_billable_seats()
    if used >= limit:
        raise PermissionError(
            f"License seat limit reached ({used}/{limit} seats in use). "
            "Demote or remove a billable user (admin/manager/chemist), or raise "
            "DOCKING_PRO_LICENSE_SEATS / entitlements JSON, before approving another."
        )


def assert_can_start_job() -> None:
    """Raise PermissionError when monthly job quota is exhausted.

    No-op when ``Feature.IDENTITY_METERING`` is off or jobs_per_month is unlimited.
    Call before pipeline work begins (never mid-run).
    """
    if not metering_enforcement_active():
        return
    entitlements = load_entitlements()
    limit = entitlements.jobs_per_month
    if limit is None:
        return
    used = count_jobs_this_utc_month()
    if used >= limit:
        raise PermissionError(
            f"Monthly job limit reached ({used}/{limit} jobs this UTC month). "
            "Wait until next month or raise DOCKING_PRO_LICENSE_JOBS_PER_MONTH / "
            "entitlements JSON before starting another pipeline run."
        )


def record_job_start(run_id: str, user: str | None = None) -> None:
    """Best-effort hook after a pipeline start is accepted.

    Job volume is counted from the team ``runs`` table
    (:func:`count_jobs_this_utc_month`); this exists for logging / future side
    effects and must never raise into the pipeline.
    """
    try:
        logger.debug(
            "metering job start recorded run_id=%s user=%s",
            run_id,
            user or "",
        )
    except Exception:  # noqa: BLE001 — never break the run
        pass


def metering_summary() -> dict[str, Any]:
    """Lightweight summary for Admin wiring (seats/jobs used vs limits)."""
    entitlements: LicenseEntitlements = load_entitlements()
    feature_on = _metering_feature_on()
    seats_used: int | None = None
    jobs_used: int | None = None
    if feature_on:
        try:
            seats_used = count_billable_seats()
        except Exception:  # noqa: BLE001
            seats_used = None
        try:
            jobs_used = count_jobs_this_utc_month()
        except Exception:  # noqa: BLE001
            jobs_used = None
    return {
        "seats_limit": entitlements.seats,
        "jobs_limit": entitlements.jobs_per_month,
        "metering_enabled": entitlements.metering_enabled and feature_on,
        "feature_enabled": feature_on,
        "seats_used": seats_used,
        "jobs_used": jobs_used,
        "enforcement_active": metering_enforcement_active(),
    }

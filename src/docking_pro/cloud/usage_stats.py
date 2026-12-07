"""Admin usage aggregation for cloud-batch and team-run visibility."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Iterable
from typing import Any

from docking_pro.db.workspace_db import aggregate_runs_by_station, aggregate_runs_by_user, query_team_runs_unscoped
from docking_pro.paths import active_station_context, rel
from docking_pro.workspace.manager import list_stations

_QUEUE_ACTIVE_STATUSES = frozenset({"submitted", "submitted_stub", "running"})
_TERMINAL_RUN_STATUSES = frozenset({"completed", "failed", "partial"})
_STALE_POLL_SECONDS = 24 * 3600


def _parse_iso_timestamp(raw: str | None) -> datetime | None:
    candidate = (raw or "").strip()
    if not candidate:
        return None
    try:
        return datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    except ValueError:
        return None


def _cloud_job_queue_state(record: dict[str, Any]) -> str | None:
    poll_status = record.get("poll_status")
    if isinstance(poll_status, dict):
        status = str(poll_status.get("status") or "").strip().lower()
        if status:
            return status
    status = str(record.get("status") or "").strip().lower()
    return status or None


def _cloud_job_poll_age_seconds(record: dict[str, Any]) -> float | None:
    raw = record.get("last_polled_at")
    if raw is None:
        return None
    try:
        return time.time() - float(raw)
    except (TypeError, ValueError):
        return None


def _is_stale_cloud_job(record: dict[str, Any]) -> bool:
    state = _cloud_job_queue_state(record)
    if state in {"completed", "failed"}:
        return False
    age = _cloud_job_poll_age_seconds(record)
    if age is None:
        return True
    return age > _STALE_POLL_SECONDS


def collect_cloud_queue_stats(station_ids: Iterable[str] | None = None) -> dict[str, Any]:
    """Scan stations' ``results/cloud_jobs`` metadata for queue depth.

    ``station_ids=None`` scans every station; otherwise only those stations,
    and job rows that name any other station are dropped.
    """
    allowed = None if station_ids is None else frozenset(station_ids)
    by_station: dict[str, dict[str, int]] = {}
    job_details: list[dict[str, Any]] = []
    totals = {"queued": 0, "running": 0, "completed": 0, "failed": 0, "stale": 0, "other": 0}

    for station in list_stations():
        station_id = station["id"]
        if allowed is not None and station_id not in allowed:
            continue
        with active_station_context(station_id):
            jobs_dir = rel("results", "cloud_jobs")
            if not jobs_dir.is_dir():
                continue
            station_counts = {"queued": 0, "running": 0, "completed": 0, "failed": 0, "stale": 0, "other": 0}
            for path in sorted(jobs_dir.glob("*.json")):
                try:
                    record = json.loads(path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    station_counts["other"] += 1
                    totals["other"] += 1
                    continue
                if _is_stale_cloud_job(record):
                    bucket = "stale"
                else:
                    state = _cloud_job_queue_state(record)
                    if state in {"running"}:
                        bucket = "running"
                    elif state in {"completed"}:
                        bucket = "completed"
                    elif state in {"failed"}:
                        bucket = "failed"
                    elif state in _QUEUE_ACTIVE_STATUSES:
                        bucket = "queued"
                    else:
                        bucket = "other"
                job_station = record.get("station_id") or station_id
                if allowed is not None and job_station not in allowed:
                    continue
                station_counts[bucket] += 1
                totals[bucket] += 1
                job_details.append(
                    {
                        "job_id": record.get("job_id", path.stem),
                        "station_id": job_station,
                        "backend": record.get("backend", "slurm"),
                        "status": _cloud_job_queue_state(record) or record.get("status"),
                        "last_polled_at": record.get("last_polled_at"),
                        "stale": bucket == "stale",
                    }
                )
            if any(station_counts.values()):
                by_station[station_id] = station_counts

    return {
        "totals": totals,
        "by_station": by_station,
        "queue_depth": totals["queued"] + totals["running"],
        "jobs": job_details,
    }


def compute_average_run_duration_seconds(
    runs: list[dict[str, Any]],
) -> float | None:
    """Compute mean run duration from on-disk manifests (seconds)."""
    durations: list[float] = []
    for row in runs:
        manifest_path = Path(str(row.get("manifest_path") or ""))
        if not manifest_path.is_file():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        status = str(manifest.get("status") or "")
        if status not in _TERMINAL_RUN_STATUSES:
            continue
        started = _parse_iso_timestamp(str(manifest.get("started_at") or ""))
        completed = _parse_iso_timestamp(str(manifest.get("completed_at") or ""))
        if started is None or completed is None:
            continue
        delta = (completed - started).total_seconds()
        if delta >= 0:
            durations.append(delta)
    if not durations:
        return None
    return sum(durations) / len(durations)


def _aggregate_runs(runs: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    """In-memory twin of ``aggregate_runs_by_user`` / ``aggregate_runs_by_station``."""
    groups: dict[Any, dict[str, Any]] = {}
    for row in runs:
        group_key = row.get(key)
        entry = groups.setdefault(
            group_key, {key: group_key, "job_count": 0, "completed_count": 0, "failed_count": 0}
        )
        entry["job_count"] += 1
        if row.get("status") == "completed":
            entry["completed_count"] += 1
        elif row.get("status") == "failed":
            entry["failed_count"] += 1
    return sorted(groups.values(), key=lambda entry: entry["job_count"], reverse=True)


def build_usage_dashboard(
    *,
    start: str | None = None,
    end: str | None = None,
    station_ids: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Aggregate admin usage metrics for the selected time window.

    ``station_ids=None`` covers the whole install (Admins, RBAC off). Otherwise
    run counts, per-user / per-station aggregates and the cloud queue cover
    only those stations, so a Manager sees nothing from stations they are not
    granted.
    """
    runs = query_team_runs_unscoped(start=start, end=end)
    if station_ids is not None:
        allowed = frozenset(station_ids)
        runs = [row for row in runs if row.get("station_id") in allowed]
        runs_by_user = _aggregate_runs(runs, "user_id")
        runs_by_station = _aggregate_runs(runs, "station_id")
        queue_stats = collect_cloud_queue_stats(allowed)
    else:
        runs_by_user = aggregate_runs_by_user(start=start, end=end)
        runs_by_station = aggregate_runs_by_station(start=start, end=end)
        queue_stats = collect_cloud_queue_stats()
    avg_duration = compute_average_run_duration_seconds(runs)
    metering: dict[str, Any] = {}
    try:
        from docking_pro.identity_gov.metering import metering_summary

        metering = metering_summary()
    except Exception:  # noqa: BLE001 — dashboard must stay available without pack
        metering = {}
    return {
        "window": {"start": start, "end": end},
        "total_runs": len(runs),
        "runs_by_user": runs_by_user,
        "runs_by_station": runs_by_station,
        "average_duration_seconds": avg_duration,
        "cloud_queue": queue_stats,
        "cost_estimate_available": False,
        "cost_estimate_note": (
            "Dollar-cost estimation requires instance-type and billing-duration metadata "
            "not captured by the current AWS Batch integration. Job counts and queue depth "
            "are shown instead; Cost Explorer integration is a separate follow-up."
        ),
        # License metering signals (Enterprise Identity pack) — Chat 4 wires UI.
        "seats_used": metering.get("seats_used"),
        "seats_limit": metering.get("seats_limit"),
        "jobs_used": metering.get("jobs_used"),
        "jobs_limit": metering.get("jobs_limit"),
        "metering": metering,
    }


def default_usage_window() -> tuple[str, str]:
    """Return ISO-8601 start/end for the current UTC month-to-date window."""
    today = datetime.now(timezone.utc).date()
    start = datetime.combine(today.replace(day=1), datetime.min.time(), tzinfo=timezone.utc).isoformat()
    end = datetime.combine(today, datetime.max.time().replace(microsecond=0), tzinfo=timezone.utc).isoformat()
    return start, end

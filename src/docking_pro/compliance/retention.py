"""Enterprise data-retention policy — purge bulk run artifacts, preserve audit tombstones.

Per-run ``audit.jsonl`` (HMAC-signed fingerprints), ``esign.jsonl`` (Part 11
e-signature records), ``manifest.json`` (run metadata), and
``config_snapshot.yaml`` (immutable inputs) survive a purge so GLP-style
provenance remains even after docked poses and logs are reclaimed.

Legal holds (``compliance.pack.retention_policy``) exclude held station/run
pairs from :func:`preview_retention` / :func:`apply_retention_policy`. The
hold check fails closed: if the hold store cannot be read, discovery and
purge raise :class:`LegalHoldCheckError` and nothing is deleted.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docking_pro.compliance.audit_trail import _AUDIT_HEAD, _AUDIT_JSONL
from docking_pro.compliance.pack.esign import _ESIGN_JSONL
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import active_station_context, rel
from docking_pro.workflow.run_manager import write_run_manifest
from docking_pro.workspace.manager import list_stations

logger = get_logger(__name__)

# Compliance records that must outlive a purge. The names are the writers'
# own constants, so a rename there cannot silently drop a file from this list.
_PRESERVED_FILENAMES = frozenset(
    # _AUDIT_HEAD is what makes tail truncation of audit.jsonl detectable;
    # purging it would leave the preserved log unverifiable.
    {"manifest.json", "config_snapshot.yaml", _AUDIT_JSONL, _AUDIT_HEAD, _ESIGN_JSONL}
)
_RETENTION_ENV = "DOCKING_PRO_RETENTION_DAYS"


class LegalHoldCheckError(RuntimeError):
    """Whether a run is on legal hold could not be determined; nothing was purged."""


def _is_on_legal_hold(station_id: str, run_id: str) -> bool:
    """Legal-hold check that fails closed.

    Any failure (an unreadable or corrupt hold store, an import error) raises
    :class:`LegalHoldCheckError` instead of answering "not held": a hold that
    cannot be read must block the purge, not wave it through.
    """
    try:
        from docking_pro.compliance.pack.retention_policy import is_on_hold

        return is_on_hold(station_id, run_id)
    except Exception as exc:  # noqa: BLE001 — any failure blocks the purge
        logger.error("Legal-hold check failed for %s/%s: %s", station_id, run_id, exc)
        raise LegalHoldCheckError(
            f"Retention purge stopped: could not check legal holds for {station_id}/{run_id} "
            f"({exc}). Fix or restore workspaces/_compliance/legal_holds.json and retry."
        ) from exc


@dataclass(frozen=True)
class RetentionCandidate:
    """A run folder eligible for bulk-artifact purge."""

    station_id: str
    run_id: str
    run_dir: Path
    age_days: float
    status: str
    user: str | None
    project_name: str | None
    purgeable_bytes: int


@dataclass
class RetentionPreview:
    retention_days: int
    candidates: list[RetentionCandidate] = field(default_factory=list)

    @property
    def total_purgeable_bytes(self) -> int:
        return sum(item.purgeable_bytes for item in self.candidates)


@dataclass
class PurgeResult:
    station_id: str
    run_id: str
    deleted_paths: list[str] = field(default_factory=list)
    bytes_freed: int = 0


@dataclass
class RetentionApplyResult:
    retention_days: int
    dry_run: bool
    purged: list[PurgeResult] = field(default_factory=list)
    skipped_run_ids: list[str] = field(default_factory=list)
    skipped_legal_hold: list[str] = field(default_factory=list)

    @property
    def total_bytes_freed(self) -> int:
        return sum(item.bytes_freed for item in self.purged)


def get_retention_days() -> int | None:
    """Return configured retention threshold in days, or ``None`` when disabled."""
    raw = os.environ.get(_RETENTION_ENV, "").strip()
    if not raw:
        return None
    try:
        days = int(raw)
    except ValueError:
        return None
    return days if days > 0 else None


def _parse_manifest_timestamp(manifest: dict[str, Any]) -> datetime | None:
    for key in ("completed_at", "started_at"):
        raw = str(manifest.get(key) or "").strip()
        if not raw:
            continue
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            continue
    return None


def _run_age_days(run_dir: Path, manifest: dict[str, Any], *, now: datetime | None = None) -> float:
    reference = now or datetime.now(timezone.utc)
    started = _parse_manifest_timestamp(manifest)
    if started is None:
        started = datetime.fromtimestamp(run_dir.stat().st_mtime, tz=timezone.utc)
    delta = reference - started
    return max(delta.total_seconds() / 86400.0, 0.0)


def _purgeable_bytes(run_dir: Path) -> int:
    total = 0
    for item in run_dir.iterdir():
        if item.name in _PRESERVED_FILENAMES:
            continue
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                pass
        elif item.is_dir():
            for path in item.rglob("*"):
                if path.is_file():
                    try:
                        total += path.stat().st_size
                    except OSError:
                        pass
    return total


def _iter_station_ids(station_id: str | None) -> list[str]:
    if station_id:
        return [station_id]
    return [item["id"] for item in list_stations()]


def _load_manifest(run_dir: Path) -> dict[str, Any] | None:
    manifest_path = run_dir / "manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        return json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def find_eligible_runs(
    retention_days: int,
    *,
    station_id: str | None = None,
    now: datetime | None = None,
) -> list[RetentionCandidate]:
    """Return runs at or beyond the retention threshold (inclusive boundary)."""
    if retention_days <= 0:
        return []

    candidates: list[RetentionCandidate] = []
    for sid in _iter_station_ids(station_id):
        with active_station_context(sid):
            runs_dir = rel("runs")
            if not runs_dir.is_dir():
                continue
            for run_dir in sorted(runs_dir.glob("run_*")):
                if not run_dir.is_dir():
                    continue
                manifest = _load_manifest(run_dir)
                if manifest is None:
                    continue
                status = str(manifest.get("status") or "unknown")
                if status == "in_progress":
                    continue
                if manifest.get("artifacts_purged"):
                    continue
                age_days = _run_age_days(run_dir, manifest, now=now)
                if age_days < retention_days:
                    continue
                if _is_on_legal_hold(sid, run_dir.name):
                    continue
                purgeable = _purgeable_bytes(run_dir)
                if purgeable <= 0:
                    continue
                candidates.append(
                    RetentionCandidate(
                        station_id=sid,
                        run_id=run_dir.name,
                        run_dir=run_dir,
                        age_days=round(age_days, 2),
                        status=status,
                        user=manifest.get("user"),
                        project_name=manifest.get("project_name"),
                        purgeable_bytes=purgeable,
                    )
                )
    return candidates


def preview_retention(
    retention_days: int,
    *,
    station_id: str | None = None,
    now: datetime | None = None,
) -> RetentionPreview:
    """Build a dry-run preview of runs that would be purged (legal holds excluded)."""
    return RetentionPreview(
        retention_days=retention_days,
        candidates=find_eligible_runs(retention_days, station_id=station_id, now=now),
    )


def purge_run_bulk_artifacts(run_dir: Path) -> PurgeResult:
    """Delete bulk artifacts in a run folder; preserve audit/manifest tombstones."""
    deleted_paths: list[str] = []
    bytes_freed = 0
    station_id = run_dir.parent.parent.name if run_dir.parent.name == "runs" else ""

    for item in sorted(run_dir.iterdir(), key=lambda path: path.name):
        if item.name in _PRESERVED_FILENAMES:
            continue
        if item.is_dir():
            dir_bytes = sum(
                path.stat().st_size
                for path in item.rglob("*")
                if path.is_file()
            )
            shutil.rmtree(item)
            bytes_freed += dir_bytes
            deleted_paths.append(str(item))
        elif item.is_file():
            try:
                bytes_freed += item.stat().st_size
            except OSError:
                pass
            item.unlink(missing_ok=True)
            deleted_paths.append(str(item))

    manifest_path = run_dir / "manifest.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            manifest = {"run_id": run_dir.name}
        manifest["artifacts_purged"] = True
        manifest["purged_at"] = datetime.now(timezone.utc).isoformat()
        write_run_manifest(run_dir, manifest)

    return PurgeResult(
        station_id=station_id,
        run_id=run_dir.name,
        deleted_paths=deleted_paths,
        bytes_freed=bytes_freed,
    )


def apply_retention_policy(
    retention_days: int,
    *,
    station_id: str | None = None,
    run_ids: frozenset[str] | None = None,
    dry_run: bool = False,
    now: datetime | None = None,
) -> RetentionApplyResult:
    """Apply the retention policy to eligible runs (or a confirmed subset).

    Candidates on legal hold are omitted from the preview and never purged.
    When ``run_ids`` is provided, held ids appear in ``skipped_legal_hold``
    (and also in ``skipped_run_ids`` when they were requested but ineligible).

    On an audited tier under ``DOCKING_PRO_AUDIT_STRICT=1`` with no audit signing key a
    real purge is refused before anything is deleted: every caller audits the purge
    afterwards, and that record cannot be signed. A dry run deletes nothing, so it is not refused.
    """
    if not dry_run and get_tier_manager().is_feature_enabled(Feature.AUDIT_TRAIL):
        from docking_pro.compliance.audit_events import refuse_if_audit_unsigned_under_strict

        refuse_if_audit_unsigned_under_strict()
    preview = preview_retention(retention_days, station_id=station_id, now=now)
    selected = preview.candidates
    skipped_hold: list[str] = []
    if run_ids is not None:
        # Surface holds for requested ids that age-eligible discovery skipped.
        for sid in _iter_station_ids(station_id):
            for rid in sorted(run_ids):
                if _is_on_legal_hold(sid, rid):
                    skipped_hold.append(rid)
        skipped_hold = sorted(set(skipped_hold))
        selected = [item for item in selected if item.run_id in run_ids]
        skipped = sorted(run_ids - {item.run_id for item in selected})
    else:
        skipped = []

    purged: list[PurgeResult] = []
    if not dry_run:
        for candidate in selected:
            # Re-check hold at apply time in case a hold was placed after preview.
            if _is_on_legal_hold(candidate.station_id, candidate.run_id):
                skipped_hold.append(candidate.run_id)
                continue
            try:
                purged.append(purge_run_bulk_artifacts(candidate.run_dir))
            except OSError as exc:
                logger.warning("Could not purge run %s: %s", candidate.run_id, exc)

    return RetentionApplyResult(
        retention_days=retention_days,
        dry_run=dry_run,
        purged=purged,
        skipped_run_ids=skipped,
        skipped_legal_hold=sorted(set(skipped_hold)),
    )

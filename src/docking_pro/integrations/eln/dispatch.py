"""Best-effort ELN hit push after successful runs (Enterprise only)."""

from __future__ import annotations

import importlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docking_pro.integrations.eln.base import ElnConnector, ElnPushResult
from docking_pro.integrations.eln.config import resolve_enabled_connectors
from docking_pro.integrations.eln.payload import HitExportPayload
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

# Empty by default; Chats 1–3 register via register_connector() after auto-import.
_CONNECTOR_REGISTRY: dict[str, ElnConnector] = {}

_AUTO_IMPORT_MODULES = (
    "docking_pro.integrations.eln.benchling",
    "docking_pro.integrations.eln.dotmatics",
    "docking_pro.integrations.eln.cdd",
)

_SUCCESS_STATUSES = frozenset({"completed", "success", "succeeded"})


def register_connector(key: str, connector: ElnConnector) -> None:
    """Register a connector under a canonical key (first registration wins).

    Chats 1–3 call this at module import time, e.g.::

        register_connector("benchling", BenchlingConnector())

    If a key is already present (e.g. a test fake registered before auto-import),
    the existing entry is kept so ``_ensure_connectors_loaded`` cannot clobber it.
    Clear ``_CONNECTOR_REGISTRY`` first when an intentional replace is needed.
    """
    normalized = str(key or "").strip().lower()
    if not normalized:
        raise ValueError("connector key must be non-empty")
    if normalized in _CONNECTOR_REGISTRY:
        return
    _CONNECTOR_REGISTRY[normalized] = connector


def get_registered_connectors() -> dict[str, ElnConnector]:
    """Return a shallow copy of the live registry (after auto-discover)."""
    _ensure_connectors_loaded()
    return dict(_CONNECTOR_REGISTRY)


def _ensure_connectors_loaded() -> None:
    """Import vendor modules so they can self-register; ignore missing modules."""
    for module_name in _AUTO_IMPORT_MODULES:
        try:
            importlib.import_module(module_name)
        except ModuleNotFoundError:
            continue
        except Exception as exc:
            logger.warning("ELN connector module %s failed to import: %s", module_name, exc)


def public_eln_error(error: str | None) -> str | None:
    """Short push error safe to show and store. Vendor HTTP bodies stay in the log."""
    if error is None:
        return None
    text = str(error).strip()
    if not text:
        return None
    match = re.match(r"HTTP\s+(\d+)\b", text)
    if match and ("{" in text or "<" in text or len(text) > 80):
        return f"HTTP {match.group(1)}"
    if "{" in text or text.lower().startswith(("<!doctype", "<html")):
        return "push failed"
    return text


def _stamp_eln_push(
    manifest_path: str | None,
    connector_key: str,
    result: ElnPushResult,
    *,
    ligand_count: int,
) -> None:
    """Record the push that just finished, including ok: false, on the run manifest."""
    if not manifest_path:
        return
    path = Path(manifest_path)
    if not path.is_file():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        logger.warning("Could not read manifest to record ELN push: %s", path)
        return
    if not isinstance(data, dict):
        return
    eln_push = data.get("eln_push")
    if not isinstance(eln_push, dict):
        eln_push = {}
    eln_push[connector_key] = {
        "at": datetime.now(timezone.utc).isoformat(),
        "ok": bool(result.ok),
        "external_id": result.external_id,
        "error": public_eln_error(result.error),
        "ligand_count": ligand_count,
    }
    data["eln_push"] = eln_push
    try:
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        logger.warning("Could not record ELN push on manifest %s: %s", path, exc)


def maybe_push_eln_hits(
    *,
    run_id: str,
    station_id: str | None,
    project_name: str | None,
    status: str,
    manifest_path: str | None = None,
    manifest: dict[str, Any] | None = None,
    user_id: str | None = None,
    user_source: str | None = None,
) -> list[ElnPushResult]:
    """Push top hits to configured ELN connectors — never raises to the caller."""
    results: list[ElnPushResult] = []
    try:
        if str(status or "").strip().lower() not in _SUCCESS_STATUSES:
            return results
        if not get_tier_manager().is_feature_enabled(Feature.ELN_CONNECTORS):
            return results

        enabled = resolve_enabled_connectors()
        if not enabled:
            return results

        _ensure_connectors_loaded()
        payload = HitExportPayload.from_run_artifacts(
            station_id=station_id or "unknown",
            run_id=run_id,
            project_name=project_name,
            user_id=user_id,
            manifest_path=manifest_path,
            manifest=manifest,
        )

        for key in enabled:
            connector = _CONNECTOR_REGISTRY.get(key)
            if connector is None:
                logger.warning("ELN connector %r enabled but not registered — skipping", key)
                results.append(
                    ElnPushResult(ok=False, error=f"connector {key!r} not registered")
                )
                continue
            try:
                if not connector.is_configured():
                    logger.warning("ELN connector %r enabled but not configured — skipping", key)
                    results.append(
                        ElnPushResult(ok=False, error=f"connector {key!r} not configured")
                    )
                    continue
                result = connector.push_hits(payload)
            except Exception as exc:
                logger.warning("ELN connector %r push failed for run %s: %s", key, run_id, exc)
                result = ElnPushResult(ok=False, error=str(exc))
            results.append(result)
            # Stamp BEFORE auditing. Under DOCKING_PRO_AUDIT_STRICT=1 the audit call
            # raises when the audit store is down; the push has already happened by
            # then, so its record (and external id) must not depend on the audit write.
            _stamp_eln_push(
                manifest_path,
                key,
                result,
                ligand_count=len(payload.ligands),
            )
            _maybe_audit_eln_push(
                key, run_id, station_id, result, user_id=user_id, user_source=user_source
            )

        return results
    except Exception as exc:
        logger.warning("ELN hit push skipped for run %s: %s", run_id, exc)
        return results


def _maybe_audit_eln_push(
    connector_key: str,
    run_id: str,
    station_id: str | None,
    result: ElnPushResult,
    *,
    user_id: str | None = None,
    user_source: str | None = None,
) -> None:
    """Record the push in the audit trail, under ``user_id`` when a caller is known.

    ``user_source`` says whether that name was verified. It is only honoured
    when a caller actually supplied ``user_id``: on the AUTOMATIC push there is
    no caller, the actor comes from ``resolve_run_user()``, and the provenance
    must be derived from that same identity chain rather than asserted here.
    Passing a caller's provenance through to an actor it did not supply is how
    an unverified name would acquire a verified label.
    """
    if not get_tier_manager().is_feature_enabled(Feature.AUDIT_TRAIL):
        return
    from docking_pro.compliance.audit_events import record_audit_event_best_effort
    from docking_pro.identity import resolve_run_user

    caller_user = (user_id or "").strip()
    record_audit_event_best_effort(
        "eln_push",
        caller_user or resolve_run_user(),
        {
            "run_id": run_id,
            "station_id": station_id,
            "connector": connector_key,
            "ok": result.ok,
            "external_id": result.external_id,
            "error": public_eln_error(result.error),
        },
        user_source=user_source if caller_user else None,
        context=f"run {run_id}",
        logger=logger,
    )

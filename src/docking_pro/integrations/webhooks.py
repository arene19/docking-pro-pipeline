"""Best-effort outbound webhooks for run completion/failure (Enterprise only)."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests as _requests

from docking_pro.integrations import safe_http
from docking_pro.integrations.url_safety import (
    UnsafeURLError,
    is_customer_deploy,
    redact_url,
    validate_public_https_url,
)
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.pipeline.config_utils import load_master_config

logger = get_logger(__name__)

WEBHOOK_URL_ENV = "DOCKING_PRO_WEBHOOK_URL"
WEBHOOK_ALLOWLIST_ENV = "DOCKING_PRO_WEBHOOK_ALLOWLIST"
WEBHOOK_SECRET_ENV = "DOCKING_PRO_WEBHOOK_SECRET"
_POST_TIMEOUT_S = 5
_SIGNATURE_HEADER = "X-Arene-Signature"
_WEBHOOK_MAX_ATTEMPTS = 3
_WEBHOOK_RETRY_BACKOFF_S = (0.5, 1.5)


def _is_customer_deploy() -> bool:
    return is_customer_deploy()


def _parse_webhook_allowlist() -> list[str]:
    raw = os.environ.get(WEBHOOK_ALLOWLIST_ENV, "").strip()
    if not raw:
        return []
    return [entry.strip().lower() for entry in raw.split(",") if entry.strip()]


def _host_matches_allowlist(host: str, allowlist: list[str]) -> bool:
    normalized = host.lower().rstrip(".")
    for entry in allowlist:
        if entry.startswith("."):
            suffix = entry[1:]
            if normalized == suffix or normalized.endswith(entry):
                return True
        elif normalized == entry:
            return True
    return False


class WebhookDeliveryError(ValueError):
    """A webhook was not delivered. The message never contains the URL path."""


def describe_webhook_error(exc: BaseException) -> str:
    """Loggable summary of a delivery failure (11#4).

    ``str()`` of a ``requests`` error embeds the full URL ("... for url: ..."
    or "Max retries exceeded with url: /services/T…/B…/<secret>"), and Slack
    and Teams put the webhook secret in that path. Log the status code or the
    exception type instead; our own errors are already redacted.
    """
    if isinstance(exc, (WebhookDeliveryError, UnsafeURLError)):
        return str(exc)
    if isinstance(exc, _requests.HTTPError) and exc.response is not None:
        return f"HTTP {exc.response.status_code}"
    return type(exc).__name__


def _webhook_host_allowed(host: str) -> bool:
    allowlist = _parse_webhook_allowlist()
    return not allowlist or _host_matches_allowlist(host, allowlist)


def validate_webhook_url(url: str) -> str | None:
    """Return a safe webhook URL or None if the target is invalid or unsafe."""
    candidate = str(url or "").strip()
    if not candidate:
        return None

    parsed = urlparse(candidate)
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return None

    allowlist = _parse_webhook_allowlist()
    if allowlist and not _host_matches_allowlist(host, allowlist):
        return None

    # Soft-accept unresolved HTTPS hostnames at config time; POST re-resolves
    # and fails closed when DNS is empty (anti DNS-rebinding).
    return validate_public_https_url(
        candidate,
        allow_localhost_http=True,
        allow_unresolved_https=True,
    )


def build_webhook_payload(
    *,
    run_id: str,
    station_id: str | None,
    project_name: str | None,
    status: str,
    manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a generic JSON payload for Slack/Teams/custom endpoints.

    Includes a ``text`` summary (Slack/Teams incoming-webhook minimum) plus
    structured fields for custom SIEM/automation consumers.
    """
    duration_s: float | None = None
    num_ligands: int | None = None
    num_receptors: int | None = None
    error: str | None = None

    if manifest:
        project_name = project_name or manifest.get("project_name")
        error = manifest.get("error")
        started_raw = str(manifest.get("started_at") or "").strip()
        completed_raw = str(manifest.get("completed_at") or "").strip()
        if started_raw and completed_raw:
            try:
                started = datetime.fromisoformat(started_raw.replace("Z", "+00:00"))
                completed = datetime.fromisoformat(completed_raw.replace("Z", "+00:00"))
                duration_s = max((completed - started).total_seconds(), 0.0)
            except ValueError:
                duration_s = None
        inputs = manifest.get("inputs") or {}
        num_ligands = len(inputs.get("active_ligands") or [])
        num_receptors = len(inputs.get("active_receptors") or [])

    station_label = station_id or "unknown"
    summary = f"Arene Docking run {run_id} on {station_label}: {status}"
    if project_name:
        summary = f"{summary} ({project_name})"

    payload: dict[str, Any] = {
        "text": summary,
        "run_id": run_id,
        "station_id": station_id,
        "project_name": project_name,
        "status": status,
        "duration_s": duration_s,
        "num_ligands": num_ligands,
        "num_receptors": num_receptors,
        "notified_at": datetime.now(timezone.utc).isoformat(),
    }
    if error:
        payload["error"] = error
    return payload


def resolve_webhook_url(station_id: str | None = None) -> str | None:
    """Per-station ``workflow.webhook_url`` wins; else global env fallback."""
    raw_url: str | None = None
    if station_id:
        try:
            master = load_master_config(station_id)
            workflow = master.get("workflow") or {}
            per_station = str(workflow.get("webhook_url") or "").strip()
            if per_station:
                raw_url = per_station
        except (OSError, ValueError):
            pass
    if not raw_url:
        raw_url = os.environ.get(WEBHOOK_URL_ENV, "").strip() or None
    if not raw_url:
        return None
    validated = validate_webhook_url(raw_url)
    if validated is None:
        logger.warning("Webhook URL rejected (invalid or unsafe): %s", redact_url(raw_url))
        return None
    return validated


def webhook_signing_secret() -> bytes | None:
    raw = os.environ.get(WEBHOOK_SECRET_ENV, "").strip()
    if not raw:
        return None
    return raw.encode("utf-8")


def webhook_signing_required() -> bool:
    """True when unsigned webhook delivery must be refused (N-008).

    Fail-closed in production deployments, and whenever a webhook URL is
    configured (webhooks are in use).
    """
    from docking_pro.licensing.license_manager import is_production_deploy

    if is_production_deploy():
        return True
    if os.environ.get(WEBHOOK_URL_ENV, "").strip():
        return True
    return False


def sign_webhook_payload(payload: dict[str, Any], secret: bytes) -> str:
    """Return ``sha256=<hex>`` HMAC over the canonical JSON body."""
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    digest = hmac.new(secret, body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _post_webhook(webhook_url: str, payload: dict[str, Any]) -> None:
    # Config-time check (allowlist, scheme). safe_http re-checks every hop at
    # send time, resolves strictly and pins the connection to the checked IP.
    if validate_webhook_url(webhook_url) is None:
        raise WebhookDeliveryError(f"Webhook URL became unsafe at send time: {redact_url(webhook_url)}")

    headers: dict[str, str] = {"Content-Type": "application/json"}
    secret = webhook_signing_secret()
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    if not secret:
        if webhook_signing_required():
            raise WebhookDeliveryError(
                f"{WEBHOOK_SECRET_ENV} is required for signed webhook delivery — "
                "refusing to send an unsigned payload."
            )
    else:
        # The HMAC covers only this body, so it is not a reusable credential;
        # it stays on a redirect the endpoint itself chose.
        headers[_SIGNATURE_HEADER] = sign_webhook_payload(payload, secret)

    response = safe_http.safe_post(
        webhook_url,
        data=body.encode("utf-8"),
        headers=headers,
        timeout=_POST_TIMEOUT_S,
        allow_localhost_http=True,
        host_check=_webhook_host_allowed,
    )
    if response.status_code in (301, 302, 303, 307, 308):
        raise WebhookDeliveryError(f"HTTP {response.status_code} redirect with no Location")
    response.raise_for_status()


def notify_run_webhook_async(payload: dict[str, Any], webhook_url: str) -> None:
    """Fire-and-forget POST — never raises; logs failures only.

    Retries up to ``_WEBHOOK_MAX_ATTEMPTS`` with short exponential backoff
    (NEW-005) so transient network blips do not silently drop notifications.
    """

    def _worker() -> None:
        last_exc: Exception | None = None
        for attempt in range(1, _WEBHOOK_MAX_ATTEMPTS + 1):
            try:
                _post_webhook(webhook_url, payload)
                return
            except Exception as exc:
                last_exc = exc
                if attempt < _WEBHOOK_MAX_ATTEMPTS:
                    delay = _WEBHOOK_RETRY_BACKOFF_S[min(attempt - 1, len(_WEBHOOK_RETRY_BACKOFF_S) - 1)]
                    logger.warning(
                        "Webhook delivery attempt %d/%d failed for run %s: %s — retrying in %.1fs",
                        attempt,
                        _WEBHOOK_MAX_ATTEMPTS,
                        payload.get("run_id"),
                        describe_webhook_error(exc),
                        delay,
                    )
                    time.sleep(delay)
        logger.warning(
            "Webhook delivery failed for run %s after %d attempts: %s",
            payload.get("run_id"),
            _WEBHOOK_MAX_ATTEMPTS,
            describe_webhook_error(last_exc) if last_exc is not None else "unknown error",
        )

    thread = threading.Thread(target=_worker, name="docking-pro-webhook", daemon=True)
    thread.start()


def _load_manifest(manifest_path: str | None) -> dict[str, Any] | None:
    if not manifest_path:
        return None
    try:
        return json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def maybe_notify_run_webhook(
    *,
    run_id: str,
    station_id: str | None,
    project_name: str | None,
    status: str,
    manifest_path: str | None = None,
    manifest: dict[str, Any] | None = None,
) -> None:
    """Notify on terminal run status only — must never block or fail the run."""
    if status == "in_progress":
        return
    if not get_tier_manager().is_feature_enabled(Feature.WEBHOOK_NOTIFICATIONS):
        return
    webhook_url = resolve_webhook_url(station_id)
    if not webhook_url:
        return
    validated_url = validate_webhook_url(webhook_url)
    if not validated_url:
        logger.warning("Webhook delivery skipped for unsafe URL: %s", redact_url(webhook_url))
        return
    if webhook_signing_required() and webhook_signing_secret() is None:
        logger.warning(
            "Webhook delivery skipped for run %s: %s is unset — refusing unsigned delivery",
            run_id,
            WEBHOOK_SECRET_ENV,
        )
        return
    resolved_manifest = manifest if manifest is not None else _load_manifest(manifest_path)
    payload = build_webhook_payload(
        run_id=run_id,
        station_id=station_id,
        project_name=project_name,
        status=status,
        manifest=resolved_manifest,
    )
    notify_run_webhook_async(payload, validated_url)

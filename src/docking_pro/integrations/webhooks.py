"""Best-effort outbound webhooks for run completion/failure (Enterprise only)."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

import requests as _requests
from requests.adapters import HTTPAdapter

from docking_pro.integrations.url_safety import (
    ip_is_blocked,
    is_customer_deploy,
    resolve_host_ips,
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


def _resolve_host_ips(hostname: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    return resolve_host_ips(hostname)


def _ip_is_blocked(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return ip_is_blocked(ip)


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
        logger.warning("Webhook URL rejected (invalid or unsafe): %s", raw_url)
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


def _safe_ips_for_host(hostname: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """Re-resolve and filter blocked IPs immediately before connect (anti-TOCTOU)."""
    ips = _resolve_host_ips(hostname)
    return [ip for ip in ips if not _ip_is_blocked(ip)]


def _post_url_with_pinned_ip(webhook_url: str, pinned_ip: str) -> tuple[str, str]:
    """Rewrite URL host to a literal IP; return (url, original_hostname)."""
    parsed = urlparse(webhook_url)
    host = parsed.hostname or ""
    # Bracket IPv6 literals for URL netloc.
    try:
        ip_obj = ipaddress.ip_address(pinned_ip)
        netloc_host = f"[{pinned_ip}]" if ip_obj.version == 6 else pinned_ip
    except ValueError:
        netloc_host = pinned_ip
    if parsed.port:
        netloc = f"{netloc_host}:{parsed.port}"
    else:
        netloc = netloc_host
    return urlunparse(parsed._replace(netloc=netloc)), host


class _SNIHostAdapter(HTTPAdapter):
    """HTTPS adapter that keeps SNI/cert validation on the original hostname.

    Used when connecting to a DNS-pinned literal IP so cert checks still use
    the customer-configured hostname (anti-TOCTOU without breaking TLS).
    """

    def __init__(self, server_hostname: str, **kwargs: Any) -> None:
        self._server_hostname = server_hostname
        super().__init__(**kwargs)

    def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):  # type: ignore[no-untyped-def]
        pool_kwargs["assert_hostname"] = self._server_hostname
        pool_kwargs["server_hostname"] = self._server_hostname
        return super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)


def _post_webhook(webhook_url: str, payload: dict[str, Any]) -> None:
    # Re-validate immediately before send (closes DNS-rebinding window).
    if validate_webhook_url(webhook_url) is None:
        raise ValueError(f"Webhook URL became unsafe at send time: {webhook_url}")

    parsed = urlparse(webhook_url)
    hostname = (parsed.hostname or "").strip().lower()
    headers: dict[str, str] = {"Content-Type": "application/json"}
    secret = webhook_signing_secret()
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    if not secret:
        if webhook_signing_required():
            raise ValueError(
                f"{WEBHOOK_SECRET_ENV} is required for signed webhook delivery — "
                "refusing to send an unsigned payload."
            )
    else:
        headers[_SIGNATURE_HEADER] = sign_webhook_payload(payload, secret)

    # Pin to a currently-safe resolved IP when the host is a name (not literal).
    post_url = webhook_url
    original_host = hostname
    use_sni_adapter = False
    try:
        ipaddress.ip_address(hostname)
        is_literal = True
    except ValueError:
        is_literal = False

    if hostname and not is_literal and hostname != "localhost":
        safe_ips = _safe_ips_for_host(hostname)
        all_ips = _resolve_host_ips(hostname)
        if not all_ips:
            raise ValueError(
                f"Webhook host {hostname} did not resolve — refusing send "
                "(fail-closed against DNS rebinding)"
            )
        if any(_ip_is_blocked(ip) for ip in all_ips):
            raise ValueError(f"Webhook host {hostname} resolves to a blocked address")
        if not safe_ips:
            raise ValueError(f"Webhook host {hostname} has no safe resolved addresses")
        pinned = str(safe_ips[0])
        post_url, original_host = _post_url_with_pinned_ip(webhook_url, pinned)
        headers["Host"] = original_host
        # HTTPS also pins the IP; SNI/cert validation stays on original_host.
        use_sni_adapter = parsed.scheme.lower() == "https"

    session = _requests.Session()
    if use_sni_adapter:
        session.mount("https://", _SNIHostAdapter(original_host))
    session.post(
        post_url,
        data=body.encode("utf-8"),
        headers=headers,
        timeout=_POST_TIMEOUT_S,
    ).raise_for_status()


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
                        exc,
                        delay,
                    )
                    time.sleep(delay)
        logger.warning(
            "Webhook delivery failed for run %s after %d attempts: %s",
            payload.get("run_id"),
            _WEBHOOK_MAX_ATTEMPTS,
            last_exc,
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
        logger.warning("Webhook delivery skipped for unsafe URL: %s", webhook_url)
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

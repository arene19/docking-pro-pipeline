"""Tests for outbound run-completion webhooks (Task 3)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from docking_pro.integrations.webhooks import (
    WEBHOOK_URL_ENV,
    build_webhook_payload,
    maybe_notify_run_webhook,
    notify_run_webhook_async,
    resolve_webhook_url,
    validate_webhook_url,
)
from docking_pro.licensing.rbac import Permission, Role, has_permission
from docking_pro.licensing.tier_manager import Feature
from docking_pro.paths import set_active_station
from docking_pro.workflow.run_manager import begin_run_tracking, create_run_folder, mark_run_failed
from docking_pro.workspace.manager import create_station, delete_station


def test_build_webhook_payload_completed_run_includes_counts_and_duration() -> None:
    started = datetime(2026, 7, 1, 12, 0, 0, tzinfo=timezone.utc).isoformat()
    completed = datetime(2026, 7, 1, 12, 30, 0, tzinfo=timezone.utc).isoformat()
    manifest = {
        "run_id": "run_20260701_120000",
        "project_name": "VKORC1 Screen",
        "started_at": started,
        "completed_at": completed,
        "status": "completed",
        "inputs": {
            "active_ligands": ["warfarin", "dicoumarol"],
            "active_receptors": ["VKORC1"],
        },
    }
    payload = build_webhook_payload(
        run_id="run_20260701_120000",
        station_id="VKORC1",
        project_name=None,
        status="completed",
        manifest=manifest,
    )
    assert payload["run_id"] == "run_20260701_120000"
    assert payload["station_id"] == "VKORC1"
    assert payload["status"] == "completed"
    assert payload["project_name"] == "VKORC1 Screen"
    assert payload["num_ligands"] == 2
    assert payload["num_receptors"] == 1
    assert payload["duration_s"] == pytest.approx(1800.0)
    assert "text" in payload
    assert "VKORC1 Screen" in payload["text"]


def test_build_webhook_payload_failed_run_includes_error() -> None:
    manifest = {
        "run_id": "run_fail",
        "project_name": "Fail Test",
        "status": "failed",
        "error": "Cancelled by user",
        "inputs": {"active_ligands": [], "active_receptors": []},
    }
    payload = build_webhook_payload(
        run_id="run_fail",
        station_id="StationA",
        project_name="Fail Test",
        status="failed",
        manifest=manifest,
    )
    assert payload["status"] == "failed"
    assert payload["error"] == "Cancelled by user"
    assert "failed" in payload["text"].lower()


def test_resolve_webhook_url_prefers_per_station_config(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import get_project_root

    get_project_root.cache_clear()
    station_id = create_station("Webhook Station")
    master_path = tmp_path / "workspaces" / station_id / "config_master.yaml"
    master_path.write_text(
        "workflow:\n  webhook_url: https://example.com/station-hook\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(WEBHOOK_URL_ENV, "https://example.com/global-hook")
    assert resolve_webhook_url(station_id) == "https://example.com/station-hook"
    delete_station(station_id)


def test_resolve_webhook_url_falls_back_to_env(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import get_project_root

    get_project_root.cache_clear()
    station_id = create_station("No Webhook Station")
    monkeypatch.setenv(WEBHOOK_URL_ENV, "https://example.com/global-hook")
    assert resolve_webhook_url(station_id) == "https://example.com/global-hook"
    delete_station(station_id)


@patch("docking_pro.integrations.webhooks.time.sleep")
@patch("docking_pro.integrations.webhooks._requests.Session")
@patch(
    "docking_pro.integrations.webhooks._resolve_host_ips",
    return_value=[__import__("ipaddress").ip_address("93.184.216.34")],
)
@patch(
    "docking_pro.integrations.webhooks._safe_ips_for_host",
    return_value=[__import__("ipaddress").ip_address("93.184.216.34")],
)
def test_notify_run_webhook_async_does_not_raise_on_failure(
    mock_safe_ips, mock_resolve, mock_session_cls, mock_sleep
) -> None:
    mock_session = MagicMock()
    mock_session_cls.return_value = mock_session
    mock_session.post.side_effect = requests.exceptions.Timeout
    notify_run_webhook_async({"text": "hello", "run_id": "run_1"}, "https://example.com/hook")
    # Join the daemon thread so the mocked post is exercised before the test ends.
    import threading

    for thread in threading.enumerate():
        if thread.name == "docking-pro-webhook":
            thread.join(timeout=5)
    assert mock_session.post.call_count == 3
    assert mock_sleep.call_count == 2


def test_sign_webhook_payload_stable_hmac(monkeypatch) -> None:
    from docking_pro.integrations.webhooks import sign_webhook_payload

    secret = b"test-secret"
    payload = {"run_id": "r1", "status": "completed", "text": "hi"}
    sig1 = sign_webhook_payload(payload, secret)
    sig2 = sign_webhook_payload({"status": "completed", "text": "hi", "run_id": "r1"}, secret)
    assert sig1 == sig2
    assert sig1.startswith("sha256=")


@patch("docking_pro.integrations.webhooks._requests.Session")
@patch(
    "docking_pro.integrations.webhooks._resolve_host_ips",
    return_value=[__import__("ipaddress").ip_address("93.184.216.34")],
)
@patch(
    "docking_pro.integrations.webhooks._safe_ips_for_host",
    return_value=[__import__("ipaddress").ip_address("93.184.216.34")],
)
def test_post_webhook_includes_signature_when_secret_set(
    mock_safe_ips, mock_resolve, mock_session_cls, monkeypatch
) -> None:
    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_SECRET", "unit-test-secret")
    mock_session = MagicMock()
    mock_session_cls.return_value = mock_session
    mock_session.post.return_value.raise_for_status.return_value = None
    from docking_pro.integrations.webhooks import _post_webhook

    _post_webhook("https://example.com/hook", {"run_id": "r1", "status": "completed", "text": "ok"})
    assert mock_session.post.called
    kwargs = mock_session.post.call_args.kwargs
    headers = kwargs.get("headers") or {}
    assert "X-Arene-Signature" in headers
    assert headers["X-Arene-Signature"].startswith("sha256=")


def test_maybe_notify_run_webhook_skips_in_progress(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv(WEBHOOK_URL_ENV, "https://example.com/hook")
    with patch("docking_pro.integrations.webhooks.notify_run_webhook_async") as mock_notify:
        maybe_notify_run_webhook(
            run_id="run_1",
            station_id="StationA",
            project_name="Test",
            status="in_progress",
        )
    mock_notify.assert_not_called()


def test_maybe_notify_run_webhook_fires_on_terminal_status(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv(WEBHOOK_URL_ENV, "https://example.com/hook")
    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_SECRET", "unit-test-secret")
    with patch("docking_pro.integrations.webhooks.notify_run_webhook_async") as mock_notify:
        maybe_notify_run_webhook(
            run_id="run_1",
            station_id="StationA",
            project_name="Test",
            status="completed",
            manifest={"started_at": datetime.now(timezone.utc).isoformat()},
        )
    mock_notify.assert_called_once()


@pytest.fixture
def enterprise_station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    from docking_pro.paths import get_project_root

    get_project_root.cache_clear()
    station_id = create_station("WebhookRunTest")
    set_active_station(station_id)
    yield station_id, tmp_path
    set_active_station(None)
    delete_station(station_id)


@patch("docking_pro.integrations.webhooks._requests.Session")
def test_mark_run_failed_completes_when_webhook_unreachable(
    mock_session_cls, enterprise_station, monkeypatch
) -> None:
    mock_session = MagicMock()
    mock_session_cls.return_value = mock_session
    mock_session.post.side_effect = requests.exceptions.ConnectionError("down")
    config = {"project_name": "Webhook Fail Test", "ligands": {}, "receptors": {}}
    run_dir = create_run_folder("Webhook Fail Test", config)
    begin_run_tracking(run_dir, config)
    monkeypatch.setenv(WEBHOOK_URL_ENV, "https://example.com/hook")
    mark_run_failed(run_dir, "boom")
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "failed"
    assert manifest["error"] == "boom"
    for thread in __import__("threading").enumerate():
        if thread.name == "docking-pro-webhook":
            thread.join(timeout=2)


def test_webhook_settings_gated_on_manage_cloud_batch_permission() -> None:
    """Webhook URL configuration reuses MANAGE_CLOUD_BATCH (Manager+, not Chemist)."""
    assert has_permission(Role.MANAGER, Permission.MANAGE_CLOUD_BATCH) is True
    assert has_permission(Role.CHEMIST, Permission.MANAGE_CLOUD_BATCH) is False


def test_app_sidebar_webhook_section_uses_permission_gate() -> None:
    """Regression: sidebar notifications field must stay behind MANAGE_CLOUD_BATCH."""
    app_path = Path(__file__).resolve().parents[1] / "src" / "docking_pro" / "ui" / "app.py"
    source = app_path.read_text(encoding="utf-8")
    assert "Feature.WEBHOOK_NOTIFICATIONS" in source
    assert "can(Permission.MANAGE_CLOUD_BATCH)" in source
    assert 'key=sk("webhook_url")' in source


def test_webhook_notifications_is_enterprise_feature(monkeypatch) -> None:
    from docking_pro.licensing.tier_manager import TierManager

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    assert TierManager.from_env().is_feature_enabled(Feature.WEBHOOK_NOTIFICATIONS) is True
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    assert TierManager.from_env().is_feature_enabled(Feature.WEBHOOK_NOTIFICATIONS) is False


@pytest.mark.parametrize("tier", ["academic", "pro"])
def test_upsert_run_status_skips_webhook_on_non_enterprise_tier(monkeypatch, tier: str) -> None:
    """Regression: Academic/Pro installs must not fire completion webhooks."""
    from docking_pro.pipeline.orchestrator import _upsert_run_status

    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    monkeypatch.setenv(WEBHOOK_URL_ENV, "https://example.com/hook")
    with patch("docking_pro.integrations.webhooks.notify_run_webhook_async") as mock_notify:
        _upsert_run_status(
            run_id="run_no_webhook",
            project_name="No Webhook",
            status="completed",
            manifest_path="/tmp/manifest.json",
        )
    mock_notify.assert_not_called()


@pytest.mark.parametrize("tier", ["academic", "pro"])
def test_maybe_notify_run_webhook_skips_on_non_enterprise_tier(monkeypatch, tier: str) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    monkeypatch.setenv(WEBHOOK_URL_ENV, "https://example.com/hook")
    with patch("docking_pro.integrations.webhooks.notify_run_webhook_async") as mock_notify:
        maybe_notify_run_webhook(
            run_id="run_1",
            station_id="StationA",
            project_name="Test",
            status="failed",
        )
    mock_notify.assert_not_called()


@pytest.mark.parametrize(
    "unsafe_url",
    [
        "http://127.0.0.1/hook",
        "https://127.0.0.1/hook",
        "https://10.0.0.5/services/hook",
        "https://192.168.1.10/hook",
        "https://169.254.169.254/latest/meta-data/",
        "https://[::1]/hook",
    ],
)
def test_webhook_rejects_internal_ip(unsafe_url: str) -> None:
    assert validate_webhook_url(unsafe_url) is None


def test_webhook_rejects_file_scheme() -> None:
    assert validate_webhook_url("file:///etc/passwd") is None


def test_webhook_allows_slack_https() -> None:
    url = "https://hooks.slack.com/services/T000/B000/XXXXXXXX"
    assert validate_webhook_url(url) == url


def test_resolve_webhook_url_invalid_returns_none(monkeypatch, caplog) -> None:
    monkeypatch.setenv(WEBHOOK_URL_ENV, "http://127.0.0.1/internal")
    with caplog.at_level("WARNING"):
        assert resolve_webhook_url() is None
    assert "Webhook URL rejected" in caplog.text


@patch("docking_pro.integrations.webhooks._requests.Session")
def test_post_webhook_refuses_unsigned_when_secret_required(mock_session_cls, monkeypatch) -> None:
    """N-008: production / webhooks-in-use must not deliver without a signing secret."""
    monkeypatch.setenv(WEBHOOK_URL_ENV, "https://example.com/hook")
    monkeypatch.delenv("DOCKING_PRO_WEBHOOK_SECRET", raising=False)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    mock_session = MagicMock()
    mock_session_cls.return_value = mock_session
    from docking_pro.integrations.webhooks import _post_webhook

    with pytest.raises(ValueError, match="DOCKING_PRO_WEBHOOK_SECRET"):
        _post_webhook("https://example.com/hook", {"run_id": "r1", "status": "completed", "text": "ok"})
    mock_session.post.assert_not_called()


def test_maybe_notify_skips_when_secret_missing_and_required(monkeypatch) -> None:
    """N-008: maybe_notify must refuse unsigned delivery when signing is required."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv(WEBHOOK_URL_ENV, "https://example.com/hook")
    monkeypatch.delenv("DOCKING_PRO_WEBHOOK_SECRET", raising=False)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    with patch("docking_pro.integrations.webhooks.notify_run_webhook_async") as mock_notify:
        maybe_notify_run_webhook(
            run_id="run_1",
            station_id="StationA",
            project_name="Test",
            status="completed",
        )
    mock_notify.assert_not_called()

"""SSRF / outbound URL safety for webhooks + ELN connectors."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from docking_pro.integrations.url_safety import (
    normalize_and_validate_eln_base_url,
    validate_public_https_url,
)


def test_validate_public_https_rejects_metadata_and_private(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    assert validate_public_https_url("https://169.254.169.254/latest") is None
    assert validate_public_https_url("https://10.0.0.5/hook") is None
    assert validate_public_https_url("http://example.com/hook") is None
    assert validate_public_https_url("https://metadata.google.internal/") is None
    assert validate_public_https_url("https://100.64.1.2/hook") is None  # CGNAT
    assert validate_public_https_url("https://[fc00::1]/hook") is None  # IPv6 ULA
    assert validate_public_https_url("https://0.0.0.0/hook") is None


def test_eln_base_url_rejects_private_literal() -> None:
    with pytest.raises(ValueError, match="rejected"):
        normalize_and_validate_eln_base_url("https://127.0.0.1/api/v2")
    with pytest.raises(ValueError, match="rejected"):
        normalize_and_validate_eln_base_url("https://192.168.1.10/api")


def test_eln_base_url_accepts_public_https() -> None:
    with patch(
        "docking_pro.integrations.url_safety.resolve_host_ips",
        return_value=[__import__("ipaddress").ip_address("93.184.216.34")],
    ):
        out = normalize_and_validate_eln_base_url("https://example.com/api/v2")
    assert out == "https://example.com/api/v2/"


def test_webhook_post_fails_closed_on_empty_dns(monkeypatch) -> None:
    from docking_pro.integrations import webhooks

    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_SECRET", "unit-test-secret")

    with patch.object(webhooks, "_resolve_host_ips", return_value=[]):
        with patch.object(webhooks, "_safe_ips_for_host", return_value=[]):
            with pytest.raises(ValueError, match="did not resolve"):
                webhooks._post_webhook(
                    "https://hooks.example.com/hook",
                    {"text": "hi", "run_id": "r1", "status": "completed"},
                )

"""A customer build must never fall back to Academic silently.

license_status() explains the license state in plain language; it is logged at
startup / on change and returned in /ui/client-config for the UI banner.
"""
from __future__ import annotations

import base64
import logging
from datetime import date, timedelta

import pytest

from docking_pro.licensing import license_manager as lm
from docking_pro.licensing.license_manager import (
    diagnose_license_key,
    generate_license_key,
    license_status,
    log_license_status,
    verify_license,
)
from docking_pro.licensing.tier_manager import ProductTier
from docking_pro.paths import clear_paths_cache
from license_test_keys import install_test_keypair, mint_test_keypair


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    for var in (
        "DOCKING_PRO_LICENSE_KEY", "DOCKING_PRO_LICENSE_SECRET", "DOCKING_PRO_LICENSE_PRIVATE_KEY",
        "DOCKING_PRO_DEPLOY", "DOCKING_PRO_USE_PREBUILT", "DOCKING_PRO_FORCE_DOWNGRADE",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    # 10#5: the build marker is no longer read through DOCKING_PRO_ROOT — that
    # was the bypass, since a customer sets that variable themselves. Point the
    # fixed lookup at this test's marker instead, so _customer_build() below
    # still simulates a customer image.
    from docking_pro.licensing import license_manager

    monkeypatch.setattr(
        license_manager,
        "_build_mode_marker_paths",
        lambda: (tmp_path / ".docking_pro_build_mode",),
    )
    clear_paths_cache()
    yield
    clear_paths_cache()


def _customer_build(tmp_path):
    (tmp_path / ".docking_pro_build_mode").write_text("customer\n", encoding="utf-8")
    clear_paths_cache()


def _key(tier: ProductTier, expiry: str = "2099-12-31") -> str:
    return generate_license_key(tier, expiry=expiry)


def _no_secret_in(status: dict, key: str) -> None:
    assert key not in str(status)


# ── diagnose_license_key agrees with verify_license ──────────────────────────

def test_diagnosis_matches_verify_license(monkeypatch):
    install_test_keypair(monkeypatch)
    good = _key(ProductTier.PRO)
    expired = _key(ProductTier.PRO, expiry="2001-01-01")
    other_priv, _ = mint_test_keypair()
    monkeypatch.setenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", other_priv)
    foreign = _key(ProductTier.ENTERPRISE)
    cases = {
        good: "valid",
        expired: "expired",
        foreign: "bad_signature",
        "": "missing",
        "!!!not base64": "malformed",
        base64.urlsafe_b64encode(b"v2:pro:2099-12-31").decode(): "malformed",
    }
    for key, code in cases.items():
        tier, got, _ = diagnose_license_key(key)
        assert got == code, key
        assert (tier is not None) == (verify_license(key) is not None)


def test_hmac_key_rejected_on_customer_build_with_reason(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SECRET", "test-secret")
    hmac_key = _key(ProductTier.PRO)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET")
    _customer_build(tmp_path)
    assert verify_license(hmac_key) is None
    assert diagnose_license_key(hmac_key)[1] == "hmac_rejected"


# ── license_status on a customer build ───────────────────────────────────────

def test_customer_build_invalid_key_is_loud(monkeypatch, tmp_path):
    install_test_keypair(monkeypatch)
    other_priv, _ = mint_test_keypair()
    monkeypatch.setenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", other_priv)
    bad = _key(ProductTier.ENTERPRISE)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY")
    _customer_build(tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", bad)
    st = license_status()
    assert st["customer_build"] is True
    assert st["state"] == "invalid"
    assert st["severity"] == "error"
    assert st["effective_tier"] == "academic"
    assert "signature" in st["message"] and "Academic" in st["message"]
    _no_secret_in(st, bad)


def test_customer_build_expired_key_names_date(monkeypatch, tmp_path):
    install_test_keypair(monkeypatch)
    old = _key(ProductTier.PRO, expiry="2020-05-01")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY")
    _customer_build(tmp_path)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", old)
    st = license_status()
    assert st["state"] == "expired" and st["severity"] == "error"
    assert "2020-05-01" in st["message"]
    assert st["effective_tier"] == "academic"


def test_customer_build_paid_tier_without_key_is_error(monkeypatch, tmp_path):
    _customer_build(tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    st = license_status()
    assert st["state"] == "missing" and st["severity"] == "error"
    assert st["requested_tier"] == "pro" and st["effective_tier"] == "academic"
    assert "No license key found" in st["message"]


def test_customer_build_academic_without_key_is_info(monkeypatch, tmp_path):
    _customer_build(tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    st = license_status()
    assert st["state"] == "missing" and st["severity"] == "info"
    assert "Academic edition" in st["message"]


def test_customer_build_valid_key_ok(monkeypatch, tmp_path):
    install_test_keypair(monkeypatch)
    good = _key(ProductTier.ENTERPRISE)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY")
    _customer_build(tmp_path)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", good)
    st = license_status()
    assert st["state"] == "valid" and st["severity"] == "ok"
    assert st["effective_tier"] == "enterprise" and st["message"] == ""


def test_expiring_soon_warns(monkeypatch, tmp_path):
    install_test_keypair(monkeypatch)
    soon = (date.today() + timedelta(days=10)).isoformat()
    key = _key(ProductTier.PRO, expiry=soon)
    _customer_build(tmp_path)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    st = license_status()
    assert st["state"] == "valid" and st["severity"] == "warning"
    assert soon in st["message"]


def test_dev_build_without_key_is_disclosed_not_silent(monkeypatch):
    """Revised 2026-12-28: this asserted ``severity == "ok"`` (see F1).

    Only two kinds of install reach a paid tier with no license key: a
    development tree, and one that defeated build-mode detection — a customer
    pack can shadow the build marker from its own compose file, and that bypass
    reported "ok" exactly like a dev box. Since no in-image signal can tell the
    two apart (``license_manager``'s module docstring says why), the honest
    behaviour is to disclose the state in both rather than stay quiet in both.
    A licensed deployment has a key and never sees this.
    """
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    st = license_status()
    assert st["customer_build"] is False
    assert st["effective_tier"] == "pro"
    assert st["state"] == "unlicensed" and st["severity"] == "warning"
    assert "development/unlicensed build" in str(st["message"])


# ── logging ──────────────────────────────────────────────────────────────────

def test_log_license_status_logs_error_once_per_change(monkeypatch, tmp_path, caplog):
    _customer_build(tmp_path)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "garbage-key-value")
    monkeypatch.setattr(lm, "_last_logged_license_state", None)
    log = logging.getLogger("test.license")
    with caplog.at_level(logging.INFO, logger="test.license"):
        log_license_status(log)
        log_license_status(log)
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1
    assert "LICENSE: License not accepted" in errors[0].getMessage()
    assert "garbage-key-value" not in caplog.text


# ── /ui/client-config carries the status ─────────────────────────────────────

def test_client_config_exposes_license_notice(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from docking_pro.api.server import create_app

    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "k" * 24)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "garbage-key-value")
    _customer_build(tmp_path)
    body = TestClient(create_app()).get("/ui/client-config").json()
    lic = body["license"]
    assert lic["severity"] == "error" and lic["state"] == "invalid"
    assert lic["effective_tier"] == body["tier"] == "academic"
    assert "garbage-key-value" not in str(body)

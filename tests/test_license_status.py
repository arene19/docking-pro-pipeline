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
        expired: "maintenance_expired",
        foreign: "bad_signature",
        "": "missing",
        "!!!not base64": "malformed",
        base64.urlsafe_b64encode(b"v2:pro:2099-12-31").decode(): "malformed",
    }
    for key, code in cases.items():
        tier, got, _ = diagnose_license_key(key)
        assert got == code, key
        assert (tier is not None) == (verify_license(key) is not None)


def _old_style_hmac_key(tier: str) -> str:
    """A key as the removed HMAC path minted it, with the secret that shipped in src/."""
    import hashlib
    import hmac

    payload = f"{tier}:2099-12-31"
    sig = hmac.new(b"docking-pro-dev-secret", payload.encode(), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{payload}:{sig}".encode()).decode("ascii")


@pytest.mark.parametrize("customer", [False, True])
def test_hmac_key_rejected_everywhere_with_reason(monkeypatch, tmp_path, customer):
    """Was customer-build only (``hmac_rejected``). The HMAC path is gone, so an
    old-style key is refused in a development tree too, and the reason says why."""
    hmac_key = _old_style_hmac_key("pro")
    if customer:
        _customer_build(tmp_path)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", hmac_key)
    assert verify_license(hmac_key) is None
    assert diagnose_license_key(hmac_key)[1] == "legacy_rejected"
    st = license_status()
    assert st["state"] == "invalid" and st["effective_tier"] == "academic"
    assert "could be forged" in st["message"]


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


def test_customer_build_out_of_maintenance_key_keeps_tier_and_names_date(monkeypatch, tmp_path):
    """Inverted 2026-12-28 for perpetual licensing: this asserted state
    ``expired``, severity ``error`` and an Academic effective tier. A past date
    now ends the update window only, so the tier stands and the message says
    that updates, not features, have stopped."""
    install_test_keypair(monkeypatch)
    old = _key(ProductTier.PRO, expiry="2020-05-01")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY")
    _customer_build(tmp_path)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", old)
    st = license_status()
    assert st["state"] == "maintenance_expired" and st["severity"] == "warning"
    assert "2020-05-01" in st["message"]
    assert "will not install" in st["message"]
    assert st["effective_tier"] == "pro" and st["licensed_tier"] == "pro"
    assert lm.first_run_licence_notice() is None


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


def test_dev_build_without_key_is_academic_and_says_so(monkeypatch, no_development_licence):
    """Revised again 2026-12-28 (tier hardening). This asserted that a dev tree
    with ``DOCKING_PRO_TIER=pro`` and no key ran as Pro and was *disclosed* as
    unlicensed. ``DOCKING_PRO_TIER`` no longer grants anything anywhere, so the
    same install is Academic, and the status says the requested tier is locked
    instead of saying it is running unlicensed."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    st = license_status()
    assert st["customer_build"] is False and st["production"] is False
    assert st["effective_tier"] == "academic"
    assert st["state"] == "missing" and st["severity"] == "error"
    assert "stay locked" in str(st["message"])
    assert st["provenance"] == "none"


def test_first_run_notice_without_a_licence(monkeypatch, no_development_licence):
    """Requirement 3: a lab that asked for a paid tier, or whose key was refused, is told.

    A plain Academic install with no key at all is NOT warned (owner decision,
    KNOWN-PROBLEMS #172): nothing is wrong with it.
    """
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    assert lm.first_run_licence_notice() is None, "plain Academic, no key: no banner"
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    notice = lm.first_run_licence_notice()
    assert notice is not None
    assert "running as Academic" in notice["headline"]
    assert "DOCKING_PRO_LICENSE_KEY" in notice["body"] and ".env" in notice["body"]
    assert "Nothing of yours is deleted" in notice["body"]
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "garbage-key-value")
    notice = lm.first_run_licence_notice()
    assert notice is not None and "was not accepted" in notice["body"]
    assert "garbage-key-value" not in str(notice)


def test_first_run_notice_absent_with_a_verified_licence(monkeypatch):
    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", _key(ProductTier.PRO))
    assert lm.first_run_licence_notice() is None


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

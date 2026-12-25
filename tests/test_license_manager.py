"""Tests for license key verification."""

from __future__ import annotations

import os

from pathlib import Path

import pytest

from docking_pro.licensing.license_manager import generate_license_key, verify_license
from docking_pro.licensing.tier_manager import ProductTier, TierManager
from license_test_keys import install_test_keypair


@pytest.fixture(autouse=True)
def _no_baked_build_marker(monkeypatch):
    """Model a dev/CI build unless a test bakes the marker itself.

    The release smoke suite runs this module inside the customer image, where
    the real build marker sits at a fixed path the app always finds (10#5), so
    without this every test would silently run in customer mode. Tests that
    need customer mode set ``DOCKING_PRO_DEPLOY`` or call ``_bake_marker``.
    """
    from docking_pro.licensing import license_manager

    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: ())


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SECRET", "test-secret")
    # Never inherit a vendor private key from the ambient shell (vendor.env).
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)


def test_generate_and_verify_pro_license() -> None:
    key = generate_license_key(ProductTier.PRO)
    assert verify_license(key) == ProductTier.PRO


def test_tier_manager_prefers_license_key(monkeypatch) -> None:
    key = generate_license_key(ProductTier.ENTERPRISE)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    assert TierManager.from_env().tier == ProductTier.ENTERPRISE


def test_invalid_license_returns_none() -> None:
    assert verify_license("not-a-valid-key") is None


def test_enforce_production_deploy_allows_missing_secret(monkeypatch) -> None:
    """Customer packs verify Ed25519 keys with the embedded public key — no SECRET needed."""
    monkeypatch.setenv("DOCKING_PRO_USE_PREBUILT", "true")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    from docking_pro.licensing.license_manager import enforce_production_deploy

    enforce_production_deploy()


def test_enforce_production_deploy_rejects_any_license_secret(monkeypatch) -> None:
    """BETA-SEC-001: any LICENSE_SECRET on customer deploy enables HMAC forgery."""
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SECRET", "unique-customer-secret-hex")
    from docking_pro.licensing.license_manager import enforce_production_deploy

    with pytest.raises(RuntimeError, match="DOCKING_PRO_LICENSE_SECRET"):
        enforce_production_deploy()


def test_enforce_production_deploy_rejects_hardcoded_default_secret(monkeypatch) -> None:
    """P4-002 / BETA-SEC-001: boot must fail if HMAC secret is present at all."""
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SECRET", "docking-pro-dev-secret")
    from docking_pro.licensing.license_manager import enforce_production_deploy

    with pytest.raises(RuntimeError, match="DOCKING_PRO_LICENSE_SECRET"):
        enforce_production_deploy()


def test_ed25519_generate_and_verify_without_hmac_secret(monkeypatch) -> None:
    """BETA-SEC-001: vendor private key signs; customers verify with public key only."""
    install_test_keypair(monkeypatch)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    key = generate_license_key(ProductTier.ENTERPRISE)
    assert verify_license(key) == ProductTier.ENTERPRISE
    # Public-key verify must not accept a forged/garbage key.
    assert verify_license("not-a-valid-key") is None


def test_academic_boot_ignores_invalid_license_key(monkeypatch) -> None:
    """P4-003: an invalid/expired license key must not block Academic-tier startup."""
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "not-a-valid-key")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    from docking_pro.licensing.license_manager import enforce_production_deploy

    enforce_production_deploy()


def test_academic_boot_ignores_expired_license_key(monkeypatch) -> None:
    """P4-003: an expired license key must not block Academic-tier startup."""
    expired_key = generate_license_key(ProductTier.PRO, expiry="2000-01-01")
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", expired_key)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    from docking_pro.licensing.license_manager import enforce_production_deploy

    enforce_production_deploy()


def test_production_deploy_rejects_hmac_license_verify(monkeypatch) -> None:
    """Customer/prod must not accept self-forged HMAC keys even if SECRET is set in process."""
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SECRET", "forge-me")
    hmac_key = generate_license_key(ProductTier.ENTERPRISE)
    assert verify_license(hmac_key) == ProductTier.ENTERPRISE  # non-prod OK
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    assert verify_license(hmac_key) is None


def _bake_marker(monkeypatch, directory, value: str = "customer"):
    """Put the build marker where the fixed lookup finds it (10#5).

    The marker is no longer read through ``get_project_root()``/``DOCKING_PRO_ROOT``
    — that was the bypass — so these tests point the fixed lookup at a temporary
    copy instead of moving the project root.
    """
    from docking_pro.licensing import license_manager

    marker = Path(directory) / ".docking_pro_build_mode"
    marker.write_text(f"{value}\n", encoding="utf-8")
    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: (marker,))
    return marker


def test_is_production_deploy_true_via_baked_build_marker(monkeypatch, tmp_path) -> None:
    """H-06: the build-time image marker must be authoritative regardless of
    runtime env vars, since docker-compose.customer.yml / .env are plain text
    files a customer can edit or delete lines from."""
    from docking_pro.licensing.license_manager import is_production_deploy
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    clear_paths_cache()
    try:
        _bake_marker(monkeypatch, tmp_path)
        assert is_production_deploy() is True
    finally:
        clear_paths_cache()


def test_is_production_deploy_false_when_marker_missing_and_no_env(monkeypatch, tmp_path) -> None:
    """Dev/CI images never bake the marker, so the legacy env-var honor
    system must remain the sole gate for them (no behavior change)."""
    from docking_pro.licensing.license_manager import is_production_deploy
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    clear_paths_cache()
    try:
        assert is_production_deploy() is False
    finally:
        clear_paths_cache()


def test_is_production_deploy_ignores_marker_with_dev_value(monkeypatch, tmp_path) -> None:
    """A marker baked with the default dev value must not be treated as a
    customer build."""
    from docking_pro.licensing.license_manager import is_production_deploy
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    clear_paths_cache()
    try:
        _bake_marker(monkeypatch, tmp_path, "dev")
        assert is_production_deploy() is False
    finally:
        clear_paths_cache()


def test_customer_editing_compose_file_cannot_bypass_baked_marker(monkeypatch, tmp_path) -> None:
    """H-06 regression: even if the customer sets DOCKING_PRO_TIER directly
    (as if they deleted the DOCKING_PRO_DEPLOY=customer line from their
    docker-compose.customer.yml), a genuine customer build still enforces
    production licensing via the baked marker, so an unlicensed tier claim
    is rejected instead of silently granted."""
    from docking_pro.licensing.license_manager import ProductionDeployError, enforce_production_deploy
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    clear_paths_cache()
    try:
        _bake_marker(monkeypatch, tmp_path)
        with pytest.raises(ProductionDeployError):
            enforce_production_deploy()
    finally:
        clear_paths_cache()


def test_baked_marker_forces_academic_despite_env_tier_claim(monkeypatch, tmp_path) -> None:
    """H-06 end-to-end: with the customer marker baked in, setting
    DOCKING_PRO_TIER=enterprise directly (simulating a customer who deleted
    the DOCKING_PRO_DEPLOY=customer line from their compose file) must still
    resolve to Academic, since resolve_tier() forces Academic under
    is_production_deploy() unless a verified license key is present."""
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    clear_paths_cache()
    try:
        _bake_marker(monkeypatch, tmp_path)
        assert TierManager.from_env().tier == ProductTier.ACADEMIC
    finally:
        clear_paths_cache()


def test_prebuilt_without_deploy_cannot_grant_pro_without_key(monkeypatch) -> None:
    """P4-001: DOCKING_PRO_USE_PREBUILT alone must not grant paid tiers without a license."""
    monkeypatch.setenv("DOCKING_PRO_USE_PREBUILT", "true")
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    assert TierManager.resolve_tier() == ProductTier.ACADEMIC


def test_force_downgrade_allows_academic_boot_with_stale_pro_key(monkeypatch) -> None:
    """P4-004: customers can self-downgrade while keeping the key via DOCKING_PRO_FORCE_DOWNGRADE."""
    install_test_keypair(monkeypatch)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    key = generate_license_key(ProductTier.PRO)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    monkeypatch.setenv("DOCKING_PRO_FORCE_DOWNGRADE", "1")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    from docking_pro.licensing.license_manager import enforce_production_deploy

    enforce_production_deploy()
    assert TierManager.from_env().tier == ProductTier.ACADEMIC


def test_customer_deploy_pro_tier_requires_valid_license(monkeypatch) -> None:
    """P4-001/P4-003: Pro tier in a customer deploy still requires a verified license."""
    from docking_pro.licensing.license_manager import ProductionDeployError, enforce_production_deploy

    install_test_keypair(monkeypatch)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "not-a-valid-key")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    with pytest.raises(ProductionDeployError, match="invalid or expired"):
        enforce_production_deploy()

    install_test_keypair(monkeypatch)
    valid_key = generate_license_key(ProductTier.PRO)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", valid_key)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    enforce_production_deploy()
    assert TierManager.from_env().tier == ProductTier.PRO


def test_enforce_production_deploy_requires_sso_cookie_secret(monkeypatch) -> None:
    """N-007: Enterprise + SSO in production requires a strong cookie secret."""
    from docking_pro.licensing.license_manager import ProductionDeployError, enforce_production_deploy

    install_test_keypair(monkeypatch)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    key = generate_license_key(ProductTier.ENTERPRISE)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    monkeypatch.setenv("DOCKING_PRO_AUDIT_HMAC_KEY", "a" * 64)
    monkeypatch.setenv("DOCKING_PRO_SSO_ENABLED", "1")
    monkeypatch.delenv("DOCKING_PRO_SSO_COOKIE_SECRET", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)

    with pytest.raises(ProductionDeployError, match="DOCKING_PRO_SSO_COOKIE_SECRET"):
        enforce_production_deploy()

    monkeypatch.setenv("DOCKING_PRO_SSO_COOKIE_SECRET", "x" * 32)
    with pytest.raises(ProductionDeployError, match="identity provider|CLIENT_ID"):
        enforce_production_deploy()

    monkeypatch.setenv("DOCKING_PRO_SSO_PROVIDER", "okta")
    monkeypatch.setenv("DOCKING_PRO_SSO_OKTA_CLIENT_ID", "okta-client")
    monkeypatch.setenv("DOCKING_PRO_SSO_OKTA_CLIENT_SECRET", "okta-secret")
    monkeypatch.setenv(
        "DOCKING_PRO_SSO_OKTA_SERVER_METADATA_URL",
        "https://example.okta.com/.well-known/openid-configuration",
    )
    enforce_production_deploy()


def test_enforce_production_deploy_requires_webhook_secret_when_url_set(monkeypatch) -> None:
    """N-008: Enterprise production with webhook URL must require signing secret."""
    from docking_pro.licensing.license_manager import ProductionDeployError, enforce_production_deploy

    install_test_keypair(monkeypatch)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    key = generate_license_key(ProductTier.ENTERPRISE)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    monkeypatch.setenv("DOCKING_PRO_AUDIT_HMAC_KEY", "a" * 64)
    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_URL", "https://hooks.example.com/hook")
    monkeypatch.delenv("DOCKING_PRO_WEBHOOK_SECRET", raising=False)
    monkeypatch.delenv("DOCKING_PRO_SSO_ENABLED", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)

    with pytest.raises(ProductionDeployError, match="DOCKING_PRO_WEBHOOK_SECRET"):
        enforce_production_deploy()

    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_SECRET", "unit-test-webhook-secret")
    enforce_production_deploy()

def test_enforce_production_deploy_rejects_license_private_key(monkeypatch) -> None:
    """Customer packs must not carry the Ed25519 signing private key."""
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    install_test_keypair(monkeypatch)
    from docking_pro.licensing.license_manager import ProductionDeployError, enforce_production_deploy

    with pytest.raises(ProductionDeployError, match="DOCKING_PRO_LICENSE_PRIVATE_KEY"):
        enforce_production_deploy()

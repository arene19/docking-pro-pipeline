"""Tests for product tier helpers (legacy shim)."""

from __future__ import annotations

from license_test_keys import install_test_keypair

from docking_pro.licensing import tier as tier_module
from docking_pro.licensing.tier_manager import TierManager, get_tier_manager


def test_academic_default(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    assert tier_module.get_product_tier() == "academic"
    assert not tier_module.is_pro_tier()
    assert not tier_module.is_enterprise_tier()


def test_pro_aliases(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "biotech")
    assert tier_module.get_product_tier() == "pro"
    assert tier_module.is_pro_tier()
    assert not tier_module.is_enterprise_tier()


def test_enterprise_tier(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    assert tier_module.get_product_tier() == "enterprise"
    assert tier_module.is_enterprise_tier()
    assert tier_module.is_pro_tier()


def test_tier_display_name(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    assert tier_module.tier_display_name() == "Academic"
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    assert tier_module.tier_display_name() == "Pro"
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    assert tier_module.tier_display_name() == "Enterprise"


def test_shim_delegates_to_tier_manager(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    manager = get_tier_manager()
    assert tier_module.get_product_tier() == manager.tier.value
    assert tier_module.is_pro_tier() == manager.is_pro_accessible()
    assert tier_module.tier_display_name() == manager.display_name()
    assert tier_module.pro_feature_label("GNINA") == manager.pro_feature_label("GNINA")


def test_resolve_tier_direct(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "premium")
    assert TierManager.resolve_tier() == TierManager.from_env().tier


def test_shim_downgrades_to_academic_in_customer_deploy_without_license(monkeypatch) -> None:
    """P4-001: the legacy shim must also refuse to honor DOCKING_PRO_TIER=pro
    for customer deploys that lack a verified license key."""
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    assert tier_module.get_product_tier() == "academic"
    assert not tier_module.is_pro_tier()
    assert not tier_module.is_enterprise_tier()


def test_shim_force_downgrade_ignores_license(monkeypatch) -> None:
    from docking_pro.licensing.license_manager import generate_license_key
    from docking_pro.licensing.tier_manager import ProductTier

    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", generate_license_key(ProductTier.ENTERPRISE))
    monkeypatch.setenv("DOCKING_PRO_FORCE_DOWNGRADE", "1")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    assert tier_module.get_product_tier() == "academic"

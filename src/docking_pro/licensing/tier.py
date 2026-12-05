"""Backward-compatible tier helpers — delegates to tier_manager."""

from __future__ import annotations

from docking_pro.licensing.tier_manager import (
    Feature,
    ProductTier,
    TierLimits,
    TierManager,
    get_limits,
    get_tier_manager,
    is_enterprise_accessible,
    is_pro_accessible,
)


def get_product_tier() -> str:
    """Return the active product tier."""
    return get_tier_manager().tier.value


def is_pro_tier() -> bool:
    return is_pro_accessible()


def is_enterprise_tier() -> bool:
    return is_enterprise_accessible()


def pro_feature_label(feature: str) -> str:
    return get_tier_manager().pro_feature_label(feature)


def enterprise_feature_label(feature: str) -> str:
    return get_tier_manager().enterprise_feature_label(feature)


def tier_display_name() -> str:
    """Human-readable tier label for UI badges."""
    return get_tier_manager().display_name()

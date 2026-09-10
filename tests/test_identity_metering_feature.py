"""Feature gate for the Enterprise Identity & metering pack."""

from __future__ import annotations

import pytest

from docking_pro.licensing.tier_manager import Feature, TierManager


def test_identity_metering_is_enterprise_only(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    assert TierManager.from_env().is_feature_enabled(Feature.IDENTITY_METERING) is True


@pytest.mark.parametrize("tier", ["academic", "pro"])
def test_identity_metering_disabled_on_non_enterprise(monkeypatch, tier: str) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    assert TierManager.from_env().is_feature_enabled(Feature.IDENTITY_METERING) is False


def test_identity_metering_feature_value() -> None:
    assert Feature.IDENTITY_METERING.value == "identity_metering"

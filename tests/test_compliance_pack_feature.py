"""Feature gate for the Enterprise Compliance & validation pack."""

from __future__ import annotations

import pytest

from docking_pro.licensing.tier_manager import Feature, TierManager


def test_compliance_pack_is_enterprise_only(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    assert TierManager.from_env().is_feature_enabled(Feature.COMPLIANCE_PACK) is True


@pytest.mark.parametrize("tier", ["academic", "pro"])
def test_compliance_pack_disabled_on_non_enterprise(monkeypatch, tier: str) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    assert TierManager.from_env().is_feature_enabled(Feature.COMPLIANCE_PACK) is False


def test_compliance_pack_feature_value() -> None:
    assert Feature.COMPLIANCE_PACK.value == "compliance_pack"

"""Feature gate for the Pro+ Library screening presets pack."""

from __future__ import annotations

import pytest

from docking_pro.licensing.tier_manager import Feature, TierManager


@pytest.mark.parametrize("tier", ["pro", "enterprise"])
def test_library_presets_enabled_on_pro_plus(monkeypatch, tier: str) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    assert TierManager.from_env().is_feature_enabled(Feature.LIBRARY_PRESETS) is True


def test_library_presets_disabled_on_academic(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    assert TierManager.from_env().is_feature_enabled(Feature.LIBRARY_PRESETS) is False


def test_library_presets_feature_value() -> None:
    assert Feature.LIBRARY_PRESETS.value == "library_presets"

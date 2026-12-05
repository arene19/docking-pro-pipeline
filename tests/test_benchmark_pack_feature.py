"""Feature gate for the Pro+ Benchmark / enrichment pack."""

from __future__ import annotations

import pytest

from docking_pro.licensing.tier_manager import Feature, TierManager


@pytest.mark.parametrize("tier", ["pro", "enterprise"])
def test_benchmark_pack_enabled_on_pro_plus(monkeypatch, tier: str) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    assert TierManager.from_env().is_feature_enabled(Feature.BENCHMARK_PACK) is True


def test_benchmark_pack_disabled_on_academic(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    assert TierManager.from_env().is_feature_enabled(Feature.BENCHMARK_PACK) is False


def test_benchmark_pack_feature_value() -> None:
    assert Feature.BENCHMARK_PACK.value == "benchmark_pack"

"""Lightweight checks that Benchmark pack upgrade/docs/env wiring is present."""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.licensing.tier_manager import Feature, TierManager
from docking_pro.ui.components.upgrade_panel import TIER_COMPARISON_ROWS

ROOT = Path(__file__).resolve().parents[1]


def test_upgrade_panel_includes_benchmark_pack_row() -> None:
    featured = {row[4] for row in TIER_COMPARISON_ROWS if row[4] is not None}
    assert Feature.BENCHMARK_PACK in featured
    labels = {row[0] for row in TIER_COMPARISON_ROWS}
    assert "Benchmark / enrichment pack" in labels
    row = next(r for r in TIER_COMPARISON_ROWS if r[4] is Feature.BENCHMARK_PACK)
    assert row[1] == "Teaser" and row[2] == "✓" and row[3] == "✓"


def test_benchmark_pack_enabled_for_pro_and_enterprise(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    assert TierManager.from_env().is_feature_enabled(Feature.BENCHMARK_PACK) is True

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    assert TierManager.from_env().is_feature_enabled(Feature.BENCHMARK_PACK) is True


def test_benchmark_pack_disabled_for_academic(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    assert TierManager.from_env().is_feature_enabled(Feature.BENCHMARK_PACK) is False


def test_benchmark_pack_doc_has_ui_paths_and_non_claims() -> None:
    text = (ROOT / "docs" / "BENCHMARK_PACK.md").read_text(encoding="utf-8")
    assert "Results → Overview → Benchmark / enrichment" in text
    assert "Results → Benchmark" in text
    assert "DEMO_BANNER" in text
    assert "Markdown" in text and "PDF" in text
    assert "SCIENTIFIC_LIMITATIONS.md" in text
    assert "Not** a full CASF" in text or "not a full CASF" in text.lower()
    assert "Landing" not in text
    assert "(Chat 3)" not in text
    assert "(Chat 4)" not in text


def test_customer_install_points_at_benchmark_docs() -> None:
    text = (ROOT / "CUSTOMER_INSTALL.md").read_text(encoding="utf-8")
    assert "docs/BENCHMARK_PACK.md" in text


def test_env_templates_note_benchmark_pack() -> None:
    for name in (".env.customer.pro", ".env.customer.enterprise"):
        if not (ROOT / name).is_file():
            # Gitignored, so no worktree has it, nor the container leg that mounts
            # one. Only a run in the main checkout covers this; no routine leg does.
            pytest.skip(f"{name} not present (gitignored local template)")
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "Feature.BENCHMARK_PACK" in text
        assert "docs/BENCHMARK_PACK.md" in text


def test_pack_init_reexports_helpers() -> None:
    from docking_pro import benchmark

    assert hasattr(benchmark, "BenchmarkReport")
    assert hasattr(benchmark, "build_benchmark_report")
    assert hasattr(benchmark, "build_demo_benchmark_report")
    assert hasattr(benchmark, "attach_redock")
    assert hasattr(benchmark, "load_demo_labels")
    assert hasattr(benchmark, "DEMO_BANNER")
    assert hasattr(benchmark, "report_to_markdown")
    assert hasattr(benchmark, "report_to_pdf_bytes")
    assert "build_benchmark_report" in benchmark.__all__
    assert "to_pdf" in benchmark.__all__

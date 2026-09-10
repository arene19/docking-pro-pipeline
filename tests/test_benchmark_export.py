"""Markdown / PDF export for BenchmarkReport (Chat 3)."""

from __future__ import annotations

import pandas as pd
import pytest

from docking_pro.benchmark.export import report_to_markdown, report_to_pdf_bytes, to_pdf
from docking_pro.benchmark.pipeline import build_benchmark_report
from docking_pro.benchmark.report import BENCHMARK_DISCLAIMER


def _labeled_df() -> pd.DataFrame:
    rows = []
    for i in range(5):
        rows.append({"ligand_id": f"A{i}", "score": -10.0 + i, "label": 1})
    for i in range(15):
        rows.append({"ligand_id": f"D{i}", "score": float(i), "label": 0})
    return pd.DataFrame(rows)


def test_report_to_markdown_contains_auc_and_disclaimer(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    report = build_benchmark_report(_labeled_df(), source="labeled_csv")
    md = report_to_markdown(report)
    assert "ROC-AUC" in md
    assert report.roc_auc is not None
    assert f"{report.roc_auc:.3f}" in md or "AUC" in md
    assert "disclaimer" in md.lower() or BENCHMARK_DISCLAIMER.split(".")[0] in md
    assert "SCIENTIFIC_LIMITATIONS" in md
    assert "DEMO DATA" not in md


def test_demo_banner_in_markdown_and_pdf(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    report = build_benchmark_report(
        _labeled_df(),
        source="demo",
        is_demo=True,
    )
    md = report_to_markdown(report)
    assert "DEMO DATA" in md
    assert "not a customer assay" in md.lower()

    pdf = report_to_pdf_bytes(report)
    assert isinstance(pdf, (bytes, bytearray))
    assert len(pdf) > 100
    assert pdf[:4] == b"%PDF"
    # Demo PDF should be at least as large as a non-demo report (banner adds content).
    non_demo = build_benchmark_report(_labeled_df(), source="labeled_csv", is_demo=False)
    assert len(pdf) >= len(report_to_pdf_bytes(non_demo)) - 50


def test_report_to_pdf_bytes_nonempty_smoke(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    report = build_benchmark_report(_labeled_df(), source="labeled_csv", target_name="T1")
    pdf = report_to_pdf_bytes(report)
    assert isinstance(pdf, (bytes, bytearray))
    assert len(pdf) > 100
    assert pdf[:4] == b"%PDF"


def test_to_pdf_writes_file(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    report = build_benchmark_report(_labeled_df(), source="labeled_csv")
    out = to_pdf(report, tmp_path / "benchmark_report.pdf")
    assert out.is_file()
    assert out.stat().st_size > 100

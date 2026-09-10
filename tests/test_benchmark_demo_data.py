"""Demo actives/decoys + redock attach + scores template (Chat 2)."""

from __future__ import annotations

import math

import pandas as pd
import pytest

from docking_pro.benchmark.demo_data import (
    DEMO_BANNER,
    IS_DEMO,
    demo_csv_path,
    load_demo_labels,
)
from docking_pro.benchmark.pipeline import (
    attach_redock,
    build_benchmark_report,
    build_demo_benchmark_report,
    merge_uploaded_labels,
    template_from_scores,
)
from docking_pro.benchmark.report import BenchmarkReport
from docking_pro.ui.components.vs_metrics_panel import scores_df_to_vs_template
from docking_pro.validation.receptor_validation import RedockingResult, save_redocking_result


def _reset_paths(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()


def test_load_demo_labels_shape_and_ids() -> None:
    df = load_demo_labels()
    assert list(df.columns) == ["ligand_id", "score", "label"]
    assert 20 <= len(df) <= 40
    assert set(df["label"].unique()) <= {0, 1}
    assert df["label"].sum() >= 1
    assert (df["label"] == 0).sum() >= 1
    assert all(
        str(lid).startswith("DEMO_ACTIVE_") or str(lid).startswith("DEMO_DECOY_")
        for lid in df["ligand_id"]
    )
    assert demo_csv_path().is_file()
    assert "demo data" in DEMO_BANNER.lower() or "DEMO DATA" in DEMO_BANNER
    assert "not a customer assay" in DEMO_BANNER.lower()
    assert IS_DEMO is True


def test_demo_report_is_demo_and_auc_finite(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    report = build_demo_benchmark_report()
    assert report.source == "demo"
    assert report.is_demo is True
    assert report.n_compounds == len(load_demo_labels())
    assert report.roc_auc is not None
    assert math.isfinite(report.roc_auc)
    # Sensible non-trivial enrichment for the synthetic set (not random ~0.5).
    assert report.roc_auc > 0.7
    assert report.redock is None


def test_attach_redock_when_sidecar_present(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    _reset_paths(monkeypatch, tmp_path)
    save_redocking_result(
        RedockingResult(
            target_name="DemoTarget",
            status="pass",
            rmsd_angstrom=1.1,
            detail="1.10 Å vs. crystal LIG",
            checked_at="2026-07-10T00:00:00+00:00",
        )
    )
    report = build_benchmark_report(
        load_demo_labels(),
        source="demo",
        is_demo=True,
        target_name="DemoTarget",
    )
    assert report.redock is None
    attach_redock(report, "DemoTarget")
    assert report.redock is not None
    assert report.redock["target_name"] == "DemoTarget"
    assert report.redock["status"] == "pass"
    assert report.redock["passed"] is False
    assert report.redock["stale"] is True
    assert report.redock["rmsd_angstrom"] == pytest.approx(1.1)
    assert report.redock["detail"]
    assert report.redock["checked_at"]


def test_attach_redock_noop_when_absent(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    _reset_paths(monkeypatch, tmp_path)
    report = build_demo_benchmark_report(target_name="MissingTarget")
    assert report.redock is None
    # Explicit attach also no-ops.
    attach_redock(report, "MissingTarget")
    assert report.redock is None


def test_build_demo_benchmark_report_attaches_redock(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    _reset_paths(monkeypatch, tmp_path)
    save_redocking_result(
        RedockingResult(
            target_name="CDK2",
            status="marginal",
            rmsd_angstrom=2.5,
            detail="2.50 Å",
            checked_at="2026-07-10T12:00:00+00:00",
        )
    )
    report = build_demo_benchmark_report(target_name="CDK2")
    assert report.is_demo is True
    assert report.redock is not None
    assert report.redock["status"] == "marginal"
    assert report.redock["stale"] is True
    assert report.redock["passed"] is False


def test_template_from_scores_matches_vs_panel() -> None:
    scores = pd.DataFrame(
        {
            "ligand_name": ["L1", "L2", "L3"],
            "best_affinity": [-9.1, -5.0, -3.2],
        }
    )
    expected = scores_df_to_vs_template(scores)
    got = template_from_scores(scores)
    assert list(got.columns) == ["ligand_id", "score", "label"]
    assert got.equals(expected)
    assert (got["label"] == "").all()


def test_merge_uploaded_labels() -> None:
    scores = pd.DataFrame(
        {
            "ligand_id": ["A", "B", "C"],
            "score": [-8.0, -4.0, -2.0],
            "label": ["", "", ""],
        }
    )
    labels = pd.DataFrame({"ligand_id": ["A", "C"], "label": [1, 0]})
    merged = merge_uploaded_labels(scores, labels)
    assert list(merged.columns) == ["ligand_id", "score", "label"]
    assert merged["ligand_id"].tolist() == ["A", "C"]
    assert merged["label"].tolist() == [1, 0]


def test_demo_banner_on_report_path(monkeypatch) -> None:
    """is_demo True implies UI should show DEMO_BANNER (constant available)."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    report = build_demo_benchmark_report()
    assert isinstance(report, BenchmarkReport)
    assert report.is_demo is True
    assert "customer assay" in DEMO_BANNER.lower()

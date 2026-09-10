"""Core Benchmark report builder (Chat 1)."""

from __future__ import annotations

import pandas as pd
import pytest

from docking_pro.benchmark.pipeline import (
    build_benchmark_report,
    load_benchmark_report,
    normalize_labels_frame,
    save_benchmark_report,
)
from docking_pro.benchmark.report import BENCHMARK_DISCLAIMER, BenchmarkReport


def _perfect_ranking_df(n_actives: int = 10, n_decoys: int = 90) -> pd.DataFrame:
    """Actives all rank above decoys (lower score = better)."""
    rows = []
    for i in range(n_actives):
        rows.append({"ligand_id": f"A{i}", "score": -100.0 + i, "label": 1})
    for i in range(n_decoys):
        rows.append({"ligand_id": f"D{i}", "score": float(i), "label": 0})
    return pd.DataFrame(rows)


def test_perfect_ranking_high_auc_and_ef(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    report = build_benchmark_report(_perfect_ranking_df(), source="labeled_csv")
    assert report.n_compounds == 100
    assert report.n_actives == 10
    assert report.n_decoys == 90
    assert report.roc_auc is not None and report.roc_auc == pytest.approx(1.0)
    assert report.ef_1pct is not None and report.ef_1pct > 1.0
    assert report.ef_xpct is not None and report.ef_xpct > 1.0
    assert report.ef_fraction == 0.05
    assert "SCIENTIFIC_LIMITATIONS.md" in report.disclaimer


def test_all_active_metrics_are_none(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    df = pd.DataFrame(
        {
            "ligand_id": ["a", "b", "c"],
            "score": [-8.0, -7.0, -6.0],
            "label": [1, 1, 1],
        }
    )
    report = build_benchmark_report(df, source="labeled_csv")
    assert report.n_actives == 3
    assert report.n_decoys == 0
    # AUC undefined without decoys; EF is defined (ratio vs random = 1.0).
    assert report.roc_auc is None
    assert report.ef_1pct == pytest.approx(1.0)
    assert report.ef_xpct == pytest.approx(1.0)
    assert report.to_dict()["roc_auc"] is None


def test_all_decoy_metrics_are_none(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    df = pd.DataFrame(
        {
            "ligand_id": ["a", "b", "c"],
            "score": [-1.0, 0.0, 1.0],
            "label": [0, 0, 0],
        }
    )
    report = build_benchmark_report(df, source="labeled_csv")
    assert report.n_actives == 0
    assert report.n_decoys == 3
    assert report.roc_auc is None
    assert report.ef_1pct is None
    assert report.ef_xpct is None
    assert all(report.to_dict()[k] is None for k in ("roc_auc", "ef_1pct", "ef_xpct"))


def test_feature_off_rejected(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    with pytest.raises(PermissionError, match="BENCHMARK_PACK"):
        build_benchmark_report(_perfect_ranking_df(2, 2), source="labeled_csv")


def test_to_dict_round_trip(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    report = build_benchmark_report(
        _perfect_ranking_df(5, 15),
        source="screening_plus_labels",
        target_name="CDK2",
        run_id="run-1",
        redock={"target_name": "CDK2", "status": "pass", "rmsd_angstrom": 1.2},
        ef_fraction=0.05,
    )
    restored = BenchmarkReport.from_dict(report.to_dict())
    assert restored.to_dict() == report.to_dict()
    assert restored.target_name == "CDK2"
    assert restored.redock is not None
    assert restored.disclaimer == BENCHMARK_DISCLAIMER


def test_nan_becomes_none_in_to_dict() -> None:
    report = BenchmarkReport(roc_auc=float("nan"), ef_1pct=float("inf"), ef_xpct=None)
    payload = report.to_dict()
    assert payload["roc_auc"] is None
    assert payload["ef_1pct"] is None
    assert payload["ef_xpct"] is None


def test_normalize_labels_frame_aliases() -> None:
    df = pd.DataFrame(
        {
            "ligand_name": ["x", "y"],
            "best_affinity": [-9.0, -2.0],
            "label": [1, 0],
        }
    )
    out = normalize_labels_frame(df)
    assert list(out.columns) == ["ligand_id", "score", "label"]
    assert out["label"].tolist() == [1, 0]


def test_normalize_missing_columns() -> None:
    with pytest.raises(ValueError, match="ligand_id"):
        normalize_labels_frame(pd.DataFrame({"score": [1.0], "label": [1]}))


def test_save_load_json(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    report = build_benchmark_report(_perfect_ranking_df(3, 7), source="labeled_csv")
    path = tmp_path / "results" / "benchmark" / "benchmark_report.json"
    saved = save_benchmark_report(report, path)
    assert saved == path
    loaded = load_benchmark_report(path)
    assert loaded.to_dict() == report.to_dict()


def test_redock_omitted_when_not_provided(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    report = build_benchmark_report(_perfect_ranking_df(2, 2), source="demo", is_demo=True)
    assert report.redock is None
    assert report.is_demo is True
    assert report.to_dict()["redock"] is None

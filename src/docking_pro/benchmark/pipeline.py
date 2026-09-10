"""Build BenchmarkReport from labeled scores.

Reuses ``docking_pro.chemistry.vs_metrics`` and the same column rules as the
VS metrics panel — does not duplicate AUC/EF loops.

Chat 2 helpers: ``template_from_scores``, ``merge_uploaded_labels``,
``attach_redock``, ``build_demo_benchmark_report``.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from docking_pro.benchmark.demo_data import IS_DEMO, load_demo_labels
from docking_pro.benchmark.report import (
    BENCHMARK_DISCLAIMER,
    BenchmarkReport,
    BenchmarkSource,
    _json_safe_float,
)
from docking_pro.chemistry.vs_metrics import enrichment_factor, roc_auc
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.paths import rel
from docking_pro.ui.components.vs_metrics_panel import scores_df_to_vs_template
from docking_pro.validation.receptor_validation import redocking_result_with_freshness

# Same required columns / aliases as ui.components.vs_metrics_panel.
_REQUIRED_VS_COLUMNS = frozenset({"ligand_id", "score", "label"})
_SCORE_ALIASES = ("score", "best_affinity", "best_cnn_affinity", "Docking_Score_kcal_mol")
_ID_ALIASES = ("ligand_id", "ligand_name", "Ligand_ID", "Name")
_LABEL_ALIASES = ("label", "active", "is_active", "Label")


def _require_benchmark_pack() -> None:
    if not get_tier_manager().is_feature_enabled(Feature.BENCHMARK_PACK):
        raise PermissionError(
            "Benchmark / enrichment pack requires Feature.BENCHMARK_PACK "
            "(Pro or Enterprise; set DOCKING_PRO_TIER=pro)."
        )


def normalize_labels_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Return a frame with canonical ``ligand_id``, ``score``, ``label`` (1/0).

    Accepts the same score/id aliases as the VS metrics panel. Raises
    ``ValueError`` when required columns cannot be resolved.
    """
    if df is None or not isinstance(df, pd.DataFrame):
        raise ValueError(
            f"CSV must include columns: {', '.join(sorted(_REQUIRED_VS_COLUMNS))}"
        )

    id_col = next((c for c in _ID_ALIASES if c in df.columns), None)
    score_col = next((c for c in _SCORE_ALIASES if c in df.columns), None)
    label_col = next((c for c in _LABEL_ALIASES if c in df.columns), None)

    missing: set[str] = set()
    if id_col is None:
        missing.add("ligand_id")
    if score_col is None:
        missing.add("score")
    if label_col is None:
        missing.add("label")
    if missing:
        raise ValueError(
            f"CSV must include columns: {', '.join(sorted(_REQUIRED_VS_COLUMNS))}"
        )

    labels = pd.to_numeric(df[label_col], errors="coerce").fillna(0).astype(int)
    # Clamp non-{0,1} to 0/1 for count stability (truthy → 1).
    labels = (labels != 0).astype(int)

    return pd.DataFrame(
        {
            "ligand_id": df[id_col].astype(str),
            "score": pd.to_numeric(df[score_col], errors="coerce").fillna(0),
            "label": labels,
        }
    ).reset_index(drop=True)


def build_benchmark_report(
    labels_df: Any,
    *,
    source: BenchmarkSource,
    is_demo: bool = False,
    target_name: str | None = None,
    run_id: str | None = None,
    redock: dict[str, Any] | None = None,
    ef_fraction: float = 0.05,
) -> BenchmarkReport:
    """Compute ROC-AUC + EF metrics and return a ``BenchmarkReport``.

    Gates on ``Feature.BENCHMARK_PACK``. Metrics reuse ``chemistry.vs_metrics``
    (same math as ``compute_vs_metrics_from_frame``). ``ef_xpct`` is EF at
    ``ef_fraction`` (default 5%).
    """
    _require_benchmark_pack()

    if not isinstance(labels_df, pd.DataFrame):
        labels_df = pd.DataFrame(labels_df)

    normalized = normalize_labels_frame(labels_df)
    scores = normalized["score"].to_numpy(dtype=float)
    labels = normalized["label"].to_numpy(dtype=int)

    n_compounds = int(len(normalized))
    n_actives = int(labels.sum())
    n_decoys = n_compounds - n_actives

    auc = roc_auc(scores, labels)
    ef1 = enrichment_factor(scores, labels, fraction=0.01)
    efx = enrichment_factor(scores, labels, fraction=float(ef_fraction))

    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    return BenchmarkReport(
        schema_version=1,
        created_at=created_at,
        source=source,
        is_demo=is_demo,
        target_name=target_name,
        run_id=run_id,
        n_compounds=n_compounds,
        n_actives=n_actives,
        n_decoys=n_decoys,
        roc_auc=_json_safe_float(auc),
        ef_1pct=_json_safe_float(ef1),
        ef_xpct=_json_safe_float(efx),
        ef_fraction=float(ef_fraction),
        redock=redock if redock is not None else None,
        disclaimer=BENCHMARK_DISCLAIMER,
    )


def default_benchmark_report_path(filename: str = "benchmark_report.json") -> Path:
    """Default JSON path under ``results/benchmark/`` (workspace-aware)."""
    return rel("results", "benchmark", filename)


def save_benchmark_report(report: BenchmarkReport, path: str | Path | None = None) -> Path:
    """Write report JSON (atomic replace). Defaults to ``results/benchmark/benchmark_report.json``."""
    out = Path(path) if path is not None else default_benchmark_report_path()
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(report.to_dict(), indent=2)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(out)
    return out


def load_benchmark_report(path: str | Path) -> BenchmarkReport:
    """Load a ``BenchmarkReport`` from JSON written by ``save_benchmark_report``."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Benchmark report JSON must be an object")
    return BenchmarkReport.from_dict(data)


def template_from_scores(scores_df: pd.DataFrame) -> pd.DataFrame:
    """Build a ``ligand_id`` / ``score`` / ``label`` template from screening scores.

    Reuses ``scores_df_to_vs_template`` (VS metrics panel) — does not fork column
    rules. ``label`` is left empty for the user to fill (1=active, 0=decoy).
    """
    return scores_df_to_vs_template(scores_df)


def merge_uploaded_labels(
    scores_or_template_df: pd.DataFrame,
    labels_df: pd.DataFrame,
) -> pd.DataFrame:
    """Merge actives/decoys labels onto a scores or template frame by ``ligand_id``.

    Prefer uploading a single CSV that already has ``score`` + ``label`` and
    passing it to ``build_benchmark_report`` / ``normalize_labels_frame``. Use
    this helper when scores come from a run and labels are a separate upload
    (``ligand_id`` + ``label``, optionally with ``score`` that is ignored when
    scores are already present on the left frame).

    Returns a canonical ``ligand_id``, ``score``, ``label`` frame.
    """
    if scores_or_template_df is None or not isinstance(scores_or_template_df, pd.DataFrame):
        raise ValueError("scores_or_template_df must be a DataFrame")
    if labels_df is None or not isinstance(labels_df, pd.DataFrame):
        raise ValueError("labels_df must be a DataFrame")

    # Left side: resolve id + score (label may be empty on a template).
    id_col = next((c for c in _ID_ALIASES if c in scores_or_template_df.columns), None)
    score_col = next((c for c in _SCORE_ALIASES if c in scores_or_template_df.columns), None)
    if id_col is None or score_col is None:
        raise ValueError(
            f"Scores/template must include ligand id and score columns "
            f"(aliases: {', '.join(_ID_ALIASES)} / {', '.join(_SCORE_ALIASES)})"
        )

    left = pd.DataFrame(
        {
            "ligand_id": scores_or_template_df[id_col].astype(str),
            "score": pd.to_numeric(scores_or_template_df[score_col], errors="coerce"),
        }
    ).dropna(subset=["score"])

    label_col = next((c for c in _LABEL_ALIASES if c in labels_df.columns), None)
    label_id_col = next((c for c in _ID_ALIASES if c in labels_df.columns), None)
    if label_col is None or label_id_col is None:
        raise ValueError(
            "labels_df must include ligand id and label columns "
            f"(aliases: {', '.join(_ID_ALIASES)} / {', '.join(_LABEL_ALIASES)})"
        )

    right = pd.DataFrame(
        {
            "ligand_id": labels_df[label_id_col].astype(str),
            "label": pd.to_numeric(labels_df[label_col], errors="coerce").fillna(0).astype(int),
        }
    )
    right["label"] = (right["label"] != 0).astype(int)
    # One label per ligand_id (last wins if duplicates).
    right = right.drop_duplicates(subset=["ligand_id"], keep="last")

    merged = left.merge(right, on="ligand_id", how="inner")
    if merged.empty:
        raise ValueError("No overlapping ligand_id values between scores and labels")
    return merged.reset_index(drop=True)


def _redock_summary_dict(result: Any) -> dict[str, Any]:
    """Map ``RedockingResult`` into the BenchmarkReport.redock payload shape."""
    return {
        "target_name": result.target_name,
        "status": result.status,
        "rmsd_angstrom": result.rmsd_angstrom,
        "detail": result.detail,
        "checked_at": result.checked_at,
        "stale": bool(getattr(result, "stale", False)),
        "stale_reason": getattr(result, "stale_reason", "") or "",
        "passed": bool(getattr(result, "passed", False)),
    }


def attach_redock(report: BenchmarkReport, target_name: str) -> BenchmarkReport:
    """Attach the latest per-target redock summary into ``report.redock``.

    Uses ``redocking_result_with_freshness`` so a stored pass cannot stay green
    after setup changes. No-op when no result is stored for the target.
    """
    if not target_name:
        return report
    receptor_info: dict[str, Any] = {}
    try:
        from docking_pro.pipeline.config_utils import load_config

        receptors = (load_config() or {}).get("receptors") or {}
        if isinstance(receptors, dict) and isinstance(receptors.get(target_name), dict):
            receptor_info = receptors[target_name]
    except Exception:
        receptor_info = {}
    result = redocking_result_with_freshness(target_name, receptor_info)
    if result is None:
        return report
    report.redock = _redock_summary_dict(result)
    return report


def build_demo_benchmark_report(
    target_name: str | None = None,
    *,
    ef_fraction: float = 0.05,
    attach_redock_summary: bool = True,
) -> BenchmarkReport:
    """One-shot demo report from built-in synthetic actives/decoys.

    Sets ``source="demo"`` and ``is_demo=True``. When ``target_name`` is given
    and ``attach_redock_summary`` is True, attaches the latest redock sidecar
    entry if present.
    """
    labels = load_demo_labels()
    report = build_benchmark_report(
        labels,
        source="demo",
        is_demo=IS_DEMO,
        target_name=target_name,
        ef_fraction=ef_fraction,
    )
    if attach_redock_summary and target_name:
        attach_redock(report, target_name)
    return report

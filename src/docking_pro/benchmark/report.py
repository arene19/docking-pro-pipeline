"""Benchmark report artifact (schema_version=1)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Literal

BenchmarkSource = Literal["demo", "labeled_csv", "screening_plus_labels"]

BENCHMARK_DISCLAIMER = (
    "Enrichment metrics are for structure-based triage only — not clinical "
    "validation or calibrated binding affinities. See docs/SCIENTIFIC_LIMITATIONS.md."
)


def _json_safe_float(value: float | None) -> float | None:
    """Map NaN/Inf to None so the payload is JSON-serializable."""
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


@dataclass
class BenchmarkReport:
    """Chemist-facing enrichment / redock summary report.

    Contract fields match ``docs/BENCHMARK_PACK_AGENT_PROMPTS.md`` (schema_version=1).
    """

    schema_version: int = 1
    created_at: str = ""
    source: BenchmarkSource = "labeled_csv"
    is_demo: bool = False
    target_name: str | None = None
    run_id: str | None = None
    n_compounds: int = 0
    n_actives: int = 0
    n_decoys: int = 0
    roc_auc: float | None = None
    ef_1pct: float | None = None
    ef_xpct: float | None = None
    ef_fraction: float = 0.05
    redock: dict[str, Any] | None = None
    disclaimer: str = field(default=BENCHMARK_DISCLAIMER)

    def to_dict(self) -> dict[str, Any]:
        """Serialize for JSON; NaN/Inf metrics become ``None``."""
        return {
            "schema_version": self.schema_version,
            "created_at": self.created_at,
            "source": self.source,
            "is_demo": self.is_demo,
            "target_name": self.target_name,
            "run_id": self.run_id,
            "n_compounds": self.n_compounds,
            "n_actives": self.n_actives,
            "n_decoys": self.n_decoys,
            "roc_auc": _json_safe_float(self.roc_auc),
            "ef_1pct": _json_safe_float(self.ef_1pct),
            "ef_xpct": _json_safe_float(self.ef_xpct),
            "ef_fraction": self.ef_fraction,
            "redock": self.redock,
            "disclaimer": self.disclaimer,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BenchmarkReport:
        """Reconstruct a report from ``to_dict`` / JSON payload."""
        return cls(
            schema_version=int(data.get("schema_version", 1)),
            created_at=str(data.get("created_at") or ""),
            source=data.get("source") or "labeled_csv",  # type: ignore[arg-type]
            is_demo=bool(data.get("is_demo", False)),
            target_name=data.get("target_name"),
            run_id=data.get("run_id"),
            n_compounds=int(data.get("n_compounds") or 0),
            n_actives=int(data.get("n_actives") or 0),
            n_decoys=int(data.get("n_decoys") or 0),
            roc_auc=_json_safe_float(data.get("roc_auc")),
            ef_1pct=_json_safe_float(data.get("ef_1pct")),
            ef_xpct=_json_safe_float(data.get("ef_xpct")),
            ef_fraction=float(data.get("ef_fraction") if data.get("ef_fraction") is not None else 0.05),
            redock=data.get("redock"),
            disclaimer=str(data.get("disclaimer") or BENCHMARK_DISCLAIMER),
        )

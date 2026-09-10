"""Built-in demo actives/decoys set for Benchmark pack POCs.

This is **demo data** — synthetic scores for product demos only.
It is **not** a customer assay and must never be presented as real
experimental results.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

# UI / export copy — always surface when is_demo is True.
DEMO_BANNER = (
    "DEMO DATA — synthetic actives/decoys for product demos only. "
    "Not a customer assay and not real experimental results."
)

# Metadata flag for callers that need a constant (reports also set is_demo=True).
IS_DEMO = True

_DEMO_CSV = Path(__file__).resolve().parent / "data" / "demo_actives_decoys.csv"


def demo_csv_path() -> Path:
    """Path to the packaged demo actives/decoys CSV."""
    return _DEMO_CSV


def load_demo_labels() -> pd.DataFrame:
    """Return the tiny built-in demo DataFrame: ``ligand_id``, ``score``, ``label``.

    Rows use obviously fake IDs (``DEMO_ACTIVE_*`` / ``DEMO_DECOY_*``).
    Lower ``score`` is better (docking convention). Labels are 1=active, 0=decoy.
    """
    if not _DEMO_CSV.is_file():
        raise FileNotFoundError(
            f"Demo actives/decoys CSV missing: {_DEMO_CSV}. "
            "Reinstall the docking_pro package or restore benchmark/data/."
        )
    df = pd.read_csv(_DEMO_CSV)
    required = {"ligand_id", "score", "label"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(
            f"Demo CSV must include columns: {', '.join(sorted(required))}"
        )
    out = pd.DataFrame(
        {
            "ligand_id": df["ligand_id"].astype(str),
            "score": pd.to_numeric(df["score"], errors="coerce"),
            "label": pd.to_numeric(df["label"], errors="coerce").fillna(0).astype(int),
        }
    )
    if out["score"].isna().any():
        raise ValueError("Demo CSV contains non-numeric scores")
    return out.reset_index(drop=True)

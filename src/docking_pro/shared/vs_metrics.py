"""Virtual screening ROC / enrichment helpers (Streamlit-free)."""

from __future__ import annotations

from typing import Any

import pandas as pd

from docking_pro.chemistry.vs_metrics import enrichment_factor, roc_auc

_REQUIRED_VS_COLUMNS = frozenset({"ligand_id", "score", "label"})

# Common docking-result column aliases → VS metrics template columns.
_SCORE_ALIASES = ("score", "best_affinity", "best_cnn_affinity", "Docking_Score_kcal_mol")
_ID_ALIASES = ("ligand_id", "ligand_name", "Ligand_ID", "Name")


def compute_vs_metrics_from_frame(labels_df: pd.DataFrame) -> dict[str, Any]:
    """Return ROC-AUC and EF@1% from a labeled actives/decoys table.

    Raises ``ValueError`` when required columns are missing.
    """
    missing = _REQUIRED_VS_COLUMNS - set(labels_df.columns)
    if missing:
        raise ValueError(f"CSV must include columns: {', '.join(sorted(_REQUIRED_VS_COLUMNS))}")
    scores = pd.to_numeric(labels_df["score"], errors="coerce").fillna(0).to_numpy()
    labels = pd.to_numeric(labels_df["label"], errors="coerce").fillna(0).astype(int).to_numpy()
    return {
        "roc_auc": roc_auc(scores, labels),
        "ef_1pct": enrichment_factor(scores, labels, fraction=0.01),
    }


def scores_df_to_vs_template(scores_df: pd.DataFrame) -> pd.DataFrame:
    """Build a ligand_id/score/label template from scoped docking scores (P6-013).

    ``label`` is left empty so the user must supply actives/decoys before metrics run.
    """
    if scores_df is None or scores_df.empty:
        return pd.DataFrame(columns=["ligand_id", "score", "label"])

    id_col = next((c for c in _ID_ALIASES if c in scores_df.columns), None)
    score_col = next((c for c in _SCORE_ALIASES if c in scores_df.columns), None)
    if id_col is None or score_col is None:
        return pd.DataFrame(columns=["ligand_id", "score", "label"])

    out = pd.DataFrame(
        {
            "ligand_id": scores_df[id_col].astype(str),
            "score": pd.to_numeric(scores_df[score_col], errors="coerce"),
            "label": "",
        }
    )
    return out.dropna(subset=["score"]).reset_index(drop=True)

"""Synthetic accessibility scoring (Ertl SA_Score)."""

from __future__ import annotations

from rdkit import Chem

from docking_pro.chemistry.sa_score.ertl_sascorer import calculateScore


def calculate_sa_score(smiles: str) -> float | None:
    """Return SA score (1=easy, 10=hard) or None if SMILES invalid."""
    mol = Chem.MolFromSmiles(str(smiles).strip())
    if mol is None:
        return None
    try:
        score = calculateScore(mol)
        return float(score) if score is not None else None
    except Exception:
        return None

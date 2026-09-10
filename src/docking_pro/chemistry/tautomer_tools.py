"""Tautomer enumeration for Pro-tier docking."""

from __future__ import annotations

import re

from rdkit import Chem
from rdkit.Chem.MolStandardize import rdMolStandardize

from docking_pro.logging_config import get_logger

TAUTOMER_SUFFIX_RE = re.compile(r"^(?P<base>.+)_taut_\d+$")
logger = get_logger(__name__)


def _emit_run_warning(message: str) -> None:
    logger.warning(message)
    try:
        from docking_pro.pipeline.docking_engine import add_run_warning

        add_run_warning(message)
    except ImportError:
        pass


def enumerate_tautomers(smiles: str, *, max_tautomers: int = 3) -> list[str]:
    """Return up to max_tautomers unique canonical tautomer SMILES."""
    mol = Chem.MolFromSmiles(str(smiles).strip())
    if mol is None:
        raise ValueError("Could not parse SMILES for tautomer enumeration")

    enumerator = rdMolStandardize.TautomerEnumerator()
    tautomers = enumerator.Enumerate(mol)
    unique: list[str] = []
    seen: set[str] = set()
    truncated = False
    cap = max(1, max_tautomers)
    for taut in tautomers:
        canon = Chem.MolToSmiles(taut, isomericSmiles=True)
        if canon in seen:
            continue
        seen.add(canon)
        if len(unique) >= cap:
            truncated = True
            break
        unique.append(canon)
    if truncated:
        _emit_run_warning(
            f"Tautomer enumeration returned more than {cap} distinct tautomer(s) for '{smiles}' "
            f"but only the first {cap} were kept (max_tautomers={cap}) — "
            "additional plausible tautomers were not docked."
        )
    return unique or [Chem.MolToSmiles(mol, isomericSmiles=True)]


def expand_ligands_with_tautomers(
    ligands: dict[str, str],
    *,
    max_tautomers: int = 3,
) -> tuple[dict[str, str], dict[str, str]]:
    """Expand ligand dict with tautomer variants. Returns (expanded, tautomer_to_base map)."""
    expanded: dict[str, str] = {}
    base_map: dict[str, str] = {}
    for base_name, smiles in ligands.items():
        try:
            tautomers = enumerate_tautomers(smiles, max_tautomers=max_tautomers)
        except ValueError as exc:
            message = f"Tautomer enumeration skipped for {base_name}: {exc}"
            _emit_run_warning(message)
            expanded[base_name] = smiles
            base_map[base_name] = base_name
            continue
        if len(tautomers) == 1:
            expanded[base_name] = tautomers[0]
            base_map[base_name] = base_name
            continue
        for index, taut_smiles in enumerate(tautomers, start=1):
            taut_name = f"{base_name}_taut_{index}"
            expanded[taut_name] = taut_smiles
            base_map[taut_name] = base_name
    return expanded, base_map


def base_ligand_id(ligand_name: str, base_map: dict[str, str] | None = None) -> str:
    if base_map and ligand_name in base_map:
        return base_map[ligand_name]
    match = TAUTOMER_SUFFIX_RE.match(ligand_name)
    if match:
        return match.group("base")
    return ligand_name


def collapse_tautomer_screening_results(df, base_map: dict[str, str] | None = None):
    """Keep the best-scoring tautomer row per base ligand."""
    import pandas as pd

    if df is None or df.empty or "ligand_name" not in df.columns:
        return df
    working = df.copy()
    working["_base_ligand"] = working["ligand_name"].astype(str).map(lambda name: base_ligand_id(name, base_map))
    has_best_affinity = "best_affinity" in working.columns
    has_best_cnn_affinity = (
        "best_cnn_affinity" in working.columns and working["best_cnn_affinity"].notna().any()
    )
    if not has_best_affinity and not has_best_cnn_affinity:
        raise ValueError("Tautomer collapse requires best_cnn_affinity and/or best_affinity columns.")

    sort_cols: list[str] = []
    if has_best_cnn_affinity:
        sort_cols.append("best_cnn_affinity")
    if has_best_affinity:
        sort_cols.append("best_affinity")
    working = working.sort_values(sort_cols, na_position="last")
    collapsed = working.drop_duplicates("_base_ligand", keep="first").copy()
    collapsed["ligand_name"] = collapsed["_base_ligand"]
    collapsed = collapsed.drop(columns=["_base_ligand"])
    return collapsed.reset_index(drop=True)

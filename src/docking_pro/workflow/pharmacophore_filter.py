"""Pharmacophore-style filtering on PLIP hydrogen-bond contacts."""

from __future__ import annotations

import re

import pandas as pd

from docking_pro.pipeline.analysis import key_interactions_from_row, match_plip_rows

RESIDUE_TOKEN_RE = re.compile(r"([A-Za-z0-9]+:\d+|[A-Za-z]{3}\d+)")

# A well-formed required-residue token is either "chain:resnum" (e.g. A:217) or
# PLIP-style "RESNAME"+resnum (e.g. ASP217). Anything else can never match a PLIP
# contact cell and should be rejected at dry-run rather than silently matching nothing.
VALID_RESIDUE_TOKEN_RE = re.compile(r"^[A-Za-z0-9]+:\d+$|^[A-Za-z]{3}\d+$")


def is_valid_residue_token(token: str) -> bool:
    """Return True if token is a well-formed 'chain:resnum' or 'RESNAME+resnum' token."""
    return bool(VALID_RESIDUE_TOKEN_RE.match(str(token).strip()))


def parse_required_residues(raw: str | list[str] | None) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, list):
        tokens = raw
    else:
        tokens = re.split(r"[\s,;]+", str(raw).strip())
    return [token.strip().upper() for token in tokens if token.strip()]


def _normalize_residue_token(token: str) -> str:
    token = token.strip().upper()
    if ":" in token:
        chain, resnum = token.split(":", 1)
        if resnum.isdigit():
            return f"{chain}:{int(resnum)}"
    match = re.match(r"^([A-Z]{3})(\d+)$", token)
    if match:
        return f"{match.group(1)}{match.group(2)}"
    return token


def _token_match_keys(token: str) -> set[str]:
    """Expand a residue token into match keys. Chain-qualified tokens stay chain-bound.

    ``A:217`` matches ``A:217`` or ``A:ASP217`` but never ``B:217``.
    Unqualified ``ASP217`` still matches the same residue name+number on any chain.
    """
    normalized = _normalize_residue_token(token)
    keys = {normalized}
    if ":" in normalized:
        chain, rest = normalized.split(":", 1)
        keys.add(f"{chain}:{rest}")
        if rest.isdigit():
            keys.add(f"{chain}:{int(rest)}")
        else:
            match = re.match(r"^([A-Z]{3})(\d+)$", rest)
            if match:
                keys.add(f"{chain}:{int(match.group(2))}")
                keys.add(f"{chain}:{match.group(1)}{match.group(2)}")
        return keys
    match = re.match(r"^([A-Z]{3})(\d+)$", normalized)
    if match:
        keys.add(f"{match.group(1)}{int(match.group(2))}")
    return keys


def _residue_tokens_from_cell(cell) -> set[str]:
    if cell is None or (isinstance(cell, float) and pd.isna(cell)):
        return set()
    text = str(cell).replace(" ", "")
    tokens = RESIDUE_TOKEN_RE.findall(text)
    normalized = {_normalize_residue_token(token) for token in tokens}
    return {token for token in normalized if token}


def row_passes_hbond_filter(row: pd.Series, required_residues: list[str]) -> bool:
    """Return True when **every** required residue token matches found H-bonds (AND).

    Multiple residues mean all must be present (e.g. ``ASP217,SER220`` requires both).
    Each token still matches via its expanded keys (``A:217`` ↔ ``ASP217``).
    """
    if not required_residues:
        return True
    found_keys: set[str] = set()
    for token in _residue_tokens_from_cell(row.get("H_Bond_Residues")):
        found_keys |= _token_match_keys(token)
    for token in _residue_tokens_from_cell(row.get("Key_Interactions_PLIP")):
        found_keys |= _token_match_keys(token)
    for token in required_residues:
        normalized = _normalize_residue_token(token)
        if ":" in normalized:
            chain, resnum_raw = normalized.split(":", 1)
            if resnum_raw.isdigit():
                resnum = int(resnum_raw)
                # PLIP cells may omit chain information for H-bond contacts.
                # In that case, allow `A:217` to match `ASP217`-style tokens.
                if any(
                    (
                        k == f"{chain}:{resnum}"
                        or k.startswith(f"{chain}:")
                        or (re.match(r"^[A-Z]{3}\d+$", k) and k.endswith(str(resnum)))
                    )
                    for k in found_keys
                ):
                    continue
        if not (_token_match_keys(token) & found_keys):
            return False
    return True


def filter_dataframe_by_required_hbonds(df: pd.DataFrame, required_residues: list[str]) -> pd.DataFrame:
    if df.empty or not required_residues:
        return df
    mask = df.apply(lambda row: row_passes_hbond_filter(row, required_residues), axis=1)
    return df[mask].copy()


def _plip_row_for_ligand(plip_df: pd.DataFrame, ligand_id: str, target_name: str) -> dict | None:
    match = match_plip_rows(plip_df, ligand_id, target_name or None)
    if match.empty:
        return None
    return match.iloc[-1].to_dict()


def filter_screening_by_required_hbonds(
    screening_df: pd.DataFrame,
    *,
    target_name: str,
    required_residues: list[str],
    plip_df: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    """Drop screening rows whose best pose lacks required H-bond contacts."""
    if screening_df.empty or not required_residues:
        return screening_df, []

    plip_df = plip_df if plip_df is not None else pd.DataFrame()
    ligand_col = "ligand_name" if "ligand_name" in screening_df.columns else None
    if not ligand_col:
        return screening_df, []

    passed_names: list[str] = []
    skipped: list[str] = []
    for ligand_id in screening_df[ligand_col].astype(str).unique():
        plip_row = _plip_row_for_ligand(plip_df, ligand_id, target_name)
        check_row = pd.Series(
            {
                "H_Bond_Residues": plip_row.get("H_Bond_Residues", "None") if plip_row else "None",
                "Key_Interactions_PLIP": (
                    plip_row.get("Key_Interactions") or key_interactions_from_row(plip_row)
                    if plip_row
                    else "None"
                ),
            }
        )
        if row_passes_hbond_filter(check_row, required_residues):
            passed_names.append(ligand_id)
        else:
            skipped.append(ligand_id)

    filtered = screening_df[screening_df[ligand_col].astype(str).isin(passed_names)].copy()
    return filtered, skipped

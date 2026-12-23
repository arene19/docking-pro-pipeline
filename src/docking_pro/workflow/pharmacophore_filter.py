"""Pharmacophore-style filtering on PLIP hydrogen-bond contacts."""

from __future__ import annotations

import re

import pandas as pd

from docking_pro.logging_config import get_logger
from docking_pro.pipeline.analysis import key_interactions_from_row, match_plip_rows

logger = get_logger(__name__)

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
                # PLIP cells may omit chain information for H-bond contacts, so
                # `A:217` may legitimately arrive as `ASP217`.
                #
                # 11#8: this used to also accept any key starting with the
                # chain, so a pose whose only H-bond was `A:99` satisfied a
                # requirement for `A:217`, and a suffix test accepted `ASP1217`
                # for residue 217 (and `ASP217` for `A:17`). Compare the parsed
                # residue number instead.
                if any(k == f"{chain}:{resnum}" for k in found_keys):
                    continue
                unqualified_numbers = set()
                for key in found_keys:
                    if ":" in key:
                        continue
                    match_key = re.match(r"^[A-Z]{3}0*(\d+)$", key)
                    if match_key:
                        unqualified_numbers.add(int(match_key.group(1)))
                if resnum in unqualified_numbers:
                    continue
        if not (_token_match_keys(token) & found_keys):
            return False
    return True


def filter_dataframe_by_required_hbonds(df: pd.DataFrame, required_residues: list[str]) -> pd.DataFrame:
    if df.empty or not required_residues:
        return df
    mask = df.apply(lambda row: row_passes_hbond_filter(row, required_residues), axis=1)
    return df[mask].copy()


def _plip_row_for_ligand(
    plip_df: pd.DataFrame,
    ligand_id: str,
    target_name: str,
    run_id: str | None = None,
) -> dict | None:
    """Return the PLIP row that describes this ligand in **this** run.

    11#9: ``results/interaction_profile.csv`` accumulates across runs under the
    default additive policy, and ``match_plip_rows`` filters on ligand and
    receptor only — so the last row could belong to an earlier run with a
    different box, exhaustiveness or receptor conformer, and that row decided
    whether the ligand was kept. When a run id is known, rows of other runs are
    not eligible; no row for this run reads as "not scored", never as the old
    run's contacts.

    A profile with **no** ``run_id`` column at all is the same situation, not a
    safe one: it is what ``plip_backfill`` wrote before it stamped its rows, and
    what any profile predating the 11#9 fix looks like. Trusting ``iloc[-1]``
    there is exactly the behaviour this function exists to prevent, so a
    requested run id with nothing to match against also reads as "not scored".
    """
    match = match_plip_rows(plip_df, ligand_id, target_name or None)
    if match.empty:
        return None
    if run_id:
        if "run_id" not in match.columns:
            return None
        match = match[match["run_id"].astype(str) == str(run_id)]
        if match.empty:
            return None
    return match.iloc[-1].to_dict()


def filter_screening_by_required_hbonds(
    screening_df: pd.DataFrame,
    *,
    target_name: str,
    required_residues: list[str],
    plip_df: pd.DataFrame | None = None,
    run_id: str | None = None,
    reasons: dict[str, str] | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    """Drop screening rows whose best pose lacks required H-bond contacts.

    ``run_id`` scopes the PLIP profile to this run (11#9). ``reasons``, when
    given, is filled with why each dropped ligand was dropped, so a ligand that
    PLIP never scored in this run is reported as unscored rather than as one
    that simply lacks the contact.
    """
    if screening_df.empty or not required_residues:
        return screening_df, []

    plip_df = plip_df if plip_df is not None else pd.DataFrame()
    ligand_col = "ligand_name" if "ligand_name" in screening_df.columns else None
    if not ligand_col:
        return screening_df, []

    passed_names: list[str] = []
    skipped: list[str] = []
    unscored = 0
    for ligand_id in screening_df[ligand_col].astype(str).unique():
        plip_row = _plip_row_for_ligand(plip_df, ligand_id, target_name, run_id)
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
            if plip_row is None:
                unscored += 1
                if reasons is not None:
                    reasons[ligand_id] = "PLIP recorded no interactions for it in this run"
            elif reasons is not None:
                reasons[ligand_id] = "missing required H-bond to " + ", ".join(required_residues)

    if unscored and unscored == len(skipped) and not passed_names:
        # Every ligand was dropped for want of PLIP data, not for want of the
        # contact: say so once, loudly, instead of reporting an empty hit list
        # as though the pharmacophore had been evaluated (11#9).
        logger.warning(
            "Post-dock pharmacophore filter had no PLIP rows for run %s on %s: "
            "all %s ligand(s) were dropped as unscored, not as non-binders",
            run_id or "(unknown)",
            target_name or "(unknown target)",
            unscored,
        )

    filtered = screening_df[screening_df[ligand_col].astype(str).isin(passed_names)].copy()
    return filtered, skipped

"""Derive parent ligand IDs and enumeration types for export provenance."""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

TAUTOMER_SUFFIX_RE = re.compile(r"^(?P<base>.+)_taut_\d+$")
PROTONATION_SUFFIX_RE = re.compile(r"^(?P<base>.+)_prot_\d+$")
_STEREO_SUFFIX_RE = re.compile(r"^(?P<base>.+)_[RS]$")
_ISO_SUFFIX_RE = re.compile(r"^(?P<base>.+)_iso\d+$")

# Ordered so stacked names like lig_prot_1_taut_2 peel one suffix per pass.
_ENUM_SUFFIX_PATTERNS = (
    TAUTOMER_SUFFIX_RE,
    PROTONATION_SUFFIX_RE,
    _STEREO_SUFFIX_RE,
    _ISO_SUFFIX_RE,
)


def peel_one_enum_suffix(ligand_name: str) -> str | None:
    """Peel a single known enum suffix; return the base or ``None`` if none match."""
    name = str(ligand_name or "").strip()
    if not name:
        return None
    for pattern in _ENUM_SUFFIX_PATTERNS:
        match = pattern.match(name)
        if match:
            return match.group("base")
    return None


def resolve_parent_ligand_id(ligand_name: str) -> str:
    """Return the parent compound ID, recursively stripping known enum suffixes.

    Known suffixes: ``_taut_N``, ``_prot_N``, ``_R``/``_S``, ``_isoN``.
    Stacked names such as ``lig_prot_1_taut_2`` peel to ``lig`` (BETA-SCI-012).
    """
    name = str(ligand_name or "").strip()
    if not name:
        return name
    seen = {name}
    for _ in range(16):
        peeled = peel_one_enum_suffix(name)
        if peeled is None or peeled in seen or not peeled:
            return name
        seen.add(peeled)
        name = peeled
    return name


def is_enumerant_of(parent_id: str, ligand_name: str) -> bool:
    """True when ``ligand_name`` is ``parent_id`` or parent plus known enum suffixes.

    Rejects bare-prefix collisions (e.g. ``warfarin_extra`` for parent ``warfarin``)
    because only known suffixes (``_prot_N``, ``_taut_N``, ``_R``/``_S``, ``_isoN``)
    may be peeled (BETA-SCI-013).
    """
    parent = str(parent_id or "").strip()
    name = str(ligand_name or "").strip()
    if not parent or not name:
        return False
    if name == parent:
        return True
    if not name.startswith(f"{parent}_"):
        return False
    current = name
    for _ in range(16):
        peeled = peel_one_enum_suffix(current)
        if peeled is None:
            return False
        if peeled == parent:
            return True
        if len(peeled) < len(parent):
            return False
        current = peeled
    return False


def ligand_id_from_docked_pdbqt(
    docked_pdbqt: str | Path | None,
    target_name: str | None = None,
) -> str | None:
    """Recover the pre-collapse ligand id from a docked PDBQT path/stem."""
    if docked_pdbqt is None:
        return None
    raw = str(docked_pdbqt).strip()
    if not raw or raw.lower() in {"nan", "none"}:
        return None
    stem = Path(raw).stem
    if stem.endswith("_docked"):
        stem = stem[: -len("_docked")]
    target = str(target_name or "").strip()
    if target:
        suffix = f"_{target}"
        if stem.endswith(suffix):
            return stem[: -len(suffix)] or None
    return stem or None


def resolve_enum_type(ligand_name: str) -> str:
    """Classify a docked ligand row as original, tautomer, protomer, or stereoisomer."""
    name = str(ligand_name or "").strip()
    if TAUTOMER_SUFFIX_RE.match(name):
        return "tautomer"
    if PROTONATION_SUFFIX_RE.match(name):
        return "protomer"
    if _STEREO_SUFFIX_RE.match(name) or _ISO_SUFFIX_RE.match(name):
        return "stereoisomer"
    return "original"


def derive_ligand_provenance(ligand_name: str) -> tuple[str, str]:
    """Return ``(Parent_Ligand_ID, Enum_Type)`` for export columns."""
    return resolve_parent_ligand_id(ligand_name), resolve_enum_type(ligand_name)


def rewrite_admet_names_for_winners(
    admet_df: pd.DataFrame,
    screening_df: pd.DataFrame,
    *,
    target_name: str | None = None,
) -> pd.DataFrame:
    """Rename ADMET ``Name`` from winning enumerant → collapsed parent ``ligand_name``.

    Losing enumerant rows are left unchanged. When a parent name already exists,
    the rewritten winner row wins (``keep=\"last\"`` after rename).
    """
    if admet_df is None or admet_df.empty or "Name" not in admet_df.columns:
        return admet_df if admet_df is not None else pd.DataFrame()
    if screening_df is None or screening_df.empty or "ligand_name" not in screening_df.columns:
        return admet_df

    rename_map: dict[str, str] = {}
    for _, row in screening_df.iterrows():
        parent = str(row.get("ligand_name", "")).strip()
        if not parent:
            continue
        target = target_name or row.get("target_name") or row.get("Target")
        pose_id = ligand_id_from_docked_pdbqt(row.get("docked_pdbqt"), target)
        if pose_id and pose_id != parent:
            rename_map[pose_id] = parent

    if not rename_map:
        return admet_df

    out = admet_df.copy()
    out["Name"] = out["Name"].astype(str).map(lambda n: rename_map.get(n, n))
    return out.drop_duplicates(subset=["Name"], keep="last").reset_index(drop=True)

"""Classify PLIP residue tokens for figures and UI.

PLIP reports H-bonds out to ~4.1 Å. Display code must not treat those as
conventional hydrogen bonds. One residue gets one type; higher rank wins:

π-stack > H-bond ≤ 3.5 Å > halogen > polar / weak PLIP H-bond > aromatic packing > hydrophobic
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

import pandas as pd

HBOND_DA_MAX = 3.5
AROMATIC = frozenset({"PHE", "TYR", "TRP", "HIS"})
AA3 = {
    "ALA": "Ala", "ARG": "Arg", "ASN": "Asn", "ASP": "Asp", "CYS": "Cys",
    "GLN": "Gln", "GLU": "Glu", "GLY": "Gly", "HIS": "His", "ILE": "Ile",
    "LEU": "Leu", "LYS": "Lys", "MET": "Met", "PHE": "Phe", "PRO": "Pro",
    "SER": "Ser", "THR": "Thr", "TRP": "Trp", "TYR": "Tyr", "VAL": "Val",
}
# none < hydrophobic < aromatic < polar < halogen < hbond < pi-stack
CONTACT_TYPES = ("none", "hydrophobic", "aromatic", "polar", "halogen", "hbond", "pi-stack")
STACK_TYPES = ("hydrophobic", "aromatic", "polar", "halogen", "hbond", "pi-stack")
TYPE_COLORS = {
    "none": "#F7F7F7",
    "hydrophobic": "#B8B8B8",
    "aromatic": "#CC79A7",
    "polar": "#56B4E9",
    "hbond": "#E69F00",
    "halogen": "#009E73",
    "pi-stack": "#7A3E9D",
}
TYPE_LABELS = {
    "hbond": "H-bond (≤ 3.5 Å)",
    "polar": "polar / weak PLIP H-bond",
    "aromatic": "aromatic contact (no π-stack)",
    "pi-stack": "PLIP π-stack",
    "halogen": "halogen",
    "hydrophobic": "hydrophobic",
}
TOKEN_RE = re.compile(
    r"^(?:([A-Za-z0-9]+):)?([A-Z]{3})(-?\d+)(?:\(([\d.]+)A\))?$",
    re.IGNORECASE,
)
# 6WV3 GFP–VKORC1–GFP pdb2pqr reindex: prep Tyr276 = UniProt Tyr139.
_6WV3_PREP_TO_UNIPROT = 137
_6WV3_FUSION_MARKERS = frozenset({("TYR", 276), ("ASN", 217), ("TRP", 196)})

AssignedContact = tuple[str, str, str]  # resn, type, note


def parse_plip_tokens(cell: Any) -> list[tuple[str, str, int, float | None]]:
    """Return (chain, resn, resi, distance_or_none) from a PLIP CSV cell."""
    if cell is None or (isinstance(cell, float) and pd.isna(cell)):
        return []
    out: list[tuple[str, str, int, float | None]] = []
    for raw in str(cell).split(","):
        raw = raw.strip()
        if not raw or raw.lower() in {"none", "nan"}:
            continue
        match = TOKEN_RE.match(raw.replace(" ", ""))
        if not match:
            continue
        chain = match.group(1) or "A"
        resn = match.group(2).upper()
        resi = int(match.group(3))
        dist = float(match.group(4)) if match.group(4) else None
        out.append((chain, resn, resi, dist))
    return out


def looks_like_6wv3_vkor_fusion(receptor: str, residues: Iterable[tuple[str, int]]) -> bool:
    """True only for the 6WV3 GFP-fusion numbering (fail-closed)."""
    if "VKOR" not in str(receptor).upper():
        return False
    present = {(str(resn).upper(), int(resi)) for resn, resi in residues}
    return _6WV3_FUSION_MARKERS <= present


def display_residue_label(resn: str, resi: int, *, remap_6wv3: bool = False) -> str:
    stem = AA3.get(resn.upper(), resn.title())
    number = resi - _6WV3_PREP_TO_UNIPROT if remap_6wv3 else resi
    return f"{stem}{number}"


def classify_plip_row(row: pd.Series) -> dict[tuple[str, int], AssignedContact]:
    """Map (chain, resi) to (resn, type, note) for one PLIP profile row."""
    assigned: dict[tuple[str, int], AssignedContact] = {}

    def set_type(chain: str, resn: str, resi: int, kind: str, note: str) -> None:
        key = (chain, resi)
        prev = assigned.get(key)
        rank = CONTACT_TYPES.index(kind)
        if prev is None or CONTACT_TYPES.index(prev[1]) < rank:
            assigned[key] = (resn, kind, note)

    for chain, resn, resi, _dist in parse_plip_tokens(row.get("Pi_Stacking_Residues")):
        set_type(chain, resn, resi, "pi-stack", "PLIP pi-stack")
    for chain, resn, resi, dist in parse_plip_tokens(row.get("Halogen_Residues")):
        set_type(chain, resn, resi, "halogen", f"{dist:.2f} Å" if dist is not None else "halogen")
    for chain, resn, resi, dist in parse_plip_tokens(row.get("H_Bond_Residues")):
        if dist is None or dist <= HBOND_DA_MAX:
            set_type(chain, resn, resi, "hbond", f"{dist:.2f} Å" if dist is not None else "H-bond")
        elif resn in {"TRP", "PHE", "HIS"}:
            set_type(chain, resn, resi, "aromatic", f"weak PLIP H-bond {dist:.2f} Å")
        else:
            set_type(chain, resn, resi, "polar", f"weak PLIP H-bond {dist:.2f} Å")
    for chain, resn, resi, _dist in parse_plip_tokens(row.get("Salt_Bridge_Residues")):
        set_type(chain, resn, resi, "polar", "salt bridge")
    for chain, resn, resi, _dist in parse_plip_tokens(row.get("Hydrophobic_Residues")):
        if resn in AROMATIC:
            set_type(chain, resn, resi, "aromatic", "hydrophobic aromatic")
        else:
            set_type(chain, resn, resi, "hydrophobic", "hydrophobic")
    return assigned


def profile_residue_identities(df: pd.DataFrame) -> set[tuple[str, int]]:
    found: set[tuple[str, int]] = set()
    residue_cols = [col for col in df.columns if str(col).endswith("_Residues")]
    for _, row in df.iterrows():
        for col in residue_cols:
            for _chain, resn, resi, _dist in parse_plip_tokens(row.get(col)):
                found.add((resn, resi))
    return found


def typed_ligand_residue_map(
    df: pd.DataFrame,
    *,
    receptor: str,
) -> tuple[dict[str, dict[str, str]], bool]:
    """ligand -> residue label -> type. Merges duplicate ligand rows; higher rank wins."""
    sub = df[df["Receptor"].astype(str) == str(receptor)]
    remap = looks_like_6wv3_vkor_fusion(str(receptor), profile_residue_identities(sub))
    cell: dict[str, dict[str, str]] = {}
    rank = {name: index for index, name in enumerate(CONTACT_TYPES)}
    for _, row in sub.iterrows():
        lig = str(row.get("Ligand", ""))
        cell.setdefault(lig, {})
        for (_chain, resi), (resn, kind, _note) in classify_plip_row(row).items():
            label = display_residue_label(resn, resi, remap_6wv3=remap)
            prev = cell[lig].get(label)
            if prev is None or rank[prev] < rank[kind]:
                cell[lig][label] = kind
    return cell, remap


def residue_type_occupancy(df: pd.DataFrame, *, receptor: str) -> tuple[pd.DataFrame, bool]:
    """Ligand occupancy per residue and type (one type per ligand-residue)."""
    cell, remap = typed_ligand_residue_map(df, receptor=receptor)
    counts: dict[str, dict[str, int]] = {}
    for _lig, residues in cell.items():
        for label, kind in residues.items():
            counts.setdefault(label, {name: 0 for name in STACK_TYPES})
            counts[label][kind] += 1
    if not counts:
        return pd.DataFrame(), remap
    table = pd.DataFrame.from_dict(counts, orient="index")
    table["total"] = table[list(STACK_TYPES)].sum(axis=1)
    table["_order"] = [_residue_sort_key(name)[0] for name in table.index]
    table = table.sort_values(["total", "_order"], ascending=[False, True]).drop(columns="_order")
    return table, remap


def _residue_sort_key(name: str) -> tuple[int, str]:
    match = re.search(r"-?\d+", str(name))
    if match:
        return (int(match.group()), str(name))
    return (9999, str(name))


def sorted_residue_labels(labels: Iterable[str]) -> list[str]:
    return sorted(labels, key=_residue_sort_key)

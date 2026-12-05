"""Ligand structure parse/merge helpers (Streamlit-free)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from docking_pro.chemistry.enantiomer_tools import canonicalize_ligand_smiles

# Fixed user-facing copy (P5-011) — library details stay in logs only.
STRUCTURE_PARSE_FAILED = "Could not parse the uploaded structure file. Check the format and try again."
CSV_READ_FAILED = "Could not read the uploaded CSV. Check encoding and column headers."

BATCH_CSV_TEMPLATE = """ligand_id,smiles
aspirin,CC(=O)OC1=CC=CC=C1C(=O)O
ethanol,CCO
"""

_SDF_NAME_PROPS = (
    "PUBCHEM_IUPAC_TRADITIONAL_NAME",
    "PUBCHEM_IUPAC_NAME",
    "PUBCHEM_TITLE",
    "PUBCHEM_COMPOUND_CID_NAME",
)

_GENERIC_UPLOAD_STEMS = frozenset({"compound", "ligand", "mol", "structure", "untitled", "download"})


def _slug_ligand_id(raw: str) -> str:
    """Normalize a human-readable label into a library-safe ligand id."""
    text = str(raw).strip().lower()
    text = re.sub(r"[^\w\-]+", "_", text.replace(" ", "_"))
    return text.strip("_")


def _is_numeric_cid(value: str) -> bool:
    return str(value).strip().isdigit()


def _resolve_structure_ligand_id(mol, index: int, upload_filename: str) -> str:
    """Prefer human names over PubChem CIDs (e.g. 2244) from bare 3D SDF exports."""
    for prop in _SDF_NAME_PROPS:
        if mol.HasProp(prop):
            candidate = _slug_ligand_id(mol.GetProp(prop))
            if candidate and not _is_numeric_cid(candidate):
                return candidate
    if mol.HasProp("_Name"):
        name = str(mol.GetProp("_Name")).strip()
        if name and not _is_numeric_cid(name):
            slug = _slug_ligand_id(name)
            if slug:
                return slug
    stem = Path(upload_filename).stem
    slug = _slug_ligand_id(stem)
    if slug and slug not in _GENERIC_UPLOAD_STEMS and not _is_numeric_cid(slug):
        return slug
    return f"compound_{index}"


def _library_smiles_from_mol(mol) -> str:
    from rdkit import Chem

    return canonicalize_ligand_smiles(Chem.MolToSmiles(mol, isomericSmiles=True))


def _smiles_from_mol_block(mol_block: str) -> str | None:
    from rdkit import Chem

    mol = Chem.MolFromMolBlock(mol_block, sanitize=True, removeHs=False)
    if mol is None:
        return None
    return Chem.MolToSmiles(mol, isomericSmiles=True)


def _structure_stale_ligand_keys(mol, resolved_id: str) -> list[str]:
    """Old library keys to drop when resolved_id replaces a PubChem CID title (e.g. 2244 → aspirin)."""
    stale: list[str] = []
    if mol.HasProp("_Name"):
        raw = str(mol.GetProp("_Name")).strip()
        if raw:
            key = _slug_ligand_id(raw) or raw
            if key and key != resolved_id:
                stale.append(key)
    return stale


def merge_structure_imports(
    ligands: dict[str, Any],
    imported: dict[str, str],
    drop_keys: list[str] | None = None,
) -> dict[str, Any]:
    """Add parsed structures and remove stale CID aliases or duplicate canonical SMILES."""
    merged = dict(ligands)
    for key in drop_keys or []:
        merged.pop(key, None)
    for name, smiles in imported.items():
        try:
            canon = canonicalize_ligand_smiles(smiles)
        except ValueError:
            canon = smiles
        for existing_key in list(merged.keys()):
            if existing_key == name:
                continue
            entry = merged[existing_key]
            existing_smiles = entry.get("smiles") if isinstance(entry, dict) else entry
            if not existing_smiles:
                continue
            try:
                if canonicalize_ligand_smiles(str(existing_smiles)) == canon:
                    merged.pop(existing_key, None)
            except ValueError:
                continue
        merged[name] = {"smiles": smiles, "active": True}
    return merged


def parse_structure_bytes(raw: bytes, filename: str) -> tuple[dict[str, str], list[str], list[str]]:
    """Parse SDF/MOL2 bytes into ligand_id -> canonical SMILES (no Streamlit calls)."""
    from rdkit import Chem

    suffix = Path(filename).suffix.lower()
    ligands: dict[str, str] = {}
    errors: list[str] = []
    drop_keys: list[str] = []

    if suffix == ".sdf":
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".sdf", delete=False) as tmp:
            tmp.write(raw)
            tmp_path = tmp.name
        try:
            for index, mol in enumerate(Chem.SDMolSupplier(tmp_path), start=1):
                if mol is None:
                    errors.append(f"Entry {index}: could not parse")
                    continue
                name = _resolve_structure_ligand_id(mol, index, filename)
                drop_keys.extend(_structure_stale_ligand_keys(mol, name))
                try:
                    smiles = _library_smiles_from_mol(mol)
                except ValueError as exc:
                    errors.append(f"Entry {index} ({name}): {exc}")
                    continue
                ligands[name] = smiles
        finally:
            Path(tmp_path).unlink(missing_ok=True)
    else:
        text = raw.decode("utf-8", errors="ignore")
        blocks = [text] if "@<TRIPOS>MOLECULE" not in text else text.split("@<TRIPOS>MOLECULE")
        for index, block in enumerate(blocks, start=1):
            if not block.strip():
                continue
            mol_block = block if block.startswith("@") else f"@<TRIPOS>MOLECULE{block}"
            smiles = _smiles_from_mol_block(mol_block)
            if not smiles:
                errors.append(f"Entry {index}: could not derive SMILES")
                continue
            try:
                smiles = canonicalize_ligand_smiles(smiles)
            except ValueError as exc:
                errors.append(f"Entry {index}: {exc}")
                continue
            first_line = block.strip().splitlines()[0].strip() if block.strip() else f"compound_{index}"
            ligand_id = _slug_ligand_id(first_line) or f"compound_{index}"
            ligands[ligand_id] = smiles
    return ligands, errors, drop_keys

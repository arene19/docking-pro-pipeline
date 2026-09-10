"""Local RDKit 2D ligand drawings for the React UI (all tiers).

Uses the same sanitization path as ligand intake (``validate_smiles``).
Does not change protonation, tautomer enumeration, or docking.
"""

from __future__ import annotations

from typing import Any

from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

PREVIEW_WIDTH = 520
PREVIEW_HEIGHT = 390
PREVIEW_LARGE_WIDTH = 900
PREVIEW_LARGE_HEIGHT = 680

PREP_CONFIRMATION = (
    "This is the structure that will be prepared for docking. "
    "Later protonation or tautomer enumeration may create additional states."
)


def ligand_smiles_and_meta(raw: Any) -> tuple[str, dict[str, Any]]:
    """Extract SMILES plus optional source/CID from a library entry."""
    if isinstance(raw, str):
        return raw, {}
    if not isinstance(raw, dict):
        return "", {}
    smiles = str(raw.get("smiles") or "")
    meta = {
        "source": raw.get("source"),
        "pubchem_cid": raw.get("pubchem_cid"),
    }
    return smiles, meta


def as_pubchem_cid(value: Any) -> int | None:
    try:
        cid = int(value)
    except (TypeError, ValueError):
        return None
    return cid if cid >= 1 else None


def _empty_payload(
    *,
    name: str | None = None,
    source: str | None = None,
    pubchem_cid: int | None = None,
    message: str = "",
) -> dict[str, Any]:
    return {
        "ok": False,
        "svg": None,
        "canonical_smiles": None,
        "formula": None,
        "molecular_weight": None,
        "name": (name or "").strip() or None,
        "source": (source or "").strip() or None,
        "pubchem_cid": pubchem_cid,
        "warnings": [],
        "fragment_count": 0,
        "message": message,
        "confirmation": PREP_CONFIRMATION,
        "width": PREVIEW_WIDTH,
        "height": PREVIEW_HEIGHT,
    }


def render_structure_preview(
    smiles: str,
    name: str = "",
    *,
    source: str | None = None,
    pubchem_cid: int | None = None,
    large: bool = False,
) -> dict[str, Any]:
    """Validate SMILES and, when valid, draw a local RDKit SVG."""
    from docking_pro.validation.smiles_validator import validate_smiles
    from rdkit import Chem
    from rdkit.Chem import Descriptors, rdMolDescriptors
    from rdkit.Chem.Draw import rdMolDraw2D

    result = validate_smiles(smiles)
    payload = _empty_payload(
        name=name,
        source=source,
        pubchem_cid=as_pubchem_cid(pubchem_cid),
        message=result.message,
    )
    if not result.ok or not result.canonical_smiles:
        return payload

    mol = Chem.MolFromSmiles(result.canonical_smiles)
    if mol is None:
        payload["message"] = result.message or "RDKit could not parse this SMILES."
        return payload

    warnings: list[str] = []
    fragments = Chem.GetMolFrags(mol, asMols=False)
    payload["fragment_count"] = len(fragments)
    if len(fragments) > 1:
        warnings.append(
            "This SMILES has disconnected fragments (for example a salt). "
            "Docking preparation keeps the largest organic fragment."
        )
    if mol.GetNumAtoms() == 0:
        payload["message"] = "This SMILES has no atoms to draw."
        return payload

    width = PREVIEW_LARGE_WIDTH if large else PREVIEW_WIDTH
    height = PREVIEW_LARGE_HEIGHT if large else PREVIEW_HEIGHT
    payload["width"] = width
    payload["height"] = height
    try:
        draw_mol = rdMolDraw2D.PrepareMolForDrawing(mol, kekulize=True)
    except Exception:
        logger.warning("PrepareMolForDrawing failed; drawing sanitized mol")
        draw_mol = mol
        warnings.append("Standard drawing preparation failed; showing a simpler 2D layout.")

    try:
        drawer = rdMolDraw2D.MolDraw2DSVG(width, height)
        opts = drawer.drawOptions()
        opts.addStereoAnnotation = True
        opts.explicitMethyl = True
        opts.clearBackground = True
        drawer.DrawMolecule(draw_mol)
        drawer.FinishDrawing()
        svg = drawer.GetDrawingText().strip()
        if svg.startswith("<?xml"):
            svg = svg.split(">", 1)[-1].lstrip()
    except Exception as exc:
        logger.warning("RDKit 2D draw failed: %s", exc)
        payload["message"] = "The SMILES is valid but the 2D picture could not be drawn."
        payload["warnings"] = warnings
        payload["canonical_smiles"] = result.canonical_smiles
        return payload

    if not svg or "<svg" not in svg:
        payload["message"] = "The SMILES is valid but the 2D picture could not be drawn."
        payload["canonical_smiles"] = result.canonical_smiles
        return payload

    payload.update(
        {
            "ok": True,
            "svg": svg,
            "smiles": str(smiles or "").strip(),
            "canonical_smiles": result.canonical_smiles,
            "formula": rdMolDescriptors.CalcMolFormula(mol),
            "molecular_weight": round(float(Descriptors.MolWt(mol)), 2),
            "warnings": warnings,
            "message": "Valid SMILES",
        }
    )
    return payload

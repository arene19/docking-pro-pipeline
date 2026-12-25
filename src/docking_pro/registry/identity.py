"""Compound identity for the cross-run registry.

A compound is keyed on the **full standard InChIKey** of its parent structure,
and also carries the *skeleton* — the first block of that key — so that
stereoisomers, tautomers and protomers of one parent group together without
being merged.

What an InChIKey match does and does not mean
---------------------------------------------
It means "the same parent structure after the normalisation recorded in
``normalisation``". It does **not** mean the same assay-relevant species:
salts are reduced to the largest organic fragment, and protomer/tautomer
differences that survive InChI normalisation are collapsed into one key on
purpose. That is a convenience for "have we docked this before?", not a claim
about chemical identity. See :data:`REGISTRY_IDENTITY_CAVEAT`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

REGISTRY_IDENTITY_CAVEAT = (
    "Compounds are grouped by the InChIKey of the parent structure, after salts "
    "and counter-ions are reduced to the largest organic fragment. A match "
    "therefore means the same parent structure — not the same assay-relevant "
    "species. Protomer, tautomer and salt-form differences are collapsed on "
    "purpose so that 'have we docked this before?' is answerable; that is a "
    "convenience, not a chemical identity claim. Compare the skeleton (the "
    "first InChIKey block) to see related stereoisomers and protomers that were "
    "registered separately."
)

#: Recorded on every compound row so a future reader knows which normalisation
#: produced its key. Bump the suffix if the pipeline ever changes.
NORMALISATION_BASE = "largest_organic_fragment+uncharge+rdkit_canonical+std_inchikey/v1"
NORMALISATION_DESALTED = NORMALISATION_BASE + "+desalted"


class CompoundIdentityError(ValueError):
    """The SMILES could not be turned into a registry identity."""


@dataclass(frozen=True)
class CompoundIdentity:
    inchikey: str
    skeleton: str
    canonical_smiles: str
    input_smiles: str
    normalisation: str
    desalted: bool = False
    properties: dict[str, Any] = field(default_factory=dict)

    @property
    def properties_json(self) -> str:
        return json.dumps(self.properties, sort_keys=True)


def skeleton_of(inchikey: str) -> str:
    """First block of an InChIKey — the connectivity skeleton."""
    return (inchikey or "").split("-", 1)[0]


def _uncharge(mol: Any) -> Any:
    """Neutralise the ionisation a counter-ion left behind.

    A sodium salt desalts to the carboxylate, whose InChIKey is not the neutral
    acid's — so without this step the same compound pasted with and without its
    salt would register twice, which is exactly the thing the registry exists
    to stop. Permanent charges (quaternary ammonium and the like) are left
    alone by RDKit's Uncharger. This is also why the caveat says protomer
    differences are collapsed on purpose.
    """
    try:
        from rdkit.Chem.MolStandardize import rdMolStandardize
    except ImportError:  # pragma: no cover - RDKit ships this
        return mol
    try:
        return rdMolStandardize.Uncharger().uncharge(mol)
    except Exception:
        return mol


def _descriptors(mol: Any) -> dict[str, Any]:
    """A small, cheap property set. Never raises: properties are a convenience."""
    try:
        from rdkit.Chem import Crippen, Descriptors, rdMolDescriptors
    except ImportError:  # pragma: no cover - RDKit is a hard dependency in app images
        return {}
    props: dict[str, Any] = {}
    for name, fn in (
        ("mw", lambda: round(float(Descriptors.MolWt(mol)), 3)),
        ("logp", lambda: round(float(Crippen.MolLogP(mol)), 3)),
        ("tpsa", lambda: round(float(rdMolDescriptors.CalcTPSA(mol)), 3)),
        ("hbd", lambda: int(rdMolDescriptors.CalcNumHBD(mol))),
        ("hba", lambda: int(rdMolDescriptors.CalcNumHBA(mol))),
        ("heavy_atoms", lambda: int(mol.GetNumHeavyAtoms())),
        ("rotatable_bonds", lambda: int(rdMolDescriptors.CalcNumRotatableBonds(mol))),
    ):
        try:
            props[name] = fn()
        except Exception:
            continue
    return props


def compound_identity(smiles: str, *, with_properties: bool = True) -> CompoundIdentity:
    """Normalise ``smiles`` and return its registry identity.

    Raises :class:`CompoundIdentityError` when RDKit cannot parse the input or
    cannot produce a standard InChIKey for it (inorganics and some exotic
    valences have no InChI).
    """
    raw = (smiles or "").strip()
    if not raw:
        raise CompoundIdentityError("SMILES is empty")

    try:
        from rdkit import Chem
        from rdkit import RDLogger
    except ImportError as exc:  # pragma: no cover
        raise CompoundIdentityError("RDKit is required to register compounds") from exc

    # The salt path the pipeline already uses — not a second implementation.
    from docking_pro.pipeline.ligand_prep import extract_largest_organic_fragment

    RDLogger.DisableLog("rdApp.*")
    try:
        parent_smiles, desalted = extract_largest_organic_fragment(raw)
        mol = Chem.MolFromSmiles(parent_smiles)
        if mol is None:
            raise CompoundIdentityError(f"RDKit could not parse SMILES: {raw!r}")
        mol = _uncharge(mol)
        canonical = Chem.MolToSmiles(mol)
        try:
            inchikey = Chem.MolToInchiKey(mol)
        except Exception as exc:
            raise CompoundIdentityError(f"No standard InChIKey for SMILES: {raw!r}") from exc
        if not inchikey:
            raise CompoundIdentityError(f"No standard InChIKey for SMILES: {raw!r}")
        properties = _descriptors(mol) if with_properties else {}
    finally:
        RDLogger.EnableLog("rdApp.*")

    return CompoundIdentity(
        inchikey=inchikey,
        skeleton=skeleton_of(inchikey),
        canonical_smiles=canonical,
        input_smiles=raw,
        normalisation=NORMALISATION_DESALTED if desalted else NORMALISATION_BASE,
        desalted=desalted,
        properties=properties,
    )


def looks_like_inchikey(value: str) -> bool:
    """True for a full standard InChIKey or a bare 14-character skeleton."""
    text = (value or "").strip().upper()
    if not text:
        return False
    parts = text.split("-")
    if len(parts) == 1:
        return len(parts[0]) == 14 and parts[0].isalpha()
    if len(parts) != 3:
        return False
    return (
        len(parts[0]) == 14
        and parts[0].isalpha()
        and len(parts[1]) == 10
        and parts[1].isalpha()
        and len(parts[2]) == 1
        and parts[2].isalpha()
    )

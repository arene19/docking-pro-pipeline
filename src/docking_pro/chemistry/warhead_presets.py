"""Warhead presets for covalent (TCI) docking prep."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rdkit import Chem
from rdkit.Chem import AllChem


@dataclass(frozen=True)
class WarheadPreset:
    """Metadata for a reactive warhead + target residue combination."""

    name: str
    label: str
    target_residue_types: tuple[str, ...]
    warhead_smarts: str
    reaction_smarts: str
    tether_smarts: str
    tether_smarts_indices: tuple[int, int]
    sidechain_smiles: str


WARHEAD_PRESETS: dict[str, WarheadPreset] = {
    "acrylamide": WarheadPreset(
        name="acrylamide",
        label="Acrylamide (Michael acceptor)",
        target_residue_types=("CYS",),
        # P2-014: require a *terminal, unsubstituted* vinyl carbon ([CH2]=[CH]-).
        # The previous "C=CC(=O)N" matched any alpha,beta-unsaturated primary/
        # secondary amide (e.g. crotonamide, cinnamide) even though those are
        # not genuine covalent-warhead acrylamides — a substituent on the
        # terminal alkene carbon changes the Michael-addition chemistry/
        # reactivity and is not handled by this preset's reaction SMARTS.
        warhead_smarts="[CH2]=[CH]C(=O)[NX3;H1,H2]",
        reaction_smarts=(
            "[CH2:1]=[CH:2]-[C:3](=[O:4])-[NX3;H1,H2:5]>>"
            "N[C@@H](CS[C:1][C:2][C:3](=[O:4])[N:5])"
        ),
        tether_smarts="SCC",
        tether_smarts_indices=(3, 2),
        sidechain_smiles="N[C@@H](CS)",
    ),
    "chloroacetamide": WarheadPreset(
        name="chloroacetamide",
        label="Chloroacetamide",
        target_residue_types=("CYS",),
        warhead_smarts="[Cl][CH2]C(=O)[NX3;H1,H2]",
        # Note: the reaction template must include the CH2 between the
        # chlorine and the carbonyl carbon explicitly — a template of
        # "[Cl:1]-[C:2](=[O:3])-[N:4]" (Cl directly on the carbonyl carbon)
        # never matches a genuine chloroacetamide (Cl-CH2-C(=O)-N) and
        # RunReactants silently returns no products.
        reaction_smarts=(
            "[Cl:1][CH2:2][C:3](=[O:4])[N:5]>>"
            "N[C@@H](CS[C:2][C:3](=[O:4])[N:5])"
        ),
        tether_smarts="SCC",
        tether_smarts_indices=(3, 2),
        sidechain_smiles="N[C@@H](CS)",
    ),
}

WARHEAD_CHOICES = tuple(WARHEAD_PRESETS.keys()) + ("custom",)


def get_warhead_preset(name: str) -> WarheadPreset | None:
    key = (name or "").strip().lower()
    if key == "custom":
        return None
    return WARHEAD_PRESETS.get(key)


def list_warhead_presets() -> list[WarheadPreset]:
    return list(WARHEAD_PRESETS.values())


def validate_warhead_name(name: str) -> bool:
    key = (name or "").strip().lower()
    return key in WARHEAD_PRESETS or key == "custom"


def build_conjugate_smiles(
    ligand_smiles: str,
    warhead: str,
    *,
    residue_type: str = "CYS",
) -> str:
    """Build a covalent conjugate SMILES for Meeko tethered prep."""
    preset = get_warhead_preset(warhead)
    if preset is None:
        raise ValueError(f"Custom warhead requires manual conjugate SMILES — preset {warhead!r} not supported")

    residue = residue_type.strip().upper()
    if residue not in preset.target_residue_types:
        raise ValueError(
            f"Warhead {warhead!r} targets {preset.target_residue_types}, not {residue_type!r}"
        )

    mol = Chem.MolFromSmiles(ligand_smiles)
    if mol is None:
        raise ValueError(f"Invalid ligand SMILES: {ligand_smiles!r}")

    if not mol.HasSubstructMatch(Chem.MolFromSmarts(preset.warhead_smarts)):
        raise ValueError(
            f"Ligand does not contain warhead pattern {preset.warhead_smarts!r} for preset {warhead!r}"
        )

    rxn = AllChem.ReactionFromSmarts(preset.reaction_smarts)
    products = rxn.RunReactants((mol,))
    if not products:
        raise ValueError(f"Could not build covalent conjugate for warhead {warhead!r}")

    # P2-013: RunReactants can emit one output tuple per distinct match of the
    # reactant template (e.g. multiple candidate warhead sites, or symmetry-
    # equivalent atom orderings). Silently taking products[0][0] risks picking
    # an arbitrary regio/stereo outcome. Sanitize + canonicalize every distinct
    # product set and only proceed if they all collapse to the same molecule;
    # otherwise this is a genuine ambiguity the caller must resolve.
    distinct_smiles: dict[str, Any] = {}
    for product_set in products:
        product = product_set[0]
        Chem.SanitizeMol(product)
        canonical = Chem.MolToSmiles(product)
        distinct_smiles.setdefault(canonical, product)

    if len(distinct_smiles) > 1:
        raise ValueError(
            f"Warhead {warhead!r} reaction produced {len(distinct_smiles)} distinct "
            f"conjugate products for ligand {ligand_smiles!r}: {sorted(distinct_smiles)}. "
            "Multiple regio/stereochemical outcomes are ambiguous — supply a more "
            "specific ligand SMILES or resolve the correct product manually."
        )

    (canonical_smiles,) = distinct_smiles.keys()
    return canonical_smiles


def resolve_tether_options(
    warhead: str,
    ligand_info: dict[str, Any] | None = None,
) -> tuple[str, tuple[int, int]]:
    """Return tether SMARTS and indices from preset or ligand overrides."""
    ligand_info = ligand_info or {}
    custom_smarts = ligand_info.get("tether_smarts")
    custom_indices = ligand_info.get("tether_smarts_indices")
    if custom_smarts and custom_indices and len(custom_indices) >= 2:
        return str(custom_smarts), (int(custom_indices[0]), int(custom_indices[1]))

    preset = get_warhead_preset(warhead)
    if preset is None:
        raise ValueError("Custom warhead requires tether_smarts and tether_smarts_indices in ligand config")
    return preset.tether_smarts, preset.tether_smarts_indices

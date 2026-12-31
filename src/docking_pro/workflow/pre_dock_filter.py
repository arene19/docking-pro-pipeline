"""Pre-dock ligand filtering (PAINS alerts and SA score gate)."""

from __future__ import annotations

from collections.abc import Collection

from rdkit import Chem
from rdkit.Chem.FilterCatalog import FilterCatalog, FilterCatalogParams

from docking_pro.chemistry.sascorer import calculate_sa_score

# Known reference / demo pharmaceuticals that RDKit PAINS flags as false positives.
PAINS_BYPASS_LIGAND_IDS = frozenset({"warfarin_S", "warfarin_R", "warfarin"})

_PAINS_CATALOG: FilterCatalog | None = None


def _pains_catalog() -> FilterCatalog:
    """One PAINS catalog for the process — rebuild-per-call is ~280k allocs."""
    global _PAINS_CATALOG
    if _PAINS_CATALOG is None:
        params = FilterCatalogParams()
        params.AddCatalog(FilterCatalogParams.FilterCatalogs.PAINS)
        _PAINS_CATALOG = FilterCatalog(params)
    return _PAINS_CATALOG


def filter_ligands_pre_dock(
    ligands: dict[str, str],
    *,
    skip_pains: bool = True,
    max_sa_score: float = 6.0,
    skip_sa: bool = False,
    exempt: Collection[str] = (),
) -> tuple[dict[str, str], list[str]]:
    """Return ligands passing PAINS/SA gates and human-readable skip messages.

    When ``skip_sa`` is True the SA gate is disabled (scores are still computed
    later in ADMET/export). PAINS remains controlled by ``skip_pains``.

    *exempt* names ligands the two judgement gates must not apply to. It does
    not exempt them from being read: a SMILES RDKit cannot parse cannot be
    docked, exempt or not, so that check still reports.
    """
    passed: dict[str, str] = {}
    skip_messages: list[str] = []
    catalog = _pains_catalog() if skip_pains else None

    for name, smiles in ligands.items():
        mol = Chem.MolFromSmiles(str(smiles).strip())
        if mol is None:
            skip_messages.append(f"{name}: invalid SMILES")
            continue

        # PAINS and SA both ask "is this a sensible molecule to pursue". For a
        # reference ligand the question does not arise: it exists as a solved
        # crystal structure, nobody is going to synthesise it, and it is
        # already a known binder of this very receptor. Gating it on either
        # measures the wrong thing, and skipping it silently cost a professor
        # the one result that tells them whether to trust the others.
        # Owner decision, 2026-12-31.
        if name in exempt:
            passed[name] = smiles
            continue

        if catalog is not None and name not in PAINS_BYPASS_LIGAND_IDS:
            pains_entry = catalog.GetFirstMatch(mol)
            if pains_entry is not None:
                skip_messages.append(f"{name}: PAINS alert — {pains_entry.GetDescription()}")
                continue

        if not skip_sa:
            sa_score = calculate_sa_score(smiles)
            if sa_score is not None and sa_score > float(max_sa_score):
                skip_messages.append(f"{name}: SA score {sa_score:.2f} exceeds max {max_sa_score:.1f}")
                continue

        passed[name] = smiles

    return passed, skip_messages

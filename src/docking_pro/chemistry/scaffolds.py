"""Bemis-Murcko scaffold assignment — the cheap, interpretable diversity layer.

Why this module exists
----------------------
A 5,000-compound screen ranked on a docking score returns a top-50 that is
routinely twenty analogues of one chemotype wearing different substituents. A
chemist who orders five compounds off that list has ordered one idea five
times. Grouping the list by scaffold is the cheapest honest fix: it is a
structural grouping anyone can check by eye, and it is computed from the
ligand's own SMILES with no model and no fitted parameter.

What a Murcko scaffold is, and is not
-------------------------------------
The Bemis-Murcko scaffold is the ring systems of a molecule plus the linkers
between them, with every terminal side chain removed; the *generic framework*
goes further and flattens every atom to carbon and every bond to single, so
that a pyridine and a benzene share one framework.

It is a **structural grouping, not a medicinal-chemistry series definition**.
Two compounds a chemist would call the same series can land on different
Murcko scaffolds (one has a ring the other does not); two compounds nobody
would call a series can share one (the scaffold is a benzene). The scaffold is
a cheap index into the hit list, not a judgement about SAR.

Ring perception is RDKit's
--------------------------
Every scaffold here comes from ``rdkit.Chem.Scaffolds.MurckoScaffold``. This
module writes no ring perception of its own: it normalises the input, calls
RDKit, and labels the awkward cases.

The awkward cases, each with a defined label
-------------------------------------------
* **Acyclic ligands have no Murcko scaffold.** RDKit returns an empty molecule
  for them. They are labelled :data:`ACYCLIC_LABEL`, never the empty string: an
  empty cell in a hit table silently groups every acyclic compound with every
  compound whose SMILES failed to parse, which is two different facts.
* **A fragment can reduce to a single ring.** ``c1ccccc1`` is a perfectly well
  defined Murcko scaffold, and it is kept as the scaffold SMILES — but it is a
  weak grouping, so :class:`ScaffoldAssignment` records
  ``kind == "single_ring"`` and the diversity summary says how many of the
  groups it is counting are bare rings.
* **An unparseable SMILES has no scaffold at all**, and gets ``None`` — the
  "undefined for this row" value the derived-column registry requires, not a
  label that would group unparseable rows together as though they shared
  chemistry.

Enumerants inherit the parent's scaffold
----------------------------------------
``docs/SCIENTIFIC_LIMITATIONS.md`` records that the pre-dock filters treat a
protomer/tautomer/stereoisomer as its parent compound, and the campaign CSV
collapses to the best-scoring parent. Scaffold assignment follows the same
convention rather than inventing a second one, in two layers:

1. :func:`normalise_for_scaffold` desalts (reusing the pipeline's own
   ``extract_largest_organic_fragment``), neutralises charges and drops
   stereochemistry before scaffolding, so ``lig_prot_1`` and ``lig_S`` land on
   their parent's scaffold even when nothing tells the code they are
   enumerants.
2. Where the caller can resolve a parent compound's SMILES — the export frame
   can, from the station's ligand library — :func:`scaffold_for_row` uses the
   **parent's** SMILES. That is what covers ring tautomers, whose scaffolds can
   legitimately differ (keto/enol shifts a ring bond order) and which
   normalisation alone cannot reconcile.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

#: The scaffold label for a ligand with no ring system at all. A defined label
#: rather than "" so that acyclic compounds group together *explicitly* and
#: stay distinguishable from rows whose scaffold is unknown.
ACYCLIC_LABEL = "ACYCLIC (no ring system)"

ScaffoldKind = Literal["murcko", "single_ring", "acyclic", "unparseable"]


@dataclass(frozen=True)
class ScaffoldAssignment:
    """One ligand's scaffold, both levels of it, plus what kind it is.

    Attributes:
        murcko: Bemis-Murcko scaffold SMILES, or :data:`ACYCLIC_LABEL`.
        framework: Generic (graph) framework SMILES — every atom carbon, every
            bond single — or :data:`ACYCLIC_LABEL`. Equal to ``murcko`` only by
            coincidence; it is the coarser grouping of the two.
        kind: ``murcko`` (two or more rings, or one ring plus linkers),
            ``single_ring`` (the scaffold is a single ring — a defined but
            weak grouping), ``acyclic`` (no ring system), or ``unparseable``.
        ring_count: Number of rings RDKit found in the scaffold (SSSR count —
            naphthalene counts two, which is why ``single_ring`` keys off this
            and not off fused-system membership).
    """

    murcko: str
    framework: str
    kind: ScaffoldKind
    ring_count: int

    @property
    def is_defined(self) -> bool:
        """True when RDKit produced a real scaffold (not acyclic/unparseable)."""
        return self.kind in {"murcko", "single_ring"}


def _rdkit():
    from rdkit import Chem
    from rdkit.Chem.Scaffolds import MurckoScaffold

    return Chem, MurckoScaffold


@lru_cache(maxsize=8192)
def normalise_for_scaffold(smiles: str) -> str | None:
    """Canonical SMILES for scaffolding, or ``None`` when RDKit cannot parse it.

    Three normalisations, each one the reason an enumerant lands on its
    parent's scaffold:

    * **desalt** — the largest organic fragment, via the pipeline's own
      ``extract_largest_organic_fragment`` (not a second implementation), so a
      sodium salt and its free acid share a scaffold;
    * **neutralise** — RDKit's ``Uncharger``, so a protomer (``[nH+]``) and its
      neutral parent (``n``) share a scaffold;
    * **drop stereochemistry** — so ``_R`` and ``_S`` enumerants share one.

    Cached: a screening export calls this once per row and libraries repeat
    scaffolds heavily.
    """
    text = (smiles or "").strip()
    if not text or text.lower() in {"nan", "none"}:
        return None
    Chem, _ = _rdkit()
    from rdkit import RDLogger

    # The pipeline's salt handling, reused rather than forked.
    from docking_pro.pipeline.ligand_prep import extract_largest_organic_fragment

    RDLogger.DisableLog("rdApp.*")
    try:
        try:
            parent, _desalted = extract_largest_organic_fragment(text)
        except Exception:
            parent = text
        mol = Chem.MolFromSmiles(parent)
        if mol is None:
            return None
        try:
            from rdkit.Chem.MolStandardize import rdMolStandardize

            mol = rdMolStandardize.Uncharger().uncharge(mol)
        except Exception:  # pragma: no cover - MolStandardize ships with RDKit
            logger.debug("Uncharger unavailable; scaffolding the SMILES as given")
        Chem.RemoveStereochemistry(mol)
        return Chem.MolToSmiles(mol)
    except Exception:  # pragma: no cover - defensive: scaffolding never raises
        return None
    finally:
        RDLogger.EnableLog("rdApp.*")


@lru_cache(maxsize=8192)
def assign_scaffold(smiles: str) -> ScaffoldAssignment:
    """Scaffold and generic framework for one SMILES, awkward cases labelled.

    Never raises. An unparseable SMILES yields ``kind == "unparseable"`` with
    empty strings, which callers turn into a blank cell rather than a label.
    """
    normalised = normalise_for_scaffold(smiles)
    if normalised is None:
        return ScaffoldAssignment("", "", "unparseable", 0)

    Chem, MurckoScaffold = _rdkit()
    from rdkit import RDLogger

    RDLogger.DisableLog("rdApp.*")
    try:
        mol = Chem.MolFromSmiles(normalised)
        if mol is None:  # pragma: no cover - normalise_for_scaffold already parsed it
            return ScaffoldAssignment("", "", "unparseable", 0)
        scaffold = MurckoScaffold.GetScaffoldForMol(mol)
        if scaffold is None or scaffold.GetNumAtoms() == 0:
            # No ring system: RDKit hands back an empty molecule, and the only
            # honest scaffold is "there isn't one".
            return ScaffoldAssignment(ACYCLIC_LABEL, ACYCLIC_LABEL, "acyclic", 0)
        murcko = Chem.MolToSmiles(scaffold)
        try:
            framework = Chem.MolToSmiles(MurckoScaffold.MakeScaffoldGeneric(scaffold))
        except Exception:
            # MakeScaffoldGeneric refuses some exotic valences; the Murcko
            # scaffold still stands, so fall back to it rather than failing.
            framework = murcko
        ring_count = int(scaffold.GetRingInfo().NumRings())
        kind: ScaffoldKind = "single_ring" if ring_count <= 1 else "murcko"
        return ScaffoldAssignment(murcko, framework, kind, ring_count)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Scaffold assignment failed for a SMILES: %s", exc)
        return ScaffoldAssignment("", "", "unparseable", 0)
    finally:
        RDLogger.EnableLog("rdApp.*")


def scaffold_smiles(smiles: Any) -> str | None:
    """Murcko scaffold SMILES for *smiles*, or ``None`` when it is undefined.

    ``None`` means "undefined for this row" — a missing or unparseable SMILES.
    An acyclic ligand is not undefined: it gets :data:`ACYCLIC_LABEL`.
    """
    if smiles is None:
        return None
    assignment = assign_scaffold(str(smiles))
    if assignment.kind == "unparseable":
        return None
    return assignment.murcko


def generic_framework_smiles(smiles: Any) -> str | None:
    """Generic (graph) framework SMILES, or ``None`` when undefined."""
    if smiles is None:
        return None
    assignment = assign_scaffold(str(smiles))
    if assignment.kind == "unparseable":
        return None
    return assignment.framework


def parent_smiles_for_row(
    row: Any,
    *,
    smiles_lookup: dict[str, str] | None = None,
) -> str | None:
    """The SMILES a row's scaffold should be computed from.

    The parent compound's SMILES when the row is an enumerant and the lookup
    (the station's ligand library) knows the parent; otherwise the row's own
    SMILES. This is the convention ``docs/SCIENTIFIC_LIMITATIONS.md`` records
    for the pre-dock filters — a protomer is triaged as its parent compound —
    applied to scaffold assignment rather than a second convention invented
    for it.
    """
    if row is None:
        return None
    get = row.get if hasattr(row, "get") else None
    if get is None:
        return None
    own = str(get("SMILES") or "").strip()
    parent_id = str(get("Parent_Ligand_ID") or "").strip()
    ligand_id = str(get("Ligand_ID") or "").strip()
    if smiles_lookup and parent_id and parent_id != ligand_id:
        parent_smiles = str(smiles_lookup.get(parent_id) or "").strip()
        if parent_smiles:
            return parent_smiles
    return own or None


def scaffold_for_row(
    row: Any,
    *,
    smiles_lookup: dict[str, str] | None = None,
) -> str | None:
    """Murcko scaffold for an export row, resolving the parent where possible."""
    return scaffold_smiles(parent_smiles_for_row(row, smiles_lookup=smiles_lookup))

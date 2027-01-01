"""Physical-plausibility checks for a docked pose.

Why this module exists
----------------------
AutoDock Vina will happily return, with a perfectly respectable score, a pose
whose geometry is not physically possible: a ligand folded through itself, a
distorted bond, a buckled aromatic ring, a ligand overlapping the protein, a
ligand half outside the search box, or an inverted stereocentre.  The score
function does not check any of that, and before this module nothing else in
the app did either.  Every downstream surface — the 3D viewer, the publication
figures, the ChimeraX session, the PDF report — rendered such a pose without
comment.

So each pose is checked here, and a pose that fails is **marked**, never
hidden: the chemist is the one who decides whether a flagged pose is worth
looking at, and silently dropping a row would be a worse failure than showing
a bad one.

What is checked, and by what
----------------------------
Ligand-internal geometry is checked by `PoseBusters
<https://github.com/maabuu/posebusters>`_ (Buttenschoen, Morris & Deane,
*Chem. Sci.* 2024), the de-facto standard for this exact question.  Its
``mol`` configuration supplies bond lengths, bond angles, internal steric
clash, aromatic-ring flatness, double-bond flatness and non-aromatic ring
puckering.  The checks PoseBusters cannot know about are implemented here:

* **receptor clash** — PoseBusters' intermolecular check is not metal-aware,
  and this app can now keep catalytic metals in the receptor (see
  :mod:`docking_pro.pipeline.prep_policy`).  A genuine Zn–carboxylate
  coordination contact at 2.0 Å is chemistry, not a clash, so the check here
  exempts metal–donor pairs down to
  :data:`METAL_COORDINATION_MIN_ANGSTROM`.
* **grid-box containment** — the search box is the app's own parameter; no
  general-purpose checker knows it.
* **stereochemistry preserved** — compared against the input SMILES this run
  actually docked, which again only the app holds.

:func:`torsional_strain` is reported alongside, and is deliberately **not**
part of the pass/fail verdict: it is a force-field heuristic (see its
docstring), and PoseBusters' own ``internal_energy`` ratio check is excluded
from the verdict for the same reason.  A strained pose is reported as strained
and left for the chemist to judge.  Because that column is discarded, the module
that computes it is also dropped from the configuration handed to PoseBusters -
see :func:`prune_unread_energy_modules` for the measured reason why computing a
discarded number is not free.

Fail-closed, not fail-silent
----------------------------
A check that cannot be run records ``None`` ("not checked"), never ``True``.
``None`` propagates to a blank ``Pose_Valid`` cell rather than a green one:
"we did not check this" and "this pose is fine" must never look the same.
That is the same stance ``Heuristic_Binder_Band`` takes for Vinardo rows and
``Efficiency_Basis`` takes for GNINA rows.

Where the values go
-------------------
:func:`annotate_screening_frame` writes the encoded check map and the strain
value onto the screening frame; the derived-column registry
(:mod:`docking_pro.export.derived_columns`) decodes them into ``Pose_Valid``
and ``Pose_Validity_Failures``.  The encoding, not the verdict, is what the
pipeline stores, so there is exactly one place that decides what "valid"
means.
"""

from __future__ import annotations

import copy
import math
import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Column names (the pipeline writes the first two; the registry derives the
# rest — see docking_pro/export/derived_columns.py).
# ---------------------------------------------------------------------------

#: Encoded ``name=pass|fail|skip`` map, written by the pipeline.
POSE_VALIDITY_CHECKS_COLUMN = "Pose_Validity_Checks"
#: Torsional strain in kcal/mol, written by the pipeline.
POSE_STRAIN_COLUMN = "Pose_Strain_kcal_mol"
#: Overall verdict, derived from the check map by the registry.
POSE_VALID_COLUMN = "Pose_Valid"
#: Comma-separated names of the checks that failed, derived by the registry.
POSE_VALIDITY_FAILURES_COLUMN = "Pose_Validity_Failures"

#: Marker printed wherever a failing pose is rendered (viewer badge, figure
#: caption, ChimeraX script, PDF). One string so every surface agrees and the
#: tests can assert the same text in each output.
POSE_INVALID_MARKER = "PHYSICALLY IMPLAUSIBLE POSE"

#: The one-line explanation that accompanies the marker.
POSE_INVALID_EXPLANATION = (
    "This pose failed one or more physical-validity checks (geometry, steric clash, "
    "stereochemistry or search-box containment). It is shown, not hidden, so the "
    "failure can be inspected — but it should not be presented as a binding mode."
)

#: Caption for the strain number, which is a heuristic and is captioned as one
#: on every surface that prints it.
POSE_STRAIN_CAPTION = (
    "Pose_Strain_kcal_mol is a HEURISTIC force-field estimate, not a measurement: the "
    "MMFF94s (or UFF) energy of the docked conformer minus the energy of the same "
    "conformer after local relaxation. It is a lower bound on true torsional strain "
    "(the relaxed reference is the nearest local minimum, not the global one), it is "
    "not comparable between ligands of different size, and it is deliberately NOT part "
    "of the Pose_Valid verdict. High strain is a reason to look at a pose, not a reason "
    "to reject it."
)

# ---------------------------------------------------------------------------
# Thresholds. Every one of these is a judgement call, so each is named,
# documented and used in exactly one place.
# ---------------------------------------------------------------------------

#: A non-metal contact counts as a clash below this fraction of the sum of the
#: two van der Waals radii. PoseBusters' own intermolecular-distance default.
CLASH_VDW_FRACTION = 0.75

#: Below this, even a metal–donor contact is a clash rather than coordination.
#: Shorter than any real coordination bond (Zn–O is ~1.9–2.2 Å, Mg–O ~2.0–2.1,
#: Fe–N ~1.9–2.2), so a genuine coordination contact is never flagged and a
#: true overlap still is.
METAL_COORDINATION_MIN_ANGSTROM = 1.7

#: Metal–donor contacts up to this distance are treated as coordination and
#: exempted from the clash check. Generous enough for the long end of
#: first-row transition-metal and alkaline-earth coordination.
METAL_COORDINATION_MAX_ANGSTROM = 3.0

#: Slack on the search box before an atom counts as outside it. Vina keeps
#: atom centres inside the box, so this only absorbs PDBQT coordinate rounding
#: (three decimal places) and post-docking local optimisation.
GRID_BOX_TOLERANCE_ANGSTROM = 0.5

#: Receptor atoms further than this from any ligand atom cannot clash with it,
#: so the neighbour search never needs to look past it.
_CLASH_SEARCH_RADIUS_ANGSTROM = 5.0

#: Elements treated as coordinating metals in the receptor.
METAL_ELEMENTS: frozenset[str] = frozenset(
    {
        "LI", "NA", "K", "RB", "CS", "BE", "MG", "CA", "SR", "BA",
        "SC", "Y", "TI", "V", "CR", "MN", "FE", "CO", "NI", "CU", "ZN",
        "ZR", "NB", "MO", "RU", "RH", "PD", "AG", "CD",
        "W", "RE", "OS", "IR", "PT", "AU", "HG",
        "AL", "GA", "IN", "TL", "SN", "PB", "BI",
        "LA", "CE", "SM", "EU", "GD", "TB", "DY", "HO", "ER", "TM", "YB", "LU",
    }
)

#: Ligand elements that can donate a lone pair to a receptor metal.
COORDINATING_DONOR_ELEMENTS: frozenset[str] = frozenset(
    {"N", "O", "S", "SE", "P", "F", "CL", "BR", "I"}
)

#: Van der Waals radii in Angstrom (Bondi, with Truhlar's additions), used for
#: the receptor clash test. RDKit's periodic table is used where it has an
#: entry; this map is the fallback and keeps the test independent of the RDKit
#: version's radius table for the elements that actually occur in a receptor.
_VDW_RADII: dict[str, float] = {
    "H": 1.10, "C": 1.70, "N": 1.55, "O": 1.52, "F": 1.47, "P": 1.80,
    "S": 1.80, "CL": 1.75, "BR": 1.85, "I": 1.98, "SE": 1.90, "B": 1.92,
    "SI": 2.10, "NA": 2.27, "MG": 1.73, "K": 2.75, "CA": 2.31, "ZN": 1.39,
    "MN": 1.97, "FE": 1.94, "CO": 1.92, "NI": 1.63, "CU": 1.40, "CD": 1.58,
    "HG": 1.55, "MO": 2.10, "W": 2.10, "PT": 1.75, "AU": 1.66,
}
_DEFAULT_VDW_RADIUS = 1.80

# ---------------------------------------------------------------------------
# The check set.
# ---------------------------------------------------------------------------

#: Check name -> short human label, in report order. The names are the stable
#: contract: they appear in ``Pose_Validity_Failures`` and in the tests.
CHECK_LABELS: dict[str, str] = {
    "pose_parsed": "pose readable and matches the docked ligand",
    "bond_lengths": "bond lengths within tolerance",
    "bond_angles": "bond angles within tolerance",
    "internal_clash": "no internal steric clash",
    "aromatic_ring_flatness": "aromatic rings planar",
    "non_aromatic_ring_puckering": "saturated rings not flattened",
    "double_bond_flatness": "double bonds planar",
    "stereochemistry": "stereochemistry preserved from input",
    "receptor_clash": "no steric clash with the receptor",
    "inside_grid_box": "ligand inside the search box",
}

CHECK_NAMES: tuple[str, ...] = tuple(CHECK_LABELS)

#: PoseBusters ``mol``-config column -> our check name. Columns deliberately
#: left out: ``internal_energy`` (a strain heuristic — reported separately,
#: never part of the verdict) and the loading/sanitisation columns, which are
#: folded into ``pose_parsed`` by :func:`_posebusters_checks`.
_POSEBUSTERS_COLUMN_MAP: dict[str, str] = {
    "bond_lengths": "bond_lengths",
    "bond_angles": "bond_angles",
    "internal_steric_clash": "internal_clash",
    "aromatic_ring_flatness": "aromatic_ring_flatness",
    "non-aromatic_ring_non-flatness": "non_aromatic_ring_puckering",
    "double_bond_flatness": "double_bond_flatness",
}

#: PoseBusters columns that mean "the molecule could not be read or made
#: sense of", which is ``pose_parsed`` failing rather than a geometry failure.
_POSEBUSTERS_LOAD_COLUMNS: tuple[str, ...] = (
    "mol_pred_loaded",
    "sanitization",
    "all_atoms_connected",
    "no_radicals",
)


# ---------------------------------------------------------------------------
# Result type.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PoseValidity:
    """The outcome of checking one pose.

    Attributes:
        checks: Check name -> ``True`` (passed), ``False`` (failed) or ``None``
            (not checked). A check that could not be run is never ``True``.
        strain_kcal_mol: Heuristic torsional strain, or ``None``.
        notes: Human-readable detail for the failures and skips, in order.
        checker: Which implementation produced the geometry checks
            (``"posebusters"``, or ``"builtin"`` for the fallback).
    """

    checks: dict[str, bool | None] = field(default_factory=dict)
    strain_kcal_mol: float | None = None
    notes: tuple[str, ...] = ()
    checker: str = "posebusters"

    @property
    def failures(self) -> tuple[str, ...]:
        """Names of the checks that failed, in :data:`CHECK_NAMES` order."""
        return tuple(name for name in CHECK_NAMES if self.checks.get(name) is False)

    @property
    def skipped(self) -> tuple[str, ...]:
        """Names of the checks that were not run, in :data:`CHECK_NAMES` order."""
        return tuple(
            name
            for name in CHECK_NAMES
            if name in self.checks and self.checks.get(name) is None
        )

    @property
    def valid(self) -> bool | None:
        """``False`` if any check failed, ``True`` if all ran and passed.

        ``None`` when nothing was checked at all — an unchecked pose must not
        read as a valid one.  A pose whose *checked* parts all passed is
        reported valid even if some checks were skipped; the skips are listed
        in :attr:`notes` and in ``Pose_Validity_Failures``' companion text so
        the gap is visible rather than implied.
        """
        if any(value is False for value in self.checks.values()):
            return False
        if any(value is True for value in self.checks.values()):
            return True
        return None

    def as_dict(self) -> dict[str, Any]:
        """Serialise for the manifest / API payload."""
        return {
            "valid": self.valid,
            "checks": dict(self.checks),
            "failures": list(self.failures),
            "skipped": list(self.skipped),
            "strain_kcal_mol": self.strain_kcal_mol,
            "notes": list(self.notes),
            "checker": self.checker,
        }


# ---------------------------------------------------------------------------
# Encoding, so the frame carries the check map and the registry decodes it.
# ---------------------------------------------------------------------------

_ENCODE_VALUES: dict[bool | None, str] = {True: "pass", False: "fail", None: "skip"}
_DECODE_VALUES: dict[str, bool | None] = {"pass": True, "fail": False, "skip": None}


def encode_checks(checks: Mapping[str, bool | None]) -> str:
    """Encode a check map as ``name=pass;name=fail;name=skip``.

    Registry order, so the string is stable and diffable, and only names in
    :data:`CHECK_NAMES` are emitted — an unknown key is a bug, not data to
    pass through to an export.
    """
    parts = [
        f"{name}={_ENCODE_VALUES[checks[name]]}"
        for name in CHECK_NAMES
        if name in checks
    ]
    return ";".join(parts)


def decode_checks(value: Any) -> dict[str, bool | None]:
    """Decode an encoded check map; ``{}`` for anything unreadable.

    Tolerant on purpose: this reads a CSV cell that may have been round-tripped
    through pandas (``NaN`` for a blank) or hand-edited.  An unparseable token
    is dropped rather than raising, because a malformed cell must not be able
    to fail an export.
    """
    if value is None:
        return {}
    if isinstance(value, float) and math.isnan(value):
        return {}
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return {}
    checks: dict[str, bool | None] = {}
    for token in text.split(";"):
        token = token.strip()
        if not token or "=" not in token:
            continue
        name, _, state = token.partition("=")
        name = name.strip()
        state = state.strip().lower()
        if name in CHECK_LABELS and state in _DECODE_VALUES:
            checks[name] = _DECODE_VALUES[state]
    return checks


def failure_labels(failures: Iterable[str]) -> list[str]:
    """Human labels for failed check names (unknown names pass through)."""
    return [CHECK_LABELS.get(name, name) for name in failures]


# ---------------------------------------------------------------------------
# Geometry helpers.
# ---------------------------------------------------------------------------


def _element_symbol(atom: Any) -> str:
    try:
        return str(atom.GetSymbol()).strip().upper()
    except Exception:  # pragma: no cover - defensive
        return ""


def _vdw_radius(symbol: str) -> float:
    return _VDW_RADII.get(symbol.strip().upper(), _DEFAULT_VDW_RADIUS)


def is_metal_element(symbol: Any) -> bool:
    """True when *symbol* is an element this module treats as a metal ion."""
    return str(symbol).strip().upper() in METAL_ELEMENTS


def _conformer_positions(mol: Any) -> list[tuple[float, float, float]]:
    conf = mol.GetConformer()
    return [
        (float(p.x), float(p.y), float(p.z))
        for p in (conf.GetAtomPosition(i) for i in range(mol.GetNumAtoms()))
    ]


# ---------------------------------------------------------------------------
# Pose loading: PDBQT -> PDB -> RDKit Mol with bond orders from the SMILES.
# ---------------------------------------------------------------------------


#: Returned as the reason when there is no input SMILES to read the pose's
#: bond orders from. It means "not checked", not "invalid", and
#: :func:`check_pose_from_pdbqt` branches on it rather than on its text.
_NO_REFERENCE_SMILES = "no reference SMILES for this ligand, so bond orders are unknown"

#: Meeko's macrocycle ring-closure glue comes in two kinds. ``CG0``-``CG9`` are REAL
#: carbons of the ligand. ``G0``-``G9`` are DUMMIES: no atom of the molecule, each sitting
#: 0.001-0.039 A from the ``CG`` atom it pairs with. The converter maps every type it does
#: not know to carbon, which is right for the first kind and turns the second into a
#: phantom carbon that no SMILES has, so only this kind is left out of the read.
_GLUE_DUMMY_TYPE = re.compile(r"^G[0-9]$")


def _without_glue_dummies(pdbqt_path: Path, into: Path) -> Path:
    """*pdbqt_path* itself, or a copy in *into* with its ``G0``-``G9`` atoms left out.

    A pose with no dummy is handed back untouched, so every such pose is read exactly as
    before. A file that cannot be read here is handed back too: the converter reports it.
    """
    from docking_pro.pipeline.analysis import _extract_pdbqt_atom_type

    try:
        with open(pdbqt_path, encoding="utf-8") as handle:
            lines = handle.readlines()
    except (OSError, UnicodeError):
        return pdbqt_path
    kept = [
        line
        for line in lines
        if not (
            line.startswith(("ATOM", "HETATM"))
            and _GLUE_DUMMY_TYPE.match(_extract_pdbqt_atom_type(line))
        )
    ]
    if len(kept) == len(lines):
        return pdbqt_path
    into.write_text("".join(kept), encoding="utf-8")
    return into


def pose_mol_from_pdbqt(
    pdbqt_path: str | Path,
    reference_smiles: str | None = None,
    *,
    model_index: int = 0,
    workdir: str | Path | None = None,
) -> tuple[Any | None, str]:
    """Load one PDBQT pose model as an RDKit molecule with correct bond orders.

    Reuses :func:`docking_pro.pipeline.analysis._pdbqt_model_to_pdb` for the
    PDBQT→PDB conversion — there is exactly one converter in this codebase and
    this is not a second one.  It is asked to drop the ``BEGIN_RES`` blocks:
    with flexible side-chain docking, which is the Run page's default, the
    pose file also carries the receptor side-chains Vina was allowed to move,
    and reading those as ligand atoms hands the geometry checker two
    disconnected fragments — which it correctly rejects, over a sound pose.
    See :func:`flexible_residue_atoms`, which is where those atoms go.

    A PDB file carries no bond orders, and every ligand-geometry check needs
    them: without them an aromatic ring is six single bonds and its flatness
    means nothing.  So the connectivity is taken from the PDB and the bond
    orders from *reference_smiles*, the SMILES this run actually docked, via
    RDKit's ``AssignBondOrdersFromTemplate``.  That also makes the match itself
    a check: if the pose does not correspond to the ligand we think we docked,
    the template assignment fails and ``pose_parsed`` fails with it.

    Returns:
        ``(mol, "")`` on success, or ``(None, reason)``.
    """
    from rdkit import Chem
    from rdkit.Chem import AllChem

    pdbqt_path = Path(pdbqt_path)
    if not pdbqt_path.is_file():
        return None, f"pose file not found: {pdbqt_path.name}"

    from docking_pro.pipeline.analysis import _pdbqt_model_to_pdb

    temp: TemporaryDirectory[str] | None = None
    if workdir is None:
        temp = TemporaryDirectory(prefix="pose_validity_")
        base = Path(temp.name)
    else:
        base = Path(workdir)
        base.mkdir(parents=True, exist_ok=True)
    try:
        pose_pdb = base / f"{pdbqt_path.stem}_model{model_index}.pdb"
        if not _pdbqt_model_to_pdb(
            _without_glue_dummies(pdbqt_path, base / f"{pdbqt_path.stem}_no_glue_dummies.pdbqt"),
            pose_pdb,
            model_index=model_index,
            drop_flexible_residues=True,
        ):
            return None, f"could not extract model {model_index} from {pdbqt_path.name}"
        # sanitize=False: a pose read without bond orders routinely fails
        # valence checks that AssignBondOrdersFromTemplate is about to fix.
        # removeHs=False for the same reason — RDKit's H removal wants a
        # sanitized molecule; the hydrogens are stripped below instead.
        raw = Chem.MolFromPDBFile(str(pose_pdb), removeHs=False, sanitize=False)
    finally:
        if temp is not None:
            temp.cleanup()

    if raw is None:
        return None, "RDKit could not read the converted pose PDB"

    heavy = _strip_hydrogens(raw)
    if heavy is None or heavy.GetNumAtoms() == 0:
        return None, "pose has no heavy atoms"

    if not reference_smiles:
        # No template to match against. A PDB file carries no bond orders, so
        # without one an aromatic ring is six single bonds and its flatness
        # would mean nothing. This is "we cannot check", not "the pose is
        # broken", and the caller must be able to tell the two apart.
        return None, _NO_REFERENCE_SMILES

    template = Chem.MolFromSmiles(str(reference_smiles).strip())
    if template is None:
        return None, f"unparseable reference SMILES: {reference_smiles!r}"
    template = Chem.RemoveHs(template)

    try:
        mol = AllChem.AssignBondOrdersFromTemplate(template, heavy)
    except Exception as exc:
        return None, (
            "pose atoms do not match the docked ligand's SMILES "
            f"({type(exc).__name__}: {exc})"
        )
    if mol is None:
        return None, "pose atoms do not match the docked ligand's SMILES"

    try:
        Chem.SanitizeMol(mol)
    except Exception as exc:
        return None, f"pose did not sanitize after bond-order assignment: {exc}"
    return mol, ""


def _strip_hydrogens(mol: Any) -> Any | None:
    """Remove explicit hydrogens without requiring a sanitized molecule."""
    from rdkit import Chem

    editable = Chem.RWMol(mol)
    for index in sorted(
        (a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum() == 1), reverse=True
    ):
        editable.RemoveAtom(index)
    try:
        return editable.GetMol()
    except Exception:  # pragma: no cover - defensive
        return None


# ---------------------------------------------------------------------------
# Receptor atoms.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ReceptorAtom:
    """One receptor heavy atom: what it is, where it is, and what it came from."""

    element: str
    x: float
    y: float
    z: float
    resname: str = ""
    chain: str = ""
    #: Residue sequence number *with* its insertion code, as written.
    resnum: str = ""
    #: PDB atom name, e.g. ``CB``. Upper-cased, whitespace stripped.
    name: str = ""

    @property
    def is_metal(self) -> bool:
        return is_metal_element(self.element)

    @property
    def atom_key(self) -> tuple[str, str, str, str]:
        """Chain, residue, residue name and atom name — one atom of a protein."""
        return (self.chain, self.resnum, self.resname, self.name)


def load_receptor_atoms(receptor_path: str | Path) -> list[ReceptorAtom]:
    """Read receptor heavy atoms from a PDB or PDBQT file.

    Parsed line-by-line rather than through Biopython on purpose: this needs
    to read a *prepared* receptor, which may be either a PDB or the PDBQT the
    engine was actually given, and the PDBQT atom-type column is already
    handled by :mod:`docking_pro.pipeline.analysis`.  Hydrogens are skipped —
    receptor protonation is model-dependent and a clash test built on
    predicted hydrogen positions would flag H-bonds.
    """
    path = Path(receptor_path)
    if not path.is_file():
        return []
    from docking_pro.pipeline.analysis import (
        _extract_pdbqt_atom_type,
        _pdbqt_type_to_element,
    )

    is_pdbqt = path.suffix.lower() == ".pdbqt"
    atoms: list[ReceptorAtom] = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if not line.startswith(("ATOM", "HETATM")):
                    continue
                if len(line) < 54:
                    continue
                try:
                    x = float(line[30:38])
                    y = float(line[38:46])
                    z = float(line[46:54])
                except ValueError:
                    continue
                if is_pdbqt:
                    element = _pdbqt_type_to_element(_extract_pdbqt_atom_type(line))
                else:
                    element = line[76:78].strip().upper()
                    if not element:
                        # Fall back to the atom name's leading letters, as PDB
                        # files written by older tools omit columns 77-78.
                        element = "".join(
                            c for c in line[12:16].strip() if c.isalpha()
                        )[:2].upper()
                element = element.strip().upper()
                if not element or element == "H" or element == "D":
                    continue
                atoms.append(
                    ReceptorAtom(
                        element=element,
                        x=x,
                        y=y,
                        z=z,
                        resname=line[17:20].strip().upper(),
                        chain=line[21:22].strip().upper(),
                        resnum=line[22:27].strip().upper(),
                        name=line[12:16].strip().upper(),
                    )
                )
    except OSError as exc:
        logger.warning("Could not read receptor %s for pose validity: %s", path, exc)
        return []
    return atoms


def flexible_residue_atoms(
    pdbqt_path: str | Path, *, model_index: int = 0
) -> list[ReceptorAtom]:
    """Receptor side-chains Vina moved, read out of a flexible-docking pose.

    Flexible side-chain docking is on by default on the Run page, and the
    pose file it produces carries the moved side-chains in
    ``BEGIN_RES``/``END_RES`` blocks after the ligand.  Those atoms are
    receptor, so this returns them as :class:`ReceptorAtom` — the same type
    :func:`load_receptor_atoms` returns, because the clash check is the one
    place they belong.  Hydrogens are skipped for the same reason as there.

    Returns an empty list for a rigid pose, which is how a caller tells the
    two apart.
    """
    path = Path(pdbqt_path)
    if not path.is_file():
        return []
    from docking_pro.pipeline.analysis import (
        _extract_pdbqt_atom_type,
        _pdbqt_type_to_element,
        iter_pdbqt_model_atoms,
    )

    atoms: list[ReceptorAtom] = []
    try:
        for line, in_flexible in iter_pdbqt_model_atoms(path, model_index):
            if not in_flexible or len(line) < 54:
                continue
            try:
                x = float(line[30:38])
                y = float(line[38:46])
                z = float(line[46:54])
            except ValueError:
                continue
            element = _pdbqt_type_to_element(_extract_pdbqt_atom_type(line))
            element = element.strip().upper()
            if not element or element in {"H", "D"}:
                continue
            atoms.append(
                ReceptorAtom(
                    element=element,
                    x=x,
                    y=y,
                    z=z,
                    resname=line[17:20].strip().upper(),
                    chain=line[21:22].strip().upper(),
                    resnum=line[22:27].strip().upper(),
                    name=line[12:16].strip().upper(),
                )
            )
    except OSError as exc:
        logger.warning("Could not read flexible residues from %s: %s", path, exc)
        return []
    return atoms


def merge_flexible_side_chains(
    receptor_atoms: Sequence[ReceptorAtom],
    flexible_atoms: Sequence[ReceptorAtom],
) -> tuple[list[ReceptorAtom], str | None]:
    """Put the moved side-chains into the receptor, in place of their originals.

    Why substitute rather than simply add:  the receptor file the clash check
    is given is the *whole* receptor, with every side-chain in its input
    rotamer — including the ones Vina was allowed to move.  Adding the docked
    rotamer and keeping the input one would test the ligand against a protein
    that has both, and flexible docking exists precisely because the ligand
    wants the space the side-chain vacated.  That would report a clash with a
    conformation the protein is no longer in, which is the same false verdict
    this module was fixed for, wearing a different check's name.

    Matching is on chain, residue number (with insertion code), residue name
    and atom name, so the backbone of a flexible residue — which does not
    move, and which the ``BEGIN_RES`` block does not carry past CA — stays in
    the receptor.  An atom the receptor does not have is simply added.

    Returns the merged atoms and a note for the pose's record, or
    ``(list(receptor_atoms), None)`` when there is nothing to merge.
    """
    if not flexible_atoms:
        return list(receptor_atoms), None
    moved = {atom.atom_key for atom in flexible_atoms}
    kept = [atom for atom in receptor_atoms if atom.atom_key not in moved]
    replaced = len(receptor_atoms) - len(kept)
    residues = sorted(
        {
            f"{atom.resname} {atom.chain}{atom.resnum}".strip()
            for atom in flexible_atoms
        }
    )
    note = (
        f"flexible side-chain docking: {len(flexible_atoms)} moved receptor "
        f"atom(s) in {len(residues)} residue(s) ({', '.join(residues)}) were "
        f"read as receptor, not ligand, and replaced {replaced} atom(s) of the "
        "input rotamer for the clash check"
    )
    return kept + list(flexible_atoms), note


# ---------------------------------------------------------------------------
# The individual checks this module implements itself.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ClashContact:
    """One receptor contact that the clash check judged, and how."""

    ligand_element: str
    receptor_element: str
    receptor_resname: str
    distance: float
    verdict: str  # "clash" | "coordination" | "ok"


def receptor_clash_contacts(
    mol: Any,
    receptor_atoms: Sequence[ReceptorAtom],
    *,
    clash_fraction: float = CLASH_VDW_FRACTION,
    metal_aware: bool = True,
) -> list[ClashContact]:
    """Judge every close ligand–receptor heavy-atom contact.

    A contact is a clash when the separation falls below
    ``clash_fraction`` x (sum of van der Waals radii).  The exception is a
    metal–donor pair: a receptor metal within
    :data:`METAL_COORDINATION_MAX_ANGSTROM` of a ligand N/O/S/Se/P/halogen is
    *coordination*, which is what a metalloprotein pose is supposed to look
    like, and is exempt down to :data:`METAL_COORDINATION_MIN_ANGSTROM`.
    Below that it is an overlap again, metal or not.

    Without that exception the check would reject every correct metalloprotein
    pose: a Zn–carboxylate contact at 2.0 Å is far inside
    0.75 x (1.39 + 1.52) = 2.18 Å.
    """
    if mol is None or not receptor_atoms:
        return []
    positions = _conformer_positions(mol)
    elements = [_element_symbol(atom) for atom in mol.GetAtoms()]
    contacts: list[ClashContact] = []
    search_sq = _CLASH_SEARCH_RADIUS_ANGSTROM**2
    for (lx, ly, lz), ligand_element in zip(positions, elements, strict=True):
        if ligand_element == "H":
            continue
        ligand_radius = _vdw_radius(ligand_element)
        for atom in receptor_atoms:
            dx = atom.x - lx
            dy = atom.y - ly
            dz = atom.z - lz
            distance_sq = dx * dx + dy * dy + dz * dz
            if distance_sq > search_sq:
                continue
            distance = math.sqrt(distance_sq)
            coordinating = (
                metal_aware
                and atom.is_metal
                and ligand_element in COORDINATING_DONOR_ELEMENTS
            )
            if coordinating:
                if distance < METAL_COORDINATION_MIN_ANGSTROM:
                    verdict = "clash"
                elif distance <= METAL_COORDINATION_MAX_ANGSTROM:
                    verdict = "coordination"
                else:
                    verdict = "ok"
            else:
                limit = clash_fraction * (ligand_radius + _vdw_radius(atom.element))
                verdict = "clash" if distance < limit else "ok"
            if verdict != "ok":
                contacts.append(
                    ClashContact(
                        ligand_element=ligand_element,
                        receptor_element=atom.element,
                        receptor_resname=atom.resname,
                        distance=distance,
                        verdict=verdict,
                    )
                )
    return contacts


def atoms_outside_box(
    mol: Any,
    center: Sequence[float],
    size: Sequence[float],
    *,
    tolerance: float = GRID_BOX_TOLERANCE_ANGSTROM,
) -> list[tuple[int, float]]:
    """Ligand atoms outside the search box, as ``(atom index, overshoot Å)``.

    The overshoot is the largest per-axis excess beyond the box face, so the
    note can say how far out the ligand sits rather than only that it is out.
    """
    if mol is None:
        return []
    half = [abs(float(s)) / 2.0 + float(tolerance) for s in size]
    origin = [float(c) for c in center]
    outside: list[tuple[int, float]] = []
    for index, position in enumerate(_conformer_positions(mol)):
        overshoot = max(
            abs(position[axis] - origin[axis]) - half[axis] for axis in range(3)
        )
        if overshoot > 0:
            outside.append((index, overshoot))
    return outside


def _stripped_smiles(mol: Any) -> str:
    """Canonical SMILES with every stereo descriptor removed."""
    from rdkit import Chem

    flat = Chem.Mol(mol)
    Chem.RemoveStereochemistry(flat)
    return Chem.MolToSmiles(flat)


def stereochemistry_matches(mol: Any, reference_smiles: str) -> tuple[bool | None, str]:
    """Compare the pose's 3D stereochemistry with the docked input SMILES.

    The comparison is made on **canonical SMILES**, not atom by atom.  An
    atom-by-atom comparison needs a pose-to-template atom mapping, and on a
    molecule with any graph symmetry the mapping is not unique — picking the
    wrong automorphism would report an inversion that is not there.  Canonical
    SMILES are symmetry-safe by construction, and they also pick up double-bond
    (E/Z) inversions, which an atom-centred comparison would miss entirely.

    Only stereo elements the input SMILES actually *defines* are compared.  An
    input with an undefined centre says nothing about which epimer was
    intended, so demanding a match there would flag a pose for a choice the
    input never made; this app reports undefined centres separately
    (``Stereocenters`` / ``Stereo_Warning``).  Undefined elements are therefore
    cleared from the pose before the comparison, which leaves the defined ones
    still being checked — a pose that inverts a defined centre is caught even
    when some other centre was left open.

    Returns ``(verdict, detail)``; the verdict is ``None`` when there is
    nothing to compare or the two are not the same constitution.
    """
    from rdkit import Chem

    if mol is None:
        return None, "no pose molecule"
    reference = Chem.MolFromSmiles(str(reference_smiles).strip())
    if reference is None:
        return None, f"unparseable reference SMILES: {reference_smiles!r}"

    pose = Chem.Mol(mol)
    try:
        Chem.AssignStereochemistryFrom3D(pose)
    except Exception as exc:
        return None, f"could not assign stereochemistry from the pose geometry: {exc}"

    if _stripped_smiles(pose) != _stripped_smiles(reference):
        return None, "the pose is not the same constitution as the input SMILES"

    try:
        elements = Chem.FindPotentialStereo(reference)
    except Exception as exc:  # pragma: no cover - defensive
        return None, f"could not enumerate the input's stereo elements: {exc}"
    defined = [
        element
        for element in elements
        if element.specified == Chem.StereoSpecified.Specified
    ]
    unspecified = [
        element
        for element in elements
        if element.specified != Chem.StereoSpecified.Specified
    ]
    if not defined:
        return None, "input SMILES defines no stereochemistry to compare"

    comparable = Chem.Mol(pose)
    if unspecified:
        match = pose.GetSubstructMatch(reference, useChirality=False)
        if not match or len(match) != reference.GetNumAtoms():
            return None, (
                f"input SMILES leaves {len(unspecified)} stereo element(s) undefined and the "
                "pose could not be mapped onto it, so the defined ones cannot be isolated"
            )
        editable = Chem.RWMol(comparable)
        for element in unspecified:
            index = int(element.centeredOn)
            if element.type == Chem.StereoType.Atom_Tetrahedral:
                editable.GetAtomWithIdx(match[index]).SetChiralTag(
                    Chem.ChiralType.CHI_UNSPECIFIED
                )
            elif element.type == Chem.StereoType.Bond_Double:
                bond = reference.GetBondWithIdx(index)
                pose_bond = editable.GetBondBetweenAtoms(
                    match[bond.GetBeginAtomIdx()], match[bond.GetEndAtomIdx()]
                )
                if pose_bond is not None:
                    pose_bond.SetStereo(Chem.BondStereo.STEREONONE)
        comparable = editable.GetMol()
        Chem.AssignStereochemistry(comparable, cleanIt=True, force=True)

    pose_smiles = Chem.MolToSmiles(comparable)
    reference_smiles_canonical = Chem.MolToSmiles(reference)
    if pose_smiles == reference_smiles_canonical:
        return True, f"{len(defined)} defined stereo element(s) preserved"
    return False, (
        f"stereochemistry differs from the input: pose is {pose_smiles}, "
        f"input is {reference_smiles_canonical}"
    )


def torsional_strain(mol: Any) -> tuple[float | None, str]:
    """Heuristic internal strain of the docked conformer, in kcal/mol.

    The docked conformer's force-field energy minus the energy of the same
    conformer after unrestrained local minimisation.  MMFF94s where the
    molecule can be typed, UFF otherwise; which one was used is in the
    returned detail, because the two are not on the same scale.

    This is a **heuristic**, and :data:`POSE_STRAIN_CAPTION` is the caption it
    must carry.  Two things it is not: it is not a measurement, and it is not
    the full strain relative to the global minimum — the reference is the
    nearest local minimum, so the number is a lower bound.  It is reported
    next to the verdict and excluded from it.
    """
    from rdkit import Chem
    from rdkit.Chem import AllChem

    if mol is None:
        return None, "no pose molecule"
    try:
        with_hydrogens = Chem.AddHs(Chem.Mol(mol), addCoords=True)
    except Exception as exc:
        return None, f"could not add hydrogens: {exc}"

    def _field(target: Any) -> tuple[Any, str]:
        try:
            properties = AllChem.MMFFGetMoleculeProperties(target, mmffVariant="MMFF94s")
        except Exception:
            properties = None
        if properties is not None:
            try:
                return AllChem.MMFFGetMoleculeForceField(target, properties), "MMFF94s"
            except Exception:
                pass
        try:
            return AllChem.UFFGetMoleculeForceField(target), "UFF"
        except Exception:
            return None, ""

    docked_field, engine = _field(with_hydrogens)
    if docked_field is None:
        return None, "no force field could type this ligand"
    try:
        docked_energy = float(docked_field.CalcEnergy())
    except Exception as exc:
        return None, f"force-field energy failed for the docked pose: {exc}"

    relaxed = Chem.Mol(with_hydrogens)
    relaxed_field, _ = _field(relaxed)
    if relaxed_field is None:  # pragma: no cover - the same molecule typed once
        return None, "no force field could type the relaxed conformer"
    try:
        relaxed_field.Minimize(maxIts=2000)
        relaxed_energy = float(relaxed_field.CalcEnergy())
    except Exception as exc:
        return None, f"relaxation failed: {exc}"

    strain = docked_energy - relaxed_energy
    if math.isnan(strain) or math.isinf(strain):
        return None, "force-field energy was not finite"
    # A negative value means the minimiser ended above where it started, which
    # it cannot do: report zero rather than a number that reads as "less
    # strained than relaxed".
    return max(0.0, strain), f"{engine}: docked {docked_energy:.2f}, relaxed {relaxed_energy:.2f} kcal/mol"


# ---------------------------------------------------------------------------
# PoseBusters, and the built-in fallback for its ligand-geometry checks.
# ---------------------------------------------------------------------------


def posebusters_available() -> bool:
    """True when PoseBusters can be imported in this environment."""
    try:
        import posebusters  # noqa: F401
    except Exception:
        return False
    return True


#: Set this to 1 to hand PoseBusters its stock ``mol`` configuration again,
#: computing every module it ships with including the ones this file discards.
#: Here so that a site which suspects the pruning below can rule it out in one
#: environment variable rather than a patch.
POSEBUSTERS_FULL_CONFIG_ENV = "DOCKING_PRO_POSEBUSTERS_FULL_CONFIG"


def _module_output_names(module: Mapping[str, Any]) -> set[str]:
    """Every column name a PoseBusters config module can contribute."""
    names: set[str] = set()
    outputs = module.get("chosen_binary_test_output")
    if isinstance(outputs, (list, tuple)):
        names.update(str(name) for name in outputs)
    rename = module.get("rename_outputs")
    if isinstance(rename, Mapping):
        names.update(str(key) for key in rename)
        names.update(str(value) for value in rename.values())
    return names


def prune_unread_energy_modules(config: Mapping[str, Any]) -> dict[str, Any] | None:
    """Drop config modules that only compute an energy column we never read.

    PoseBusters' ``mol`` configuration computes an ``internal_energy`` ratio,
    and this file has always discarded it on purpose: it is a force-field
    heuristic, the same reason :func:`torsional_strain` is reported beside the
    verdict rather than inside it (see the module docstring and
    ``_POSEBUSTERS_COLUMN_MAP``).  Computing it anyway is not free.  Measured on
    2026-12-28 over a 36-complex redocking run: for one ligand RDKit could not
    embed, the energy-ratio module failed conformer generation **eleven times at
    about sixty seconds each - seventeen minutes of a twenty-minute validity
    pass** - and every second of it produced a number that was then thrown away.
    A lab docking a few awkward ligands overnight pays that repeatedly and sees
    nothing but a slow run.

    The filter is deliberately narrow and fails safe.  A module is dropped only
    when it is an energy module *and* nothing it declares as output appears
    among the columns we actually read, so a future PoseBusters that moves a
    geometry check into that module keeps it.  ``None`` means "nothing to drop",
    including when the config is not shaped as expected, and the caller then
    uses the stock configuration unchanged - a pruning that cannot be applied
    confidently is not applied at all.
    """
    modules = config.get("modules")
    if not isinstance(modules, (list, tuple)) or not modules:
        return None
    read_columns = set(_POSEBUSTERS_COLUMN_MAP) | set(_POSEBUSTERS_LOAD_COLUMNS)
    kept: list[Any] = []
    for module in modules:
        if not isinstance(module, Mapping):
            kept.append(module)
            continue
        label = f"{module.get('name', '')} {module.get('function', '')}".lower()
        produced = _module_output_names(module)
        if "energy" in label and produced and not (produced & read_columns):
            continue
        kept.append(module)
    if len(kept) == len(modules):
        return None
    pruned = copy.deepcopy(dict(config))
    pruned["modules"] = kept
    return pruned


_POSEBUSTERS_CONFIG_CACHE: dict[str, Any] = {}


def _posebusters_config() -> Any:
    """The configuration handed to PoseBusters, pruned once per process.

    Falls back to the string ``"mol"`` - PoseBusters' own stock configuration -
    whenever the pruning cannot be done, so this can only ever make the checker
    faster, never change what it checks.
    """
    if os.environ.get(POSEBUSTERS_FULL_CONFIG_ENV, "").strip() in {"1", "true", "yes"}:
        return "mol"
    if "config" in _POSEBUSTERS_CONFIG_CACHE:
        return _POSEBUSTERS_CONFIG_CACHE["config"]
    config: Any = "mol"
    try:
        from posebusters import PoseBusters

        stock = getattr(PoseBusters(config="mol"), "config", None)
        if isinstance(stock, Mapping):
            pruned = prune_unread_energy_modules(stock)
            if pruned is not None:
                # Prove the pruned configuration is accepted before caching it.
                # If it were not, ``_posebusters_checks`` would catch the error
                # per pose and fall back to the weaker built-in geometry checks
                # - a silent downgrade of the verdict in exchange for speed,
                # which is the opposite of the trade this is making.
                PoseBusters(config=pruned)
                config = pruned
                logger.debug(
                    "PoseBusters: dropped %d module(s) whose only output is an "
                    "energy column this pipeline does not read",
                    len(stock["modules"]) - len(pruned["modules"]),
                )
    except Exception as exc:  # noqa: BLE001
        logger.debug("PoseBusters config could not be pruned (%s); using 'mol'", exc)
        config = "mol"
    _POSEBUSTERS_CONFIG_CACHE["config"] = config
    return config


def _posebusters_checks(mol: Any) -> tuple[dict[str, bool | None], list[str], bool]:
    """Run PoseBusters' ``mol`` configuration over one pose.

    Returns ``(checks, notes, ran)``.  ``ran`` is False when PoseBusters is
    unavailable or raised, so the caller can fall back rather than silently
    recording "not checked" for geometry the fallback can in fact check.
    """
    try:
        from posebusters import PoseBusters
    except Exception as exc:
        return {}, [f"PoseBusters is not installed ({exc})"], False

    # PoseBusters logs one INFO line per call announcing its configuration.
    # A screening run calls it once per row, so that is thousands of lines
    # saying the same thing; quiet it to WARNING, where a real problem still
    # gets through.
    import logging as _logging

    _logging.getLogger("posebusters.posebusters").setLevel(_logging.WARNING)

    try:
        table = PoseBusters(config=_posebusters_config()).bust([mol])
    except Exception as exc:
        logger.warning("PoseBusters raised on a pose: %s", exc)
        return {}, [f"PoseBusters raised: {exc}"], False

    if table is None or len(table) == 0:
        return {}, ["PoseBusters returned no result for this pose"], False

    row = table.iloc[0]
    notes: list[str] = []

    def _value(column: str) -> bool | None:
        if column not in table.columns:
            return None
        raw = row[column]
        if raw is None:
            return None
        if isinstance(raw, float) and math.isnan(raw):
            return None
        return bool(raw)

    load_failures = [
        column for column in _POSEBUSTERS_LOAD_COLUMNS if _value(column) is False
    ]
    checks: dict[str, bool | None] = {}
    if load_failures:
        notes.append(
            "PoseBusters could not make chemical sense of the pose: "
            + ", ".join(load_failures)
        )
        checks["pose_parsed"] = False
        for name in _POSEBUSTERS_COLUMN_MAP.values():
            checks[name] = None
        return checks, notes, True

    for column, name in _POSEBUSTERS_COLUMN_MAP.items():
        checks[name] = _value(column)
        if checks[name] is False:
            notes.append(f"PoseBusters: {CHECK_LABELS[name]} — failed")
    return checks, notes, True


def _builtin_geometry_checks(mol: Any) -> tuple[dict[str, bool | None], list[str]]:
    """Fallback ligand-geometry checks for an environment without PoseBusters.

    Deliberately coarse, and reported as ``checker="builtin"`` so a reader can
    tell which implementation produced a verdict.  It exists so that a
    checkout without PoseBusters degrades to weaker checks instead of to no
    checks at all; the shipped image installs PoseBusters and the Dockerfile
    fails the build if the import does not work.
    """
    from rdkit import Chem
    from rdkit.Chem import rdMolTransforms

    checks: dict[str, bool | None] = {}
    notes: list[str] = ["ligand geometry checked by the built-in fallback, not PoseBusters"]
    positions = _conformer_positions(mol)

    def _distance(i: int, j: int) -> float:
        a, b = positions[i], positions[j]
        return math.dist(a, b)

    # Bond lengths: compare against the sum of covalent radii, +/- 25 %.
    table = Chem.GetPeriodicTable()
    bond_failures: list[str] = []
    for bond in mol.GetBonds():
        i, j = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        expected = table.GetRcovalent(mol.GetAtomWithIdx(i).GetAtomicNum()) + table.GetRcovalent(
            mol.GetAtomWithIdx(j).GetAtomicNum()
        )
        if expected <= 0:
            continue
        ratio = _distance(i, j) / expected
        if ratio < 0.75 or ratio > 1.25:
            bond_failures.append(f"{i}-{j} at {ratio:.2f} x the covalent-radius sum")
    checks["bond_lengths"] = not bond_failures
    if bond_failures:
        notes.append("bond lengths out of tolerance: " + "; ".join(bond_failures[:5]))

    # Bond angles: anything under 60 degrees is not a chemical angle.
    angle_failures: list[str] = []
    conformer = mol.GetConformer()
    for atom in mol.GetAtoms():
        neighbours = [n.GetIdx() for n in atom.GetNeighbors()]
        for first in range(len(neighbours)):
            for second in range(first + 1, len(neighbours)):
                try:
                    angle = rdMolTransforms.GetAngleDeg(
                        conformer, neighbours[first], atom.GetIdx(), neighbours[second]
                    )
                except Exception:
                    continue
                if angle < 60.0:
                    angle_failures.append(
                        f"{neighbours[first]}-{atom.GetIdx()}-{neighbours[second]} at {angle:.0f} deg"
                    )
    checks["bond_angles"] = not angle_failures
    if angle_failures:
        notes.append("bond angles out of tolerance: " + "; ".join(angle_failures[:5]))

    # Internal clash: non-bonded, non-1,3, non-1,4 pairs closer than 0.75 x the
    # van der Waals radius sum.
    paths = Chem.GetDistanceMatrix(mol)
    clashes: list[str] = []
    atoms = list(mol.GetAtoms())
    for i in range(len(atoms)):
        for j in range(i + 1, len(atoms)):
            if paths[i][j] <= 3:
                continue
            limit = CLASH_VDW_FRACTION * (
                _vdw_radius(_element_symbol(atoms[i])) + _vdw_radius(_element_symbol(atoms[j]))
            )
            distance = _distance(i, j)
            if distance < limit:
                clashes.append(f"{i}-{j} at {distance:.2f} A (limit {limit:.2f})")
    checks["internal_clash"] = not clashes
    if clashes:
        notes.append("internal steric clash: " + "; ".join(clashes[:5]))

    # Aromatic-ring flatness: RMS deviation from the ring's best-fit plane.
    flat_failures: list[str] = []
    for ring in mol.GetRingInfo().AtomRings():
        if not all(mol.GetAtomWithIdx(index).GetIsAromatic() for index in ring):
            continue
        deviation = _plane_rms([positions[index] for index in ring])
        if deviation is not None and deviation > 0.25:
            flat_failures.append(f"ring {tuple(ring)} deviates {deviation:.2f} A from planar")
    checks["aromatic_ring_flatness"] = not flat_failures
    if flat_failures:
        notes.append("aromatic ring not planar: " + "; ".join(flat_failures))

    # The remaining PoseBusters checks have no fallback: not checked, not passed.
    checks["non_aromatic_ring_puckering"] = None
    checks["double_bond_flatness"] = None
    notes.append(
        "saturated-ring puckering and double-bond flatness were not checked "
        "(PoseBusters unavailable)"
    )
    return checks, notes


def _plane_rms(points: Sequence[tuple[float, float, float]]) -> float | None:
    """RMS distance of *points* from their best-fit plane, or ``None``."""
    if len(points) < 4:
        return 0.0
    try:
        import numpy as np
    except Exception:  # pragma: no cover - numpy is a hard dependency
        return None
    array = np.asarray(points, dtype=float)
    centred = array - array.mean(axis=0)
    # The plane normal is the singular vector with the smallest singular value.
    _, _, vectors = np.linalg.svd(centred, full_matrices=False)
    normal = vectors[-1]
    distances = centred @ normal
    return float(np.sqrt(float((distances**2).mean())))


# ---------------------------------------------------------------------------
# The public entry points.
# ---------------------------------------------------------------------------


def check_pose(
    mol: Any,
    *,
    reference_smiles: str | None = None,
    receptor_atoms: Sequence[ReceptorAtom] | None = None,
    box_center: Sequence[float] | None = None,
    box_size: Sequence[float] | None = None,
    metal_aware: bool = True,
    compute_strain: bool = True,
) -> PoseValidity:
    """Check one already-loaded pose molecule.

    Every argument beyond *mol* is optional and its absence skips the checks
    that need it — recorded as ``None``, never as a pass.  Give the receptor
    to get a clash verdict, the box to get a containment verdict, and the
    input SMILES to get a stereochemistry verdict.
    """
    checks: dict[str, bool | None] = {}
    notes: list[str] = []

    if mol is None:
        checks["pose_parsed"] = False
        notes.append("the pose could not be loaded")
        return PoseValidity(checks=checks, notes=tuple(notes), checker="none")

    checks["pose_parsed"] = True

    geometry, geometry_notes, ran = _posebusters_checks(mol)
    checker = "posebusters"
    if not ran:
        geometry, geometry_notes = _builtin_geometry_checks(mol)
        checker = "builtin"
    checks.update(geometry)
    notes.extend(geometry_notes)
    if checks.get("pose_parsed") is False:
        # The geometry checker rejected the molecule outright; the remaining
        # checks would be measuring a molecule nobody can interpret.
        return PoseValidity(checks=checks, notes=tuple(notes), checker=checker)

    if reference_smiles:
        verdict, detail = stereochemistry_matches(mol, reference_smiles)
        checks["stereochemistry"] = verdict
        if verdict is not True:
            notes.append(f"stereochemistry: {detail}")
    else:
        checks["stereochemistry"] = None
        notes.append("stereochemistry not checked: no input SMILES for this ligand")

    if receptor_atoms:
        contacts = receptor_clash_contacts(
            mol, receptor_atoms, metal_aware=metal_aware
        )
        clashes = [c for c in contacts if c.verdict == "clash"]
        coordination = [c for c in contacts if c.verdict == "coordination"]
        checks["receptor_clash"] = not clashes
        if clashes:
            worst = min(clashes, key=lambda c: c.distance)
            notes.append(
                f"{len(clashes)} steric clash(es) with the receptor; closest "
                f"{worst.ligand_element}...{worst.receptor_element} "
                f"({worst.receptor_resname or 'receptor'}) at {worst.distance:.2f} A"
            )
        if coordination:
            closest = min(coordination, key=lambda c: c.distance)
            notes.append(
                f"{len(coordination)} metal coordination contact(s) treated as "
                f"chemistry rather than clash; closest {closest.ligand_element}..."
                f"{closest.receptor_element} at {closest.distance:.2f} A"
            )
    else:
        checks["receptor_clash"] = None
        notes.append("receptor clash not checked: no receptor structure available")

    if box_center is not None and box_size is not None:
        outside = atoms_outside_box(mol, box_center, box_size)
        checks["inside_grid_box"] = not outside
        if outside:
            worst = max(outside, key=lambda item: item[1])
            notes.append(
                f"{len(outside)} atom(s) outside the search box; furthest "
                f"{worst[1]:.2f} A beyond a box face"
            )
    else:
        checks["inside_grid_box"] = None
        notes.append("search-box containment not checked: no box for this pose")

    strain: float | None = None
    if compute_strain:
        strain, detail = torsional_strain(mol)
        if strain is None:
            notes.append(f"strain not computed: {detail}")

    return PoseValidity(
        checks=checks,
        strain_kcal_mol=None if strain is None else round(strain, 2),
        notes=tuple(notes),
        checker=checker,
    )


def check_pose_from_pdbqt(
    pdbqt_path: str | Path,
    *,
    reference_smiles: str | None = None,
    receptor_path: str | Path | None = None,
    receptor_atoms: Sequence[ReceptorAtom] | None = None,
    box_center: Sequence[float] | None = None,
    box_size: Sequence[float] | None = None,
    model_index: int = 0,
    metal_aware: bool = True,
    compute_strain: bool = True,
) -> PoseValidity:
    """Check one pose model of a docked PDBQT file — the pipeline entry point.

    A flexible side-chain pose is split here: the ligand is checked as the
    ligand, and the side-chains Vina moved are merged into the receptor for
    the clash check, replacing their input rotamer (see
    :func:`merge_flexible_side_chains`).  With no receptor to merge them into
    there is no clash check to improve, so they are left out rather than
    standing in for a receptor — two side-chains alone would answer "no clash
    with the receptor" after looking at almost none of it.
    """
    mol, reason = pose_mol_from_pdbqt(
        pdbqt_path, reference_smiles, model_index=model_index
    )
    if mol is None:
        # "We could not read this pose" and "we had nothing to read it against"
        # are different claims. Only the first is a failure; the second leaves
        # every check unrun, which surfaces as a blank verdict rather than a
        # red one, because marking an unverifiable pose invalid would be as
        # dishonest as marking it valid.
        unchecked = reason == _NO_REFERENCE_SMILES
        return PoseValidity(
            checks={name: None for name in CHECK_NAMES} if unchecked else {"pose_parsed": False},
            notes=(reason,),
            checker="none",
        )
    if receptor_atoms is None and receptor_path:
        receptor_atoms = load_receptor_atoms(receptor_path)
    flex_note: str | None = None
    if receptor_atoms:
        # Only when there is something to merge: annotate_screening_frame
        # loads the receptor once and reuses the list for thousands of rows,
        # and a rigid run must not pay a copy of tens of thousands of atoms
        # per row for a feature it is not using.
        moved = flexible_residue_atoms(pdbqt_path, model_index=model_index)
        if moved:
            receptor_atoms, flex_note = merge_flexible_side_chains(receptor_atoms, moved)
    result = check_pose(
        mol,
        reference_smiles=reference_smiles,
        receptor_atoms=receptor_atoms,
        box_center=box_center,
        box_size=box_size,
        metal_aware=metal_aware,
        compute_strain=compute_strain,
    )
    if flex_note:
        result = replace(result, notes=result.notes + (flex_note,))
    return result


# ---------------------------------------------------------------------------
# Frame-level annotation, called from the orchestrator.
# ---------------------------------------------------------------------------


def annotate_screening_frame(
    df: Any,
    *,
    smiles_by_ligand: Mapping[str, str] | None = None,
    box_center: Sequence[float] | None = None,
    box_size: Sequence[float] | None = None,
    receptor_path: str | Path | None = None,
    metal_aware: bool = True,
    max_rows: int | None = None,
) -> Any:
    """Add the pose-validity columns to a screening frame, in place.

    One pose per row: the top-ranked model, which is the one every surface
    renders and the one the row's score belongs to.

    The receptor is loaded once per call rather than once per row — a
    receptor file is tens of thousands of atoms and a screening frame is
    thousands of rows.

    Never raises: a row whose check blows up gets a blank verdict and a logged
    warning, because a plausibility check must not be able to fail a run that
    has already produced its results.
    """
    if df is None or getattr(df, "empty", True):
        return df
    columns = list(getattr(df, "columns", []))
    if "docked_pdbqt" not in columns:
        return df

    cached_atoms: dict[str, list[ReceptorAtom]] = {}

    def _atoms_for(path: str) -> list[ReceptorAtom]:
        if path not in cached_atoms:
            cached_atoms[path] = load_receptor_atoms(path)
        return cached_atoms[path]

    encoded: list[str | None] = []
    strains: list[float | None] = []
    checked = 0
    for record in df.to_dict("records"):
        if max_rows is not None and checked >= max_rows:
            encoded.append(None)
            strains.append(None)
            continue
        docked = str(record.get("docked_pdbqt") or "").strip()
        if not docked or not Path(docked).is_file():
            encoded.append(None)
            strains.append(None)
            continue
        ligand = str(record.get("ligand_name") or "")
        smiles = None
        if smiles_by_ligand:
            smiles = smiles_by_ligand.get(ligand)
        if not smiles:
            smiles = record.get("SMILES") or record.get("smiles")
        receptor = str(record.get("receptor_pdb") or receptor_path or "").strip()
        try:
            result = check_pose_from_pdbqt(
                docked,
                reference_smiles=str(smiles) if smiles else None,
                receptor_atoms=_atoms_for(receptor) if receptor else None,
                box_center=box_center,
                box_size=box_size,
                metal_aware=metal_aware,
            )
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Pose validity failed for %s: %s", ligand or docked, exc)
            encoded.append(None)
            strains.append(None)
            continue
        checked += 1
        encoded.append(encode_checks(result.checks) or None)
        strains.append(result.strain_kcal_mol)

    df[POSE_VALIDITY_CHECKS_COLUMN] = encoded
    df[POSE_STRAIN_COLUMN] = strains
    return df


# ---------------------------------------------------------------------------
# Run-level summary, for the Results overview and the PDF.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PoseValiditySummary:
    """Run-level counts of how many rendered poses are physically plausible."""

    checked: int = 0
    failing: int = 0
    unchecked: int = 0

    @property
    def passing(self) -> int:
        return max(0, self.checked - self.failing)

    @property
    def has_failures(self) -> bool:
        return self.failing > 0

    def as_dict(self) -> dict[str, int]:
        return {
            "checked": self.checked,
            "failing": self.failing,
            "passing": self.passing,
            "unchecked": self.unchecked,
        }

    def sentence(self) -> str | None:
        """One line for the Results overview and the PDF, or ``None``.

        ``None`` only when nothing was checked at all; a clean run still gets
        a sentence, because "we checked and they are fine" is information a
        chemist wants before putting a figure in a slide deck.
        """
        if self.checked == 0:
            return None
        if self.failing == 0:
            return (
                f"All {self.checked} top poses pass the physical-validity checks "
                "(geometry, steric clash, stereochemistry, search-box containment)."
            )
        return (
            f"{self.failing} of {self.checked} top poses fail physical validity. "
            "Failing poses are marked, not removed — check them before using any of "
            "them as a binding mode."
        )


def summarize_frame(df: Any) -> PoseValiditySummary:
    """Count passing, failing and unchecked poses in an export/screening frame."""
    if df is None or getattr(df, "empty", True):
        return PoseValiditySummary()
    columns = list(getattr(df, "columns", []))
    if POSE_VALIDITY_CHECKS_COLUMN not in columns:
        return PoseValiditySummary(unchecked=int(len(df)))
    checked = failing = unchecked = 0
    for value in df[POSE_VALIDITY_CHECKS_COLUMN].tolist():
        checks = decode_checks(value)
        if not checks:
            unchecked += 1
            continue
        verdict = PoseValidity(checks=checks).valid
        if verdict is None:
            unchecked += 1
            continue
        checked += 1
        if verdict is False:
            failing += 1
    return PoseValiditySummary(checked=checked, failing=failing, unchecked=unchecked)


#: The glyph appended to a flagged ligand's label on a figure.
POSE_INVALID_FIGURE_GLYPH = "*"


def figure_caption_line(
    flagged: Mapping[str, Sequence[str]], *, glyph: str = POSE_INVALID_FIGURE_GLYPH
) -> str | None:
    """Caption text naming the compounds on a figure whose pose failed validity.

    ``None`` when nothing on the figure is flagged, so a clean figure gets no
    extra caption clutter.  A flagged figure names the compounds and the checks
    they failed: a bare asterisk with no legend is how a caveat gets lost
    between the figure and the slide it is pasted into.
    """
    if not flagged:
        return None
    parts = [
        # The lead-in says these compounds failed; without a verdict word
        # here too, the parenthesis reads as what the pose satisfies.
        f"{name}{glyph} (failed: {'; '.join(failure_labels(failures))})"
        for name, failures in sorted(flagged.items())
    ]
    return (
        f"{POSE_INVALID_MARKER} — {glyph} marks compounds whose top-ranked pose failed a "
        f"physical-validity check: {', '.join(parts)}. {POSE_INVALID_EXPLANATION}"
    )


def failures_by_ligand(
    df: Any, *, ligand_column: str = "ligand_name"
) -> dict[str, tuple[str, ...]]:
    """Map ligand name -> failed check names, for the rows that failed.

    Only actual failures are returned.  A pose that passed, and a pose that was
    never checked, both contribute nothing: a marker means "this failed", and
    :func:`summarize_frame` is what reports how much went unchecked.
    """
    if df is None or getattr(df, "empty", True):
        return {}
    columns = list(getattr(df, "columns", []))
    if POSE_VALIDITY_CHECKS_COLUMN not in columns or ligand_column not in columns:
        return {}
    flagged: dict[str, tuple[str, ...]] = {}
    for record in df.to_dict("records"):
        checks = decode_checks(record.get(POSE_VALIDITY_CHECKS_COLUMN))
        if not checks:
            continue
        result = PoseValidity(checks=checks)
        if result.valid is False:
            flagged[str(record.get(ligand_column))] = result.failures
    return flagged


def pose_marker_lines(failures: Iterable[str], *, prefix: str = "") -> list[str]:
    """The marker block every rendering surface prints for a failing pose.

    One function so the 3D viewer, the figure caption, the ChimeraX script and
    the PDF cannot drift apart, and so a test can assert the same marker text
    in each of them.
    """
    labels = failure_labels(failures)
    lines = [f"{prefix}{POSE_INVALID_MARKER}"]
    if labels:
        lines.append(f"{prefix}Failed checks: {', '.join(labels)}.")
    lines.append(f"{prefix}{POSE_INVALID_EXPLANATION}")
    return lines

"""Derived export columns — the extension point for computed ranking metrics.

Why this module exists
----------------------
An AutoDock Vina score scales with heavy-atom count: add atoms, pick up more
favourable contacts, score more negatively.  A hit list sorted on
``Docking_Score_kcal_mol`` alone is therefore, to a first approximation, a hit
list sorted by molecular weight — the oldest known failure mode in
structure-based triage.  Size-normalised metrics (ligand efficiency and
friends) are the standard correction, and this module computes them.

Every metric here is derived from a **docking score**, which is a ranking
proxy and not a measured free energy.  A ligand efficiency computed from one
is a size-normalised *score*, not an assay-derived ligand efficiency.  That is
why each column name carries a ``Score_Derived_`` prefix and each registry
entry carries a ``caption`` that every export surface is required to print —
the same precedent ``Heuristic_Binder_Band`` set for the Strong/Medium/Weak
band.

The registry
------------
``DERIVED_COLUMNS`` is the single source of truth.  Adding an entry to it is
all that is needed to make a column appear in:

* the export row assembly and ``EXPORT_COLUMNS``
  (``docking_pro.export.report_export``),
* the CSV export (values **and** caption comment lines),
* the Excel export (values, plus the "Derived Columns" sheet),
* the PDF report (the derived-metrics table and the caption block),
* the API results payload (``/stations/{id}/results/export`` serialises
  whatever columns the frame carries), and
* the React results table (labels and captions mirrored in
  ``web/src/derivedColumns.ts``, which ``tests/test_derived_columns.py``
  asserts stays in sync).

Which of those surfaces a column reaches is **declared on the entry itself**,
in :class:`ColumnSurfaces`, and nowhere else.  Before that declaration existed,
a column's existence lived here and the surfaces it was supposed to reach lived
in three further hand-maintained lists (``EXPORT_COLUMNS``, the PDF's own
derived-table tuple, the limitations bullets), which could and did drift apart
in silence: four scaffold columns printed a caption in the PDF and never a
value, and five consensus columns were promised by six documents and reached
no surface at all.  ``tests/test_column_surface_conformance.py`` now walks
every declaration against every surface and fails in both directions.  A column
may declare that it reaches *no* customer surface — see
:data:`DECLARED_ONLY_COLUMNS` — but it must say why.

Two insertion anchors are marked in the registry list below so that parallel
workstreams do not collide:

* ``DERIVED_COLUMN_ANCHOR_POSE_VALIDITY`` — insert pose-validity columns there
  (directly after the ligand-efficiency entry).
* ``DERIVED_COLUMN_ANCHOR_SCAFFOLD_DIVERSITY`` — append scaffold-diversity
  columns there (at the end of the tuple).

Compute contract
----------------
``compute`` receives the export record as a mapping and returns the cell value
(or ``None`` when the metric is undefined for that row — never a sentinel
number, never a division by zero).  ``apply_derived_columns`` fills the record
in registry order, so an entry may read a value an earlier entry wrote; that
is how the efficiency metrics reuse ``Heavy_Atom_Count`` instead of parsing
the SMILES again.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, MutableMapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

from docking_pro.chemistry.diversity import (
    CLUSTER_ID_COLUMN,
    CLUSTER_SIZE_COLUMN,
    DEFAULT_TANIMOTO_CUTOFF,
    MORGAN_BITS,
    MORGAN_RADIUS,
    SCAFFOLD_COLUMN,
    TANIMOTO_DECIMALS,
    TANIMOTO_REFERENCE_COLUMN,
)
from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

SortDirection = Literal["higher_is_better", "lower_is_better", "none"]

#: Scoring engines whose primary score is *always* an AutoDock-style kcal/mol
#: docking score, i.e. the ones for which "-score / heavy atoms" has units of
#: kcal/mol per heavy atom whatever else is on the row.
#:
#: Vinardo re-weights Vina's terms and scores systematically less negative on
#: the same complex, so its efficiency numbers are computable but are **not**
#: comparable with Vina's.  ``Efficiency_Basis`` records which score each row's
#: metrics came from precisely so that comparison is never silent.
#:
#: GNINA is deliberately not in this set — but it is not excluded by name
#: either; see :func:`row_has_kcal_score`.  A GNINA run ranks on the CNN
#: affinity only when it has one: ``cnn_scoring: none`` ("Vina only — classic
#: scoring, no AI" in the UI) and any tier without ``Feature.GNINA`` both leave
#: ``Docking_Score_kcal_mol`` holding the Vina affinity GNINA still reports.
#: Such a row carries a genuine kcal/mol score and gets efficiency metrics; a
#: row actually ranked on the CNN affinity (a predicted pK, not an energy) does
#: not.  Any other engine fails closed, the stance ``_binder_band`` takes.
KCAL_SCORE_ENGINES: frozenset[str] = frozenset({"", "vina", "vinardo"})

#: The one engine whose score column holds either a kcal/mol Vina affinity or a
#: CNN affinity, decided per row rather than per run.
GNINA_ENGINE = "gnina"

#: kcal/mol per log unit of affinity: RT·ln(10) at 298.15 K
#: (1.98720425e-3 kcal/mol/K × 298.15 K × ln 10).  Used only to turn a docking
#: score into the *score-implied* pKd that BEI conventionally takes from a
#: measured pIC50/pKd.
KCAL_PER_LOG_UNIT = 1.3642

LIGAND_EFFICIENCY_COLUMN = "Score_Derived_LE_kcal_per_HA"
LIPE_COLUMN = "Score_Derived_LipE"
BEI_COLUMN = "Score_Derived_BEI"
HEAVY_ATOM_COLUMN = "Heavy_Atom_Count"
EFFICIENCY_BASIS_COLUMN = "Efficiency_Basis"

SCORE_COLUMN = "Docking_Score_kcal_mol"
ENGINE_COLUMN = "Scoring_Engine"
#: GNINA's CNN affinity, as ``report_export`` also writes it into
#: ``Docking_Score_kcal_mol`` when that is what the run ranks on.  Comparing the
#: two is how a row says which of the two scores it is carrying.
#:
#: FIXED: this was ``CNN_Affinity_kcal_mol``, which named a predicted pK as
#: kcal/mol — the same contradiction #108 fixed in the Streamlit header, except
#: this one was in the **exported schema**, as was ``GNINA_Ranking_Score_pK``
#: beside it in ``EXPORT_COLUMNS``.  The error was in the sign as well as the
#: unit: a pK is larger-is-better and kcal/mol is more-negative-is-better, so a
#: reader who trusted the header sorted the CSV backwards and read the bottom of
#: their hit list as the top.  Renamed with **no compatibility alias**: an alias
#: leaves the false name readable and labs keep using it, while a rename breaks
#: an analysis script loudly, today, in front of someone who can fix it.
#:
#: The old comment here estimated the rename at "eleven sites"; the figure was
#: never derived.  It is 12 code lines in 5 files and 24 lines in 6 test files,
#: counted with no pathspec.  Recorded because the figure was load-bearing for
#: the decision to defer.
CNN_AFFINITY_COLUMN = "CNN_Affinity_pK"

# Pose-validity column names and the strain caption live in the pipeline
# module that produces them, so there is one spelling of each. Imported at
# module scope because they are needed to build the registry; the heavier
# RDKit-backed helpers are imported inside the compute functions, as the
# efficiency metrics do.
from docking_pro.pipeline.pose_validity import (  # noqa: E402
    POSE_STRAIN_CAPTION,
    POSE_STRAIN_COLUMN,
    POSE_VALID_COLUMN,
    POSE_VALIDITY_CHECKS_COLUMN,
    POSE_VALIDITY_FAILURES_COLUMN,
)

# Consensus column names, imported rather than respelled: the surface
# declarations below state, in this one place, that they reach no customer
# surface. See docs/decisions/DERIVED_COLUMN_SURFACES.md.
from docking_pro.pipeline.consensus import (  # noqa: E402
    CONSENSUS_ENGINES_COLUMN,
    CONSENSUS_METHOD_COLUMN,
    CONSENSUS_RANK_COLUMN,
    CONSENSUS_SCORE_COLUMN,
    RANK_DISAGREEMENT_COLUMN,
)

#: Where a column's *value* is printed in the PDF report, or ``"none"``.
#:
#: Each name is a table the PDF builds **from these declarations** rather than
#: from a hand-kept list — ``pdf_export`` asks
#: :func:`columns_on_pdf` for the table's body.  ``"none"`` is a deliberate
#: absence and must come with a ``withheld`` reason: the defect this whole
#: mechanism exists for (D3) was four columns that printed a caption in the PDF
#: and never a value, which no list-vs-list check could see.
PdfPlacement = Literal[
    "metrics_table",
    "pose_validity_table",
    "diversity_table",
    "none",
]

#: The boolean surface fields of :class:`ColumnSurfaces`, in audit order.
#: ``pdf`` is not here: it is a placement, not a boolean, and is checked
#: separately (a caption is not a value).
SURFACE_NAMES: tuple[str, ...] = (
    "derived_registry",
    "export_columns",
    "csv",
    "excel",
    "api_payload",
    "react_table",
)


@dataclass(frozen=True)
class ColumnSurfaces:
    """Which surfaces a column must reach, declared once beside the column.

    The point of this type is that a column's *existence* and the set of
    surfaces it is supposed to reach stop being two hand-maintained lists that
    can drift apart in silence.  ``tests/test_column_surface_conformance.py``
    walks every declaration against every surface and fails in both
    directions: a declared column missing from a surface it claims, and a
    column present on a surface it never claimed.

    Every surface is stated explicitly — ``False`` is a declaration, not an
    omission — and any ``False`` (or ``pdf="none"``) requires ``withheld`` to
    say why, so "not on this surface" is visible and argued rather than
    forgotten.

    Attributes:
        derived_registry: In :data:`DERIVED_COLUMNS`, so
            ``apply_derived_columns`` computes it and ``derived_column_names``
            splices it into ``EXPORT_COLUMNS``.
        export_columns: Named in ``report_export.EXPORT_COLUMNS``. Everything
            downstream of the export frame (CSV, Excel, the API payload)
            follows from this, because ``build_export_dataframe`` materialises
            every export column — blank when the run produced no value.
        csv: Reaches the customer CSV export.
        excel: Reaches the customer Excel workbook.
        api_payload: Reaches the ``/results/export`` records.
        react_table: Has an entry in ``web/src/derivedColumns.ts``, which is
            what gives the React hit table its label and caption.
        pdf: Which PDF table prints the value; ``"none"`` for no value.
        withheld: Why the ``False``/``"none"`` entries above are deliberate.
            Required when any surface is off, and printed by the conformance
            test, so a retraction is readable at the declaration.
    """

    derived_registry: bool
    export_columns: bool
    csv: bool
    excel: bool
    api_payload: bool
    react_table: bool
    pdf: PdfPlacement
    withheld: str = ""

    def __post_init__(self) -> None:
        if self.withheld:
            return
        missing = [name for name in SURFACE_NAMES if not getattr(self, name)]
        if self.pdf == "none":
            missing.append("pdf")
        if missing:
            raise ValueError(
                "a column that does not reach "
                + ", ".join(missing)
                + " must say why in ColumnSurfaces.withheld"
            )

    @property
    def pdf_value(self) -> bool:
        """True when the PDF prints this column's value, not merely its caption."""
        return self.pdf != "none"

    def reaches(self, surface: str) -> bool:
        """Whether this column declares *surface*; ``"pdf"`` means a value."""
        if surface == "pdf":
            return self.pdf_value
        return bool(getattr(self, surface))


def _exported_everywhere(pdf: PdfPlacement) -> ColumnSurfaces:
    """The ordinary case: a registry column that reaches every surface."""
    return ColumnSurfaces(
        derived_registry=True,
        export_columns=True,
        csv=True,
        excel=True,
        api_payload=True,
        react_table=True,
        pdf=pdf,
    )


def _no_customer_surface(withheld: str) -> ColumnSurfaces:
    """A column that is computed and reachable in Python, and exported nowhere.

    Declared rather than omitted on purpose.  A column absent from the registry
    is indistinguishable from a column nobody got round to wiring up; a column
    declared with every surface off, and a reason, is a decision on the record.
    """
    return ColumnSurfaces(
        derived_registry=False,
        export_columns=False,
        csv=False,
        excel=False,
        api_payload=False,
        react_table=False,
        pdf="none",
        withheld=withheld,
    )


def _produced_by_the_pipeline(record: Mapping[str, Any]) -> Any:
    """``compute`` for a declaration whose values the pipeline writes.

    Raises rather than returning ``None``: these declarations exist to state
    surfaces, and nothing should ever ask them for a value.  They are not in
    :data:`DERIVED_COLUMNS`, so ``apply_derived_columns`` never reaches them —
    a conformance test asserts exactly that.
    """
    raise RuntimeError(
        "this column is written by the pipeline, not computed here; its registry "
        "entry declares surfaces only"
    )


@dataclass(frozen=True)
class DerivedColumn:
    """One computed export column, declared once and wired everywhere.

    Attributes:
        name: Export column name (CSV/Excel header, API payload key).
        label: Human-readable display label for the UI and PDF.
        short_label: Narrow-column label for the PDF table header.
        units: Units of the value, or ``""`` for a dimensionless/text column.
        sort: Which direction counts as better, for sortable table headers.
        caption: The honest caption this column must carry on every surface.
            Printed in CSV comment lines, the Excel "Derived Columns" sheet,
            the PDF caption block, and as the React column tooltip.
        compute: ``record -> value``; returns ``None`` when undefined.
        surfaces: Which export surfaces this column must reach — the single
            source of truth for that, checked by
            ``tests/test_column_surface_conformance.py``.
        numeric: False for text columns (they are never sorted numerically).
        decimals: Rounding applied to numeric results, so exports are readable
            and tests are exact.
        pdf_width: Column width in mm for the PDF table named by
            ``surfaces.pdf``. The PDF builds its tables from these, so a new
            registry entry needs no edit in ``pdf_export``.
    """

    name: str
    label: str
    short_label: str
    units: str
    sort: SortDirection
    caption: str
    compute: Callable[[Mapping[str, Any]], Any]
    surfaces: ColumnSurfaces
    numeric: bool = True
    decimals: int = 3
    pdf_width: float = 20.0


def _number(value: Any) -> float | None:
    """Coerce a cell to a finite float, or ``None``.

    Absorbs every "missing" shape an export row can carry: ``None``, the empty
    string, pandas ``NaN``/``NaT``, and numeric strings read back from CSV.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            value = float(text)
        except ValueError:
            return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


@lru_cache(maxsize=4096)
def _heavy_atoms_from_smiles(smiles: str) -> int | None:
    """Heavy (non-hydrogen) atom count for a SMILES string, or ``None``.

    Cached because a screening export calls it once per row and libraries
    repeat scaffolds heavily.  Never raises: an unparseable SMILES yields
    ``None`` and the dependent metrics stay blank rather than wrong.
    """
    from rdkit import Chem

    try:
        mol = Chem.MolFromSmiles(smiles)
    except Exception:  # pragma: no cover - RDKit guards its own parse
        return None
    if mol is None:
        return None
    return int(mol.GetNumHeavyAtoms())


def heavy_atom_count(smiles: Any) -> int | None:
    """Public heavy-atom count helper (``None`` for missing/unparseable input)."""
    if smiles is None:
        return None
    text = str(smiles).strip()
    if not text or text.lower() == "nan":
        return None
    return _heavy_atoms_from_smiles(text)


def _engine(record: Mapping[str, Any]) -> str:
    value = record.get(ENGINE_COLUMN)
    if value is None:
        return ""
    text = str(value).strip().lower()
    return "" if text == "nan" else text


def is_kcal_score_engine(engine: Any) -> bool:
    """True when *engine* reports an AutoDock-style kcal/mol docking score."""
    text = "" if engine is None else str(engine).strip().lower()
    if text == "nan":
        text = ""
    return text in KCAL_SCORE_ENGINES


def ranks_on_cnn_affinity(record: Mapping[str, Any]) -> bool:
    """True when this row's ``Docking_Score_kcal_mol`` holds a CNN affinity.

    This is the same test ``_export_rank_key`` in ``report_export`` uses to
    decide which rows sort higher-is-better: the engine is GNINA *and* the score
    column holds the CNN affinity the row also reports.  One rule in both places
    means the rows ranked as a predicted pK are exactly the rows no efficiency
    is computed from.
    """
    if _engine(record) != GNINA_ENGINE:
        return False
    score = _number(record.get(SCORE_COLUMN))
    cnn = _number(record.get(CNN_AFFINITY_COLUMN))
    if score is None or cnn is None:
        return False
    return score == cnn


def row_has_kcal_score(record: Mapping[str, Any]) -> bool:
    """True when the docking score on *this row* is in kcal/mol.

    Engine-level for every engine but GNINA, row-level for GNINA, and
    fail-closed for anything unrecognised — see :data:`KCAL_SCORE_ENGINES`.
    """
    engine = _engine(record)
    if is_kcal_score_engine(engine):
        return True
    if engine != GNINA_ENGINE:
        return False
    return not ranks_on_cnn_affinity(record)


def kcal_score(record: Mapping[str, Any]) -> float | None:
    """The row's docking score, but only when it is a kcal/mol score.

    Returns ``None`` whenever :func:`row_has_kcal_score` is False, so that no
    efficiency metric is ever computed from a score that is not in kcal/mol.
    """
    if not row_has_kcal_score(record):
        return None
    return _number(record.get(SCORE_COLUMN))


#: What this column says about the descriptor molecule when the row does not
#: record one — an ``admet_profile.csv`` written before ``Descriptor_Basis``
#: existed. Silence would read as "the obvious molecule", and for two years it
#: was not: every descriptor described the pH-7.4 species.
_UNRECORDED_DESCRIPTOR_MOLECULE = (
    "the molecule MW/LogP were computed on is not recorded for this row"
)


def _descriptor_molecule_note(record: Mapping[str, Any]) -> str:
    """How this row's MW/LogP name the molecule they describe.

    ``Descriptor_Basis`` is written per row by ``compute_admet_profile``. The
    constants are imported here rather than matched as literals so the two
    cannot drift apart; the import is deferred because
    ``docking_pro.export.__init__`` imports ``report_export``, which imports
    ``pipeline.analysis`` (same pattern as ``_pose_checks`` below).
    """
    from docking_pro.pipeline.analysis import (
        DESCRIPTOR_BASIS_PARENT,
        DESCRIPTOR_BASIS_PREPARED,
    )

    # Not ``str(... or "")``: the orchestrator concatenates a cached
    # ``admet_profile.csv`` with freshly computed rows, so a row from before
    # this key existed carries pandas NaN here, and ``str(nan)`` is the truthy
    # string "nan" -- which would have printed "MW/LogP describe nan".
    raw = record.get("Descriptor_Basis")
    basis = "" if _number(raw) is not None or raw is None else str(raw).strip()
    if basis.lower() in {"", "nan", "none", "<na>", "nat"}:
        basis = ""
    if basis == DESCRIPTOR_BASIS_PARENT:
        return (
            "MW/LogP describe the parent compound as supplied, not the pH-7.4 "
            "species that was docked"
        )
    if basis == DESCRIPTOR_BASIS_PREPARED:
        return (
            "MW/LogP describe the prepared species as docked, because no parent "
            "SMILES was recorded for this run"
        )
    if basis:
        return f"MW/LogP describe {basis}"
    return _UNRECORDED_DESCRIPTOR_MOLECULE


def _efficiency_basis(record: Mapping[str, Any]) -> str:
    """Text naming the score — and the descriptors — this row's metrics used.

    Carried per row rather than once in a header, because a row outlives its
    export: a chemist filters the CSV down to fifty compounds and pastes them
    into someone else's spreadsheet, and the basis has to travel with them.

    "The descriptors" was a promise this column did not keep: it named the
    score's engine and said nothing about which molecule MW and LogP came from,
    while the pipeline computed both on the protonated form. It names the
    molecule now, on every row that carries either descriptor.
    """
    engine = _engine(record)
    if not row_has_kcal_score(record):
        if engine == GNINA_ENGINE:
            return (
                "n/a — this row is ranked on GNINA's CNN affinity, a predicted pK "
                "and not a kcal/mol docking score; efficiency metrics are not "
                "defined for it"
            )
        return (
            f"n/a — '{engine or 'unknown'}' is not a recognised kcal/mol scoring "
            "engine; efficiency metrics are not defined for this row"
        )
    if _number(record.get(SCORE_COLUMN)) is None:
        return "n/a — no docking score on this row"
    if engine == GNINA_ENGINE:
        basis = "Vina score (kcal/mol) from a GNINA run with CNN scoring off"
    else:
        name = {"": "Vina", "vina": "Vina", "vinardo": "Vinardo"}.get(engine, engine)
        basis = f"{name} score (kcal/mol)"
    basis += " — compare efficiency values only within one engine"
    # Say which inputs were missing, so a blank cell is never ambiguous between
    # "not defined for this engine", "the tier does not export that descriptor"
    # and "that SMILES would not parse".
    unavailable = [
        (column, blanked)
        for column, blanked in (
            (HEAVY_ATOM_COLUMN, "LE"),
            ("MW", "BEI"),
            ("LogP", "LipE"),
        )
        if _number(record.get(column)) is None
    ]
    if unavailable:
        names = " or ".join(column for column, _ in unavailable)
        blanks = "/".join(blanked for _, blanked in unavailable)
        basis += f" · no {names} on this row, so {blanks} is blank"
    # Only where a descriptor is actually on the row: a row with neither MW nor
    # LogP has already said so above, and naming a molecule for numbers that are
    # not there would be noise.
    if _number(record.get("MW")) is not None or _number(record.get("LogP")) is not None:
        basis += f" · {_descriptor_molecule_note(record)}"
    return basis


def _compute_heavy_atoms(record: Mapping[str, Any]) -> int | None:
    return heavy_atom_count(record.get("SMILES"))


def _pose_checks(record: Mapping[str, Any]) -> dict[str, bool | None]:
    """Decode the pipeline's encoded check map off the row."""
    from docking_pro.pipeline.pose_validity import decode_checks

    return decode_checks(record.get(POSE_VALIDITY_CHECKS_COLUMN))


def _compute_pose_valid(record: Mapping[str, Any]) -> bool | None:
    """``False`` when a check failed, ``True`` when the checks that ran passed.

    ``None`` — a blank cell — when the pose was not checked.  An unchecked
    pose must not read as a valid one, which is why there is no sentinel here
    and no default of ``True``.
    """
    from docking_pro.pipeline.pose_validity import PoseValidity

    checks = _pose_checks(record)
    if not checks:
        return None
    return PoseValidity(checks=checks).valid


def _compute_pose_validity_failures(record: Mapping[str, Any]) -> str | None:
    """The failed checks' human labels, with the skipped ones named too.

    Skips are listed rather than dropped: "we checked and it passed" and "we
    could not check" are different statements, and the row is where a reader
    finds out which one they are looking at.
    """
    from docking_pro.pipeline.pose_validity import CHECK_LABELS, PoseValidity

    checks = _pose_checks(record)
    if not checks:
        return None
    result = PoseValidity(checks=checks)
    # Each entry says which it is. A bare label beside a "not checked: "
    # entry left the reader supplying the polarity of one and being handed
    # the other's, inside one column; the header comments carry the
    # polarity for the FILE, and a cell is read without them.
    parts = [f"failed: {CHECK_LABELS.get(name, name)}" for name in result.failures]
    parts += [f"not checked: {CHECK_LABELS.get(name, name)}" for name in result.skipped]
    return "; ".join(parts) if parts else ""


def _compute_pose_strain(record: Mapping[str, Any]) -> float | None:
    """Pass the pipeline's strain value through, coerced and rounded.

    Nothing is recomputed: the strain needs the pose geometry, which the export
    row does not carry.  The column exists in the registry so that the
    heuristic caption travels with the number to every surface.
    """
    return _number(record.get(POSE_STRAIN_COLUMN))


def _compute_ligand_efficiency(record: Mapping[str, Any]) -> float | None:
    """LE = -(docking score) / heavy-atom count.

    ``None`` when the score is missing, the engine is not a kcal/mol engine, or
    the heavy-atom count is missing or non-positive — so the division can never
    be by zero.  A one-heavy-atom ligand is left in rather than special-cased:
    the arithmetic is well defined and suppressing it would hide the row.
    """
    score = kcal_score(record)
    if score is None:
        return None
    heavy = record.get(HEAVY_ATOM_COLUMN)
    heavy_atoms = _number(heavy)
    if heavy_atoms is None or heavy_atoms < 1:
        return None
    return -score / heavy_atoms


def _compute_lipe(record: Mapping[str, Any]) -> float | None:
    """LipE (LLE) = -(docking score) - cLogP.  ``None`` when either is missing."""
    score = kcal_score(record)
    if score is None:
        return None
    logp = _number(record.get("LogP"))
    if logp is None:
        return None
    return -score - logp


def _compute_bei(record: Mapping[str, Any]) -> float | None:
    """Score-derived BEI = 1000 x pKd_proxy / MW, pKd_proxy = -(score)/1.3642.

    Conventional BEI divides a *measured* pIC50/pKd by molecular weight.  This
    app has no measured activity, so the pKd is read off the docking score
    through dG = -1.3642 x pKd at 298.15 K.  That substitution is the whole
    caveat, and the column's caption states it — the alternative considered was
    omitting BEI entirely rather than printing a number that reads as measured.
    """
    score = kcal_score(record)
    if score is None:
        return None
    mw = _number(record.get("MW"))
    if mw is None or mw <= 0:
        return None
    pkd_proxy = -score / KCAL_PER_LOG_UNIT
    return 1000.0 * pkd_proxy / mw


def _compute_murcko_scaffold(record: Mapping[str, Any]) -> str | None:
    """The row's Bemis-Murcko scaffold, from its SMILES.

    Per-row, so a single record exported on its own still carries a scaffold.
    ``annotate_frame`` overwrites it for a whole hit list with the *parent*
    compound's scaffold where the station library knows the parent, which is
    the convention the pre-dock filters already use for enumerants.
    """
    from docking_pro.chemistry.scaffolds import scaffold_smiles

    return scaffold_smiles(record.get("SMILES"))


def _carry_whole_list_value(column: str) -> Callable[[Mapping[str, Any]], Any]:
    """A compute for a column that only a whole hit list can define.

    A cluster ID, the size of that cluster and the similarity to a target's
    reference ligand are not row-local: the first two are a property of the set
    being exported, and the third needs the run's receptor configuration. They
    are filled by ``docking_pro.chemistry.diversity.annotate_frame`` once the
    frame exists. The compute returned here passes an already-filled value
    through, so ``apply_derived_columns`` stays idempotent and can be re-run
    over an annotated record without blanking it, and yields ``None`` — the
    registry's "undefined for this row" — when the row was never part of a
    list.
    """

    def compute(record: Mapping[str, Any]) -> Any:
        return record.get(column)

    return compute


# ---------------------------------------------------------------------------
# The registry.
#
# Adding an entry here is the whole of adding a derived column: CSV, Excel,
# PDF, the API payload and the React table all read this tuple (the React
# labels/captions are mirrored in web/src/derivedColumns.ts, which
# tests/test_derived_columns.py keeps honest).
#
# SILE (pKd / HA^0.3) was considered and deliberately left out.  Its 0.3
# exponent is fitted to *measured* affinities; applying it to a score-implied
# pKd compounds one approximation with another for no ranking information that
# LE does not already carry.  A fourth near-duplicate column would pad the
# table, not improve the hit list.
# ---------------------------------------------------------------------------
DERIVED_COLUMNS: tuple[DerivedColumn, ...] = (
    DerivedColumn(
        name=HEAVY_ATOM_COLUMN,
        surfaces=_exported_everywhere("metrics_table"),
        pdf_width=10,
        label="Heavy atoms",
        short_label="HA",
        units="atoms",
        sort="none",
        caption=(
            "Heavy_Atom_Count is the number of non-hydrogen atoms in the exported "
            "SMILES. It is the denominator of ligand efficiency and the variable raw "
            "docking scores scale with — a hit list sorted on score alone is largely "
            "sorted on this column."
        ),
        compute=_compute_heavy_atoms,
        decimals=0,
    ),
    DerivedColumn(
        name=LIGAND_EFFICIENCY_COLUMN,
        surfaces=_exported_everywhere("metrics_table"),
        pdf_width=20,
        label="Ligand efficiency (score-derived)",
        short_label="LE (score)",
        units="kcal/mol per heavy atom",
        sort="higher_is_better",
        caption=(
            "Score_Derived_LE_kcal_per_HA = -(docking score) / Heavy_Atom_Count. This is "
            "a size-normalised DOCKING SCORE, not a measured ligand efficiency: a Vina or "
            "Vinardo score is a ranking proxy, not an experimental binding free energy, so "
            "this number is not assay-derived and must not be compared with published LE "
            "values from measured affinities. Comparable only within one scoring engine "
            "(see Efficiency_Basis)."
        ),
        compute=_compute_ligand_efficiency,
        decimals=3,
    ),
    # ---- DERIVED_COLUMN_ANCHOR_POSE_VALIDITY ----------------------------------
    # Pose-validity derived columns (workstream Q5) are inserted HERE, directly
    # after the ligand-efficiency entry and before the LipE entry. Keep this
    # comment in place; it is the agreed insertion point so that Q5 and Q6 never
    # edit the same lines.
    #
    # These three read the encoded check map the pipeline wrote into
    # Pose_Validity_Checks (docking_pro.pipeline.pose_validity), rather than
    # recomputing anything: the checks need the pose file and the receptor,
    # which a frame row does not carry. Deriving the verdict here instead of
    # storing it keeps one definition of "valid" — the pipeline records what was
    # checked, this module decides what that means.
    # ---------------------------------------------------------------------------
    DerivedColumn(
        name=POSE_VALID_COLUMN,
        surfaces=_exported_everywhere("pose_validity_table"),
        pdf_width=18,
        label="Pose physically valid",
        short_label="Pose OK",
        units="",
        sort="none",
        caption=(
            "Pose_Valid is False when the top-ranked pose failed a physical-validity check "
            "(ligand geometry, internal or receptor steric clash, stereochemistry, or "
            "search-box containment), True when every check that ran passed, and BLANK when "
            "the pose was not checked — blank is not a pass. A physically valid pose can "
            "still be the wrong pose: these checks say the geometry is possible, not that "
            "the binding mode is right. Failing poses are marked, never removed from the "
            "results."
        ),
        compute=_compute_pose_valid,
        numeric=False,
    ),
    DerivedColumn(
        name=POSE_VALIDITY_FAILURES_COLUMN,
        surfaces=_exported_everywhere("pose_validity_table"),
        pdf_width=70,
        label="Pose validity failures",
        short_label="Pose fails",
        units="",
        sort="none",
        caption=(
            "Pose_Validity_Failures names the checks the top-ranked pose failed, "
            "semicolon-separated as 'failed: <name>', and is blank when none failed. "
            "Where a check could not be run it is listed as 'not checked: <name>' rather "
            "than omitted, so a gap in what was verified is visible on the row itself."
        ),
        compute=_compute_pose_validity_failures,
        numeric=False,
    ),
    DerivedColumn(
        name=POSE_STRAIN_COLUMN,
        surfaces=_exported_everywhere("pose_validity_table"),
        pdf_width=22,
        label="Pose strain (heuristic)",
        short_label="Strain",
        units="kcal/mol (heuristic)",
        sort="lower_is_better",
        caption=POSE_STRAIN_CAPTION,
        compute=_compute_pose_strain,
        decimals=2,
    ),
    DerivedColumn(
        name=LIPE_COLUMN,
        surfaces=_exported_everywhere("metrics_table"),
        pdf_width=20,
        label="LipE / LLE (score-derived)",
        short_label="LipE (score)",
        units="log units (score-derived)",
        sort="higher_is_better",
        caption=(
            "Score_Derived_LipE = -(docking score) - LogP. Score-derived lipophilic "
            "efficiency, not an assay-derived LipE/LLE: the potency term is a docking "
            "score rather than a measured pIC50, and LogP is RDKit's computed Crippen "
            "cLogP, not a measured logD. The cLogP is computed on the parent compound "
            "as supplied, not on the pH-7.4 species that was docked; Efficiency_Basis "
            "names the molecule on every row, because ranking on a cLogP taken from "
            "the ionised form raises the LipE of every ionisable compound and leaves "
            "neutral ones alone. Blank when the export carries no LogP — the "
            "Academic tier does not export the ADMET profile — and Efficiency_Basis "
            "says so on the row."
        ),
        compute=_compute_lipe,
        decimals=3,
    ),
    DerivedColumn(
        name=BEI_COLUMN,
        surfaces=_exported_everywhere("metrics_table"),
        pdf_width=20,
        label="BEI (score-derived)",
        short_label="BEI (score)",
        units="per kDa (score-derived)",
        sort="higher_is_better",
        caption=(
            "Score_Derived_BEI = 1000 x pKd_proxy / MW, where pKd_proxy = -(docking score) "
            "/ 1.3642 (dG = -1.3642 x pKd at 298.15 K). Conventional BEI uses a MEASURED "
            "pIC50/pKd; this column substitutes the docking score for it and therefore "
            "inherits every limitation of that score. It is not a measured BEI and cannot "
            "be compared with published BEI values. The MW is the parent compound's as "
            "supplied, not the docked species' — Efficiency_Basis names the molecule on "
            "every row. Blank when the export carries no MW — "
            "the Academic tier does not export the ADMET profile — and "
            "Efficiency_Basis says so on the row."
        ),
        compute=_compute_bei,
        decimals=2,
    ),
    DerivedColumn(
        name=EFFICIENCY_BASIS_COLUMN,
        surfaces=_exported_everywhere("metrics_table"),
        pdf_width=36,
        label="Efficiency basis",
        short_label="Basis",
        units="",
        sort="none",
        caption=(
            "Efficiency_Basis names the score the efficiency columns on this row were "
            "computed from, the descriptors they were missing, and the molecule MW and "
            "LogP describe — the parent compound as supplied, the prepared species as "
            "docked, or unrecorded. Vina, Vinardo and GNINA "
            "scores sit on different scales, so efficiency values from different engines "
            "are not comparable. Blank efficiency cells mean either that the row is ranked "
            "on a score that is not in kcal/mol (GNINA CNN affinity) or that the export "
            "carries no MW/LogP for it; this column says which."
        ),
        compute=_efficiency_basis,
        numeric=False,
    ),
    # ---- DERIVED_COLUMN_ANCHOR_SCAFFOLD_DIVERSITY -----------------------------
    # Scaffold-diversity derived columns (workstream Q6) are APPENDED HERE, at
    # the end of the tuple. Keep this comment as the last thing in the list; it
    # is the agreed append point so that Q5 and Q6 never edit the same lines.
    # ---------------------------------------------------------------------------
    DerivedColumn(
        name=SCAFFOLD_COLUMN,
        surfaces=_exported_everywhere("diversity_table"),
        pdf_width=76,
        label="Murcko scaffold",
        short_label="Scaffold",
        units="",
        sort="none",
        caption=(
            "Murcko_Scaffold is the Bemis-Murcko scaffold (ring systems plus the linkers "
            "between them, side chains removed) computed by RDKit from the compound's parent "
            "SMILES, so protomers, tautomers and stereoisomers inherit the parent's scaffold. "
            "It is a STRUCTURAL GROUPING, not a medicinal-chemistry series definition: "
            "compounds a chemist would call one series can carry different scaffolds, and "
            "unrelated compounds can share one. 'ACYCLIC (no ring system)' means the ligand "
            "has no ring at all; a blank cell means the SMILES could not be read."
        ),
        compute=_compute_murcko_scaffold,
        numeric=False,
    ),
    DerivedColumn(
        name=CLUSTER_ID_COLUMN,
        surfaces=_exported_everywhere("diversity_table"),
        pdf_width=18,
        label="Scaffold cluster",
        short_label="Cluster",
        units="",
        sort="none",
        caption=(
            f"Scaffold_Cluster_ID groups the exported rows by Butina clustering of Morgan "
            f"fingerprints (radius {MORGAN_RADIUS}, {MORGAN_BITS} bits) at Tanimoto "
            f"{DEFAULT_TANIMOTO_CUTOFF:g}. That cutoff is a CONVENTION, not a threshold of "
            "biological meaning, and Tanimoto similarity is fingerprint-dependent: a different "
            "fingerprint or radius gives different clusters. Cluster 1 is the largest, and IDs "
            "are assigned by size then canonical SMILES so re-exporting the same compounds "
            "gives the same IDs. Blank when the SMILES could not be read, when the row is not "
            "part of an exported list, or when the library exceeds the clustering size cap."
        ),
        compute=_carry_whole_list_value(CLUSTER_ID_COLUMN),
        decimals=0,
    ),
    DerivedColumn(
        name=CLUSTER_SIZE_COLUMN,
        surfaces=_exported_everywhere("diversity_table"),
        pdf_width=20,
        label="Cluster size",
        short_label="Cl. size",
        units="rows",
        sort="none",
        caption=(
            "Cluster_Size is how many of THE EXPORTED ROWS share this row's fingerprint "
            "cluster - a property of the list in front of you, not of the compound. A large "
            "value means the hit list is repeating one chemotype, so it changes when the "
            "export scope or the filters change. Blank wherever Scaffold_Cluster_ID is blank."
        ),
        compute=_carry_whole_list_value(CLUSTER_SIZE_COLUMN),
        decimals=0,
    ),
    DerivedColumn(
        name=TANIMOTO_REFERENCE_COLUMN,
        surfaces=_exported_everywhere("diversity_table"),
        pdf_width=20,
        label="Tanimoto to reference ligand",
        short_label="Tc ref",
        units="Tanimoto (0-1)",
        sort="none",
        caption=(
            f"Tanimoto_To_Reference is Morgan (radius {MORGAN_RADIUS}, {MORGAN_BITS} bits) "
            "Tanimoto similarity to the target's reference / co-crystal ligand: 1.0 is that "
            "ligand itself, so a high value means the hit rediscovers the known binder rather "
            "than finding a novel chemotype. Neither direction is 'better' - it is a novelty "
            "readout, not a ranking metric. Similarity is fingerprint-dependent and says "
            "nothing about shared activity. Blank when no reference ligand is configured for "
            "the target (receptors.<target>.reference_ligand_smiles, or a native_ligand_resname "
            "this app ships a structure for)."
        ),
        compute=_carry_whole_list_value(TANIMOTO_REFERENCE_COLUMN),
        decimals=TANIMOTO_DECIMALS,
    ),
)

#: Why the consensus columns reach no customer surface, stated once and
#: printed by the conformance test when it reports a declaration.
#:
#: ``build_export_dataframe`` materialises every name in ``EXPORT_COLUMNS``,
#: blank when the run produced no value, and the only conditional mechanism is
#: tier-based rather than run-based (``_active_export_columns``). Consensus
#: requires Vinardo, which ships off by default, so adding these to
#: ``EXPORT_COLUMNS`` would put permanently-blank columns in front of nearly
#: every customer. Consensus also measured no better than Vina alone on the one
#: target probed (``docs/VALIDATION.md``) and its screening power is not yet
#: measured. Promoting a column later is additive; removing a shipped one is
#: breaking. See ``docs/decisions/DERIVED_COLUMN_SURFACES.md``.
_CONSENSUS_WITHHELD = (
    "Computed by docking_pro.pipeline.consensus and written to the run's "
    "results/docked_poses/<target>/<target>_screening_results.csv; reachable "
    "through the Python API. Deliberately not in the customer export: "
    "EXPORT_COLUMNS materialises every declared column blank when the run did "
    "not produce it, and consensus is off by default, so exporting these would "
    "ship permanently-empty columns to nearly every customer. Promote them "
    "once consensus has earned a surface - see "
    "docs/decisions/DERIVED_COLUMN_SURFACES.md."
)


def _consensus_declaration(name: str, label: str, caption: str) -> DerivedColumn:
    """A surfaces-only declaration for a column the consensus pipeline writes."""
    return DerivedColumn(
        name=name,
        label=label,
        short_label=label,
        units="",
        sort="none",
        caption=caption,
        compute=_produced_by_the_pipeline,
        surfaces=_no_customer_surface(_CONSENSUS_WITHHELD),
        numeric=False,
    )


#: Columns that exist, are computed, and reach no export surface — declared
#: here so that "not exported" is a statement on the record rather than an
#: absence indistinguishable from an oversight.
#:
#: These are NOT in :data:`DERIVED_COLUMNS`: ``apply_derived_columns`` must not
#: try to compute them (the pipeline writes them) and ``derived_column_names``
#: must not splice them into ``EXPORT_COLUMNS``.
DECLARED_ONLY_COLUMNS: tuple[DerivedColumn, ...] = (
    _consensus_declaration(
        CONSENSUS_RANK_COLUMN,
        "Consensus rank",
        "Consensus_Rank aggregates the per-engine ranks (mean rank / Borda by default, "
        "or reciprocal rank), never the scores, because Vina and Vinardo kcal/mol are "
        "different scales. It is not an affinity and a rank of 1 is not a Kd.",
    ),
    _consensus_declaration(
        CONSENSUS_ENGINES_COLUMN,
        "Consensus engines",
        "Consensus_Engines names, per ligand, the scoring functions that contributed a "
        "rank — a ligand only one engine scored (prep failure, timeout) is aggregated "
        "over that one engine.",
    ),
    _consensus_declaration(
        RANK_DISAGREEMENT_COLUMN,
        "Rank disagreement",
        "Rank_Disagreement is the spread of a ligand's per-engine ranks: a ligand both "
        "functions place 3rd is a different proposition from one they rank 1st and 40th. "
        "It is empty, not 0, when only one engine contributed — one engine cannot agree "
        "with itself.",
    ),
    _consensus_declaration(
        CONSENSUS_SCORE_COLUMN,
        "Consensus score",
        "Consensus_Score is the rank aggregate itself (mean rank, or the reciprocal-rank "
        "sum), not a docking score and not in kcal/mol. It exists to order the rows; "
        "comparing its magnitude between runs is meaningless.",
    ),
    _consensus_declaration(
        CONSENSUS_METHOD_COLUMN,
        "Consensus method",
        "Consensus_Method records which aggregator produced Consensus_Rank — mean rank "
        "(Borda) or reciprocal rank (RRF) — because the two can order the same ligands "
        "differently.",
    ),
)

#: Every column whose surfaces are declared: the exported registry plus the
#: declared-only ones.  The conformance test walks this.
DECLARED_COLUMNS: tuple[DerivedColumn, ...] = (*DERIVED_COLUMNS, *DECLARED_ONLY_COLUMNS)

DERIVED_COLUMNS_BY_NAME: dict[str, DerivedColumn] = {column.name: column for column in DERIVED_COLUMNS}

DECLARED_COLUMNS_BY_NAME: dict[str, DerivedColumn] = {
    column.name: column for column in DECLARED_COLUMNS
}

DERIVED_COLUMNS_TITLE = "Derived ranking columns"

DERIVED_COLUMNS_SUMMARY = (
    "Derived columns are computed from the docking score and from the exported "
    "structures, never measured. "
    "Size-normalised scores correct for the heavy-atom bias in raw docking "
    "scores; they do not make a score an affinity."
)


def derived_column_names() -> list[str]:
    """Export column names contributed by the registry, in registry order."""
    return [column.name for column in DERIVED_COLUMNS]


def numeric_derived_column_names() -> list[str]:
    """Registry columns that hold numbers (the sortable efficiency columns)."""
    return [column.name for column in DERIVED_COLUMNS if column.numeric]


def columns_on_pdf(placement: PdfPlacement) -> tuple[DerivedColumn, ...]:
    """The declared columns whose value belongs in one PDF table, in registry order.

    ``pdf_export`` builds its derived tables from this instead of its own
    hand-kept list — the second list that D3 (four scaffold columns captioned
    in the PDF and never valued) hid in.
    """
    if placement == "none":
        raise ValueError('"none" is the absence of a PDF table, not a table')
    return tuple(c for c in DECLARED_COLUMNS if c.surfaces.pdf == placement)


def columns_for_surface(surface: str) -> tuple[DerivedColumn, ...]:
    """Every declared column that claims *surface* (``"pdf"`` means a value)."""
    return tuple(c for c in DECLARED_COLUMNS if c.surfaces.reaches(surface))


def withheld_columns() -> tuple[DerivedColumn, ...]:
    """Declared columns that are deliberately absent from some surface."""
    return tuple(c for c in DECLARED_COLUMNS if c.surfaces.withheld)


def get_declared_column(name: str) -> DerivedColumn | None:
    """Surface declaration for *name*, exported or not."""
    return DECLARED_COLUMNS_BY_NAME.get(name)


def get_derived_column(name: str) -> DerivedColumn | None:
    """Look up one registry entry by export column name."""
    return DERIVED_COLUMNS_BY_NAME.get(name)


def _round(value: Any, column: DerivedColumn) -> Any:
    if not column.numeric or value is None:
        return value
    number = _number(value)
    if number is None:
        return None
    if column.decimals == 0:
        return int(round(number))
    return round(number, column.decimals)


def apply_derived_columns(record: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    """Fill every registry column into *record*, in registry order.

    Mutates and returns *record* so the export row assembly can call it inline.
    A compute that raises is logged and the cell left blank: a derived metric
    must never be able to fail an export.
    """
    for column in DERIVED_COLUMNS:
        try:
            value = column.compute(record)
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Derived column %s failed for a row: %s", column.name, exc)
            value = None
        record[column.name] = _round(value, column)
    return record


def add_derived_columns(df: Any) -> Any:
    """Return *df* with every registry column computed from its rows.

    Frame-level entry point for callers that already hold an export frame
    (tests, and any surface that builds rows some other way).
    """
    import pandas as pd

    if df is None:
        return df
    if getattr(df, "empty", True):
        working = df.copy() if hasattr(df, "copy") else df
        for column in DERIVED_COLUMNS:
            if column.name not in working.columns:
                working[column.name] = pd.Series(dtype="object")
        return working
    values = [apply_derived_columns(dict(record)) for record in df.to_dict("records")]
    working = df.copy()
    for column in DERIVED_COLUMNS:
        working[column.name] = [row.get(column.name) for row in values]
    # The diversity columns are the one thing a per-row compute cannot answer:
    # a cluster ID and its size are properties of the whole list. Fill them once
    # the frame exists — after the row pass, so nothing it wrote is blanked.
    return annotate_diversity(working)


def annotate_diversity(df: Any, **kwargs: Any) -> Any:
    """Fill the scaffold/cluster/reference columns on an export frame.

    Thin wrapper over ``docking_pro.chemistry.diversity.annotate_frame`` so that
    export surfaces depend on this module alone. Never raises: a diversity
    metric must not be able to fail an export.
    """
    if df is None or getattr(df, "empty", True):
        return df
    try:
        from docking_pro.chemistry.diversity import annotate_frame

        return annotate_frame(df, **kwargs)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Scaffold diversity columns left blank: %s", exc)
        return df


def derived_columns_block(*, bullet_prefix: str = "- ", title: str | None = DERIVED_COLUMNS_TITLE) -> str:
    """The derived-column captions as a titled bullet-list block.

    Mirrors ``limitations.limitations_block`` so CSV, Excel, PDF and the
    methods paragraph all print the same caption text.
    """
    lines: list[str] = []
    if title:
        lines.append(f"{title} — {DERIVED_COLUMNS_SUMMARY}")
    lines.extend(f"{bullet_prefix}{column.caption}" for column in DERIVED_COLUMNS)
    return "\n".join(lines)


def derived_columns_csv_comment_lines(*, prefix: str = "#") -> list[str]:
    """The derived-column caption block as CSV comment lines."""
    return [f"{prefix} {line}" if line else prefix for line in derived_columns_block().splitlines()]


def score_size_correlation(df: Any) -> tuple[float | None, int]:
    """Pearson r between docking score and heavy-atom count, and the row count.

    Restricted to rows from a kcal/mol scoring engine that carry both values,
    because that is the only population where the bias statement means
    anything.  Returns ``(None, n)`` when fewer than three such rows exist or
    either variable has no spread.

    The React results page computes the same quantity from the same two columns
    (``web/src/sizeBias.ts``) so the figure a chemist sees on screen and the one
    in the PDF agree.
    """
    if df is None or getattr(df, "empty", True):
        return None, 0
    columns = getattr(df, "columns", [])
    if SCORE_COLUMN not in columns or HEAVY_ATOM_COLUMN not in columns:
        return None, 0
    pairs: list[tuple[float, float]] = []
    for record in df.to_dict("records"):
        if not row_has_kcal_score(record):
            continue
        score = _number(record.get(SCORE_COLUMN))
        heavy = _number(record.get(HEAVY_ATOM_COLUMN))
        if score is None or heavy is None:
            continue
        pairs.append((heavy, score))
    n = len(pairs)
    if n < 3:
        return None, n
    mean_x = sum(x for x, _ in pairs) / n
    mean_y = sum(y for _, y in pairs) / n
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in pairs)
    sxx = sum((x - mean_x) ** 2 for x, _ in pairs)
    syy = sum((y - mean_y) ** 2 for _, y in pairs)
    if sxx <= 0 or syy <= 0:
        return None, n
    return sxy / math.sqrt(sxx * syy), n


def score_size_bias_note(df: Any) -> str | None:
    """One-line run-level note when raw score tracks molecular size.

    ``None`` when there is nothing to say (too few rows, or no appreciable
    correlation).  The threshold is on the *negative* correlation: a Vina score
    becomes more negative as a ligand grows, so a strongly size-biased run has
    r at or below -0.5.
    """
    r, n = score_size_correlation(df)
    if r is None:
        return None
    if r > -0.5:
        return None
    return (
        f"Docking score tracks molecular size in this run (Pearson r = {r:.2f} between "
        f"score and heavy-atom count, n = {n}). The top of a list sorted on raw score is "
        f"largely the largest compounds; sort by {LIGAND_EFFICIENCY_COLUMN} as well before "
        "choosing what to make."
    )

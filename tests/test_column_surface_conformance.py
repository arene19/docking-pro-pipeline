"""Every declared column must reach exactly the surfaces it declares.

Why this file exists
--------------------
A column's *existence* and the set of surfaces it is supposed to reach used to
live in separate hand-maintained lists — the registry in
``docking_pro.export.derived_columns``, ``EXPORT_COLUMNS`` in
``report_export``, ``_DERIVED_TABLE_COLUMNS`` in ``pdf_export``, the
limitations bullets, the TypeScript mirror — and nothing failed when they drifted
apart.  Two defects from the 2026-12-27 verification audit are instances of
exactly that:

* **D3** — four scaffold-diversity columns printed their *caption* in the PDF
  and never a value, because ``_DERIVED_TABLE_COLUMNS`` was a second list that
  the scaffold workstream never touched.  (Measured on main at ``cddf650``,
  it was **seven** columns, not four: all three pose columns were caption-only
  too, which the audit's section-5 matrix recorded as present.  So of the twelve
  failures this file reports at ``0e45b75``, seven are ``-pdf`` cases.)
* **D2** — five consensus columns were promised by six customer-facing texts
  and reached no export surface at all.

So the checks here are deliberately **value-based, not name-based**.  A caption
that names a column is not that column reaching the PDF; the audit's matrix was
built by hand precisely because nothing asserted the difference.  Each surface
is probed with a sentinel value improbable enough that finding it in the
artefact means the *value* travelled, and the PDF probe would still pass if
every caption were deleted.

It fails in both directions.  A column present on a surface it never declared
is drift too: that is how a column gets quietly exported, or quietly wired into
the PDF, without anyone deciding it should be.

What each surface check does and does not prove
-----------------------------------------------
The ``csv``, ``excel``, ``api_payload`` and ``pdf`` probes are given a frame
directly rather than one assembled by ``build_export_dataframe``, so they prove
that a value in that column reaches that artefact — not that the customer's
export is built with the column in it.  That second half is the
``export_columns`` check plus the materialisation loop in
``report_export.build_export_dataframe``, which fills every name in
``EXPORT_COLUMNS`` on every row.  The two together are the contract; neither
alone is.  Removing a column from ``EXPORT_COLUMNS`` therefore fails as
``<column>-export_columns`` and not as ``<column>-csv``.
"""

from __future__ import annotations

import json
import re
from io import BytesIO
from pathlib import Path
from typing import get_args

import pandas as pd
import pytest

from docking_pro.export.derived_columns import (
    DECLARED_COLUMNS,
    PdfPlacement,
    DECLARED_ONLY_COLUMNS,
    DERIVED_COLUMNS,
    SURFACE_NAMES,
    columns_on_pdf,
    derived_column_names,
    withheld_columns,
)
from docking_pro.export.limitations import LIMITATIONS_BULLETS
from docking_pro.pipeline.pose_validity import (
    POSE_VALIDITY_CHECKS_COLUMN,
    encode_checks,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

#: Every surface a declaration can claim. ``pdf`` is the placement field and
#: means "the PDF prints this column's VALUE", never merely its caption.
ALL_SURFACES: tuple[str, ...] = (*SURFACE_NAMES, "pdf")

#: Sentinel cell values, one per declared exported column: improbable enough
#: that finding one in a rendered artefact means the value travelled, rather
#: than matching a word in a caption. ``Pose_Valid`` is the reason this matters
#: — its own caption contains the string "False", so a naive probe for the cell
#: value ``False`` passes on a PDF that never printed the column.
#:
#: Text sentinels are kept short on purpose: a PDF table cell truncates to its
#: width, and this file is probing whether a value was *delivered*, not how
#: ``_fit_text`` shortens a long one.
SENTINELS: dict[str, object] = {
    "Heavy_Atom_Count": 41,
    "Score_Derived_LE_kcal_per_HA": 0.8271,
    "Pose_Valid": "PZQVALID",
    "Pose_Validity_Failures": "SENTINELFAILS",
    "Pose_Strain_kcal_mol": 77.77,
    "Score_Derived_LipE": 6.8319,
    "Score_Derived_BEI": 29.3717,
    "Efficiency_Basis": "SENTINELBASIS",
    "Murcko_Scaffold": "c1ccc2ccccc2c1",
    "Scaffold_Cluster_ID": 1993,
    "Cluster_Size": 1871,
    "Tanimoto_To_Reference": 0.4213,
}

_LIGAND = "SENTINELLIG"


def _sentinel_frame() -> pd.DataFrame:
    """One row carrying a sentinel for every exported declared column.

    The derived values are written in rather than computed, so this probes the
    *delivery* of a value to each surface and nothing else; whether the compute
    functions are right is ``tests/test_derived_columns.py``'s job.
    """
    checks = {
        name: True
        for name in (
            "pose_parsed",
            "bond_lengths",
            "bond_angles",
            "aromatic_ring_flatness",
            "stereochemistry",
            "inside_grid_box",
        )
    }
    checks["internal_clash"] = False
    checks["receptor_clash"] = None

    row: dict[str, object] = {
        "Ligand_ID": _LIGAND,
        "Target": "1HSG",
        "Docking_Score_kcal_mol": -8.5,
        "Scoring_Engine": "vina",
        "SMILES": "CC(=O)Oc1ccccc1C(=O)O",
        "Status": "Success",
        "MW": 180.16,
        "LogP": 1.31,
        POSE_VALIDITY_CHECKS_COLUMN: encode_checks(checks),
    }
    row.update(SENTINELS)
    return pd.DataFrame([row])


def _needles(value: object) -> set[str]:
    """Every rendering of *value* a surface might legitimately print."""
    found = {str(value)}
    if isinstance(value, float):
        found |= {
            f"{value:.4f}",
            f"{value:.3f}".rstrip("0").rstrip("."),
            f"{value:.2f}",
            f"{value:g}",
        }
    return {n for n in found if n}


def _flat(text: str) -> str:
    """Collapse whitespace, so a reflowed or wrapped line still matches."""
    return " ".join(text.split())


@pytest.fixture(scope="module")
def artefacts(tmp_path_factory):
    """Build one of every export artefact from the sentinel frame.

    Module-scoped because rendering the PDF is the slow part and every
    parametrised case reads the same bytes.
    """
    root = tmp_path_factory.mktemp("surface_conformance_root")
    patch = pytest.MonkeyPatch()
    try:
        patch.setenv("DOCKING_PRO_ROOT", str(root))
        from docking_pro.paths import clear_paths_cache, get_project_root

        get_project_root.cache_clear()
        clear_paths_cache()

        frame = _sentinel_frame()

        from docking_pro.api.results_export_routes import _df_to_records
        from docking_pro.export import pdf_export
        from docking_pro.export.report_export import (
            export_csv_bytes,
            export_excel_bytes,
        )

        csv_text = export_csv_bytes(frame).decode("utf-8")
        csv_frame = pd.read_csv(BytesIO(csv_text.encode("utf-8")), comment="#")

        workbook = pd.read_excel(BytesIO(export_excel_bytes(frame)), sheet_name=None)

        patch.setattr(pdf_export, "build_export_dataframe", lambda **_: frame)
        pdf_bytes = pdf_export.build_pdf_report("Surface conformance")

        from pypdf import PdfReader

        pdf_text = _flat(
            "\n".join(
                page.extract_text() or "" for page in PdfReader(BytesIO(pdf_bytes)).pages
            )
        )

        records = _df_to_records(frame)
        mirror = (REPO_ROOT / "web" / "src" / "derivedColumns.ts").read_text(
            encoding="utf-8"
        )

        yield {
            "frame": frame,
            "csv_text": csv_text,
            "csv_frame": csv_frame,
            "workbook": workbook,
            "pdf_text": pdf_text,
            "records": records,
            "mirror": mirror,
            "mirror_names": set(re.findall(r'^\s*name:\s*"([^"]+)",', mirror, re.M)),
        }
    finally:
        patch.undo()
        from docking_pro.paths import clear_paths_cache, get_project_root

        get_project_root.cache_clear()
        clear_paths_cache()


def _reaches(column, surface: str, art) -> tuple[bool, str]:
    """Does *column* actually reach *surface*? Returns (reached, evidence).

    The evidence string is what the failure message prints, so a red run says
    what was looked for and where, not merely that an assert failed.
    """
    from docking_pro.export.report_export import EXPORT_COLUMNS

    name = column.name

    if surface == "derived_registry":
        return name in derived_column_names(), "derived_column_names()"
    if surface == "export_columns":
        return name in EXPORT_COLUMNS, "report_export.EXPORT_COLUMNS"
    if surface == "react_table":
        return name in art["mirror_names"], "web/src/derivedColumns.ts"
    if surface == "api_payload":
        return bool(art["records"]) and name in art["records"][0], "/results/export records"

    needles = _needles(SENTINELS.get(name))

    if surface == "csv":
        if name not in art["csv_frame"].columns:
            return False, "CSV header"
        cells = {_flat(str(v)) for v in art["csv_frame"][name].tolist()}
        return bool(cells & needles), f"CSV cell value, looked for one of {sorted(needles)}"
    if surface == "excel":
        sheet = art["workbook"].get("Docking Results")
        if sheet is None or name not in sheet.columns:
            return False, "Excel 'Docking Results' header"
        cells = {_flat(str(v)) for v in sheet[name].tolist()}
        return bool(cells & needles), f"Excel cell value, looked for one of {sorted(needles)}"
    if surface == "pdf":
        hit = any(n in art["pdf_text"] for n in needles)
        return hit, (
            f"a VALUE in the PDF (placement {column.surfaces.pdf!r}), "
            f"looked for one of {sorted(needles)} — a caption naming the column "
            "does not count"
        )
    raise AssertionError(f"unknown surface {surface!r}")


_CASES = [
    pytest.param(column, surface, id=f"{column.name}-{surface}")
    for column in DECLARED_COLUMNS
    for surface in ALL_SURFACES
]


@pytest.mark.parametrize(("column", "surface"), _CASES)
def test_a_column_reaches_exactly_the_surfaces_it_declares(column, surface, artefacts) -> None:
    """Both directions: declared-and-missing, and present-but-undeclared."""
    declared = column.surfaces.reaches(surface)
    reached, evidence = _reaches(column, surface, artefacts)

    if declared and not reached:
        pytest.fail(
            f"{column.name} declares {surface} and does not reach it "
            f"(checked: {evidence})"
        )
    if reached and not declared:
        pytest.fail(
            f"{column.name} reaches {surface} without declaring it "
            f"(checked: {evidence}; withheld reason on the declaration: "
            f"{column.surfaces.withheld or '(none)'})"
        )


def test_every_declaration_states_every_surface() -> None:
    """A surface is never left to be inferred from an omission."""
    for column in DECLARED_COLUMNS:
        for surface in ALL_SURFACES:
            assert isinstance(column.surfaces.reaches(surface), bool), (
                f"{column.name} does not state {surface}"
            )


def test_a_withheld_surface_carries_its_reason() -> None:
    """"Not on this surface" must be argued at the declaration, not forgotten."""
    for column in DECLARED_COLUMNS:
        off = [s for s in ALL_SURFACES if not column.surfaces.reaches(s)]
        if off:
            assert column.surfaces.withheld, (
                f"{column.name} does not reach {off} and gives no reason"
            )
            assert len(column.surfaces.withheld) > 40, (
                f"{column.name}'s withheld reason is too short to be a reason"
            )


def test_declared_only_columns_are_not_in_the_computing_registry() -> None:
    """Their values come from the pipeline; nothing here may try to compute them.

    ``apply_derived_columns`` iterates ``DERIVED_COLUMNS``, so a declared-only
    entry landing there would raise from ``_produced_by_the_pipeline`` on the
    first export.
    """
    names = {c.name for c in DERIVED_COLUMNS}
    for column in DECLARED_ONLY_COLUMNS:
        assert column.name not in names, (
            f"{column.name} is a surfaces-only declaration and must stay out of "
            "DERIVED_COLUMNS"
        )
    from docking_pro.export.derived_columns import _produced_by_the_pipeline

    for column in DERIVED_COLUMNS:
        assert column.compute is not _produced_by_the_pipeline, (
            f"{column.name} is in DERIVED_COLUMNS with no compute"
        )


def test_the_pdf_tables_are_built_from_the_declarations() -> None:
    """``pdf_export`` must hold no second list of derived columns.

    This is D3's mechanism, not its symptom: the symptom was caught above by
    probing for values, and this keeps the hand-maintained tuple from coming
    back.
    """
    from docking_pro.export import pdf_export

    source = Path(pdf_export.__file__).read_text(encoding="utf-8")
    for column in DECLARED_COLUMNS:
        assert f'"{column.name}"' not in source, (
            f"{column.name} is spelled literally in pdf_export.py — PDF tables "
            "are built from columns_on_pdf(), so a literal is a second list"
        )

    # Every placement the type allows, so adding one to PdfPlacement without
    # wiring a table here fails rather than raising a KeyError on the next
    # report someone generates.
    placements = [p for p in get_args(PdfPlacement) if p != "none"]
    assert placements, "PdfPlacement declares no PDF table"
    for placement in placements:
        declared = columns_on_pdf(placement)
        assert declared, f"no column declares the {placement} placement"
        rendered = pdf_export.derived_table_spec(placement)
        assert [c.name for c in declared] == [
            name for _, name in rendered.derived_cells
        ], f"the {placement} table does not match its declarations"
        assert sum(rendered.widths) <= 190, (
            f"the {placement} table is {sum(rendered.widths)}mm wide and will "
            "not fit an A4 portrait page"
        )


# --------------------------------------------------------------------------
# D2: a column that reaches no customer surface must not be promised one.
# --------------------------------------------------------------------------

#: Files allowed to name a withheld column without carrying the scope note:
#: the module that computes it, the module that declares it, the records that
#: document the decision, and the tests.
_CLAIM_EXEMPT = {
    "src/docking_pro/pipeline/consensus.py",
    "src/docking_pro/export/derived_columns.py",
    "docs/decisions/DERIVED_COLUMN_SURFACES.md",
    "docs/reviews/VERIFICATION-2026-12-27.md",
}

#: Where a reader could reasonably take a column name as a promise of export.
_CLAIM_GLOBS = ("docs/*.md", "README.md", "src/docking_pro/**/*.py", "web/src/**/*.tsx")


def _files_naming_withheld_columns() -> dict[str, set[str]]:
    """Every tracked file that names a column declared as reaching no surface."""
    names = {c.name for c in withheld_columns()}
    hits: dict[str, set[str]] = {}
    for glob in _CLAIM_GLOBS:
        for path in sorted(REPO_ROOT.glob(glob)):
            rel = path.relative_to(REPO_ROOT).as_posix()
            if rel in _CLAIM_EXEMPT or "/reviews/" in rel:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            named = {name for name in names if name in text}
            if named:
                hits[rel] = named
    return hits


def test_a_withheld_column_is_never_promised_without_its_scope() -> None:
    """D2: six texts named the consensus columns as reported; none said where.

    The rule is mechanical and needs no list of claim sites: *any* file that
    names a column declared as reaching no customer surface must also carry the
    retraction sentence, so a reader who meets the name also meets its scope.
    Adding a new mention of a withheld column anywhere turns this red.
    """
    from docking_pro.export.limitations import WITHHELD_COLUMN_SCOPE_MARKER

    offenders = {
        rel: named
        for rel, named in _files_naming_withheld_columns().items()
        if WITHHELD_COLUMN_SCOPE_MARKER
        not in _flat((REPO_ROOT / rel).read_text(encoding="utf-8"))
    }
    assert not offenders, (
        "these files name a column that reaches no customer surface without "
        f"saying so (expected the marker {WITHHELD_COLUMN_SCOPE_MARKER!r}): "
        + "; ".join(f"{rel}: {sorted(named)}" for rel, named in sorted(offenders.items()))
    )


def test_the_scope_note_says_which_surfaces_are_and_are_not_reached() -> None:
    """The retraction must name the surfaces, not merely hedge."""
    from docking_pro.export.limitations import WITHHELD_COLUMN_SCOPE_NOTE

    note = _flat(WITHHELD_COLUMN_SCOPE_NOTE)
    for phrase in ("screening_results.csv", "Python API", "not in the exported"):
        assert phrase in note, f"the scope note does not mention {phrase!r}"


# --------------------------------------------------------------------------
# D8: the limitations lockstep, generated from the declarations.
# --------------------------------------------------------------------------


def _bullets_blob() -> str:
    return _flat(" ".join(LIMITATIONS_BULLETS))


def _doc_blob() -> str:
    return _flat(
        (REPO_ROOT / "docs" / "SCIENTIFIC_LIMITATIONS.md").read_text(encoding="utf-8")
    )


@pytest.mark.parametrize(
    "column", DECLARED_COLUMNS, ids=[c.name for c in DECLARED_COLUMNS]
)
def test_every_declared_column_is_named_in_both_limitations_texts(column) -> None:
    """D8: generated from the declarations, not from two hand-written lists.

    ``LIMITATIONS_BULLETS`` is append-at-the-end and ``SCIENTIFIC_LIMITATIONS.md``
    auto-merges, which is how the pair drifts. The old check compared six
    hand-chosen substrings and so could not see a column that neither text
    mentioned; this asks the declarations instead, so adding a column to the
    registry fails the suite until both texts name it.

    Verbatim bullet-for-paragraph matching was never the contract — the
    document is prose with markdown emphasis — so the assertion is that the
    column is *named* in both.
    """
    assert column.name in _bullets_blob(), (
        f"{column.name} is not named in LIMITATIONS_BULLETS"
    )
    assert column.name in _doc_blob(), (
        f"{column.name} is not named in docs/SCIENTIFIC_LIMITATIONS.md"
    )


def test_the_react_mirror_holds_exactly_the_columns_that_declare_it() -> None:
    """Drift in the other direction: a mirror entry nobody declared."""
    mirror = (REPO_ROOT / "web" / "src" / "derivedColumns.ts").read_text(encoding="utf-8")
    mirror_names = [json.loads(f'"{n}"') for n in re.findall(r'^\s*name:\s*"([^"]+)",', mirror, re.M)]
    declared = [c.name for c in DECLARED_COLUMNS if c.surfaces.react_table]
    assert mirror_names == declared, (
        "web/src/derivedColumns.ts and the react_table declarations disagree"
    )

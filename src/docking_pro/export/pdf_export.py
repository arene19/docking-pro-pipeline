"""One-click PDF docking report export."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

import pandas as pd
from fpdf import FPDF
from fpdf.enums import XPos, YPos

from docking_pro.export.derived_columns import (
    DERIVED_COLUMNS_SUMMARY,
    LIGAND_EFFICIENCY_COLUMN,
    columns_on_pdf,
    derived_columns_block,
    score_size_bias_note,
)
from docking_pro.export.design_tokens import INK_RGB as _INK_RGB
from docking_pro.export.design_tokens import RULE_RGB as _RULE_RGB
from docking_pro.export.design_tokens import WARN_RGB as _WARN_RGB
from docking_pro.export.limitations import (
    ADMET_HEURISTIC_CAPTION,
    SCORE_DISCLAIMER,
    build_export_metadata,
    limitations_block,
)
from docking_pro.export.report_export import (
    resolve_scope_run_id,
    build_export_dataframe,
    build_run_caveats,
    plip_cell_is_empty,
    run_caveats_lines,
    sort_export_dataframe,
)
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.paths import rel
from docking_pro.workflow.results_view import latest_run_id


_UNICODE_TO_LATIN1: dict[str, str] = {
    "\u2014": "-",  # em dash
    "\u2013": "-",  # en dash
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2026": "...",
    "\u00c5": "A",  # Angstrom
    "\u212b": "A",  # Angstrom sign
    "\u00b0": " deg",
}



def _pdf_safe(text: str) -> str:
    """Encode text for core PDF fonts (Helvetica / latin-1)."""
    for source, replacement in _UNICODE_TO_LATIN1.items():
        text = text.replace(source, replacement)
    return text.encode("latin-1", errors="replace").decode("latin-1")


_ADMET_TABLE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("Ligand", "Ligand_ID"),
    ("Target", "Target"),
    ("MW", "MW"),
    ("LogP", "LogP"),
    ("QED", "QED"),
    ("Lipinski", "Lipinski_Pass"),
    ("hERG", "heuristic_hERG_risk"),
    ("CYP", "heuristic_cyp_inhibition_risk"),
    ("logS", "heuristic_logS_estimate"),
)
_ADMET_TABLE_WIDTHS: tuple[float, ...] = (28, 28, 16, 14, 12, 16, 16, 16, 14)


def _admet_cell(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "n/a"
    if isinstance(value, bool):
        return "Y" if value else "N"
    if isinstance(value, float):
        return f"{value:.2f}"
    return _pdf_safe(str(value)[:14])


def _admet_dataframe_has_values(df: pd.DataFrame) -> bool:
    value_columns = [column for _, column in _ADMET_TABLE_COLUMNS if column not in {"Ligand_ID", "Target"}]
    for column in value_columns:
        if column not in df.columns:
            continue
        if df[column].notna().any():
            return True
    return False


#: The identifying columns each derived table leads with, and their widths in
#: mm. These are PDF layout, so they live here; which *derived* columns follow
#: them does not — that comes from the registry declarations, which is the
#: whole point. ``_DERIVED_TABLE_COLUMNS`` used to be a second hand-maintained
#: list here, and D3 (four scaffold columns captioned in the PDF and never
#: valued) is what a second list costs.
_TABLE_LEAD: dict[str, tuple[tuple[tuple[str, str], float], ...]] = {
    "metrics_table": (
        (("Ligand", "Ligand_ID"), 32),
        (("Target", "Target"), 26),
        (("Score", "Docking_Score_kcal_mol"), 16),
    ),
    "pose_validity_table": (
        (("Ligand", "Ligand_ID"), 40),
        (("Target", "Target"), 30),
    ),
    "diversity_table": ((("Ligand", "Ligand_ID"), 40),),
}


@dataclass(frozen=True)
class PdfTableSpec:
    """A derived-column table, assembled from the registry declarations.

    ``derived_cells`` is exactly ``columns_on_pdf(placement)`` in registry
    order, so adding a registry entry adds a column to the PDF and removing one
    removes it, with no edit in this module.
    """

    placement: str
    lead_cells: tuple[tuple[str, str], ...]
    derived_cells: tuple[tuple[str, str], ...]
    widths: tuple[float, ...]

    @property
    def cells(self) -> tuple[tuple[str, str], ...]:
        return (*self.lead_cells, *self.derived_cells)

    @property
    def headers(self) -> tuple[str, ...]:
        return tuple(header for header, _ in self.cells)

    @property
    def columns(self) -> tuple[str, ...]:
        return tuple(column for _, column in self.cells)


def derived_table_spec(placement: str) -> PdfTableSpec:
    """Build the column/width spec for one PDF derived table."""
    lead = _TABLE_LEAD[placement]
    declared = columns_on_pdf(placement)  # type: ignore[arg-type]
    return PdfTableSpec(
        placement=placement,
        lead_cells=tuple(cell for cell, _ in lead),
        derived_cells=tuple((c.short_label, c.name) for c in declared),
        widths=(*(width for _, width in lead), *(c.pdf_width for c in declared)),
    )


def _derived_cell(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "n/a"
    if isinstance(value, float):
        return f"{value:.3f}".rstrip("0").rstrip(".")
    return str(value)


_TABLE_ROW_CAP = 25


def _render_declared_table(
    pdf: FPDF, spec: PdfTableSpec, rows: pd.DataFrame, *, cap: int = _TABLE_ROW_CAP
) -> None:
    """Render one registry-declared table: header, up to *cap* rows, overflow note.

    Shared by every derived table so that the only thing distinguishing them is
    the declarations they are built from.
    """

    def _header() -> None:
        pdf.set_font("Helvetica", "B", 8)
        for header, width in zip(spec.headers, spec.widths):
            pdf.cell(width, 6, _fit_text(pdf, _pdf_safe(header), width), border="B")
        pdf.ln()
        pdf.set_font("Helvetica", "", 8)

    # Break before the header, not after it: without this the per-row check
    # below fires on the very first row and prints the header twice, once at
    # the foot of one page and again at the head of the next.
    if pdf.get_y() > pdf.h - 32:
        pdf.add_page()
    _header()
    for _, row in rows.head(cap).iterrows():
        if pdf.get_y() > pdf.h - 25:
            pdf.add_page()
            _header()
        for column, width in zip(spec.columns, spec.widths):
            pdf.cell(
                width,
                6,
                _fit_text(pdf, _pdf_safe(_derived_cell(row.get(column))), width),
                border="B",
            )
        pdf.ln()
        pdf.set_x(pdf.l_margin)
    if len(rows) > cap:
        pdf.set_font("Helvetica", "I", 8)
        pdf.cell(
            0, 5, f"... and {len(rows) - cap} more row(s)", new_x=XPos.LMARGIN, new_y=YPos.NEXT
        )
    pdf.ln(2)


def _render_derived_metrics_section(pdf: FPDF, df: pd.DataFrame) -> None:
    """Render the size-normalised ranking table — the same rows, reordered by LE.

    Printed next to "Top docking results" on purpose: a reader who has just
    seen the score order should see, on the same report, that normalising for
    size reorders their list.  The caption says in as many words that these are
    score-derived numbers, not measured efficiencies.
    """
    if df.empty or LIGAND_EFFICIENCY_COLUMN not in df.columns:
        return
    efficiency = pd.to_numeric(df[LIGAND_EFFICIENCY_COLUMN], errors="coerce")
    if not efficiency.notna().any():
        return

    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Size-normalised ranking (score-derived)", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "I", 8)
    pdf.multi_cell(pdf.epw, 4, _pdf_safe(DERIVED_COLUMNS_SUMMARY), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    bias_note = score_size_bias_note(df)
    if bias_note:
        pdf.set_text_color(*_WARN_RGB)
        pdf.multi_cell(pdf.epw, 4, _pdf_safe(bias_note), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_text_color(*_INK_RGB)
    pdf.ln(1)

    ranked = df.assign(_le=efficiency).sort_values("_le", ascending=False, na_position="last")
    _render_declared_table(pdf, derived_table_spec("metrics_table"), ranked)


def _render_pose_validity_section(pdf: FPDF, df: pd.DataFrame) -> None:
    """Report, by name, every pose in this report that is not physically possible.

    The hit table above already glyphs the failing rows, but a glyph can be
    read past. This section states the count in a sentence and then names each
    failing compound and the checks it failed, so a reader who skims the table
    still cannot carry a bad pose into a slide deck without having been told.

    A clean run gets a sentence too: "we checked and they pass" is what makes
    the absence of this section meaningful rather than ambiguous.
    """
    from docking_pro.pipeline.pose_validity import (
        POSE_INVALID_EXPLANATION,
        POSE_INVALID_MARKER,
        failures_by_ligand,
        failure_labels,
        summarize_frame,
    )

    summary = summarize_frame(df)
    sentence = summary.sentence()
    if sentence is None and not summary.unchecked:
        return

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Pose physical validity", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 9)
    if sentence:
        pdf.multi_cell(pdf.epw, 4.5, _pdf_safe(sentence), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    if summary.unchecked:
        pdf.multi_cell(
            pdf.epw,
            4.5,
            _pdf_safe(
                f"{summary.unchecked} pose(s) were not checked. Unchecked is not a pass: "
                "nothing is known about whether those poses are physically possible."
            ),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )

    # The per-row verdict, as a table built from the registry declarations.
    # The prose above says how many failed and the glyph marks them in the hit
    # table, but neither prints what each row actually holds: before this, the
    # PDF explained what Pose_Validity_Failures and Pose_Strain_kcal_mol mean
    # and never showed either, nor Pose_Valid (D3 - and the audit's matrix
    # recorded all three as present, which is why the conformance test probes
    # for values and not for column names).
    spec = derived_table_spec("pose_validity_table")
    valued = [column for _, column in spec.derived_cells if column in df.columns]
    if valued:
        rows = df[df[valued].notna().any(axis=1)]
        if not rows.empty:
            pdf.ln(1)
            pdf.set_font("Helvetica", "I", 8)
            pdf.multi_cell(
                pdf.epw,
                4,
                _pdf_safe(
                    "Per-pose verdict. A blank Pose OK means the pose was not checked, "
                    "which is not a pass; strain is a heuristic estimate and is "
                    "deliberately not part of the verdict."
                ),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
            _render_declared_table(pdf, spec, rows)

    flagged = failures_by_ligand(df, ligand_column="Ligand_ID")
    if not flagged:
        return
    pdf.ln(1)
    pdf.set_font("Helvetica", "B", 9)
    pdf.multi_cell(pdf.epw, 4.5, _pdf_safe(POSE_INVALID_MARKER), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 8)
    for name, failures in sorted(flagged.items()):
        pdf.multi_cell(
            pdf.epw,
            4,
            # "BADPOSE_1: no internal steric clash" reads as a property of
            # the pose; it is the check the pose FAILED. The marker heading
            # above is a verdict on the pose, not on these lines.
            _pdf_safe(f"  {name} - failed: {'; '.join(failure_labels(failures))}"),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
    pdf.set_font("Helvetica", "I", 7)
    pdf.multi_cell(
        pdf.epw, 4, _pdf_safe(POSE_INVALID_EXPLANATION), new_x=XPos.LMARGIN, new_y=YPos.NEXT
    )


def _pose_validity_glyph(row: pd.Series) -> str:
    """The glyph appended to a hit-table ligand name when its pose failed.

    Kept as a thin alias: the implementation moved to ``export.pose_marks`` so that
    every surface rendering a hit list marks a failing pose the same way.
    """
    from docking_pro.export.pose_marks import pose_validity_glyph

    return pose_validity_glyph(row)


def _render_diversity_section(pdf: FPDF, df: pd.DataFrame) -> None:
    """Show the scaffold and cluster values, not only what they mean.

    D3: the PDF printed a caption for every scaffold-diversity column -
    including the sentence explaining that "Cluster 1 is the largest, and IDs
    are assigned by size then canonical SMILES" - and never showed one. The
    columns had values in the CSV, the Excel sheet and the API payload
    throughout; the PDF was the single surface that defined a column and then
    showed nothing.

    The table is a readout of the hit list in front of the reader, not a
    ranking: ``Cluster_Size`` counts the exported rows, so it changes with the
    export scope, and a high ``Tanimoto_To_Reference`` means the hit
    rediscovers the known binder rather than that it is better.
    """
    spec = derived_table_spec("diversity_table")
    present = [column for _, column in spec.derived_cells if column in df.columns]
    if df.empty or not present:
        return
    rows = df[df[present].notna().any(axis=1)]
    if rows.empty:
        return

    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Scaffold diversity", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "I", 8)
    pdf.multi_cell(
        pdf.epw,
        4,
        _pdf_safe(
            "Structural grouping of the rows in this report, not a ranking and not a "
            "medicinal-chemistry series definition. Cluster sizes count the exported "
            "rows and change with the export scope; similarity to the reference ligand "
            "is a novelty readout, in which neither direction is better. Full values, "
            "untruncated, are in the CSV and Excel exports."
        ),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(1)
    _render_declared_table(pdf, spec, rows)


def _render_derived_definitions_section(pdf: FPDF) -> None:
    """Print every registry caption, so no derived column travels uncaptioned."""
    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Derived column definitions", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 8)
    for line in derived_columns_block().splitlines():
        pdf.multi_cell(pdf.epw, 4.5, _pdf_safe(line), new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def _render_admet_section(pdf: FPDF, df: pd.DataFrame) -> None:
    if not get_tier_manager().is_feature_enabled(Feature.ADMET_DASHBOARD):
        return

    # Keep heading + caption + first content block together (avoid orphan title).
    caption = _pdf_safe(ADMET_HEURISTIC_CAPTION)
    caption_lines = max(1, int(pdf.get_string_width(caption) / max(pdf.epw, 1.0)) + 1)
    preamble_h = 4 + 8 + (caption_lines * 4) + 1 + 6
    if pdf.will_page_break(preamble_h):
        pdf.add_page()
    else:
        pdf.ln(4)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "ADMET heuristics (not predictions)", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "I", 7)
    pdf.multi_cell(pdf.epw, 4, caption, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1)

    if df.empty or not _admet_dataframe_has_values(df):
        pdf.set_font("Helvetica", "", 8)
        pdf.cell(0, 6, "No ADMET data for this run.", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        return

    pdf.set_font("Helvetica", "B", 7)
    for (header, _), width in zip(_ADMET_TABLE_COLUMNS, _ADMET_TABLE_WIDTHS):
        pdf.cell(width, 6, header, border="B")
    pdf.ln()

    pdf.set_font("Helvetica", "", 7)
    for _, row in sort_export_dataframe(df).head(12).iterrows():
        if pdf.will_page_break(6):
            pdf.add_page()
            pdf.set_font("Helvetica", "B", 7)
            for (header, _), width in zip(_ADMET_TABLE_COLUMNS, _ADMET_TABLE_WIDTHS):
                pdf.cell(width, 6, header, border="B")
            pdf.ln()
            pdf.set_font("Helvetica", "", 7)
        for (_, column), width in zip(_ADMET_TABLE_COLUMNS, _ADMET_TABLE_WIDTHS):
            pdf.cell(width, 6, _admet_cell(row.get(column)), border="B")
        pdf.ln()
        pdf.set_x(pdf.l_margin)


def _score_band(
    score: float | None,
    scoring_engine: str | None = None,
    record: Mapping[str, Any] | None = None,
) -> str:
    from docking_pro.export.report_export import _binder_band

    return _binder_band(score, scoring_engine, record=record)


_PLIP_TYPE_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("H_Bond_Residues", "Hb", "H-bond"),
    ("Hydrophobic_Residues", "Hy", "Hydrophobic"),
    ("Pi_Stacking_Residues", "Pi", "Pi-stack"),
    ("Salt_Bridge_Residues", "Sa", "Salt"),
    ("Halogen_Residues", "Ha", "Halogen"),
    ("Water_Bridge_Residues", "Wa", "Water"),
    ("Metal_Residues", "Me", "Metal"),
)

# What the PDF PRINTS for a type, where it differs from the key the pipeline writes into
# ``Key_Interactions_PLIP`` ("H-bond:"). Latin-1 only (core PDF fonts). PLIP detects these
# contacts by distance and geometry, so they are candidates, and 4.1 A is the
# donor-acceptor cutoff it applies (owner decision, KNOWN-PROBLEMS #3).
_PLIP_DISPLAY_LABELS: dict[str, str] = {
    "H_Bond_Residues": "H-bond candidate (donor-acceptor <= 4.1 A)",
}

# Maestro Ligand Interaction Diagram default neighborhood is ~4 A.
# We keep every residue within this cutoff (no count cap).
PLIP_PDF_DISTANCE_CUTOFF_A = 4.0
PLIP_PDF_CUTOFF_CHOICES_A = (3.5, 4.0, 5.0, 6.0)

_PLIP_DIST_RE = re.compile(r"\((?P<dist>\d+(?:\.\d+)?)\s*A\)", re.IGNORECASE)


def resolve_plip_pdf_cutoff(cutoff_a: float | None = None) -> float:
    """Normalize a PDF PLIP distance cutoff to an allowed choice (Angstroms)."""
    if cutoff_a is None:
        return PLIP_PDF_DISTANCE_CUTOFF_A
    value = float(cutoff_a)
    for allowed in PLIP_PDF_CUTOFF_CHOICES_A:
        if abs(value - allowed) < 1e-6:
            return allowed
    choices = ", ".join(f"{c:.1f}" for c in PLIP_PDF_CUTOFF_CHOICES_A)
    raise ValueError(f"plip_cutoff_a must be one of: {choices}")


def _plip_residue_tokens(value: object) -> list[str]:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return []
    text = str(value).strip()
    if not text or text.lower() in {"none", "nan", "n/a"}:
        return []
    return [tok.strip() for tok in text.replace(";", ",").split(",") if tok.strip()]


def _plip_token_distance(token: str) -> float | None:
    match = _PLIP_DIST_RE.search(token)
    if not match:
        return None
    try:
        return float(match.group("dist"))
    except ValueError:
        return None


def _plip_filter_by_distance(
    tokens: list[str],
    *,
    cutoff_a: float = PLIP_PDF_DISTANCE_CUTOFF_A,
) -> list[str]:
    """Keep residues within ``cutoff_a`` (Maestro-style). No count cap.

    Tokens without a distance annotation are kept (typed PLIP contacts that
    already passed detection rules).
    """
    kept: list[tuple[float, str]] = []
    undated: list[str] = []
    for token in tokens:
        dist = _plip_token_distance(token)
        if dist is None:
            undated.append(token)
        elif dist <= cutoff_a:
            kept.append((dist, token))
    kept.sort(key=lambda item: item[0])
    return [tok for _, tok in kept] + undated


def _plip_residues_for_type(
    row: pd.Series,
    column: str,
    label: str,
    *,
    cutoff_a: float = PLIP_PDF_DISTANCE_CUTOFF_A,
) -> list[str]:
    residues = _plip_residue_tokens(row.get(column))
    if not residues:
        raw = str(row.get("Key_Interactions_PLIP") or "")
        # The text written by the pipeline says "H-bond:"; a later run may write the
        # printed label instead, so accept either.
        for name in (label, _PLIP_DISPLAY_LABELS.get(column, label)):
            marker = f"{name}:"
            if marker.lower() in raw.lower():
                idx = raw.lower().find(marker.lower())
                chunk = raw[idx + len(marker) :]
                chunk = chunk.split(";")[0]
                residues = _plip_residue_tokens(chunk)
                break
    return _plip_filter_by_distance(residues, cutoff_a=cutoff_a)


def _plip_compact_counts(
    row: pd.Series,
    *,
    cutoff_a: float = PLIP_PDF_DISTANCE_CUTOFF_A,
) -> str:
    """Short PLIP summary for the top-results table cell (counts within cutoff)."""
    parts: list[str] = []
    for column, short, label in _PLIP_TYPE_COLUMNS:
        residues = _plip_residues_for_type(row, column, label, cutoff_a=cutoff_a)
        if residues:
            parts.append(f"{short}:{len(residues)}")
    if parts:
        return " ".join(parts)
    if not plip_cell_is_empty(row.get("Key_Interactions_PLIP")):
        return "yes"
    return "n/a"


def _plip_detail_line(
    row: pd.Series,
    *,
    cutoff_a: float = PLIP_PDF_DISTANCE_CUTOFF_A,
) -> str | None:
    """Wrapped detail line: all residues within the distance cutoff (no count cap)."""
    chunks: list[str] = []
    for column, _short, label in _PLIP_TYPE_COLUMNS:
        residues = _plip_residues_for_type(row, column, label, cutoff_a=cutoff_a)
        if not residues:
            continue
        chunks.append(f"{_PLIP_DISPLAY_LABELS.get(column, label)}: {', '.join(residues)}")
    if chunks:
        return "; ".join(chunks)
    raw = str(row.get("Key_Interactions_PLIP") or "").strip()
    if not plip_cell_is_empty(raw):
        filtered_chunks: list[str] = []
        for section in raw.split(";"):
            section = section.strip()
            if not section:
                continue
            if ":" in section:
                sec_label, body = section.split(":", 1)
                kept = _plip_filter_by_distance(_plip_residue_tokens(body), cutoff_a=cutoff_a)
                if kept:
                    filtered_chunks.append(f"{sec_label.strip()}: {', '.join(kept)}")
            else:
                kept = _plip_filter_by_distance(_plip_residue_tokens(section), cutoff_a=cutoff_a)
                if kept:
                    filtered_chunks.append(", ".join(kept))
        return "; ".join(filtered_chunks) if filtered_chunks else None
    return None


def _fit_text(pdf: FPDF, text: str, width: float) -> str:
    """Truncate ``text`` so it fits inside ``width`` for the current font."""
    safe = _pdf_safe(text)
    if not safe:
        return ""
    if pdf.get_string_width(safe) <= width - 1.0:
        return safe
    ellipsis = "..."
    while safe and pdf.get_string_width(safe + ellipsis) > width - 1.0:
        safe = safe[:-1]
    return (safe + ellipsis) if safe else ellipsis


def _render_plip_details_section(
    pdf: FPDF,
    sorted_df: pd.DataFrame,
    *,
    cutoff_a: float = PLIP_PDF_DISTANCE_CUTOFF_A,
) -> None:
    """Detail block under the top table — wrapped text, distance-filtered."""
    details: list[tuple[str, str]] = []
    for _, row in sorted_df.head(25).iterrows():
        line = _plip_detail_line(row, cutoff_a=cutoff_a)
        if not line:
            continue
        ligand = _pdf_safe(str(row.get("Ligand_ID", ""))[:40])
        target = _pdf_safe(str(row.get("Target", ""))[:40])
        details.append((f"{ligand} @ {target}", line))
    if not details:
        return

    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "PLIP interaction details", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "I", 7)
    pdf.multi_cell(
        pdf.epw,
        3.5,
        _pdf_safe(
            f"Counts in the table above (Hb/Hy/Pi/...). Residues below are within "
            f"{cutoff_a:.1f} A of the ligand (Maestro-style cutoff); "
            "no per-type count cap. Full unfiltered lists remain in CSV/Excel."
        ),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(1)
    for header, body in details:
        pdf.set_font("Helvetica", "B", 8)
        pdf.multi_cell(pdf.epw, 4, header, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font("Helvetica", "", 8)
        pdf.multi_cell(pdf.epw, 4, _pdf_safe(body), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(1)


def _heuristic_band(row: pd.Series) -> str:
    """Read the same Heuristic_Binder_Band value used in the CSV/Excel export.

    Falls back to recomputing the band from the docking score only when the
    column is missing, so the PDF never drifts from the tabular exports.
    """
    band = row.get("Heuristic_Binder_Band")
    if band is not None and not (isinstance(band, float) and pd.isna(band)):
        return str(band)
    # The whole row, not just its engine label: the band is decided by what
    # the row holds (see report_export._row_is_on_the_vina_band_scale), so the
    # PDF cannot reach a different verdict from the CSV for the same row.
    return _score_band(
        row.get("Docking_Score_kcal_mol"), row.get("Scoring_Engine"), record=row
    )


def _embed_figure(pdf: FPDF, image_path: Path, title: str, max_width: float | None = None) -> None:
    """Embed a titled figure, keeping the title on the same page as the image.

    fpdf auto page-break moves oversized images to the next page but leaves the
    title behind — which produced large empty gaps under affinity/PLIP headings.
    Scale to ``epw`` (mm) and fit within the remaining page when needed.
    """
    if not image_path.is_file():
        return
    from fpdf.image_parsing import get_img_info

    title_h = 8.0
    gap = 4.0
    width = min(max_width if max_width is not None else pdf.epw, pdf.epw)
    info = get_img_info(str(image_path))
    img_w = float(info["w"])
    img_h = float(info["h"])
    if img_w <= 0 or img_h <= 0:
        return
    height = width * img_h / img_w
    # Leave room for title + gap on a fresh page if we must scale down.
    max_height = pdf.h - pdf.t_margin - pdf.b_margin - title_h - gap
    if height > max_height:
        height = max_height
        width = height * img_w / img_h
        width = min(width, pdf.epw)

    needed = title_h + height + gap
    if pdf.will_page_break(needed):
        pdf.add_page()

    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, title_h, title, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.image(str(image_path), w=width, h=height)
    pdf.ln(gap)


def _first_scoped_figure(directory: Path, glob_pattern: str, name_suffix: str, targets: set[str]) -> Path | None:
    """Return the first figure in ``directory`` whose target name is in ``targets``.

    Figures are named ``{target}{name_suffix}``. The previous implementation
    picked whichever file happened to sort first alphabetically in the
    directory, with no regard for which target(s) the exported report scope
    actually covers — so a report about Target B could embed Target A's plot
    purely because "A" sorts before "B" (H-09). Restricting candidates to the
    exported targets ensures the embedded figure always matches the report.
    """
    if not targets or not directory.is_dir():
        return None
    for candidate in sorted(directory.glob(glob_pattern)):
        target_guess = candidate.name[: -len(name_suffix)] if candidate.name.endswith(name_suffix) else candidate.stem
        if target_guess in targets:
            return candidate
    return None


def _render_run_caveats_section(pdf: FPDF, run_id: str | None) -> None:
    """Render a compact 'Run caveats' section (grouped warnings, not a wall of text)."""
    lines = run_caveats_lines(build_run_caveats(run_id))
    if not lines:
        return
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_text_color(*_WARN_RGB)
    pdf.cell(
        0,
        7,
        f"Run notes ({len(lines)}) - skim before relying on results",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.set_text_color(*_INK_RGB)
    pdf.set_font("Helvetica", "", 8)
    for line in lines:
        pdf.multi_cell(pdf.epw, 4.5, _pdf_safe(f"- {line}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)


def _scoped_summary_text(df: pd.DataFrame, view_scope: str, selected_run_id: str | None) -> str:
    if view_scope == "all" or df.empty:
        summary_path = rel("results", "docking_summary_report.txt")
        if not summary_path.is_file():
            summary_path = rel("results", "summary_report.txt")
        return summary_path.read_text(encoding="utf-8") if summary_path.is_file() else "No summary report yet."

    run_label = resolve_scope_run_id(view_scope, selected_run_id, df) or "latest"
    lines = [f"Scoped results summary (run: {run_label})", ""]
    sorted_df = sort_export_dataframe(df)
    for _, row in sorted_df.head(25).iterrows():
        score = row.get("Docking_Score_kcal_mol")
        score_txt = f"{score:.2f}" if score is not None and not pd.isna(score) else "n/a"
        lines.append(
            f"  {row.get('Ligand_ID')} @ {row.get('Target')}: {score_txt} kcal/mol ({_heuristic_band(row)})"
        )
    if len(sorted_df) > 25:
        lines.append(f"  ... and {len(sorted_df) - 25} more row(s)")
    return "\n".join(lines)


def build_pdf_report(
    project_name: str | None = None,
    *,
    view_scope: str = "all",
    selected_run_id: str | None = None,
    timezone_name: str | None = None,
    plip_cutoff_a: float | None = None,
) -> bytes:
    """Build a PDF report with summary text, top poses, ADMET, PLIP, and optional figures."""
    project = project_name or "Arene Docking Run"
    plip_cutoff = resolve_plip_pdf_cutoff(plip_cutoff_a)
    df = build_export_dataframe(view_scope=view_scope, selected_run_id=selected_run_id)
    summary_text = _scoped_summary_text(df, view_scope, selected_run_id)

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    # Same look as the app: ink text and light hairline rules under table rows,
    # rather than black text in a full box grid.
    pdf.set_text_color(*_INK_RGB)
    pdf.set_draw_color(*_RULE_RGB)
    pdf.set_line_width(0.2)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "Arene Docking Report", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 11)
    # 03#7: core Helvetica is Latin-1 only, so "PI3Kα screen" or "β-lactamase"
    # made fpdf2 raise and the whole report came back a 500. Every other user
    # string in this file already goes through _pdf_safe; this one did not.
    pdf.cell(0, 8, _pdf_safe(f"Project: {project}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    manifest_run_id = resolve_scope_run_id(view_scope, selected_run_id, df)
    if view_scope == "all":
        metadata = build_export_metadata(run_id="all", timezone_name=timezone_name)
        pdf.cell(0, 8, f"Arene Docking version: {metadata['app_version']}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.cell(0, 8, f"License tier: {metadata['tier']}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.cell(0, 8, "Run ID: (all runs / campaign)", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.cell(0, 8, f"Generated: {metadata['generated_at']}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font("Helvetica", "I", 8)
        pdf.multi_cell(
            pdf.epw,
            4.5,
            _pdf_safe(
                "Note: caveats and seed metadata may reflect the latest run for reference only; "
                "this report aggregates results across the campaign."
            ),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.set_font("Helvetica", "", 11)
        # Seed / caveats still use latest as a reference pointer, never as THE run id.
        ref_run_id = latest_run_id()
        if ref_run_id:
            run_dir = rel("runs", ref_run_id)
            manifest_path = run_dir / "manifest.json"
            if manifest_path.is_file():
                try:
                    import json

                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                    seed = manifest.get("random_seed") or (manifest.get("inputs") or {}).get("random_seed")
                    if seed is not None:
                        pdf.cell(
                            0,
                            8,
                            f"Latest-run random seed (reference): {seed}",
                            new_x=XPos.LMARGIN,
                            new_y=YPos.NEXT,
                        )
                except (OSError, json.JSONDecodeError):
                    pass
        pdf.ln(4)
        _render_run_caveats_section(pdf, ref_run_id)
    else:
        metadata = build_export_metadata(run_id=manifest_run_id, timezone_name=timezone_name)
        pdf.cell(0, 8, f"Arene Docking version: {metadata['app_version']}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.cell(0, 8, f"License tier: {metadata['tier']}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.cell(0, 8, f"Run ID: {metadata['run_id']}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.cell(0, 8, f"Generated: {metadata['generated_at']}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        if manifest_run_id:
            run_dir = rel("runs", manifest_run_id)
            manifest_path = run_dir / "manifest.json"
            if manifest_path.is_file():
                try:
                    import json

                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                    seed = manifest.get("random_seed") or (manifest.get("inputs") or {}).get("random_seed")
                    if seed is not None:
                        pdf.cell(0, 8, f"Random seed: {seed}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                except (OSError, json.JSONDecodeError):
                    pass
        pdf.ln(4)

        _render_run_caveats_section(pdf, manifest_run_id)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Executive summary", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "I", 8)
    pdf.multi_cell(pdf.epw, 4.5, _pdf_safe(SCORE_DISCLAIMER), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1)
    pdf.set_font("Helvetica", "", 9)
    for line in summary_text.splitlines()[:40]:
        safe_line = _pdf_safe(line).strip()
        if not safe_line:
            pdf.ln(5)
            continue
        pdf.multi_cell(pdf.epw, 5, safe_line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3)

    if get_tier_manager().is_feature_enabled(Feature.PDF_EMBEDDED_FIGURES):
        scoped_targets = set(df["Target"].astype(str)) if not df.empty and "Target" in df.columns else set()
        if view_scope == "all":
            # The cached PNGs are the only figures that exist, and they always
            # reflect the full additive campaign per target — safe to embed
            # only for the "all runs" scope, and only for targets actually in
            # this export (see _first_scoped_figure).
            figures_dir = rel("figures")
            plots_dir = rel("results", "plots")
            affinity = _first_scoped_figure(figures_dir, "*_affinities.png", "_affinities.png", scoped_targets)
            heatmap = _first_scoped_figure(
                plots_dir, "*interaction_heatmap*.png", "_interaction_heatmap.png", scoped_targets
            )
            if affinity or heatmap:
                pdf.add_page()
                pdf.set_font("Helvetica", "B", 12)
                pdf.cell(0, 8, "Key figures", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                if affinity:
                    _embed_figure(pdf, affinity, "Docking score profile")
                if heatmap:
                    _embed_figure(pdf, heatmap, "PLIP interaction heatmap")
        elif scoped_targets:
            # For "latest"/"selected" scope, the cached campaign-wide figures
            # would show ligands/runs outside this export's scope, so they are
            # intentionally omitted rather than silently shown (H-09).
            pdf.set_font("Helvetica", "B", 12)
            pdf.cell(0, 8, "Key figures", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.set_font("Helvetica", "I", 9)
            pdf.multi_cell(
                pdf.epw,
                5,
                _pdf_safe(
                    "Affinity/interaction figures reflect the full campaign and are only embedded "
                    "for the 'All runs' export scope. Export with 'All runs' selected to include them."
                ),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
            pdf.ln(2)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Top docking results", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "B", 8)
    headers = ["Ligand", "Target", "Score", "Heuristic band", "PLIP counts"]
    widths = [36, 36, 18, 34, 56]
    for header, width in zip(headers, widths):
        pdf.cell(width, 6, header, border="B")
    pdf.ln()

    pdf.set_font("Helvetica", "", 8)
    sorted_df = sort_export_dataframe(df) if not df.empty else df
    if df.empty:
        pdf.cell(0, 6, "No docking results available.", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    else:
        for _, row in sorted_df.head(25).iterrows():
            score = row.get("Docking_Score_kcal_mol")
            cells = [
                _fit_text(
                    pdf,
                    f"{row.get('Ligand_ID', '')}{_pose_validity_glyph(row)}",
                    widths[0],
                ),
                _fit_text(pdf, str(row.get("Target", "")), widths[1]),
                f"{score:.2f}" if score is not None and not pd.isna(score) else "n/a",
                _fit_text(pdf, _heuristic_band(row), widths[3]),
                _fit_text(pdf, _plip_compact_counts(row, cutoff_a=plip_cutoff), widths[4]),
            ]
            for value, width in zip(cells, widths):
                pdf.cell(width, 6, value, border="B")
            pdf.ln()
            pdf.set_x(pdf.l_margin)
        _render_plip_details_section(pdf, sorted_df, cutoff_a=plip_cutoff)

    _render_pose_validity_section(pdf, sorted_df if not df.empty else df)

    _render_derived_metrics_section(pdf, sorted_df if not df.empty else df)

    _render_diversity_section(pdf, sorted_df if not df.empty else df)

    _render_admet_section(pdf, df)

    _render_derived_definitions_section(pdf)

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Limitations", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 8)
    for line in limitations_block().splitlines():
        pdf.multi_cell(pdf.epw, 5, _pdf_safe(line), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    buffer = BytesIO()
    pdf.output(buffer)
    return buffer.getvalue()


def export_pdf_bytes(project_name: str | None = None, **kwargs) -> bytes:
    return build_pdf_report(project_name, **kwargs)

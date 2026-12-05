"""Markdown / PDF export for BenchmarkReport (Chat 3).

Reuse FPDF style from ``docking_pro.export.pdf_export`` when implementing PDF.
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from docking_pro.benchmark.demo_data import DEMO_BANNER
from docking_pro.benchmark.report import BenchmarkReport
from docking_pro.export.pdf_export import _pdf_safe

# Short banner for demo exports (Markdown + PDF top line).
_DEMO_EXPORT_BANNER = "DEMO DATA — not a customer assay"


def _fmt_metric(value: float | None, digits: int = 3) -> str:
    if value is None:
        return "N/A"
    try:
        f = float(value)
    except (TypeError, ValueError):
        return "N/A"
    return f"{f:.{digits}f}"


def report_to_markdown(report: BenchmarkReport) -> str:
    """Render ``BenchmarkReport`` as Markdown text.

    Includes demo banner when ``report.is_demo``, metrics, counts, optional
    redock block, and the fixed disclaimer.
    """
    lines: list[str] = []

    if report.is_demo:
        lines.append(f"> **{_DEMO_EXPORT_BANNER}**")
        lines.append(f">")
        lines.append(f"> {DEMO_BANNER}")
        lines.append("")

    lines.append("# Benchmark / enrichment report")
    lines.append("")
    lines.append(f"- **Created:** {report.created_at or 'n/a'}")
    lines.append(f"- **Source:** {report.source}")
    if report.target_name:
        lines.append(f"- **Target:** {report.target_name}")
    if report.run_id:
        lines.append(f"- **Run ID:** {report.run_id}")
    lines.append(f"- **Demo data:** {'yes' if report.is_demo else 'no'}")
    lines.append("")

    lines.append("## Counts")
    lines.append("")
    lines.append(f"| Metric | Value |")
    lines.append(f"| --- | --- |")
    lines.append(f"| Compounds | {report.n_compounds} |")
    lines.append(f"| Actives | {report.n_actives} |")
    lines.append(f"| Decoys | {report.n_decoys} |")
    lines.append("")

    ef_pct = int(round(float(report.ef_fraction) * 100))
    lines.append("## Enrichment metrics")
    lines.append("")
    lines.append(f"| Metric | Value |")
    lines.append(f"| --- | --- |")
    lines.append(f"| ROC-AUC | {_fmt_metric(report.roc_auc)} |")
    lines.append(f"| EF @ 1% | {_fmt_metric(report.ef_1pct, 2)} |")
    lines.append(f"| EF @ {ef_pct}% | {_fmt_metric(report.ef_xpct, 2)} |")
    lines.append("")

    if report.redock:
        lines.append("## Redock summary")
        lines.append("")
        rd = report.redock
        lines.append(f"- **Target:** {rd.get('target_name', 'n/a')}")
        lines.append(f"- **Status:** {rd.get('status', 'n/a')}")
        rmsd = rd.get("rmsd_angstrom")
        rmsd_txt = _fmt_metric(float(rmsd), 2) if rmsd is not None else "n/a"
        lines.append(f"- **RMSD (Å):** {rmsd_txt}")
        if rd.get("detail"):
            lines.append(f"- **Detail:** {rd['detail']}")
        if rd.get("checked_at"):
            lines.append(f"- **Checked at:** {rd['checked_at']}")
        lines.append("")

    lines.append("## Disclaimer")
    lines.append("")
    lines.append(report.disclaimer or "")
    lines.append("")
    lines.append(
        "Enrichment metrics support structure-based triage and demo trust — "
        "they are **not** clinical validation or calibrated binding affinities "
        "(Kd/IC50). See `docs/SCIENTIFIC_LIMITATIONS.md`."
    )
    lines.append("")

    return "\n".join(lines)


def report_to_pdf_bytes(report: BenchmarkReport) -> bytes:
    """Render ``BenchmarkReport`` as PDF bytes (FPDF / Helvetica).

    Simple layout: optional demo banner, title, counts, metrics, optional
    redock, disclaimer.
    """
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    if report.is_demo:
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(180, 0, 0)
        pdf.multi_cell(
            pdf.epw,
            6,
            _pdf_safe(_DEMO_EXPORT_BANNER),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.set_font("Helvetica", "I", 8)
        pdf.multi_cell(
            pdf.epw,
            4.5,
            _pdf_safe(DEMO_BANNER),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.set_text_color(0, 0, 0)
        pdf.ln(2)

    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "Benchmark / enrichment report", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_font("Helvetica", "", 10)
    meta_lines = [
        f"Created: {report.created_at or 'n/a'}",
        f"Source: {report.source}",
    ]
    if report.target_name:
        meta_lines.append(f"Target: {report.target_name}")
    if report.run_id:
        meta_lines.append(f"Run ID: {report.run_id}")
    meta_lines.append(f"Demo data: {'yes' if report.is_demo else 'no'}")
    for line in meta_lines:
        pdf.cell(0, 6, _pdf_safe(line), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Counts", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 10)
    for label, value in (
        ("Compounds", report.n_compounds),
        ("Actives", report.n_actives),
        ("Decoys", report.n_decoys),
    ):
        pdf.cell(0, 6, f"{label}: {value}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)

    ef_pct = int(round(float(report.ef_fraction) * 100))
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Enrichment metrics", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 10)
    for label, value, digits in (
        ("ROC-AUC", report.roc_auc, 3),
        ("EF @ 1%", report.ef_1pct, 2),
        (f"EF @ {ef_pct}%", report.ef_xpct, 2),
    ):
        pdf.cell(
            0,
            6,
            _pdf_safe(f"{label}: {_fmt_metric(value, digits)}"),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
    pdf.ln(2)

    if report.redock:
        rd = report.redock
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, "Redock summary", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font("Helvetica", "", 10)
        rmsd = rd.get("rmsd_angstrom")
        rmsd_txt = _fmt_metric(float(rmsd), 2) if rmsd is not None else "n/a"
        for line in (
            f"Target: {rd.get('target_name', 'n/a')}",
            f"Status: {rd.get('status', 'n/a')}",
            f"RMSD (A): {rmsd_txt}",
        ):
            pdf.cell(0, 6, _pdf_safe(line), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        if rd.get("detail"):
            pdf.multi_cell(
                pdf.epw,
                5,
                _pdf_safe(f"Detail: {rd['detail']}"),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
        if rd.get("checked_at"):
            pdf.cell(
                0,
                6,
                _pdf_safe(f"Checked at: {rd['checked_at']}"),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
        pdf.ln(2)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Disclaimer", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "I", 8)
    pdf.multi_cell(
        pdf.epw,
        4.5,
        _pdf_safe(report.disclaimer or ""),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(1)
    pdf.set_font("Helvetica", "", 8)
    pdf.multi_cell(
        pdf.epw,
        4.5,
        _pdf_safe(
            "Enrichment metrics support structure-based triage and demo trust — "
            "they are not clinical validation or calibrated binding affinities "
            "(Kd/IC50). See docs/SCIENTIFIC_LIMITATIONS.md."
        ),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    buffer = BytesIO()
    pdf.output(buffer)
    return buffer.getvalue()


def to_markdown(report: BenchmarkReport) -> str:
    """Alias for ``report_to_markdown`` (public package API)."""
    return report_to_markdown(report)


def to_pdf(report: BenchmarkReport, path: str | Path) -> Path:
    """Write ``BenchmarkReport`` as a PDF file; return the output path."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(report_to_pdf_bytes(report))
    return out

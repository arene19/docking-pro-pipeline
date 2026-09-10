"""Tests for PDF report export.

These tests parse the actual rendered PDF text (via ``pypdf``) rather than
only checking the ``%PDF`` magic bytes, so regressions like P7-004 (wrong
ADMET column names) and P7-005/P7-006 (missing disclaimers, inconsistent
heuristic-band labeling) are caught by CI.
"""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
from pypdf import PdfReader

from docking_pro.export.limitations import LIMITATIONS_BULLETS, SCORE_DISCLAIMER, build_export_metadata
from docking_pro.export.pdf_export import _first_scoped_figure, _pdf_safe, build_pdf_report
from docking_pro.licensing.tier_manager import Feature

# Minimal valid 1x1 pixel PNG, used so fpdf2's pdf.image() can decode a real
# (tiny) image when a test needs an on-disk figure to actually be embedded.
_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _pdf_text(pdf_bytes: bytes) -> str:
    """Extract concatenated text from every page of a PDF report."""
    reader = PdfReader(BytesIO(pdf_bytes))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def test_pdf_safe_replaces_unicode_dashes() -> None:
    assert "?" not in _pdf_safe("BETA_SMOKE_TEST — SUMMARY REPORT")
    assert "BETA_SMOKE_TEST - SUMMARY REPORT" in _pdf_safe("BETA_SMOKE_TEST — SUMMARY REPORT")


def test_build_export_metadata_local_timezone(monkeypatch) -> None:
    from datetime import datetime, timezone

    meta = build_export_metadata(
        run_id="run_x",
        generated_at=datetime(2026, 7, 7, 13, 36, 0, tzinfo=timezone.utc),
        timezone_name="Europe/Berlin",
    )
    assert "15:36:00" in meta["generated_at"]
    assert "Europe/Berlin" in meta["generated_at"] or "UTC+02" in meta["generated_at"]


@patch("docking_pro.export.pdf_export.build_export_dataframe")
@patch("docking_pro.export.pdf_export.rel")
def test_build_pdf_report_multiple_admet_rows(mock_rel, mock_export_df, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PdfTest")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    results_dir = tmp_path / "workspaces" / "PdfTest" / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    summary_path = results_dir / "summary_report.txt"
    summary_path.write_text("BETA_SMOKE_TEST — SUMMARY REPORT\nDocking summary line one.\n", encoding="utf-8")

    mock_rel.side_effect = lambda *parts: tmp_path / "workspaces" / "PdfTest" / Path(*parts)

    mock_export_df.return_value = pd.DataFrame(
        [
            {
                "Ligand_ID": "warfarin_S",
                "Target": "VKORC1_Human",
                "Docking_Score_kcal_mol": -8.06,
                "Heuristic_Binder_Band": "Medium",
                "Key_Interactions_PLIP": "SER160",
                "MW": 218.21,
                "LogP": 1.387,
                "QED": 0.6681,
                "Lipinski_Pass": True,
                "heuristic_hERG_risk": "Low",
                "heuristic_cyp_inhibition_risk": "Medium",
                "heuristic_logS_estimate": -3.2,
            },
            {
                "Ligand_ID": "aspirin",
                "Target": "VKORC1_Human",
                "Docking_Score_kcal_mol": -7.11,
                "Heuristic_Binder_Band": "Weak",
                "Key_Interactions_PLIP": "ASN217",
                "MW": 205.19,
                "LogP": 0.74,
                "QED": 0.5388,
                "Lipinski_Pass": True,
                "heuristic_hERG_risk": "High",
                "heuristic_cyp_inhibition_risk": "Low",
                "heuristic_logS_estimate": -1.9,
            },
        ]
    )

    def _is_feature_enabled(feature: Feature) -> bool:
        return feature == Feature.ADMET_DASHBOARD

    with patch("docking_pro.export.pdf_export.get_tier_manager") as mock_tier:
        mock_tier.return_value.is_feature_enabled.side_effect = _is_feature_enabled
        pdf_bytes = build_pdf_report("PdfTest")

    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 500

    text = _pdf_text(pdf_bytes)

    assert "BETA_SMOKE_TEST - SUMMARY REPORT" in text
    assert "BETA_SMOKE_TEST ? SUMMARY REPORT" not in text

    # ADMET section renders as a table (not prose key=value lines).
    assert "ADMET heuristics (not predictions)" in text
    assert "hERG(heuristic)=" not in text
    assert "CYP(heuristic)=" not in text
    assert "logS(heuristic)=" not in text
    assert "Low" in text
    assert "High" in text
    assert "Lipinski" in text

    # P7-006: the "Heuristic band" column/header must be used (not bare
    # "Band"), and its value must come from the same Heuristic_Binder_Band
    # field as the CSV export -- not a value recomputed from the score. The
    # warfarin_S row's score (-8.06) would map to "Strong" under the
    # score-only threshold logic, so seeing "Medium" here proves the PDF is
    # reading Heuristic_Binder_Band directly.
    assert "Heuristic band" in text
    assert "Medium" in text
    assert "Weak" in text
    assert "Strong" not in text

    # P7-006: a score disclaimer must appear in the executive summary.
    assert "approximate ranking proxies" in text
    assert "not calibrated binding affinities" in text

    # P7-005: the standard limitations block must be appended as a PDF
    # section (acting as the report's closing "footer").
    assert "Limitations" in text
    assert "SCIENTIFIC_LIMITATIONS.md" in text
    for bullet in LIMITATIONS_BULLETS:
        # Extracted PDF text may wrap long bullets across lines, so compare
        # on the first several words rather than the full sentence.
        snippet = " ".join(bullet.split()[:6])
        assert snippet in text.replace("\n", " ")

    # P7-008: PDF header must include app version, tier, run_id, and local timestamp.
    assert "Arene Docking version:" in text
    assert "License tier:" in text
    assert "Run ID:" in text
    assert "Generated:" in text


@patch("docking_pro.export.pdf_export.build_export_dataframe")
@patch("docking_pro.export.pdf_export.rel")
def test_build_pdf_report_empty_dataframe_still_has_disclaimers(mock_rel, mock_export_df, tmp_path, monkeypatch) -> None:
    """Disclaimers/limitations must render even when there is no data to show."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PdfEmpty")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    results_dir = tmp_path / "workspaces" / "PdfEmpty" / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "summary_report.txt").write_text("No runs yet.\n", encoding="utf-8")
    mock_rel.side_effect = lambda *parts: tmp_path / "workspaces" / "PdfEmpty" / Path(*parts)
    mock_export_df.return_value = pd.DataFrame()

    with patch("docking_pro.export.pdf_export.get_tier_manager") as mock_tier:
        mock_tier.return_value.is_feature_enabled.return_value = False
        pdf_bytes = build_pdf_report("PdfEmpty")

    assert pdf_bytes.startswith(b"%PDF")
    text = _pdf_text(pdf_bytes)
    assert SCORE_DISCLAIMER.splitlines()[0][:40] in text.replace("\n", " ")
    assert "Limitations" in text
    assert "SCIENTIFIC_LIMITATIONS.md" in text
    assert "ADMET flags" not in text


@patch("docking_pro.export.pdf_export.build_export_dataframe")
@patch("docking_pro.export.pdf_export.rel")
def test_build_pdf_report_protein_a_integration(mock_rel, mock_export_df, tmp_path, monkeypatch) -> None:
    """P12-014: deterministic Protein_A-style PDF via tmp_path (no skip-on-missing workspace)."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "Protein_A")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    results_dir = tmp_path / "workspaces" / "Protein_A" / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "summary_report.txt").write_text("Protein_A summary\n", encoding="utf-8")
    mock_rel.side_effect = lambda *parts: tmp_path / "workspaces" / "Protein_A" / Path(*parts)
    mock_export_df.return_value = pd.DataFrame(
        [
            {
                "Ligand_ID": "aspirin",
                "Target": "VKORC1",
                "Docking_Score_kcal_mol": -7.1,
                "Heuristic_Binder_Band": "Weak",
                "Key_Interactions_PLIP": "",
            }
        ]
    )

    with patch("docking_pro.export.pdf_export.get_tier_manager") as mock_tier:
        mock_tier.return_value.is_feature_enabled.return_value = False
        pdf_bytes = build_pdf_report("Protein_A")

    assert pdf_bytes.startswith(b"%PDF")
    text = _pdf_text(pdf_bytes)
    assert "SCIENTIFIC_LIMITATIONS.md" in text


def test_build_pdf_report_with_corrupt_sidecar_csvs(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PdfCorrupt")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("PdfCorrupt")

    station_root = tmp_path / "workspaces" / "PdfCorrupt" / "results"
    station_root.mkdir(parents=True, exist_ok=True)
    (station_root / "summary_report.txt").write_text("Summary", encoding="utf-8")
    (station_root / "admet_profile.csv").write_text("bad\n csv", encoding="utf-8")
    (station_root / "interaction_profile.csv").write_text("also bad", encoding="utf-8")

    pose_dir = station_root / "docked_poses" / "TargetA"
    pose_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "ligand_name": "aspirin",
                "best_affinity": -7.0,
                "success": True,
                "target_name": "TargetA",
            }
        ]
    ).to_csv(pose_dir / "TargetA_screening_results.csv", index=False)

    with patch("docking_pro.export.pdf_export.get_tier_manager") as mock_tier:
        mock_tier.return_value.is_feature_enabled.return_value = False
        pdf_bytes = build_pdf_report("PdfCorrupt")

    assert pdf_bytes.startswith(b"%PDF")
    text = _pdf_text(pdf_bytes)
    # Docking score is present even without ADMET/PLIP sidecars, and the
    # heuristic band should be derived consistently (not left blank).
    assert "aspirin" in text
    assert "Heuristic band" in text
    assert "SCIENTIFIC_LIMITATIONS.md" in text


@patch("docking_pro.export.pdf_export.build_export_dataframe")
def test_build_pdf_report_includes_run_caveats_section(mock_export_df, tmp_path, monkeypatch) -> None:
    """Batch 14: a PDF report must surface manifest warnings so a reader
    doesn't need the live UI to know a run was degraded/skipped."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PdfCaveats")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("PdfCaveats")

    run_dir = tmp_path / "workspaces" / "PdfCaveats" / "runs" / "run_caveat_pdf"
    run_dir.mkdir(parents=True, exist_ok=True)
    import json

    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": "run_caveat_pdf",
                "status": "completed_with_errors",
                "warnings": ["OpenBabel fallback used for lig1 (Meeko failed)"],
                "workflow": {"post_dock_hbond_skips": []},
            }
        ),
        encoding="utf-8",
    )

    mock_export_df.return_value = pd.DataFrame(
        [
            {
                "Ligand_ID": "lig1",
                "Target": "TargetA",
                "Docking_Score_kcal_mol": -7.5,
                "Heuristic_Binder_Band": "Medium",
                "Key_Interactions_PLIP": "",
                "run_id": "run_caveat_pdf",
            }
        ]
    )

    with patch("docking_pro.export.pdf_export.get_tier_manager") as mock_tier:
        mock_tier.return_value.is_feature_enabled.return_value = False
        pdf_bytes = build_pdf_report(
            "PdfCaveats", view_scope="selected", selected_run_id="run_caveat_pdf"
        )

    text = _pdf_text(pdf_bytes)
    assert "Run notes" in text
    assert "OpenBabel fallback used for lig1" in text

    set_active_station(None)


@patch("docking_pro.export.pdf_export.build_export_dataframe")
def test_build_pdf_report_omits_run_caveats_section_when_clean(mock_export_df, tmp_path, monkeypatch) -> None:
    """A clean run must not show a 'Run caveats' section at all."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PdfNoCaveats")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("PdfNoCaveats")

    run_dir = tmp_path / "workspaces" / "PdfNoCaveats" / "runs" / "run_clean_pdf"
    run_dir.mkdir(parents=True, exist_ok=True)
    import json

    (run_dir / "manifest.json").write_text(
        json.dumps({"run_id": "run_clean_pdf", "status": "completed"}), encoding="utf-8"
    )

    mock_export_df.return_value = pd.DataFrame(
        [
            {
                "Ligand_ID": "lig1",
                "Target": "TargetA",
                "Docking_Score_kcal_mol": -7.5,
                "Heuristic_Binder_Band": "Medium",
                "Key_Interactions_PLIP": "",
                "run_id": "run_clean_pdf",
            }
        ]
    )

    with patch("docking_pro.export.pdf_export.get_tier_manager") as mock_tier:
        mock_tier.return_value.is_feature_enabled.return_value = False
        pdf_bytes = build_pdf_report(
            "PdfNoCaveats", view_scope="selected", selected_run_id="run_clean_pdf"
        )

    text = _pdf_text(pdf_bytes)
    assert "Run caveats" not in text

    set_active_station(None)


def test_first_scoped_figure_ignores_targets_outside_export(tmp_path) -> None:
    """H-09 regression: must not pick an unrelated target's figure just
    because it sorts first alphabetically in the directory."""
    figures_dir = tmp_path / "figures"
    figures_dir.mkdir()
    (figures_dir / "AAA_Target_affinities.png").write_bytes(b"PNG-A")
    (figures_dir / "ZZZ_Target_affinities.png").write_bytes(b"PNG-Z")

    result = _first_scoped_figure(figures_dir, "*_affinities.png", "_affinities.png", {"ZZZ_Target"})
    assert result is not None
    assert result.name == "ZZZ_Target_affinities.png"


def test_first_scoped_figure_returns_none_when_no_target_matches(tmp_path) -> None:
    figures_dir = tmp_path / "figures"
    figures_dir.mkdir()
    (figures_dir / "AAA_Target_affinities.png").write_bytes(b"PNG-A")

    assert _first_scoped_figure(figures_dir, "*_affinities.png", "_affinities.png", {"Unrelated_Target"}) is None
    assert _first_scoped_figure(figures_dir, "*_affinities.png", "_affinities.png", set()) is None


@patch("docking_pro.export.pdf_export.build_export_dataframe")
@patch("docking_pro.export.pdf_export.rel")
def test_build_pdf_report_embeds_only_exported_targets_figure(mock_rel, mock_export_df, tmp_path, monkeypatch) -> None:
    """H-09 regression: with multiple targets' cached plots on disk, the PDF
    must embed the plot for the target actually present in the (all-scope)
    export, not an unrelated target that happens to sort first."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PdfFigScope")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    base = tmp_path / "workspaces" / "PdfFigScope"
    results_dir = base / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "summary_report.txt").write_text("Summary", encoding="utf-8")

    figures_dir = base / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    (figures_dir / "AAA_Unrelated_affinities.png").write_bytes(b"\x89PNG\r\n\x1a\nfake-a")
    (figures_dir / "TargetB_affinities.png").write_bytes(_TINY_PNG)

    mock_rel.side_effect = lambda *parts: base / Path(*parts)
    mock_export_df.return_value = pd.DataFrame(
        [
            {
                "Ligand_ID": "lig1",
                "Target": "TargetB",
                "Docking_Score_kcal_mol": -8.0,
                "Heuristic_Binder_Band": "Medium",
                "Key_Interactions_PLIP": "",
            }
        ]
    )

    with patch("docking_pro.export.pdf_export.get_tier_manager") as mock_tier:
        mock_tier.return_value.is_feature_enabled.side_effect = lambda feature: feature == Feature.PDF_EMBEDDED_FIGURES
        pdf_bytes = build_pdf_report("PdfFigScope", view_scope="all")

    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 500


@patch("docking_pro.export.pdf_export.build_export_dataframe")
@patch("docking_pro.export.pdf_export.rel")
def test_build_pdf_report_scoped_view_skips_campaign_wide_figures(mock_rel, mock_export_df, tmp_path, monkeypatch) -> None:
    """H-09 regression: a run-scoped export must not embed the campaign-wide
    cached figure (which may include ligands/runs outside this scope)."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PdfScopedFig")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    base = tmp_path / "workspaces" / "PdfScopedFig"
    results_dir = base / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "summary_report.txt").write_text("Summary", encoding="utf-8")

    figures_dir = base / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    (figures_dir / "TargetB_affinities.png").write_bytes(_TINY_PNG)

    mock_rel.side_effect = lambda *parts: base / Path(*parts)
    mock_export_df.return_value = pd.DataFrame(
        [
            {
                "Ligand_ID": "lig1",
                "Target": "TargetB",
                "Docking_Score_kcal_mol": -8.0,
                "Heuristic_Binder_Band": "Medium",
                "Key_Interactions_PLIP": "",
                "run_id": "run_1",
            }
        ]
    )

    with patch("docking_pro.export.pdf_export.get_tier_manager") as mock_tier:
        mock_tier.return_value.is_feature_enabled.side_effect = lambda feature: feature == Feature.PDF_EMBEDDED_FIGURES
        pdf_bytes = build_pdf_report("PdfScopedFig", view_scope="selected", selected_run_id="run_1")

    assert pdf_bytes.startswith(b"%PDF")
    text = _pdf_text(pdf_bytes)
    assert "only embedded" in text
    assert "All runs" in text


def test_resolve_plip_pdf_cutoff_choices() -> None:
    from docking_pro.export.pdf_export import resolve_plip_pdf_cutoff

    assert resolve_plip_pdf_cutoff(None) == 4.0
    assert resolve_plip_pdf_cutoff(3.5) == 3.5
    assert resolve_plip_pdf_cutoff(5) == 5.0
    with pytest.raises(ValueError, match="plip_cutoff_a"):
        resolve_plip_pdf_cutoff(4.5)


@patch("docking_pro.export.pdf_export.build_export_dataframe")
@patch("docking_pro.export.pdf_export.rel")
def test_build_pdf_report_uses_plip_cutoff(mock_rel, mock_export_df, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PdfCutoff")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    results_dir = tmp_path / "workspaces" / "PdfCutoff" / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "summary_report.txt").write_text("summary\n", encoding="utf-8")
    mock_rel.side_effect = lambda *parts: tmp_path / "workspaces" / "PdfCutoff" / Path(*parts)
    mock_export_df.return_value = pd.DataFrame(
        [
            {
                "Ligand_ID": "lig1",
                "Target": "T1",
                "Docking_Score_kcal_mol": -8.0,
                "Heuristic_Binder_Band": "Medium",
                "Hydrogen_Bond_Residues": "SER160(2.10A), ASP79(5.50A)",
                "Hydrophobic_Residues": "",
                "Pi_Stacking_Residues": "",
                "Pi_Cation_Residues": "",
                "Salt_Bridge_Residues": "",
                "Halogen_Bond_Residues": "",
                "Water_Bridge_Residues": "",
                "Metal_Residues": "",
                "Key_Interactions_PLIP": "Hbonds: SER160(2.10A), ASP79(5.50A)",
            }
        ]
    )

    with patch("docking_pro.export.pdf_export.get_tier_manager") as mock_tier:
        mock_tier.return_value.is_feature_enabled.return_value = False
        pdf_bytes = build_pdf_report("PdfCutoff", plip_cutoff_a=3.5)

    text = _pdf_text(pdf_bytes)
    assert "3.5 A" in text
    assert "SER160" in text
    assert "ASP79" not in text


def test_embed_figure_keeps_title_with_image(tmp_path: Path) -> None:
    """Tall figures must not leave their title orphaned on the previous page."""
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos

    from docking_pro.export.pdf_export import _embed_figure

    # Build a tall PNG (narrow + tall) so a naive full-epw embed overflows a page.
    try:
        from PIL import Image
    except ImportError:
        pytest.skip("Pillow required to synthesize a tall test PNG")

    tall = tmp_path / "tall_heatmap.png"
    Image.new("RGB", (400, 2000), color=(40, 80, 120)).save(tall)

    wide = tmp_path / "wide_affinity.png"
    Image.new("RGB", (1200, 400), color=(80, 120, 40)).save(wide)

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Key figures", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    _embed_figure(pdf, wide, "Binding affinity profile")
    _embed_figure(pdf, tall, "PLIP interaction heatmap")

    out = tmp_path / "figures.pdf"
    pdf.output(str(out))
    reader = PdfReader(out.open("rb"))
    assert len(reader.pages) >= 2
    # Title and image must share a page (no orphan title on page 1 after affinity).
    page_texts = [(page.extract_text() or "", len(page.images)) for page in reader.pages]
    heatmap_pages = [text for text, n_img in page_texts if "PLIP interaction heatmap" in text]
    assert heatmap_pages, page_texts
    # The page that carries the heatmap title must also carry an image.
    assert any(
        "PLIP interaction heatmap" in text and n_img >= 1 for text, n_img in page_texts
    ), page_texts


def test_build_export_metadata_reads_version_file(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    (tmp_path / "VERSION").write_text("9.8.7\n", encoding="utf-8")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    meta = build_export_metadata(run_id="run_version_test")
    assert meta["app_version"] == "9.8.7"
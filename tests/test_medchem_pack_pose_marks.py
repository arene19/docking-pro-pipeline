"""The medchem pack must mark a pose that failed its physical checks.

``export/limitations.py`` tells the customer, in those words, that a failing pose
is "MARKED, never removed or reordered, on every surface that renders it".
Reviewing PR #103 on 2026-12-28 found the medchem pack rendering a clashing pose
as hit #1 with nothing to say so — and that pack is the one the product offers
for a medchem or investor meeting, so it is the worst place to be silent.

The marking is deliberately not a filter: the pose keeps its rank, because
re-ordering by validity would quietly change the science. It gains a glyph and a
sentence saying what the glyph means.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
from pypdf import PdfReader

from docking_pro.export.medchem_pack import build_medchem_pack_pdf
from docking_pro.pipeline.pose_validity import (
    POSE_INVALID_FIGURE_GLYPH,
    POSE_VALIDITY_CHECKS_COLUMN,
    encode_checks,
)

_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)

_FAILING = encode_checks({"internal_clash": False, "box_containment": True})
_PASSING = encode_checks({"internal_clash": True, "box_containment": True})


def _pdf_text(pdf_bytes: bytes) -> str:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _frame(checks: str | None) -> pd.DataFrame:
    """Two hits where the BEST score is the one whose pose failed."""
    return pd.DataFrame(
        [
            {
                "Ligand_ID": "BADPOSE_1",
                "Target": "VKORC1",
                "Docking_Score_kcal_mol": -11.4,
                "SMILES": "CC(=O)Oc1ccccc1C(=O)O",
                "Scoring_Engine": "vina",
                POSE_VALIDITY_CHECKS_COLUMN: checks,
            },
            {
                "Ligand_ID": "goodpose_2",
                "Target": "VKORC1",
                "Docking_Score_kcal_mol": -7.11,
                "SMILES": "CC(=O)Oc1ccccc1C(=O)O",
                "Scoring_Engine": "vina",
                POSE_VALIDITY_CHECKS_COLUMN: _PASSING,
            },
        ]
    )


def _build(tmp_path: Path, frame: pd.DataFrame, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MedchemTest")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    root = tmp_path / "workspaces" / "MedchemTest"
    (root / "results" / "plots").mkdir(parents=True, exist_ok=True)
    (root / "figures").mkdir(parents=True, exist_ok=True)
    (root / "figures" / "VKORC1_affinities.png").write_bytes(_TINY_PNG)

    context = {
        "docking_params": {"scoring_engine": "vina", "exhaustiveness": 8},
        "receptors": {"VKORC1": {"active": True}},
        "receptor_names": ["VKORC1"],
        "ligand_count": 2,
        "workflow": {},
        "environment": {},
        "run_id": "run_test",
        "warning_count": 0,
    }
    metadata = {
        "app_version": "1.0.1",
        "tier": "pro",
        "run_id": "run_test",
        "generated_at": "2026-12-28 12:00:00 UTC",
    }
    with patch("docking_pro.export.medchem_pack.rel") as mock_rel, patch(
        "docking_pro.export.medchem_pack.build_export_dataframe"
    ) as mock_df, patch(
        "docking_pro.export.medchem_pack._resolve_context"
    ) as mock_ctx, patch(
        "docking_pro.export.medchem_pack.build_export_metadata"
    ) as mock_meta:
        mock_rel.side_effect = lambda *parts: root / Path(*parts)
        mock_df.return_value = frame
        mock_ctx.return_value = context
        mock_meta.return_value = metadata
        return _pdf_text(build_medchem_pack_pdf("MedchemTest", view_scope="all", top_n=5))


def test_a_failing_pose_is_marked_in_the_pack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = _build(tmp_path, _frame(_FAILING), monkeypatch)
    assert f"BADPOSE_1{POSE_INVALID_FIGURE_GLYPH}" in text, text[:2000]


def test_the_pack_says_what_the_mark_means(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = _build(tmp_path, _frame(_FAILING), monkeypatch)
    assert "FAILED a physical check" in text, text[:2000]


def test_the_failing_pose_keeps_its_rank(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Marked, never reordered: the clashing pose is still hit #1 on score."""
    text = _build(tmp_path, _frame(_FAILING), monkeypatch)
    assert text.index("BADPOSE_1") < text.index("goodpose_2"), text[:2000]


def test_a_passing_pose_is_not_marked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = _build(tmp_path, _frame(_PASSING), monkeypatch)
    assert POSE_INVALID_FIGURE_GLYPH not in text.split("Top 5 hits", 1)[-1][:400]
    assert "FAILED a physical check" not in text


@pytest.mark.parametrize("blank", [None, ""])
def test_an_unchecked_pose_is_not_marked(tmp_path: Path, blank: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Blank is not a pass, but it is not a failure either — limitations.py says so."""
    text = _build(tmp_path, _frame(blank), monkeypatch)
    assert "FAILED a physical check" not in text


def test_every_pdf_surface_that_lists_ligands_marks_pose_validity() -> None:
    """The next renderer cannot repeat this silently.

    ``limitations.py`` promises the mark on *every* surface that renders a failing
    pose. Any export module that builds a PDF table of ligands must therefore reach
    the shared helper, directly or through ``pdf_export``'s alias. This is mechanical
    on purpose: a reviewer reading one new file would not notice the promise.
    """
    export_dir = Path(__file__).resolve().parents[1] / "src" / "docking_pro" / "export"
    offenders = []
    for module in sorted(export_dir.glob("*.py")):
        source = module.read_text(encoding="utf-8")
        renders_pdf_ligand_table = "FPDF" in source and "Ligand_ID" in source and "cell(" in source
        if not renders_pdf_ligand_table:
            continue
        if "pose_validity_glyph" not in source and "_pose_validity_glyph" not in source:
            offenders.append(module.name)
    assert not offenders, (
        "these PDF surfaces list ligands without marking a failing pose, which "
        f"export/limitations.py promises on every surface that renders it: {offenders}"
    )

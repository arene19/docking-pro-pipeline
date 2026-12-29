"""A failed check must be printed as a failure, on every surface that prints it.

``CHECK_LABELS`` are positive statements of what each check verifies — "no
internal steric clash", "pose readable and matches the docked ligand". That is
the right wording for a checklist and the wrong wording for a failure list, so
any surface that prints the labels without a verdict word in front of them
hands the reader a failure worded as a pass.

Found on 2026-12-29 by running the shipped demo through the UI by hand: the
Results card listed both failing poses as "pose readable and matches the docked
ligand", which is what those poses had just failed. The same shape was in the
PDF report's flagged-ligand lines and in the figure caption, and those two are
what leaves the building — a report handed to a supervisor, a figure pasted
into a slide.

These tests assert the rendered text, not the helper that builds it: the string
a reader sees is the thing that was wrong, so it is the thing to pin. The
browser surfaces are covered by the matching assertions in
``web/src/components/PoseValiditySummaryCard.test.tsx`` and
``PoseValidityBadge.test.tsx``.
"""

from __future__ import annotations

import io
from pathlib import Path

import pandas as pd
import pytest
from pypdf import PdfReader

from docking_pro.pipeline.pose_validity import (
    CHECK_LABELS,
    POSE_VALIDITY_CHECKS_COLUMN,
    encode_checks,
    figure_caption_line,
)

_CLASH_LABEL = CHECK_LABELS["internal_clash"]


def _pdf_text(pdf_bytes: bytes) -> str:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    return " ".join(
        " ".join((page.extract_text() or "").split()) for page in reader.pages
    )


def _failing_frame() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Ligand_ID": "BADPOSE_1",
                "Target": "VKORC1",
                "Docking_Score_kcal_mol": -11.4,
                "SMILES": "CC(=O)Oc1ccccc1C(=O)O",
                "Scoring_Engine": "vina",
                POSE_VALIDITY_CHECKS_COLUMN: encode_checks(
                    {"pose_parsed": True, "internal_clash": False}
                ),
            }
        ]
    )


def test_the_pdf_prints_a_failed_check_as_a_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The report's flagged-ligand line names the verdict, not just the check.

    Before this, the line read "BADPOSE_1: no internal steric clash" under the
    marker heading — the one sentence in the report that a reader skimming for
    the bad poses will actually read, and it said the opposite of what it meant.
    """
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    from docking_pro.export import pdf_export

    monkeypatch.setattr(
        pdf_export, "build_export_dataframe", lambda **_: _failing_frame()
    )
    text = _pdf_text(pdf_export.build_pdf_report("Pose wording"))

    assert f"BADPOSE_1 - failed: {_CLASH_LABEL}" in text
    assert f"BADPOSE_1: {_CLASH_LABEL}" not in text


def test_the_figure_caption_prints_a_failed_check_as_a_failure() -> None:
    """A caption is pasted into slides without the surrounding page.

    The lead-in says the compounds failed a check; the parenthesis after each
    name then named the check in wording that reads as a property of the pose.
    """
    caption = figure_caption_line({"BadPose": ("internal_clash",)})
    assert caption is not None
    assert f"BadPose* (failed: {_CLASH_LABEL})" in caption
    assert f"BadPose* ({_CLASH_LABEL})" not in caption

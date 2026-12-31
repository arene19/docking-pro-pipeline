"""A multi-line run caveat must stay inside the CSV's comment block.

``report_export.run_caveats_csv_comment_lines`` prefixed each caveat with
``# - `` and nothing else, but caveats carry exception text
(``orchestrator`` records ``f"Target {t} failed and was skipped: {exc}"`` and
``manifest["error"] = str(exc)``), and exception text can span lines. Every line
after the first then reached the merged CSV a lab downloads
(``/stations/{id}/exports/report.csv``) as a physical line with no leading
``#``, ahead of the header row: ``read_csv(comment="#")`` and any reader that
takes the first non-comment line as the header then read the stray line as the
header.

These tests read the file the way that reader does (comment lines first, header
next), against a real ``manifest.json`` on disk, and pin a one-line caveat to
its previous bytes so the fix cannot have reshaped the common case.
"""

from __future__ import annotations

import csv
import io
import json

import pandas as pd
import pytest

from docking_pro.export import report_export
from docking_pro.export.report_export import export_csv_bytes, run_caveats_csv_comment_lines

# A stack of the breaks a producer or a reader can use: LF, CRLF, bare CR, and a
# blank line in the middle (which must not become an empty "# " line).
MULTI_WARNING = "Target T1 failed and was skipped: first line\nsecond line\r\nthird line\rfourth\n\nfifth"
MULTI_ERROR = "boom\nstack line 2"
UNICODE_SEP_WARNING = "before\u2028after"


def _caveats(**overrides):
    base = {
        "run_id": "r1",
        "warnings": [],
        "status": None,
        "error": None,
        "post_dock_hbond_skips": [],
        "licence_marking": None,
        "plip_profiled": None,
    }
    base.update(overrides)
    return base


def _use_root(monkeypatch, tmp_path) -> None:
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    set_active_station(None)
    get_project_root.cache_clear()
    clear_paths_cache()


def _write_manifest(root, run_id: str, manifest: dict) -> None:
    run_dir = root / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_multiline_caveats_every_physical_line_is_a_comment(monkeypatch) -> None:
    monkeypatch.setattr(
        report_export,
        "build_run_caveats",
        lambda run_id: _caveats(
            status="failed",
            error=MULTI_ERROR,
            warnings=[MULTI_WARNING, UNICODE_SEP_WARNING],
        ),
    )
    block = "\n".join(run_caveats_csv_comment_lines("r1")) + "\n"

    stray = [line for line in block.splitlines() if not line.startswith("#")]
    assert stray == [], f"caveat lines with no comment prefix would land ahead of the header: {stray!r}"
    # Nothing is lost, and a blank piece does not become an empty comment line.
    for piece in ("boom", "stack line 2", "first line", "second line", "third line", "fourth", "fifth", "before", "after"):
        assert piece in block
    assert not [line for line in block.splitlines() if line.strip() == "#"]
    # The count in the heading is a count of caveats, not of physical lines.
    assert "Run caveats (4)" in block  # status + error + two warnings


def test_multiline_caveat_leaves_the_header_row_first_in_the_real_csv(monkeypatch, tmp_path) -> None:
    _use_root(monkeypatch, tmp_path)
    _write_manifest(
        tmp_path,
        "run_multiline",
        {
            "run_id": "run_multiline",
            "status": "failed",
            "error": MULTI_ERROR,
            "warnings": [MULTI_WARNING],
        },
    )
    df = pd.DataFrame(
        [
            {"Ligand_ID": "lig1", "Docking_Score_kcal_mol": -7.0},
            {"Ligand_ID": "lig2", "Docking_Score_kcal_mol": -6.5},
        ]
    )
    text = export_csv_bytes(df, selected_run_id="run_multiline").decode("utf-8")

    lines = text.splitlines()
    first_data = next(line for line in lines if not line.startswith("#"))
    assert first_data == "Ligand_ID,Docking_Score_kcal_mol", f"the header row is not first after the comments: {first_data!r}"
    # Once the header is reached, no comment line follows it.
    after_header = lines[lines.index(first_data) :]
    assert not [line for line in after_header if line.startswith("#")]
    # The multi-line text is still in the file, as comments.
    comments = "\n".join(line for line in lines if line.startswith("#"))
    assert "stack line 2" in comments and "second line" in comments and "fifth" in comments

    reparsed = pd.read_csv(io.StringIO(text), comment="#")
    assert list(reparsed.columns) == ["Ligand_ID", "Docking_Score_kcal_mol"]
    assert reparsed["Ligand_ID"].tolist() == ["lig1", "lig2"]
    # The standard-library reader, taking every non-comment line as CSV.
    rows = list(csv.reader(line for line in lines if not line.startswith("#")))
    assert rows[0] == ["Ligand_ID", "Docking_Score_kcal_mol"] and len(rows) == 3


def test_single_line_caveats_keep_their_previous_bytes(monkeypatch) -> None:
    """Control: the common case is unchanged, so this is not a rewrite of the block."""
    monkeypatch.setattr(
        report_export,
        "build_run_caveats",
        lambda run_id: _caveats(status="failed", error="one line error", warnings=["OpenBabel fallback used for lig1"]),
    )
    assert run_caveats_csv_comment_lines("r1") == [
        "# Run caveats (3) — see docs before relying on these results:",
        "# - Run status: failed",
        "# - Run error: one line error",
        "# - Warning: OpenBabel fallback used for lig1",
    ]
    monkeypatch.setattr(report_export, "build_run_caveats", lambda run_id: _caveats())
    assert run_caveats_csv_comment_lines("r1") == ["# Run caveats: none recorded for this run."]


def test_the_stray_line_check_can_fail() -> None:
    """Control for the probes above: a block built the old way does leave stray lines."""
    old_style = "\n".join(f"# - {line}" for line in [f"Run error: {MULTI_ERROR}"])
    stray = [line for line in old_style.splitlines() if not line.startswith("#")]
    assert stray == ["stack line 2"]
    with pytest.raises(AssertionError):
        assert [line for line in old_style.splitlines() if not line.startswith("#")] == []

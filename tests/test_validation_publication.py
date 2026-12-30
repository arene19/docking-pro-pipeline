"""The published numbers, the machine-readable form, and the prose must agree.

``docs/validation/latest.json`` is derived from the committed ``results.json``
files by ``scripts/publish_validation_results.py``, and ``docs/VALIDATION.md``
is prose for the same numbers. Nothing stops those three drifting apart except
these tests.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS = REPO_ROOT / "docs"
LATEST = DOCS / "validation" / "latest.json"
VALIDATION_MD = DOCS / "VALIDATION.md"
PUBLISH = REPO_ROOT / "scripts" / "publish_validation_results.py"


@pytest.fixture(scope="module")
def latest() -> dict:
    assert LATEST.is_file(), f"{LATEST} is missing — run scripts/publish_validation_results.py"
    return json.loads(LATEST.read_text(encoding="utf-8"))


def test_latest_json_is_well_formed_and_says_where_it_came_from(latest: dict) -> None:
    assert latest["schema_version"] == 1
    assert latest["generated_by"].endswith("publish_validation_results.py")
    assert "results.json" in latest["source_of_truth"]
    assert latest["product_version"]


def test_latest_json_reports_the_published_docking_power_numbers(latest: dict) -> None:
    """The 2026-12-30 re-measurement against the symmetry-aware RMSD metric.

    Was 15/19 and 78.9 % until 2026-12-30. Every RMSD behind that figure came
    from ``AllChem.GetBestRMS``, which superimposes the pose onto the crystal
    ligand before measuring; PR #281 replaced it with ``rdMolAlign.CalcRMS``,
    which moves neither molecule, and the set was re-run on the merged main.
    """
    vina = latest["docking_power"]["engines"]["vina"]
    assert vina["n_attempted"] == 20
    assert vina["n_evaluated"] == 19
    assert vina["n_pass"] == 10
    assert vina["success_rate_pct"] == pytest.approx(52.6)
    assert latest["docking_power"]["set"] == "casf2013_core_subset20"


def test_the_headline_success_rate_in_the_prose_matches_latest_json(latest: dict) -> None:
    """If someone edits the table in VALIDATION.md, this fails."""
    rate = latest["docking_power"]["engines"]["vina"]["success_rate_pct"]
    text = VALIDATION_MD.read_text(encoding="utf-8")
    assert f"**{rate:.1f} %**" in text, (
        f"docs/VALIDATION.md does not state the published success rate {rate:.1f} %"
    )


def test_latest_json_records_the_reproducibility_claim_as_measured(latest: dict) -> None:
    repro = latest["reproducibility"]
    assert repro["independent_runs"] == 2
    assert repro["rmsd_agreement_decimals"] == 3
    assert repro["complexes_that_drifted"] == 0
    assert repro["complexes_compared"] == 19
    assert repro["drifted"] == []


def test_latest_json_lists_what_is_still_unmeasured_with_how_to_measure_it(
    latest: dict,
) -> None:
    """An absent number must be visibly absent, not merely missing."""
    unmeasured = latest["unmeasured"]
    assert unmeasured, "latest.json claims nothing is unmeasured"
    for entry in unmeasured:
        assert entry["what"] and entry["why"] and entry["how_to_measure"]
    topics = " ".join(e["what"].lower() for e in unmeasured)
    for expected in ("gnina", "scoring power", "cross-docking", "pocket"):
        assert expected in topics, f"latest.json does not record {expected!r} as unmeasured"


def test_gnina_is_recorded_as_unmeasured_and_not_quietly_reported(latest: dict) -> None:
    gnina = next(e for e in latest["unmeasured"] if "gnina" in e["what"].lower())
    assert "CUDA" in gnina["why"] or "cuDNN" in gnina["why"]
    assert "run-validation-benchmark.sh" in gnina["how_to_measure"]
    # And there must be no GNINA accuracy figure anywhere in the published block.
    assert "gnina" not in (latest["docking_power"]["engines"] or {})


def test_citation_rules_forbid_the_two_comparisons_that_would_be_wrong(
    latest: dict,
) -> None:
    rules = " ".join(latest["citation_rules"]).lower()
    assert "dud-e" in rules
    assert "casf-2016" in rules


def _unmeasured_bullets() -> list[str]:
    """The bullet headings under 'Not yet measured'."""
    text = VALIDATION_MD.read_text(encoding="utf-8")
    parts = text.split("## Not yet measured", 1)
    assert len(parts) == 2, "VALIDATION.md has no 'Not yet measured' section"
    section = parts[1].split("\n## ")[0]
    return [
        match.strip().lower()
        for match in re.findall(r"^- \*\*(.+?)\*\*", section, flags=re.MULTILINE)
    ]


def test_validation_md_no_longer_lists_screening_power_as_unmeasured() -> None:
    """The claim this workstream removed: it is measured now."""
    for bullet in _unmeasured_bullets():
        assert not bullet.startswith("screening power"), (
            f"'Not yet measured' still lists {bullet!r} — screening power has been measured"
        )


def test_validation_md_keeps_the_claims_that_are_still_true() -> None:
    bullets = " | ".join(_unmeasured_bullets())
    for still_unmeasured in ("scoring power", "cross-docking", "pocket-detection", "gnina"):
        assert still_unmeasured in bullets, (
            f"'Not yet measured' dropped {still_unmeasured!r}, which has not been measured"
        )


def test_validation_md_does_not_present_the_screening_set_as_dude() -> None:
    text = VALIDATION_MD.read_text(encoding="utf-8")
    assert "NOT DUD-E" in text or "not DUD-E" in text


def test_every_results_dir_latest_json_points_at_exists(latest: dict) -> None:
    for block in ("docking_power", "screening_power"):
        payload = latest.get(block)
        if not payload or not payload.get("results_dir"):
            continue
        assert (REPO_ROOT / payload["results_dir"]).is_dir(), payload["results_dir"]


def test_validation_md_links_only_to_files_that_exist() -> None:
    text = VALIDATION_MD.read_text(encoding="utf-8")
    for target in re.findall(r"\]\((?!https?:)([^)#]+)", text):
        resolved = (DOCS / target).resolve()
        assert resolved.exists(), f"docs/VALIDATION.md links to a missing path: {target}"


def test_publisher_rebuilds_latest_json_byte_for_byte_except_the_timestamp(
    tmp_path: Path,
) -> None:
    """The committed latest.json must be what the script actually produces."""
    before = json.loads(LATEST.read_text(encoding="utf-8"))
    result = subprocess.run(
        [
            sys.executable,
            str(PUBLISH),
            "--latest-only",
            "--latest-out",
            str(tmp_path / "latest.json"),
            "--from-docking-power",
            str(DOCS / "validation" / "2026-12-30" / "default_results.json"),
            "--from-docking-power-repeat",
            str(DOCS / "validation" / "2026-12-30" / "default_repeat_results.json"),
        ],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    rebuilt = tmp_path / "latest.json"
    assert rebuilt.is_file(), result.stdout + result.stderr
    after = json.loads(rebuilt.read_text(encoding="utf-8"))
    assert LATEST.read_text(encoding="utf-8"), "the committed copy must be left alone"
    before.pop("generated_at", None)
    after_without_time = dict(after)
    after_without_time.pop("generated_at", None)
    # The screening block is published separately; compare what this call rebuilds.
    before.pop("screening_power", None)
    after_without_time.pop("screening_power", None)
    assert before == after_without_time, (
        "docs/validation/latest.json is not what the publisher produces — "
        "re-run scripts/publish_validation_results.py and commit the result"
    )


def test_validation_md_has_no_dangling_internal_links() -> None:
    """Every `(#anchor)` in VALIDATION.md must point at a heading in it.

    The page is the thing customers are pointed at, and half of it exists to
    send the reader to the caveat that qualifies a number. A link that scrolls
    nowhere drops the caveat silently, which is the one failure mode this page
    cannot have.
    """
    text = VALIDATION_MD.read_text(encoding="utf-8")
    anchors = {
        re.sub(r"[^a-z0-9 \-]", "", heading.lower()).replace(" ", "-")
        for heading in re.findall(r"^#{2,6} (.+)$", text, flags=re.MULTILINE)
    }
    links = set(re.findall(r"\]\(#([a-z0-9\-]+)\)", text))
    dangling = sorted(links - anchors)
    assert not dangling, f"VALIDATION.md links to headings that do not exist: {dangling}"

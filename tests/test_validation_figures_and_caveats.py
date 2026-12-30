"""The published validation figures, and the caveats that have to travel with them.

Four things this file holds, each one a way the published record was wrong:

* ``docs/VALIDATION.md`` printed "roughly 56-93 %" for 15/19. That is Wilson's
  lower bound with Clopper-Pearson's upper, so it was narrower than the exact
  interval at both ends. The house estimator is Clopper-Pearson, named wherever
  it is printed, and the figure is recomputed here rather than trusted.
* The redocking set was described as spanning "20 different systems". It spans
  14 distinct receptor proteins, 13 among the 19 that could be evaluated, so the
  success rate describes 13 proteins and its interval assumes independence the
  complexes do not have.
* ``scripts/publish_validation_results.py`` built three blocks, and a block no
  argument named was written as ``null`` - which the file's own citation rules
  define as *unmeasured*. A no-argument ``--latest-only`` published every
  measured number as unmeasured, and the wall-clock and Vinardo results never
  reached the file at all.
* ``docs/BENCHMARK_PACK.md`` linked to a heading anchor that does not exist.
"""

from __future__ import annotations

import importlib.util
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS = REPO_ROOT / "docs"
PUBLISH = REPO_ROOT / "scripts" / "publish_validation_results.py"
LATEST = DOCS / "validation" / "latest.json"
FLOORS = REPO_ROOT / "src" / "docking_pro" / "validation" / "release_floors.json"
SET_FILE = (
    REPO_ROOT / "src" / "docking_pro" / "validation" / "benchmark_sets" / "casf2013_core_subset20.json"
)
ALL_BLOCKS = (
    "docking_power", "screening_power", "reproducibility",
    "screening_wall_clock", "vinardo_consensus",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def _flat(path: Path) -> str:
    return re.sub(r"\s+", " ", _read(path))


def _headings(path: Path) -> set[str]:
    return {
        re.sub(r"[^a-z0-9 \-]", "", h.lower()).replace(" ", "-")
        for h in re.findall(r"^#{2,6} (.+)$", _read(path), flags=re.MULTILINE)
    }


def _rebuild(tmp_path: Path, *extra: str) -> dict:
    out = tmp_path / "latest.json"
    result = subprocess.run(
        [sys.executable, str(PUBLISH), "--latest-only", "--latest-out", str(out), *extra],
        capture_output=True, text=True, cwd=str(REPO_ROOT),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(out.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def publisher():
    spec = importlib.util.spec_from_file_location("publish_validation_results", PUBLISH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def latest() -> dict:
    return json.loads(LATEST.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the interval


def test_clopper_pearson_for_15_of_19_is_the_exact_interval(publisher) -> None:
    assert publisher.clopper_pearson_pct(15, 19) == [54.4, 93.9]


def test_wilson_for_15_of_19_is_what_a_reader_recomputing_would_get(publisher) -> None:
    assert publisher.wilson_pct(15, 19) == [56.7, 91.5]


def test_the_exact_interval_is_wider_than_wilson_at_both_ends(publisher) -> None:
    exact, wilson = publisher.clopper_pearson_pct(15, 19), publisher.wilson_pct(15, 19)
    assert exact[0] < wilson[0] and exact[1] > wilson[1]


@pytest.mark.parametrize("passed,total", [(0, 1), (1, 1), (0, 19), (19, 19), (15, 19), (3, 4), (70, 100)])
def test_clopper_pearson_agrees_with_scipy_beta_quantiles(publisher, passed: int, total: int) -> None:
    """Independent of the bisection in the publisher: the beta-quantile form."""
    stats = pytest.importorskip("scipy.stats")
    alpha = 0.05
    lower = 0.0 if passed == 0 else stats.beta.ppf(alpha / 2, passed, total - passed + 1)
    upper = 1.0 if passed == total else stats.beta.ppf(1 - alpha / 2, passed + 1, total - passed)
    assert publisher.clopper_pearson_pct(passed, total) == [round(100 * lower, 1), round(100 * upper, 1)]


def test_clopper_pearson_leaves_two_and_a_half_percent_in_each_tail(publisher) -> None:
    """Checked from the binomial itself, so it needs neither SciPy nor the publisher's solver."""
    low, high = (x / 100 for x in publisher.clopper_pearson_pct(15, 19))
    upper_tail = 1 - sum(math.comb(19, i) * low**i * (1 - low) ** (19 - i) for i in range(15))
    lower_tail = sum(math.comb(19, i) * high**i * (1 - high) ** (19 - i) for i in range(16))
    assert upper_tail == pytest.approx(0.025, abs=0.002)
    assert lower_tail == pytest.approx(0.025, abs=0.002)


def test_clopper_pearson_extremes_and_empty_set(publisher) -> None:
    assert publisher.clopper_pearson_pct(0, 19)[0] == 0.0
    assert publisher.clopper_pearson_pct(19, 19)[1] == 100.0
    assert publisher.clopper_pearson_pct(0, 0) is None


def test_published_vina_rate_carries_the_interval_and_names_the_estimator(latest, publisher) -> None:
    vina = latest["docking_power"]["engines"]["vina"]
    assert vina["success_rate_ci95_estimator"] == "Clopper-Pearson"
    assert vina["success_rate_ci95_clopper_pearson_pct"] == publisher.clopper_pearson_pct(
        vina["n_pass"], vina["n_evaluated"]
    )
    assert vina["success_rate_ci95_wilson_pct"] == publisher.wilson_pct(vina["n_pass"], vina["n_evaluated"])


def test_an_engine_with_nothing_evaluated_gets_a_null_interval_not_a_made_up_one(publisher) -> None:
    row = publisher._rate_interval({"n_pass": 0, "n_evaluated": 0})
    assert row["success_rate_ci95_clopper_pearson_pct"] is None
    assert row["success_rate_ci95_estimator"] is None


@pytest.mark.parametrize("path", [DOCS / "VALIDATION.md", DOCS / "VALIDATION_FOR_LABS.md", FLOORS], ids=lambda p: p.name)
def test_the_interval_that_belongs_to_no_estimator_is_not_printed_as_an_interval(path: Path) -> None:
    text = _flat(path)
    for stale in ("roughly 56–93", "roughly 56-93", "about 56 % to 93 %"):
        for hit in re.finditer(re.escape(stale), text):
            context = text[max(0, hit.start() - 80) : hit.end() + 140]
            # The one allowed mention is the sentence that says the old figure was wrong.
            assert "earlier version" in context or "neither" in context, (
                f"{path.name} still prints {stale!r} as if it were an interval"
            )


@pytest.mark.parametrize("name", ["VALIDATION.md", "VALIDATION_FOR_LABS.md"])
def test_the_exact_interval_is_printed_and_its_estimator_named(name: str) -> None:
    """The interval on the *published* rate, 10/19 as of 2026-12-30.

    The withdrawn 15/19 interval stays in both documents beside the figure it
    belongs to, so a reader meeting the old number elsewhere can still place it.
    """
    text = _flat(DOCS / name)
    assert "28.9–75.6" in text
    assert "Clopper-Pearson" in text
    assert "31.7–72.7" in text, "Wilson is kept alongside so either can be recomputed"
    assert "54.4–93.9" in text, "the withdrawn interval is kept, labelled as withdrawn"


def test_release_floors_records_that_the_success_floor_is_not_met() -> None:
    """The 2026-12-30 re-measurement is 52.6 %, below the 70 % floor.

    The floor was deliberately NOT lowered to fit it. This pins both halves:
    the floor is untouched, and the file says in words that it is unmet, so the
    failure is visible to whoever next runs the gate instead of looking like an
    accident. It also pins that the file keeps distinguishing "does not meet the
    floor" from "excludes the floor" -- 70 % still sits inside the interval.
    """
    vina = json.loads(FLOORS.read_text(encoding="utf-8"))["redocking"]["engines"]["vina"]
    assert vina["min_success_rate_pct"] == 70.0, "the floor must not be moved to fit a measurement"
    assert vina["max_median_rmsd_angstrom"] == 1.6
    assert vina["measured_success_rate_pct"] == 52.6
    assert vina["floor_currently_met"] is False
    reason = vina["reason"]
    assert "28.9-75.6" in reason and "Clopper-Pearson" in reason
    assert "NOT MET" in reason
    assert "below the lower end" not in reason, "70 % is inside 28.9-75.6 %, not below it"
    assert "INSIDE the interval" in reason, "the file must keep 'unmet' apart from 'excluded'"


# ------------------------------------------------------- the breadth of the set


def test_receptor_table_covers_exactly_the_complexes_in_the_set_file(publisher) -> None:
    ids = {c["pdb_id"] for c in json.loads(SET_FILE.read_text(encoding="utf-8"))["complexes"]}
    assert set(publisher.RECEPTOR_UNIPROT["casf2013_core_subset20"]) == ids


def test_the_set_is_14_proteins_and_the_evaluated_part_is_13(latest) -> None:
    breadth = latest["docking_power"]["set_breadth"]
    assert breadth["n_complexes"] == 20 and breadth["n_distinct_receptor_proteins"] == 14
    assert breadth["n_evaluated_complexes"] == 19
    assert breadth["n_distinct_receptor_proteins_evaluated"] == 13
    repeated = breadth["proteins_with_more_than_one_complex"]
    assert repeated["P04058"] == ["1E66", "1GPK", "1H23"]  # acetylcholinesterase, three times
    assert len(repeated) == 5
    assert "not independent" in breadth["caveat"]


def test_the_evaluated_count_follows_whatever_the_run_left_out(publisher) -> None:
    payload = {"summary": {"vina": {"no_ligand_complexes": ["1A30"], "errored_complexes": []}}}
    breadth = publisher._set_breadth("casf2013_core_subset20", payload)
    assert breadth["n_evaluated_complexes"] == 19
    assert breadth["n_distinct_receptor_proteins_evaluated"] == 13
    payload["summary"]["vina"]["errored_complexes"] = ["1O3F"]  # the only trypsin
    assert publisher._set_breadth("casf2013_core_subset20", payload)["n_distinct_receptor_proteins_evaluated"] == 12


def test_a_set_whose_proteins_are_not_recorded_gets_no_breadth_rather_than_a_guess(publisher) -> None:
    assert publisher._set_breadth("some_other_set", {}) is None


@pytest.mark.parametrize("name", ["VALIDATION.md", "VALIDATION_FOR_LABS.md"])
def test_both_docs_say_the_19_complexes_are_13_proteins(name: str) -> None:
    assert re.search(r"13 (distinct|different) proteins", _flat(DOCS / name)), (
        f"{name} must say how many proteins the success rate came from"
    )


def test_the_20_different_systems_claim_is_gone() -> None:
    text = _flat(DOCS / "VALIDATION.md")
    assert "so 20 complexes span 20 different systems" not in text
    assert "14 distinct receptor proteins" in text


# ------------------------------------------------- the publisher drops nothing


def test_latest_only_with_no_arguments_publishes_every_measured_block(tmp_path: Path) -> None:
    """Before the fix this wrote ``null`` for docking, screening and reproducibility,
    which the file's own citation rules read as *unmeasured*."""
    data = _rebuild(tmp_path)
    for key in ALL_BLOCKS:
        assert data[key] is not None, f"{key} published as null (= unmeasured) though it is measured"


def test_naming_only_the_docking_results_does_not_blank_screening(tmp_path: Path) -> None:
    """The documented docking-only publish. On main it left ``screening_power``
    ``null`` (= unmeasured) because no argument named it."""
    results = DOCS / "validation" / "2026-12-06" / "default_results.json"
    data = _rebuild(tmp_path, "--from-docking-power", str(results))
    assert data["docking_power"] is not None and data["screening_power"] is not None


def test_a_relative_path_to_a_committed_results_file_is_accepted(tmp_path: Path) -> None:
    """On main ``--from-docking-power docs/validation/...`` raised ``ValueError``
    (``relative_to`` on a path that was never made absolute); the tests only ever
    passed absolute paths, so it was never seen. The subprocess runs from the repo root."""
    data = _rebuild(tmp_path, "--from-docking-power", "docs/validation/2026-12-06/default_results.json")
    assert data["docking_power"]["results_dir"] == "docs/validation/2026-12-06/"


def test_a_rebuild_does_not_restamp_when_the_screening_was_measured(tmp_path: Path) -> None:
    assert _rebuild(tmp_path, "--date", "2031-01-01")["screening_power"]["measured_on"] == "2026-12-26"


def test_the_committed_file_is_what_the_publisher_produces(tmp_path: Path, latest: dict) -> None:
    rebuilt = _rebuild(tmp_path)
    committed = dict(latest)
    committed.pop("generated_at"), rebuilt.pop("generated_at")
    assert committed == rebuilt, "docs/validation/latest.json is stale: re-run the publisher and commit it"


def test_wall_clock_block_is_the_median_of_the_committed_baseline(latest) -> None:
    baseline = json.loads(
        (DOCS / "validation" / "2026-12-28" / "screening_timing_baseline.json").read_text(encoding="utf-8")
    )
    block = latest["screening_wall_clock"]
    assert block["median_seconds_per_compound"] == baseline["summary"]["median_seconds_per_compound"]
    assert block["n_repeats_counted"] == 5 and block["n_repeats_void"] == 0
    assert "no mean is published" in block["statistic"]
    assert "throughput floor" in block["scope_warning"]


def test_vinardo_block_is_transcribed_and_says_so(latest) -> None:
    block = latest["vinardo_consensus"]
    assert block["raw_results_committed"] is False
    assert block["is_benchmark"] is False and block["decoys_property_matched"] is False
    assert block["kind"] == "probe"


def test_every_vinardo_figure_is_in_the_section_it_was_transcribed_from(latest) -> None:
    """The block cannot be derived, so it is pinned to the prose instead."""
    text = _read(DOCS / "VALIDATION.md")
    section = text.split("## Vinardo and consensus ranking — 2026-12-26", 1)[1].split("\n## ", 1)[0]
    block = latest["vinardo_consensus"]
    assert f"{block['actives_over_decoys_auc']['vina']:.3f}" in section
    assert f"{block['actives_over_decoys_auc']['vinardo']:.3f}" in section
    assert f"{block['ef_20pct']['vina']:.2f}" in section
    assert f"{block['native_mk1_redock_rmsd_angstrom']['vina']:.2f} Å" in section
    assert f"{block['native_mk1_redock_rmsd_angstrom']['vinardo']:.2f} Å" in section
    for seconds in block["wall_clock_seconds_15_ligands"].values():
        assert str(seconds) in section
    assert f"{block['spearman_rho_vina_vs_vinardo']:.3f}" in section
    assert "1HSG" in section and block["n_actives"] == 7 and block["n_presumed_inactives"] == 7


def test_the_publisher_hands_out_a_copy_of_the_probe_never_the_constant(publisher) -> None:
    first = publisher._vinardo_consensus_block()
    first["actives_over_decoys_auc"]["vina"] = 0.0
    assert publisher.VINARDO_CONSENSUS_PROBE["actives_over_decoys_auc"]["vina"] == 1.0


def test_citation_rules_tell_a_reader_how_to_quote_the_new_figures(latest) -> None:
    rules = " ".join(latest["citation_rules"])
    assert "Clopper-Pearson" in rules and "set_breadth" in rules and "probe" in rules


# ------------------------------------------------------------ the links a lab follows


@pytest.mark.parametrize("name", ["BENCHMARK_PACK.md", "VALIDATION_FOR_LABS.md"])
def test_anchors_into_validation_md_point_at_headings_that_exist(name: str) -> None:
    anchors = set(re.findall(r"VALIDATION\.md#([a-z0-9\-]+)", _read(DOCS / name)))
    assert anchors, f"{name} is expected to link into VALIDATION.md"
    assert not (anchors - _headings(DOCS / "VALIDATION.md")), (
        f"dangling VALIDATION.md anchors in {name}: {sorted(anchors - _headings(DOCS / 'VALIDATION.md'))}"
    )


def test_readme_does_not_claim_a_test_count_the_suite_outgrew() -> None:
    assert "~1,400 tests" not in _read(REPO_ROOT / "README.md")


# -------------------------------------------- a claim scoped to what was measured


def test_exact_reproducibility_is_scoped_to_the_pair_that_was_measured() -> None:
    """Two runs on 2026-12-30 agreed to three decimals, as two runs on 2026-12-06
    did before them. Two sentences once said more
    than that pair supports ("These numbers reproduce exactly"; "comes out to three
    decimal places every time we run it"). They are scoped to the pair, and the docs
    say the wider claim has not been established. Withdrawing an unsupported claim
    needs no new evidence; this pins that it stays withdrawn, and that nothing
    asserts a counter-claim (no figure for the variation, and no cause).

    The heading moved to the 2026-12-30 pair when the set was re-measured against
    the symmetry-aware RMSD metric. The scope of the claim did not change: it is
    still one pair of runs on one machine.
    """
    validation, labs = _flat(DOCS / "VALIDATION.md"), _flat(DOCS / "VALIDATION_FOR_LABS.md")
    assert "### These numbers reproduce exactly" not in _read(DOCS / "VALIDATION.md")
    assert "comes out to three decimal places every time we run it" not in labs
    assert "The 2026-12-30 pair reproduced to three decimals" in validation
    for name, text in (("VALIDATION.md", validation), ("VALIDATION_FOR_LABS.md", labs)):
        assert "has not been established" in text.replace("**", ""), name
        assert "2026-12-06" in text, name
    # What must NOT be written: a number from a re-run, or a named cause.
    for text in (validation, labs):
        assert "n_cpu" not in text
        assert "15 -> 17" not in text and "15 → 17" not in text


def test_the_release_gate_section_does_not_point_confidence_at_the_unsupported_claim() -> None:
    """The worst of the three: "Exact reproducibility is the strongest claim on this
    page" told a reader to rely on this above everything else, which is the claim with
    the least support. No superlative replaces it; the section says what the three
    fixes earned (same-machine repeatability, on the 2026-12-06 pair), says the gate
    runs on one machine, and says wider repeatability has not been established."""
    text = _flat(DOCS / "VALIDATION.md")
    assert "strongest claim on this page" not in text
    assert "the way the RMSDs do" not in text, "that clause borrowed the RMSDs' property by analogy"
    gate = text.split("validation-smoke-gate", 1)[1].split("### Nightly", 1)[0].replace("**", "")
    assert "twice on one machine" in gate
    assert "same-machine repeatability" in gate
    assert "has not been established" in gate and "does not test it" in gate
    assert "strongest" not in gate


def test_the_same_superlative_is_gone_from_the_floors_file_and_the_workflow_comment() -> None:
    """The release-gate section was not the only place that said exact reproducibility
    is the product's strongest claim: the determinism entry's ``reason`` and a comment in
    ci.yml did too, and CI is off, so the comment would otherwise sit unread for weeks.
    Only prose changed. The gate reads ``rmsd_decimals`` and ``max_drifted_complexes``
    from that entry and nothing else, so this pins that those two did not move."""
    determinism = json.loads(FLOORS.read_text(encoding="utf-8"))["redocking"]["determinism"]
    assert "strongest" not in determinism["reason"]
    assert "same-machine repeatability only" in determinism["reason"]
    assert "has not been established" in determinism["reason"]
    assert determinism["rmsd_decimals"] == 3 and determinism["max_drifted_complexes"] == 0
    workflow = _read(REPO_ROOT / ".github" / "workflows" / "ci.yml")
    assert "strongest quality claim" not in workflow
    assert "TWICE ON ONE MACHINE" in workflow

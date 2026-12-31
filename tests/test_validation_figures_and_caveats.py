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


def test_a_set_whose_proteins_are_not_recorded_is_never_guessed_at(publisher) -> None:
    """Replaces an assertion that the block was ``None``.

    The guess this guarded against is still guarded against -- no protein count
    is invented for an unrecorded set. What changed is the remedy: the block now
    stays and reports the breadth as unknown, because dropping it reads as *this
    set has no repeats*. See
    ``test_a_set_with_no_breadth_data_says_so_instead_of_dropping_the_block``.
    """
    breadth = publisher._set_breadth("some_other_set", {})
    assert breadth["known"] is False
    assert breadth["n_distinct_receptor_proteins_evaluated"] is None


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


# ------------------------------------- the framing a figure carries by default
#
# Three defects fixed together, all of which happened by default rather than by
# anyone deciding them, and all of which would have reached a lab through
# docs/validation/latest.json the first time a held-out figure was published.
# What each test here has to be is a test that can go RED: the repository has a
# conformance suite that passes while the sentences it covers are false, so a
# test that merely parses the published file proves nothing about it.

SPLIT_FILE = (
    REPO_ROOT / "src" / "docking_pro" / "validation" / "benchmark_sets"
    / "casf2013_pose_v1_split.json"
)
POSE_SET_FILE = (
    REPO_ROOT / "src" / "docking_pro" / "validation" / "benchmark_sets"
    / "casf2013_pose_v1.json"
)


def _subset_payload(pdb_ids) -> dict:
    """A results payload whose evaluated part is exactly ``pdb_ids``.

    ``_set_breadth`` reads the complexes a run left out, so a run over a subset
    is modelled by leaving out everything else.
    """
    everything = {
        c["pdb_id"] for c in json.loads(POSE_SET_FILE.read_text(encoding="utf-8"))["complexes"]
    }
    return {
        "summary": {
            "vina": {"no_ligand_complexes": sorted(everything - set(pdb_ids)),
                     "errored_complexes": []}
        }
    }


def test_the_interval_is_published_over_the_set_size_as_well_as_the_evaluated_part(
    publisher,
) -> None:
    """Defect 1: the interval was computed over ``n_evaluated`` only.

    A set of 58 of which 57 could be evaluated has two rates, and the sentence
    "X % on the held-out 58" is a claim about 58. With only the evaluated
    interval published there is no figure for that sentence to quote, so it
    quotes the one that is there and names the wrong denominator.
    """
    row = {"n_pass": 10, "n_evaluated": 19, "no_ligand_complexes": ["1A30"],
           "errored_complexes": []}
    block = publisher._rate_interval(row, n_complexes=20)

    # Both rates present, each naming its own denominator.
    assert block["success_rate_ci95_denominator"] == "n_evaluated"
    assert block["success_rate_ci95_clopper_pearson_pct"] == publisher.clopper_pearson_pct(10, 19)
    assert "n_complexes" in block["headline_denominator"]
    assert block["headline_success_rate_pct"] == 50.0
    assert block["headline_success_rate_ci95_clopper_pearson_pct"] == (
        publisher.clopper_pearson_pct(10, 20)
    )
    # The two must actually differ, or this test would pass on a build that
    # computed both over the same n.
    assert (
        block["headline_success_rate_ci95_clopper_pearson_pct"]
        != block["success_rate_ci95_clopper_pearson_pct"]
    ), "19 and 20 must give different intervals, or the probe proves nothing"

    # Every excluded complex, with why it went.
    assert block["excluded_from_evaluation"] == [{"pdb_id": "1A30", "status": "no_ligand"}]
    assert block["excluded_from_evaluation_unaccounted"] == 0


def test_an_exclusion_the_results_file_does_not_name_is_published_as_unaccounted(
    publisher,
) -> None:
    """The arithmetic is published, not assumed.

    20 complexes, 19 evaluated and no exclusion named means one complex is
    unaccounted for. A boolean nobody reads would hide that; a count cannot.
    """
    named = publisher._rate_interval(
        {"n_pass": 10, "n_evaluated": 19, "no_ligand_complexes": ["1A30"]}, n_complexes=20
    )
    silent = publisher._rate_interval({"n_pass": 10, "n_evaluated": 19}, n_complexes=20)
    assert named["excluded_from_evaluation_unaccounted"] == 0
    assert silent["excluded_from_evaluation_unaccounted"] == 1
    assert silent["excluded_from_evaluation"] == []


def test_a_set_with_no_breadth_data_says_so_instead_of_dropping_the_block(
    publisher,
) -> None:
    """Defect 2, and the replacement for the test that pinned it.

    This file used to assert ``_set_breadth("some_other_set", {}) is None`` --
    "no breadth rather than a guess". That reasoning was right about the guess
    and wrong about the remedy: ``RECEPTOR_UNIPROT`` holds one set, so every
    other set dropped the block entirely, and ``citation_rules`` still sends a
    reader to ``set_breadth`` for the caveat on every redocking rate. A dropped
    block reads as *this set has no repeats*; what it meant was *unknown*. The
    two differ in the direction of the error, so the block now stays and says
    which one it is.
    """
    breadth = publisher._set_breadth("a_set_nobody_recorded", {})
    assert breadth is not None, "a missing block reads as 'not applicable', not 'unknown'"
    assert breadth["known"] is False
    assert breadth["one_complex_per_protein_system"] is None, (
        "unknown breadth must not be published as 'no repeats'"
    )
    assert "UNKNOWN" in breadth["why_unknown"]
    assert breadth["how_to_record"]
    assert "not recorded" in breadth["caveat"]
    # null is this file's own word for unmeasured, so the numerics are null and
    # not absent: a consumer reading them gets the documented value.
    for key in ("n_complexes", "n_distinct_receptor_proteins",
                "n_evaluated_complexes", "n_distinct_receptor_proteins_evaluated"):
        assert key in breadth and breadth[key] is None


def test_breadth_is_derived_from_the_set_file_rather_than_retyped(publisher) -> None:
    """A set that records its own ``protein_system`` needs nothing hand-typed.

    ``RECEPTOR_UNIPROT`` is a second copy of facts the set file already holds,
    which is the kind of duplicate that drifts. The control that the derivation
    found the live object is the published figure: 14 distinct accessions for
    casf2013_core_subset20, which is what latest.json carries.
    """
    systems, basis = publisher._protein_systems("casf2013_pose_v1")
    assert basis == "derived" and systems
    assert len(systems) == 94

    recorded, recorded_basis = publisher._protein_systems("casf2013_core_subset20")
    assert recorded_basis == "recorded" and len(set(recorded.values())) == 14

    assert publisher._protein_systems("a_set_nobody_recorded") == (None, "unknown")


def test_the_independence_caveat_is_derived_from_the_set_it_describes(publisher) -> None:
    """Defect 3: the caveat was a fixed string, and false for a held-out set.

    The held-out 58 is one complex per protein system, so "several are the same
    protein" is untrue of it -- and the correction runs in the figure's favour,
    which is the kind nobody catches, because it makes a clean number look
    cautious. Both halves are asserted here: the clustered set keeps the
    clustering caveat, and the one-per-system set must not get it.
    """
    split = json.loads(SPLIT_FILE.read_text(encoding="utf-8"))
    held_out, tuning = split["held_out"], split["tuning"]
    assert len(held_out) == 58 and len(split["held_out_systems"]) == 58, (
        "this test is about a set with one complex per system; the split must still be that"
    )

    held = publisher._set_breadth("casf2013_pose_v1", _subset_payload(held_out))
    tuned = publisher._set_breadth("casf2013_pose_v1", _subset_payload(tuning))

    # The clustered half keeps the caveat it earns.
    assert tuned["one_complex_per_protein_system"] is False
    assert "not independent trials" in tuned["caveat"]
    assert tuned["n_distinct_receptor_proteins_evaluated"] == 13

    # The held-out half must NOT carry it.
    assert held["one_complex_per_protein_system"] is True
    assert held["n_evaluated_complexes"] == 58
    assert held["n_distinct_receptor_proteins_evaluated"] == 58
    assert "not independent trials" not in held["caveat"], (
        "the clustering caveat is false for a set with one complex per protein system"
    )
    assert "different protein system" in held["caveat"]

    # And the two caveats must actually be different strings, or a build that
    # returned one fixed sentence for both would pass the assertions above.
    assert held["caveat"] != tuned["caveat"]


def test_the_held_out_caveat_carries_the_seed_effect_with_both_of_its_clauses(
    publisher,
) -> None:
    """The uncertainty that is real for a one-per-system set, stated whole.

    Changing only the seed moved the same figure 14.3 points. Read as the paired
    data it is, that is 5 pass-to-fail and 0 the other way: not significant
    (exact McNemar p = 0.0625, the floor for 5 discordant pairs) and not noise at
    the 2 A threshold either. Either clause alone misleads, in opposite
    directions, so both have to be in the published sentence.
    """
    split = json.loads(SPLIT_FILE.read_text(encoding="utf-8"))
    held = publisher._set_breadth("casf2013_pose_v1", _subset_payload(split["held_out"]))
    caveat = held["caveat"]

    assert "14.3" in caveat and "48.6" in caveat and "34.3" in caveat
    assert "not a statistically significant difference" in caveat
    assert "not noise" in caveat
    assert "0.0625" in caveat
    assert "2.8" in caveat, "the oracle's 2.8 points is what makes 14.3 a ranking effect"

    # The figures go out as data as well as prose, so a reader can check the
    # sentence instead of trusting it.
    seed = held["seed_sensitivity"]
    assert seed["pass_to_fail"] == 5 and seed["fail_to_pass"] == 0
    assert seed["mcnemar_exact_p"] == 0.0625
    assert seed["same_seed_control"]["discordant_pairs"] == 0, (
        "without the same-seed control the 5-0 could be run-to-run noise"
    )
    # A clustered set must not carry them: a number published beside a sentence
    # that does not use it gets quoted on its own.
    tuned = publisher._set_breadth("casf2013_pose_v1", _subset_payload(split["tuning"]))
    assert tuned["seed_sensitivity"] is None


def test_the_published_seed_figures_are_what_the_committed_arms_say(publisher) -> None:
    """The caveat's numbers against the runs they came from.

    A figure typed into a constant is a transcription, and this one is quoted to
    labs. Re-derived here from the committed arm files: pass is < 2.0 A, and
    reconstructing it must reproduce summary.json's own n_pass for all three
    arms, which is the control that the pass rule is the right one.
    """
    levers = DOCS / "validation" / "2026-12-30-selection-levers"
    summary = {row["arm"]: row for row in json.loads(
        (levers / "summary.json").read_text(encoding="utf-8"))}
    rmsd = {}
    for arm in ("baseline", "repeat", "seed7"):
        payload = json.loads((levers / f"{arm}_arm.json").read_text(encoding="utf-8"))
        rmsd[arm] = {
            r["pdb_id"]: r["top_rmsd_angstrom"]
            for r in payload["runs"] if r.get("top_rmsd_angstrom") is not None
        }

    def passes(arm):
        return {k: v < 2.0 for k, v in rmsd[arm].items()}

    # Control: the reconstruction has to agree with the stored rates, or the
    # pass rule is not the one that produced them.
    for arm in ("baseline", "repeat", "seed7"):
        stored = summary[arm]["policies"]["vina_top"]
        assert sum(passes(arm).values()) == stored["n_pass"], arm
        assert len(passes(arm)) == stored["n_evaluated"], arm

    seed = publisher.SEED_SENSITIVITY
    base, alt = passes("baseline"), passes("seed7")
    shared = sorted(set(base) & set(alt))
    p2f = [k for k in shared if base[k] and not alt[k]]
    f2p = [k for k in shared if alt[k] and not base[k]]

    assert len(shared) == seed["paired_complexes"]
    assert len(p2f) == seed["pass_to_fail"] and sorted(p2f) == seed["pass_to_fail_complexes"]
    assert len(f2p) == seed["fail_to_pass"]
    assert sum(1 for k in shared if abs(rmsd["baseline"][k] - rmsd["seed7"][k])
               > seed["rmsd_moved_threshold_angstrom"]) == seed["rmsds_moved"]
    assert summary["baseline"]["policies"]["vina_top"]["success_rate_pct"] == seed["baseline_pct"]
    assert summary["seed7"]["policies"]["vina_top"]["success_rate_pct"] == seed["alternative_pct"]
    assert round(seed["baseline_pct"] - seed["alternative_pct"], 1) == seed["moved_points"]
    oracle = (summary["baseline"]["policies"]["oracle"]["success_rate_pct"]
              - summary["seed7"]["policies"]["oracle"]["success_rate_pct"])
    assert round(oracle, 1) == seed["oracle_moved_points"]

    # The same-seed control, re-derived rather than asserted.
    rep = passes("repeat")
    assert [k for k in shared if base[k] != rep[k]] == []
    assert sum(1 for k in shared
               if abs(rmsd["baseline"][k] - rmsd["repeat"][k]) > 0.05) == 0


def test_latest_json_publishes_the_held_out_figure_with_its_framing(latest) -> None:
    """The one thing that bears on how the headline should be read.

    RETIRED AND REPLACED, with the reasoning, rather than deleted: this was
    ``test_latest_json_lists_the_held_out_benchmark_as_unmeasured``, which
    asserted the held-out set sat in ``unmeasured`` beside GNINA and cross-
    docking. That was the honest thing to publish only while no figure existed.
    The set was measured once on 2026-12-30 and sealed, so the old assertion now
    pins a false statement, and its sibling below
    (``..._cannot_sit_beside_an_unmeasured_entry``) fails on the exact state the
    old one demanded. **The behaviour being pinned is unchanged** -- the held-out
    set's bearing on the headline must be PUBLISHED and not silently absent --
    so what moved is only where that lives: ``unmeasured`` then, the measured
    block now. Deleting it outright would have dropped the coverage with it.
    """
    block = latest["held_out_pose_accuracy"]
    entries = [e for e in latest["unmeasured"] if "held-out" in e["what"].lower()]

    # The figure and the caveat are two halves of ONE invariant: exactly one of
    # them is published, never neither and never both. Asserting only that the
    # figure is present would straddle the same moved constant as the test this
    # replaced -- a tree holding the publishing code with the result files
    # reverted away publishes neither, and `git revert` lands exactly there.
    assert bool(block) != bool(entries), (
        "exactly one of the held-out figure and the held-out caveat belongs in "
        f"latest.json; figure={'present' if block else 'absent'}, "
        f"caveat={'present' if entries else 'absent'}"
    )
    if block is None:
        # No result in the tree, so the caveat is the honest thing to publish
        # and its sibling guard below is what checks it. Nothing here to assert
        # about a figure that does not exist.
        return

    # The denominator is the whole claim. A sentence reading "X % on the held-out
    # 58" is about 58, so the headline is computed over the SET SIZE and the
    # evaluated rate goes out beside it with its own denominator labelled.
    assert block["n_complexes"] == 58, block["n_complexes"]
    assert "n_complexes" in block["headline_denominator"]
    assert block["success_rate_ci95_denominator"] == "n_evaluated"
    assert block["headline_success_rate_ci95_estimator"] == "Clopper-Pearson"
    interval = block["headline_success_rate_ci95_clopper_pearson_pct"]
    assert isinstance(interval, list) and len(interval) == 2, interval
    assert interval[0] < block["headline_success_rate_pct"] < interval[1]

    # Complexes that could not be evaluated count AGAINST the headline. With any
    # exclusion the headline must therefore be strictly the lower of the two; if
    # the two denominators were ever swapped, this is what would catch it.
    excluded = block["excluded_from_evaluation"]
    assert excluded, "five complexes were not evaluated; they must be named"
    assert block["excluded_from_evaluation_unaccounted"] == 0, (
        "every complex of the set must be either evaluated or on the excluded "
        "list; a non-zero figure means the list is incomplete"
    )
    assert all(e["pdb_id"] and e["status"] for e in excluded), excluded
    evaluated_interval = block["success_rate_ci95_clopper_pearson_pct"]
    assert evaluated_interval[0] > interval[0], (
        "the evaluated-rate interval must sit above the headline's: the headline "
        "is the conservative one"
    )

    # The framing a lab reads the number with, and the reason it is only ever
    # measured once.
    notes = " ".join(block["notes"])
    assert "measured twice is a tuning set" in notes
    assert "tuned against" in notes
    assert block["governs_release_floors"] is False
    assert "release_floors.json" in notes and "casf2013_core_subset20" in notes
    assert block["sealed_as"].startswith("MEASURED "), block["sealed_as"]


def _arm_records(summary: Path) -> list[dict]:
    """The arm records in a run summary, in whichever of its two shapes it is.

    ``docs/validation/*/summary.json`` is a LIST of arms for a lever sweep and a
    single OBJECT for a one-arm run; both shapes are in the tree. A reader built
    for one of them reads the other as "no arms", and a guard whose silence means
    "nothing to report" must not have that shape.
    """
    try:
        data = json.loads(summary.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        data = [data]
    return [rec for rec in data if isinstance(rec, dict)]


def test_a_run_summary_is_read_in_both_of_the_shapes_the_record_uses(tmp_path) -> None:
    """Both shapes, because a guard that reads one of them is blind to the other."""
    as_list = tmp_path / "a" / "summary.json"
    as_list.parent.mkdir()
    as_list.write_text(json.dumps([{"arm": "x", "subset": "tuning"}]), encoding="utf-8")
    as_dict = tmp_path / "b" / "summary.json"
    as_dict.parent.mkdir()
    as_dict.write_text(json.dumps({"arm": "y", "subset": "held_out"}), encoding="utf-8")

    assert [r["arm"] for r in _arm_records(as_list)] == ["x"]
    assert [r["arm"] for r in _arm_records(as_dict)] == ["y"]
    assert _arm_records(tmp_path / "c" / "summary.json") == []


def test_a_held_out_result_in_the_tree_cannot_sit_beside_an_unmeasured_entry(latest) -> None:
    """The one way this published file goes stale with nobody editing it.

    The held-out benchmark is measured once, on another branch, and ``unmeasured``
    is a constant in the publisher: nothing notices when that result lands. So
    the moment a complete held-out run is committed, the published record calls a
    figure unmeasured while the measurement sits in the tree beside it. This is
    the loud failure that says to re-run the publisher - and not the benchmark,
    because a held-out set measured twice is a tuning set.
    """
    summaries = sorted((DOCS / "validation").glob("*/summary.json"))
    records = [rec for s in summaries for rec in _arm_records(s)]
    # Controls: the probe must be shown able to see a run, and to read the field
    # it judges on, before its silence is evidence of anything.
    assert records, f"no run summary under {DOCS / 'validation'}: this guard reads nothing"
    assert any(rec.get("subset") for rec in records), "no record carries a subset"

    measured = sorted(
        {
            str(s.parent.relative_to(DOCS))
            for s in summaries
            for rec in _arm_records(s)
            if rec.get("subset") == "held_out" and rec.get("complete")
        }
    )
    entries = [e for e in latest["unmeasured"] if "held-out" in e["what"].lower()]

    if measured:
        assert not entries, (
            f"a complete held-out run is committed ({', '.join(measured)}) while "
            "docs/validation/latest.json still lists the held-out 58 as unmeasured. "
            "Re-run scripts/publish_validation_results.py. Do NOT re-run the "
            "benchmark: a held-out set measured twice is a tuning set."
        )
    else:
        assert entries, (
            "no held-out result is in the tree, so the unmeasured entry is the "
            "honest thing to publish and it has to stay"
        )


@pytest.mark.parametrize(
    "phrase",
    [
        # the selection caveat, not just the clustering one
        "these 19 are the complexes the software was tuned against",
        "58 complexes",
        "held out",
        # the seed effect, both clauses
        "not a statistically significant difference",
        "not just noise",
    ],
)
def test_the_lab_page_discloses_that_the_published_19_are_the_tuning_set(
    phrase: str,
) -> None:
    """Defect 4: the page disclosed the clustering and not the selection.

    Flattened, because the page wraps and a fixed-string grep over wrapped
    Markdown cannot match -- an empty result would be the pass condition of a
    broken probe. Control that the flattening works: 'Clopper-Pearson' is a
    phrase this page is known to carry.
    """
    flat = _flat(DOCS / "VALIDATION_FOR_LABS.md").lower()
    assert "clopper-pearson" in flat, "control: the probe must be able to find something"
    assert phrase.lower() in flat, f"VALIDATION_FOR_LABS.md must say: {phrase}"


@pytest.mark.parametrize(
    "phrase",
    [
        "these 19 are the tuning set",
        "one per protein system, are held out",
        "not significant",
        "not noise at the 2",
    ],
)
def test_validation_md_discloses_the_selection_caveat_too(phrase: str) -> None:
    """The detailed page a reader is sent to for the set's composition.

    VALIDATION_FOR_LABS.md links here for "which 19 complexes, and which
    proteins". It disclosed the clustering and said nothing about tuning,
    held-out or casf2013_pose_v1 at all -- so the reader who follows the link
    for more detail got less of this caveat, not more.
    """
    flat = _flat(DOCS / "VALIDATION.md").lower()
    assert "clopper-pearson" in flat, "control: the probe must be able to find something"
    assert phrase.lower() in flat, f"VALIDATION.md must say: {phrase}"

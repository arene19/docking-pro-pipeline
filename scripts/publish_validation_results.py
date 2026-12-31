#!/usr/bin/env python
"""Copy benchmark results into docs/validation/<date>/ and refresh latest.json.

``docs/validation/latest.json`` is the machine-readable citation surface: the
sales/benchmark pack, the release checklist and CI can all read the published
numbers from it without parsing Markdown, and because it is *derived* from the
same ``results.json`` files that are committed beside it, it cannot drift from
the prose on ``docs/VALIDATION.md``.

It also records what is still **unmeasured**, so a reader who finds no GNINA
accuracy number there knows that is a fact about the product and not a gap in
the file.

Usage
-----
    python scripts/publish_validation_results.py \\
        --date 2026-12-26 \\
        --redock  workspaces/_validation_benchmark/benchmark/casf2013_core_subset20 \\
        --redock-name default \\
        --screening workspaces/_validation_benchmark/screening/pdb_ccd_screen_v1 \\
        --screening-name screening

Pass ``--latest-only`` to rebuild ``latest.json`` from what is already
committed under ``docs/validation/``, without copying anything new.

Every block this call does not supply is taken from the **newest committed
copy** of its results file (by date folder), so publishing one new measurement
never blanks the others. It used to: a block nobody passed was written as
``null``, which this file's own ``citation_rules`` define as *unmeasured*, so
``--latest-only`` with no arguments published every measured number as
unmeasured, and a docking-only publish did the same to screening power.

``vinardo_consensus`` is the one block not derived from a results file. That
probe's raw output was never committed, so its figures are transcribed from
``docs/VALIDATION.md`` and the block carries ``raw_results_committed: false``.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_VALIDATION = REPO_ROOT / "docs" / "validation"
BENCHMARK_SETS = REPO_ROOT / "src" / "docking_pro" / "validation" / "benchmark_sets"

#: Measurements this product does NOT have. Published alongside the ones it
#: does, so an absent number is visibly absent rather than merely missing.
UNMEASURED: list[dict[str, str]] = [
    {
        "what": "GNINA accuracy (docking power or screening power)",
        "why": (
            "The CPU image cannot start GNINA at all: the upstream binary is "
            "linked against CUDA/cuDNN libraries NVIDIA licenses only for "
            "systems with NVIDIA GPUs. GNINA is a GPU-edition feature and has "
            "never been benchmarked on it."
        ),
        "how_to_measure": (
            "On the GPU edition: ./scripts/run-validation-benchmark.sh "
            "--engines gnina, and ./scripts/run-validation-benchmark.sh "
            "--screening --engines gnina"
        ),
    },
    {
        "what": "Scoring power / ranking power (correlation with measured affinity)",
        "why": "Not run. Docking scores are for ranking within one target.",
        "how_to_measure": "Needs a registered CASF-2016 download; no set file ships for it.",
    },
    {
        "what": "Cross-docking (a ligand into a different structure of the same protein)",
        "why": "Not run. Materially harder than the self-docking that is measured.",
        "how_to_measure": "Needs a cross-docking set file; none ships.",
    },
    {
        "what": "Pocket-detection accuracy",
        "why": (
            "Not measured. Every run that places the box on an fpocket/p2rank "
            "prediction is flagged \"guessed\": true in its manifest."
        ),
        "how_to_measure": "Needs a set with annotated true pockets; none ships.",
    },
]

CITATION_RULES = [
    "Quote a number only with the n it was measured on and the set it came from.",
    "The screening set is NOT DUD-E or LIT-PCBA; never compare its figures with published DUD-E numbers.",
    "No CASF-2016 number exists for this app. Do not quote one.",
    "An entry whose value is null is unmeasured, not zero and not pending.",
    "Quote a success rate with its 95 % Clopper-Pearson interval, and name the estimator.",
    "A redocking success rate describes the proteins in its set (see set_breadth), not proteins in general.",
    "A rate goes out with the denominator it was computed over: success_rate_pct is over n_evaluated, headline_success_rate_pct is over the set size. A sentence that names the SET (\"X % on the held-out 58\") must quote the headline figure; one that names its own denominator (\"10 of 19\") may quote the evaluated one.",
    "The caveat on a rate is the set_breadth.caveat of the set it was measured on. It is derived from that set, so do not carry one set's caveat to another.",
    "set_breadth.known false means the breadth is UNKNOWN for that set, not that the set has no repeated proteins.",
    "Every pose-accuracy figure here was measured on complexes the code was tuned against; see the held-out entry under unmeasured.",
    "vinardo_consensus is a one-target probe, not a benchmark; make no enrichment claim from it.",
]

#: The receptor protein behind each complex of a redocking set, so the number
#: of distinct proteins a success rate came from is published beside the rate.
#: The interval on a rate assumes independent trials; complexes of one protein
#: share its pocket and its preparation and are not independent.
#: UniProt accession of each entry's receptor chain (its longest protein
#: entity) in RCSB's own entity records, data.rcsb.org, read 2026-12-28.
RECEPTOR_UNIPROT: dict[str, dict[str, str]] = {
    "casf2013_core_subset20": {
        "10GS": "P09211", "1A30": "P04585", "1BCU": "P00734", "1E66": "P04058",
        "1F8D": "P03472", "1GPK": "P04058", "1H23": "P04058", "1HFS": "P08254",
        "1HNN": "P11086", "1LOL": "O26232", "1NVQ": "O14757", "1O3F": "P00760",
        "1OYT": "P00734", "1PS3": "Q24451", "1Q8T": "P00517", "1SLN": "P08254",
        "1YC1": "P07900", "2BRB": "O14757", "2GSS": "P09211", "4TMN": "P00800",
    },
}

#: What changing only the random seed did to one pose-accuracy figure, which is
#: the uncertainty a set with no repeated proteins actually has. Derived from
#: the three committed arms in docs/validation/2026-12-30-selection-levers/ —
#: summary.json for the rates, and the per-complex ``top_rmsd_angstrom`` of
#: baseline_arm.json / seed7_arm.json / repeat_arm.json for the paired counts
#: (pass is < 2.0 A; reconstructing it reproduces summary.json's n_pass of
#: 17 / 12 / 17 exactly, which is the control that the pass rule is the right
#: one). The baseline-vs-repeat pair is the control that the paired comparison
#: can report *no* difference: 0 discordant, 0 RMSDs moved.
#: Independently re-derived 2026-12-30; the same figures were first reported in
#: docs/reviews/HELD-OUT-58-OVERSIGHT-2026-12-30.md (PR #301).
SEED_SENSITIVITY: dict[str, Any] = {
    "measured_on": "2026-12-30",
    "source": "docs/validation/2026-12-30-selection-levers/",
    "subset": "the 36-complex TUNING half of casf2013_pose_v1",
    "policy": "vina_top",
    "paired_complexes": 35,
    "baseline_pct": 48.6,
    "alternative_pct": 34.3,
    "moved_points": 14.3,
    "baseline_seed": 42,
    "alternative_seed": 7,
    "oracle_moved_points": 2.8,
    "pass_to_fail": 5,
    "fail_to_pass": 0,
    "pass_to_fail_complexes": ["1GPK", "1LOR", "2G70", "3UTU", "4TMN"],
    "mcnemar_exact_p": 0.0625,
    "mcnemar_floor_note": (
        "0.0625 is the smallest p 5 discordant pairs can reach (2 x 0.5^5), so "
        "this difference cannot be significant at 0.05 however one-sided it is. "
        "It is also not noise at the threshold: the split is 5-0 and 19 of 35 "
        "RMSDs moved. Both clauses are required; either alone misleads."
    ),
    "rmsds_moved": 19,
    "rmsd_moved_threshold_angstrom": 0.05,
    "same_seed_control": {
        "arms": "baseline vs repeat, both seed 42",
        "discordant_pairs": 0,
        "rmsds_moved": 0,
    },
}

#: The Vinardo / consensus probe of 2026-12-26, **transcribed** from
#: docs/VALIDATION.md ("Vinardo and consensus ranking"). Its raw output was
#: never committed, so nothing here can be derived; a test pins every figure to
#: that section so the two cannot drift apart silently.
VINARDO_CONSENSUS_PROBE: dict[str, Any] = {
    "measured_on": "2026-12-26",
    "kind": "probe",
    "is_benchmark": False,
    "raw_results_committed": False,
    "source": "docs/VALIDATION.md#vinardo-and-consensus-ranking--2026-12-26",
    "target": "1HSG (HIV-1 protease, chains A+B)",
    "box": "co-crystal MK1, 6 A padding",
    "protocol": {"exhaustiveness": 16, "random_seed": 42, "num_modes": 9},
    "image": "docking-pro:1.0.4",
    "n_actives": 7,
    "n_presumed_inactives": 7,
    "decoys_property_matched": False,
    "actives_over_decoys_auc": {
        "vina": 1.000, "vinardo": 0.980,
        "consensus_mean_rank": 1.000, "consensus_rrf": 1.000,
    },
    "ef_20pct": {
        "vina": 2.00, "vinardo": 2.00,
        "consensus_mean_rank": 2.00, "consensus_rrf": 2.00,
    },
    "native_mk1_redock_rmsd_angstrom": {"vina": 1.70, "vinardo": 3.95},
    "wall_clock_seconds_15_ligands": {"vina": 573, "vinardo": 1028, "consensus": 1601},
    "spearman_rho_vina_vs_vinardo": 0.956,
    "finding": (
        "Negative on the one target tested: Vinardo ranked worse than Vina, lost "
        "the native pose, and the consensus matched Vina without improving on it."
    ),
    "warning": (
        "One target, fourteen ligands, seven hand-picked decoys that are not "
        "property-matched. It shows that the two functions differ and roughly "
        "how much they agree; it is not an enrichment measurement."
    ),
}


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _copy_bundle(source: Path, destination: Path, prefix: str) -> list[str]:
    """Copy results.json/.csv/summary.md as ``<prefix>_*`` into ``destination``."""
    destination.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for name, target in (
        ("results.json", f"{prefix}_results.json"),
        ("results.csv", f"{prefix}_results.csv"),
        ("summary.md", f"{prefix}_summary.md"),
    ):
        candidate = source / name
        if not candidate.is_file():
            raise SystemExit(f"Missing {candidate}")
        shutil.copy2(candidate, destination / target)
        written.append(target)
    return written


def _binomial_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p)."""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    return math.fsum(math.comb(n, i) * p**i * (1.0 - p) ** (n - i) for i in range(k + 1))


def _bisect(func: Callable[[float], float]) -> float:
    """Root of a function that is negative at 0 and positive at 1."""
    low, high = 0.0, 1.0
    for _ in range(200):
        mid = (low + high) / 2.0
        if func(mid) > 0:
            high = mid
        else:
            low = mid
    return (low + high) / 2.0


def clopper_pearson_pct(passed: int, total: int, alpha: float = 0.05) -> list[float] | None:
    """95 % Clopper-Pearson ("exact") interval, in percent, to one decimal.

    The house estimator for every published rate. Solved by inverting the two
    binomial tails with bisection, so it needs no SciPy; it agrees with
    ``scipy.stats.beta.ppf`` to machine precision. Its extra width over Wilson is
    the discreteness of the binomial, **not** an allowance for correlated
    trials, and must not be presented as one.
    """
    if total <= 0:
        return None
    lower = 0.0
    if passed > 0:  # P(X >= passed | p) = alpha/2
        lower = _bisect(lambda p: (1.0 - _binomial_cdf(passed - 1, total, p)) - alpha / 2)
    upper = 1.0
    if passed < total:  # P(X <= passed | p) = alpha/2
        upper = _bisect(lambda p: alpha / 2 - _binomial_cdf(passed, total, p))
    return [round(100 * lower, 1), round(100 * upper, 1)]


def wilson_pct(passed: int, total: int, z: float = 1.959963984540054) -> list[float] | None:
    """95 % Wilson score interval, in percent. Published beside Clopper-Pearson
    so a reader who recomputes with it can see which one was quoted."""
    if total <= 0:
        return None
    phat = passed / total
    denom = 1 + z * z / total
    centre = (phat + z * z / (2 * total)) / denom
    half = z * math.sqrt(phat * (1 - phat) / total + z * z / (4 * total * total)) / denom
    return [round(100 * max(0.0, centre - half), 1), round(100 * min(1.0, centre + half), 1)]


def _rate_interval(row: dict[str, Any], *, n_complexes: int | None = None) -> dict[str, Any]:
    """Both denominators a redocking rate has, each one labelled.

    A set of N complexes of which only M could be evaluated has **two** success
    rates, and a sentence naming the set ("X % on the held-out 58") is a claim
    about N while ``n_pass / n_evaluated`` is a figure about M. Publishing only
    the second is how the two get written into one sentence, so both go out
    here with the denominator each was computed over named beside it, and the
    complexes that are missing from M listed with the reason each was dropped.

    The headline is the rate over the **set size**, because that is the
    denominator the surrounding prose names. It is the conservative one: an
    unevaluated complex counts against it, which is right for a figure a lab
    will read as "how often does this work on a set like mine".
    """
    passed, evaluated = row.get("n_pass"), row.get("n_evaluated")
    excluded = [
        {"pdb_id": pdb, "status": status}
        for status, key in (
            ("no_ligand", "no_ligand_complexes"),
            ("errored", "errored_complexes"),
        )
        for pdb in sorted(row.get(key) or [])
    ]
    block: dict[str, Any] = {
        "success_rate_denominator": "n_evaluated",
        "success_rate_ci95_estimator": None,
        "success_rate_ci95_denominator": "n_evaluated",
        "success_rate_ci95_clopper_pearson_pct": None,
        "success_rate_ci95_wilson_pct": None,
        "headline_denominator": "n_complexes (the size of the set the prose names)",
        "headline_success_rate_pct": None,
        "headline_success_rate_ci95_estimator": None,
        "headline_success_rate_ci95_clopper_pearson_pct": None,
        "excluded_from_evaluation": excluded,
        "excluded_from_evaluation_unaccounted": None,
    }
    if not isinstance(passed, int) or not isinstance(evaluated, int) or evaluated <= 0:
        return block
    block["success_rate_ci95_estimator"] = "Clopper-Pearson"
    block["success_rate_ci95_clopper_pearson_pct"] = clopper_pearson_pct(passed, evaluated)
    block["success_rate_ci95_wilson_pct"] = wilson_pct(passed, evaluated)
    if isinstance(n_complexes, int) and n_complexes > 0:
        block["headline_success_rate_pct"] = round(100 * passed / n_complexes, 1)
        block["headline_success_rate_ci95_estimator"] = "Clopper-Pearson"
        block["headline_success_rate_ci95_clopper_pearson_pct"] = clopper_pearson_pct(
            passed, n_complexes
        )
        # Every complex of the set is either evaluated or on the excluded list.
        # A non-zero figure here means the two do not add up and the excluded
        # list is incomplete, which is published rather than silently dropped.
        block["excluded_from_evaluation_unaccounted"] = (
            n_complexes - evaluated - len(excluded)
        )
    return block


def _protein_systems(set_name: str | None) -> tuple[dict[str, str] | None, str]:
    """Each complex's receptor protein system, and where that came from.

    Preferred source is the set file's own per-complex ``protein_system``,
    which ``scripts/build_pose_benchmark_set.py`` derives from UniProt
    accessions, so the breadth of a new set needs nothing typed by hand.
    ``RECEPTOR_UNIPROT`` is the fallback for a set file that predates that
    field. Returns ``(None, "unknown")`` when neither has it.
    """
    if not set_name:
        return None, "unknown"
    path = BENCHMARK_SETS / f"{set_name}.json"
    if path.is_file():
        try:
            complexes = (_load(path).get("complexes") or [])
        except (OSError, json.JSONDecodeError):
            complexes = []
        systems = {
            entry["pdb_id"]: entry["protein_system"]
            for entry in complexes
            if isinstance(entry, dict)
            and entry.get("pdb_id")
            and entry.get("protein_system")
        }
        if systems and len(systems) == len(complexes):
            return systems, "derived"
    recorded = RECEPTOR_UNIPROT.get(set_name)
    if recorded is not None:
        return dict(recorded), "recorded"
    return None, "unknown"


def _independence_caveat(
    *, n_evaluated: int, n_distinct: int, repeated: dict[str, list[str]]
) -> str:
    """The caveat this set's own structure earns, not a fixed sentence.

    Hardcoding the clustering caveat attaches it to sets where it is false, and
    a correction that runs in the figure's *favour* is the kind nobody catches:
    it makes a clean number look dirty, which reads as caution. A set with one
    complex per protein system gets the caveat that is true of it instead, and
    that one is larger.
    """
    if n_distinct < n_evaluated:
        return (
            "The evaluated complexes are not independent trials: several are the "
            "same protein. The success-rate interval assumes independence, so it "
            "understates the uncertainty, and the rate describes these proteins, "
            "not proteins in general."
        )
    return (
        "Every evaluated complex is a different protein system, so the clustering "
        "caveat that applies to a set with repeats does not apply here and the "
        "interval is not understated on that account. The interval is still not "
        "the uncertainty of the measurement. On the tuning half of this set, "
        "changing nothing but the random seed moved the same figure "
        f"{SEED_SENSITIVITY['moved_points']} points "
        f"({SEED_SENSITIVITY['baseline_pct']} % to {SEED_SENSITIVITY['alternative_pct']} % "
        f"for {SEED_SENSITIVITY['policy']}), while the pose-selection oracle over the "
        f"same poses moved {SEED_SENSITIVITY['oracle_moved_points']}. Read as the "
        "paired data it is, that was "
        f"{SEED_SENSITIVITY['pass_to_fail']} complexes going pass-to-fail and "
        f"{SEED_SENSITIVITY['fail_to_pass']} going the other way "
        f"(exact McNemar p = {SEED_SENSITIVITY['mcnemar_exact_p']}, the floor for "
        f"{SEED_SENSITIVITY['pass_to_fail']} discordant pairs): not a statistically "
        "significant difference, and not noise around the 2.0 A threshold either, "
        f"since the split is one-sided and {SEED_SENSITIVITY['rmsds_moved']} of "
        f"{SEED_SENSITIVITY['paired_complexes']} RMSDs moved. Both halves of that "
        "sentence are needed: quoting either alone misleads. So the interval is "
        "sampling uncertainty on this set, not the range a re-run would land in."
    )


def _set_breadth(set_name: str | None, payload: dict[str, Any]) -> dict[str, Any]:
    """How many distinct receptor proteins the set, and the evaluated part of
    it, came from — and, when that is not recorded, a block that says so.

    Never ``None``. A dropped block reads as *not applicable* (this set has no
    repeats) when what it means is *unknown*, and the two differ in the
    direction of the error: the citation rules send a reader to ``set_breadth``
    for the caveat on every redocking rate, so an absent block silently
    withdraws a caveat instead of flagging that it could not be derived.
    """
    systems, basis = _protein_systems(set_name)
    engine_summary = (payload.get("summary") or {}).get("vina") or {}
    left_out = set(engine_summary.get("no_ligand_complexes") or []) | set(
        engine_summary.get("errored_complexes") or []
    )
    if systems is None:
        return {
            "known": False,
            "basis": "unknown",
            "n_complexes": None,
            "n_distinct_receptor_proteins": None,
            "n_evaluated_complexes": None,
            "n_distinct_receptor_proteins_evaluated": None,
            "proteins_with_more_than_one_complex": None,
            "one_complex_per_protein_system": None,
            "grouped_by": None,
            "why_unknown": (
                f"No per-complex protein assignment for set {set_name!r}: its set "
                "file carries no protein_system field and the set is not in this "
                "script's RECEPTOR_UNIPROT. How many distinct proteins these "
                "complexes came from is UNKNOWN, which is not the same as one "
                "protein per complex."
            ),
            "how_to_record": (
                "Add protein_system to each complex in "
                "src/docking_pro/validation/benchmark_sets/<set>.json "
                "(scripts/build_pose_benchmark_set.py derives it from UniProt "
                "accessions), or add the set to RECEPTOR_UNIPROT in "
                "scripts/publish_validation_results.py."
            ),
            "caveat": (
                "Whether these complexes are independent trials is not recorded "
                "for this set, so the framing this figure needs cannot be "
                "derived. Do not present the interval as the uncertainty, and do "
                "not read the absence of a clustering caveat as its absence in "
                "the set."
            ),
        }
    evaluated = [pdb for pdb in systems if pdb not in left_out]
    by_protein: dict[str, list[str]] = {}
    for pdb in evaluated:
        by_protein.setdefault(systems[pdb], []).append(pdb)
    repeated = {
        acc: sorted(pdbs) for acc, pdbs in sorted(by_protein.items()) if len(pdbs) > 1
    }
    return {
        "known": True,
        "basis": (
            "derived from the set file's per-complex protein_system"
            if basis == "derived"
            else "recorded in RECEPTOR_UNIPROT in scripts/publish_validation_results.py"
        ),
        "n_complexes": len(systems),
        "n_distinct_receptor_proteins": len(set(systems.values())),
        "n_evaluated_complexes": len(evaluated),
        "n_distinct_receptor_proteins_evaluated": len(by_protein),
        "proteins_with_more_than_one_complex": repeated,
        "one_complex_per_protein_system": not repeated,
        "grouped_by": "UniProt accession of each entry's receptor chain, RCSB entity records",
        # n_complexes and n_distinct_receptor_proteins count the whole set FILE.
        # A run over a subset of it (the held-out half, say) evaluates fewer, so
        # those two will not match the run's own set size; the *_evaluated pair
        # is what describes the run. Said here because two keys spelled
        # n_complexes, in this block and in the rate block, otherwise read as
        # the same quantity.
        "counts_cover": (
            f"every complex listed in src/docking_pro/validation/benchmark_sets/"
            f"{set_name}.json; a run over a subset of that file evaluates fewer, "
            "which is what n_evaluated_complexes counts"
        ),
        "caveat": _independence_caveat(
            n_evaluated=len(evaluated), n_distinct=len(by_protein), repeated=repeated
        ),
        # Only the one-complex-per-system caveat cites these, so only that case
        # carries them: a figure published beside a sentence that does not use
        # it is the kind of spare number that gets quoted on its own.
        "seed_sensitivity": None if repeated else SEED_SENSITIVITY,
    }


_DATE_DIR = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _newest_committed(filename: str) -> Path | None:
    """The newest ``docs/validation/<date>/<filename>``, by date folder."""
    found = sorted(
        path
        for path in DOCS_VALIDATION.glob(f"*/{filename}")
        if _DATE_DIR.match(path.parent.name) and path.is_file()
    )
    return found[-1] if found else None


def _results_dir(path: Path) -> str:
    try:
        return str(path.resolve().parent.relative_to(REPO_ROOT)).replace("\\", "/") + "/"
    except ValueError:
        return str(path.parent).replace("\\", "/") + "/"


HELD_OUT_UNMEASURED: dict[str, str] = {
    "what": (
        "Pose accuracy on the held-out 58 of casf2013_pose_v1 "
        "(the complexes that influenced no tuning decision)"
    ),
    "why": (
        "No result for this set is in the tree, so every pose-accuracy figure "
        "this product publishes was measured on complexes the code was tuned "
        "against: the 19 behind the headline rate are all in the TUNING half of "
        "casf2013_pose_v1_split.json, and that split's own rule puts every "
        "protein system containing one of them wholly on the tuning side. The "
        "held-out 58 is the set that answers how the product does on proteins it "
        "was not shaped around."
    ),
    "how_to_measure": (
        "Run the benchmark against the held-out half ONCE and commit the arm "
        "under docs/validation/, which is where this script looks for it. Once "
        "a complete run is there this entry is replaced automatically by the "
        "held_out_pose_accuracy block. A held-out set measured twice is a "
        "tuning set, so it is measured once and no more."
    ),
}


def _unmeasured_list(held_out_block: dict[str, Any] | None) -> list[dict[str, str]]:
    """``UNMEASURED``, plus the held-out caveat when there is no figure yet.

    The caveat and the figure are the two halves of one invariant: exactly one
    of them is published, never neither and never both. Keeping the caveat in
    the ``UNMEASURED`` constant could not express that -- a constant cannot know
    whether a result exists -- so a tree holding this code and no result file
    published neither, and the guard in
    ``tests/test_validation_figures_and_caveats.py`` then demanded an entry this
    script could no longer produce. ``git revert`` of the publishing change is
    an ordinary operation and lands in exactly that state.
    """
    if held_out_block is not None:
        return list(UNMEASURED)
    # Back in the same place it sat before the set was measured: after
    # cross-docking, before pocket detection.
    out = list(UNMEASURED)
    for index, entry in enumerate(out):
        if "pocket" in entry["what"].lower():
            out.insert(index, dict(HELD_OUT_UNMEASURED))
            return out
    out.append(dict(HELD_OUT_UNMEASURED))
    return out


def _held_out_pose_accuracy_block() -> dict[str, Any] | None:
    """Pose accuracy on complexes that influenced no tuning decision.

    Discovered from the tree, not from a flag, and from the same files that
    ``tests/test_validation_figures_and_caveats.py`` globs, so the published
    record and the guard policing it cannot disagree about whether a held-out
    result exists. Behind a flag, a ``--latest-only`` rebuild that forgot it
    would drop this block in silence while the guard stayed green -- and the
    guard only fires on the opposite mistake.

    The headline denominator is the SET SIZE, never ``n_evaluated``: a sentence
    reading "X % on the held-out 58" is a claim about 58, and an unevaluated
    complex counts against it. The seal from ``casf2013_pose_v1_split.json``
    goes out beside the figure, because the figure's whole value is that the
    set was measured once and cannot honestly be measured again.
    """
    split_path = (
        REPO_ROOT / "src" / "docking_pro" / "validation" / "benchmark_sets"
        / "casf2013_pose_v1_split.json"
    )
    seal = ""
    if split_path.is_file():
        try:
            seal = _load(split_path).get("held_out_status") or ""
        except (OSError, ValueError):
            seal = ""

    for path in sorted(DOCS_VALIDATION.glob("*/summary.json")):
        try:
            payload = _load(path)
        except (OSError, ValueError):
            continue
        # A run summary is a LIST of arms for a lever sweep and a single OBJECT
        # for a one-arm run. Both shapes are in the tree; a reader built for one
        # reads the other as "no arms".
        for rec in payload if isinstance(payload, list) else [payload]:
            if not isinstance(rec, dict):
                continue
            if rec.get("subset") != "held_out" or not rec.get("complete"):
                continue
            # The product's shipped default, registered as the headline BEFORE
            # the run. Never the best-scoring policy: choosing one after seeing
            # the results is exactly what turns a held-out figure into a tuning
            # figure, which would cost the set its only reason to exist.
            row = (rec.get("policies") or {}).get("vina_top")
            if not isinstance(row, dict):
                continue
            # This summary names its exclusion buckets `errors`/`no_ligand`;
            # _rate_interval reads the redocking spellings. Same complexes.
            row = dict(
                row,
                errored_complexes=row.get("errors"),
                no_ligand_complexes=row.get("no_ligand"),
            )
            n_complexes = row.get("n_complexes")
            folder = path.parent.name
            stamp = re.match(r"(\d{4}-\d{2}-\d{2})", folder)
            return {
                "measured_on": stamp.group(1) if stamp else None,
                "sealed_as": seal,
                "set": rec.get("set"),
                "subset": "held_out",
                "arm": rec.get("arm"),
                "selection_policy": (
                    "vina_top -- the product's shipped default (the top-ranked "
                    "Vina pose), registered as the headline before the run"
                ),
                "n_complexes": n_complexes,
                "n_protein_systems": row.get("n_protein_systems"),
                "success_criterion": (
                    "top-ranked pose RMSD < 2.0 A vs. the crystal pose, "
                    "symmetry-corrected"
                ),
                **_rate_interval(row, n_complexes=n_complexes),
                "median_rmsd_angstrom": row.get("median_rmsd_angstrom"),
                "best_rmsd_angstrom": row.get("best_rmsd_angstrom"),
                "worst_rmsd_angstrom": row.get("worst_rmsd_angstrom"),
                "governs_release_floors": False,
                "notes": [
                    "Measured once, on complexes in distinct protein systems, "
                    "none of which influenced any tuning decision. It will not "
                    "be measured again: a held-out set measured twice is a "
                    "tuning set.",
                    "This figure governs NEITHER release floor. Both floors in "
                    "release_floors.json are measured on casf2013_core_subset20 "
                    "-- a different, smaller set -- and both are currently unmet "
                    "by a deliberate owner decision, not by this result.",
                    "Every OTHER pose-accuracy figure this product publishes was "
                    "measured on complexes the code was tuned against.",
                ],
                "results_dir": f"docs/validation/{folder}",
            }
    return None


def _docking_power_block(path: Path, *, date: str, results_dir: str) -> dict[str, Any]:
    payload = _load(path)
    bset = payload.get("benchmark_set") or {}
    summary = payload.get("summary") or {}
    engines: dict[str, Any] = {}
    for engine, row in summary.items():
        engines[engine] = {
            "n_attempted": row.get("n_attempted"),
            "n_evaluated": row.get("n_evaluated"),
            "n_pass": row.get("n_pass"),
            "success_rate_pct": row.get("success_rate_pct"),
            **_rate_interval(row, n_complexes=bset.get("n_complexes")),
            "median_rmsd_angstrom": row.get("median_rmsd_angstrom"),
            "mean_rmsd_angstrom": row.get("mean_rmsd_angstrom"),
            "worst_rmsd_angstrom": row.get("worst_rmsd_angstrom"),
            "failed_complexes": row.get("failed_complexes"),
            "errored_complexes": row.get("errored_complexes"),
            "no_ligand_complexes": row.get("no_ligand_complexes"),
            "seconds_per_complex": (
                round(float(row["total_seconds"]) / int(row["n_attempted"]), 1)
                if row.get("total_seconds") and row.get("n_attempted")
                else None
            ),
        }
    return {
        "measured_on": date,
        "set": bset.get("name"),
        "n_complexes": bset.get("n_complexes"),
        "set_breadth": _set_breadth(bset.get("name"), payload),
        "success_criterion": "top-ranked pose RMSD < 2.0 A vs. the crystal pose, symmetry-corrected",
        "protocol": payload.get("settings", {}).get("docking_params"),
        "environment": payload.get("environment"),
        "wall_clock_seconds": payload.get("wall_clock_seconds"),
        "engines": engines,
        "results_dir": results_dir,
    }


def _screening_power_block(path: Path, *, date: str, results_dir: str) -> dict[str, Any]:
    payload = _load(path)
    sset = payload.get("screening_set") or {}
    summary = payload.get("summary") or {}
    per_target = summary.get("per_target") or []
    settings = payload.get("settings") or {}

    targets = [
        {
            "target": row.get("target"),
            "label": row.get("target_label"),
            "pdb_id": row.get("pdb_id"),
            "engine": row.get("engine"),
            "n_compounds": row.get("n_compounds_in_set"),
            "n_actives": row.get("n_actives_in_set"),
            "n_scored": row.get("n_scored"),
            "n_actives_unscored": row.get("n_actives_unscored"),
            "n_decoys_unscored": row.get("n_decoys_unscored"),
            "roc_auc": row.get("roc_auc"),
            "ef_1pct": row.get("ef_1pct"),
            "ef_1pct_ceiling": row.get("ef_1pct_ceiling"),
            "ef_5pct": row.get("ef_5pct"),
            "bedroc_alpha20": row.get("bedroc_alpha20"),
            "bedroc_random_baseline": row.get("bedroc_random_baseline"),
            "wall_clock_seconds_per_compound": row.get("wall_clock_seconds_per_compound"),
        }
        for row in per_target
    ]
    return {
        "measured_on": date,
        "set": sset.get("name"),
        "set_licence": sset.get("licence"),
        "n_targets": sset.get("n_targets"),
        "n_compounds": sum(int(t.get("n_compounds") or 0) for t in targets),
        "is_cut_down_run": bool(settings.get("compounds_per_target_limit")),
        "compounds_per_target_limit": settings.get("compounds_per_target_limit"),
        "definitions": sset.get("definitions"),
        "protocol": settings.get("docking_params"),
        "environment": payload.get("environment"),
        "wall_clock_seconds": payload.get("wall_clock_seconds"),
        "overall": summary.get("overall"),
        "per_target": targets,
        "results_dir": results_dir,
        "comparability_warning": (
            "This set is not DUD-E and not LIT-PCBA. Its decoys come from the PDB "
            "Chemical Component Dictionary and are presumed inactive, not measured "
            "inactive. Do not compare these figures with published DUD-E numbers."
        ),
    }


def _reproducibility_block(first: Path, second: Path) -> dict[str, Any]:
    sys.path.insert(0, str(REPO_ROOT / "src"))
    from docking_pro.validation.release_gate import rmsd_by_key

    left = rmsd_by_key(_load(first))
    right = rmsd_by_key(_load(second))
    shared = left.keys() & right.keys()
    drifted = [k for k in shared if round(left[k], 3) != round(right[k], 3)]
    return {
        "independent_runs": 2,
        "rmsd_agreement_decimals": 3,
        "complexes_compared": len(shared),
        "complexes_that_drifted": len(drifted),
        "drifted": sorted(f"{k[0]}/{k[1]}" for k in drifted),
        "largest_difference_angstrom": (
            round(max(abs(left[k] - right[k]) for k in shared), 6) if shared else None
        ),
    }


def _screening_wall_clock_block(path: Path, *, measured_on: str, results_dir: str) -> dict[str, Any]:
    """The screening wall-clock baseline: a separate, single-target run, not the
    three-target screening run, so it is its own block and never merged into
    ``screening_power``."""
    payload = _load(path)
    summary = payload.get("summary") or {}
    recommendation = payload.get("recommendation") or {}
    protocols = payload.get("protocols_seen") or {}
    return {
        "measured_on": measured_on,
        "kind": payload.get("kind"),
        "protocol_args": protocols.get("protocol_args"),
        "protocol": protocols.get("docking_params"),
        "compounds_per_repeat": protocols.get("compounds_per_target_limit"),
        "protocols_mixed": payload.get("protocols_mixed"),
        "machine": payload.get("machine"),
        "cores_in_container": payload.get("cores"),
        "concurrent": payload.get("concurrent"),
        "n_repeats_attempted": summary.get("n_repeats_attempted"),
        "n_repeats_counted": summary.get("n_repeats_counted"),
        "n_repeats_void": summary.get("n_repeats_void"),
        "statistic": "median; no mean is published",
        "median_seconds_per_compound": summary.get("median_seconds_per_compound"),
        "min_seconds_per_compound": summary.get("min_seconds_per_compound"),
        "max_seconds_per_compound": summary.get("max_seconds_per_compound"),
        "seconds_per_compound_values": summary.get("seconds_per_compound_values"),
        "spread_factor": summary.get("spread_factor"),
        "gate_ceiling_seconds_per_compound": recommendation.get("max_seconds_per_compound"),
        "gate_slowdown_factor": recommendation.get("slowdown_factor"),
        "results_dir": results_dir,
        "scope_warning": (
            "A separate run from the screening_power run: one target, a fixed set of "
            "compounds, repeated. It is a throughput floor for regression gating, not "
            "the three-target run's timing, and was never measured on a GitHub-hosted runner."
        ),
    }


def _vinardo_consensus_block() -> dict[str, Any]:
    return json.loads(json.dumps(VINARDO_CONSENSUS_PROBE))  # a copy, never the constant


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--date", default=None, help="Publication date folder (default: today, UTC)")
    parser.add_argument("--redock", default=None, help="Redocking output directory to publish")
    parser.add_argument("--redock-name", default="default", help="File prefix for the redocking bundle")
    parser.add_argument("--redock-repeat", default=None, help="Second redocking run, for reproducibility")
    parser.add_argument("--redock-repeat-name", default="default_repeat")
    parser.add_argument("--screening", default=None, help="Screening output directory to publish")
    parser.add_argument("--screening-name", default="screening")
    parser.add_argument(
        "--from-docking-power",
        default=None,
        help="Existing docs/validation/<date>/<prefix>_results.json to cite for docking power "
        "when this publish only adds screening results",
    )
    parser.add_argument(
        "--from-docking-power-repeat",
        default=None,
        help="Its reproducibility re-run, for the reproducibility block",
    )
    parser.add_argument(
        "--from-screening",
        default=None,
        help="Existing docs/validation/<date>/<prefix>_results.json to cite for screening "
        "power (default: the newest committed one)",
    )
    parser.add_argument(
        "--from-wall-clock",
        default=None,
        help="Existing screening_timing_baseline.json to cite for the wall-clock baseline "
        "(default: the newest committed one)",
    )
    parser.add_argument("--latest-only", action="store_true", help="Only rebuild latest.json")
    parser.add_argument(
        "--latest-out",
        default=None,
        help="Write latest.json here instead of docs/validation/latest.json. For "
        "checking what the publisher would produce without touching the committed "
        "copy — a test that rewrites a published artifact leaves the tree dirty.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    date = args.date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out_dir = DOCS_VALIDATION / date

    docking_json: Path | None = None
    docking_repeat_json: Path | None = None
    screening_json: Path | None = None
    docking_dir = screening_dir = ""

    if not args.latest_only:
        if args.redock:
            _copy_bundle(Path(args.redock), out_dir, args.redock_name)
            docking_json = out_dir / f"{args.redock_name}_results.json"
            docking_dir = f"docs/validation/{date}/"
            print(f"Published redocking bundle → {out_dir} ({args.redock_name}_*)")
        if args.redock_repeat:
            _copy_bundle(Path(args.redock_repeat), out_dir, args.redock_repeat_name)
            docking_repeat_json = out_dir / f"{args.redock_repeat_name}_results.json"
            print(f"Published reproducibility bundle ({args.redock_repeat_name}_*)")
        if args.screening:
            _copy_bundle(Path(args.screening), out_dir, args.screening_name)
            screening_json = out_dir / f"{args.screening_name}_results.json"
            screening_dir = f"docs/validation/{date}/"
            print(f"Published screening bundle ({args.screening_name}_*)")

    if docking_json is None and args.from_docking_power:
        docking_json = Path(args.from_docking_power)
        docking_dir = _results_dir(docking_json)
    if docking_repeat_json is None and args.from_docking_power_repeat:
        docking_repeat_json = Path(args.from_docking_power_repeat)
    if screening_json is None and args.from_screening:
        screening_json = Path(args.from_screening)
        screening_dir = _results_dir(screening_json)

    # A block this call did not supply comes from its newest committed copy.
    # Leaving it null would publish a measured number as "unmeasured".
    if docking_json is None:
        docking_json = _newest_committed(f"{args.redock_name}_results.json")
        if docking_json is not None:
            docking_dir = _results_dir(docking_json)
    if docking_repeat_json is None and docking_json is not None:
        # Only ever the re-run beside its own first run: pairing a run with a
        # repeat from another date would report drift between two protocols.
        sibling = docking_json.parent / f"{args.redock_repeat_name}_results.json"
        if sibling.is_file():
            docking_repeat_json = sibling
    if screening_json is None:
        screening_json = _newest_committed(f"{args.screening_name}_results.json")
        if screening_json is not None:
            screening_dir = _results_dir(screening_json)
    wall_clock_json = (
        Path(args.from_wall_clock)
        if args.from_wall_clock
        else _newest_committed("screening_timing_baseline.json")
    )

    version_file = REPO_ROOT / "VERSION"
    # Resolved before the dict, not inside it: the figure and the caveat are two
    # halves of one invariant, and binding this in a dict literal would make
    # publishing the right one depend on the order the keys happen to be in.
    held_out_block = _held_out_pose_accuracy_block()
    latest: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "product": "Arene Docking",
        "product_version": version_file.read_text(encoding="utf-8").strip()
        if version_file.is_file()
        else None,
        "generated_by": "scripts/publish_validation_results.py",
        "source_of_truth": (
            "Derived from the results.json files committed under docs/validation/ "
            "(docking_power, screening_power, reproducibility, screening_wall_clock: "
            "the newest committed copy of each, unless the publishing call named "
            "one). vinardo_consensus is the exception: that probe's raw output was "
            "never committed, so its figures are transcribed from docs/VALIDATION.md "
            "and the block says so. docs/VALIDATION.md is the prose for the same numbers."
        ),
        "docking_power": None,
        "screening_power": None,
        "reproducibility": None,
        "screening_wall_clock": None,
        "vinardo_consensus": _vinardo_consensus_block(),
        "held_out_pose_accuracy": held_out_block,
        "unmeasured": _unmeasured_list(held_out_block),
        "citation_rules": CITATION_RULES,
    }

    if docking_json and docking_json.is_file():
        measured_on = docking_json.parent.name
        latest["docking_power"] = _docking_power_block(
            docking_json, date=measured_on, results_dir=docking_dir
        )
    if docking_json and docking_repeat_json and docking_repeat_json.is_file():
        latest["reproducibility"] = _reproducibility_block(docking_json, docking_repeat_json)
    if screening_json and screening_json.is_file():
        # The folder the results sit in, not --date: a rebuild on another day
        # must not restamp when the screening was measured.
        latest["screening_power"] = _screening_power_block(
            screening_json, date=screening_json.parent.name, results_dir=screening_dir
        )
    if wall_clock_json is not None and wall_clock_json.is_file():
        latest["screening_wall_clock"] = _screening_wall_clock_block(
            wall_clock_json,
            measured_on=wall_clock_json.parent.name,
            results_dir=_results_dir(wall_clock_json),
        )

    latest_path = (
        Path(args.latest_out) if args.latest_out else DOCS_VALIDATION / "latest.json"
    )
    latest_path.parent.mkdir(parents=True, exist_ok=True)
    latest_path.write_text(json.dumps(latest, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {latest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

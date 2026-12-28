"""The release gate: it has to actually fail, and it has to catch drift.

A gate nobody has watched fail is not a gate. Every check in
``docking_pro.validation.release_gate`` is exercised here in both directions,
and the CLI is driven end to end so the non-zero exit status is asserted and
not assumed.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from docking_pro.validation.release_gate import (
    DEFAULT_FLOORS_PATH,
    SKIP_NOT_COMPARABLE,
    SKIP_NO_FLOOR,
    check_determinism,
    check_redocking,
    check_redocking_performance,
    check_screening,
    check_screening_performance,
    evaluate,
    load_floors,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
GATE_SCRIPT = REPO_ROOT / "scripts" / "check_release_gates.py"


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------


def _floors(**overrides) -> dict:
    base = {
        "redocking": {
            "engines": {
                "vina": {
                    "min_success_rate_pct": 70.0,
                    "max_median_rmsd_angstrom": 1.6,
                    "min_evaluated_fraction": 0.9,
                }
            },
            "accuracy_floors_min_complexes": 20,
            "determinism": {"rmsd_decimals": 3, "max_drifted_complexes": 0},
            "performance": {
                "baseline_seconds_per_complex": 33.0,
                "max_seconds_per_complex": 165.0,
                "slowdown_factor": 5.0,
                "baseline_docking_params": {
                    "exhaustiveness": 16,
                    "num_modes": 9,
                    "num_conformers": 20,
                    "n_cpu": None,
                },
            },
        },
        "screening": {
            "engines": {
                "vina": {
                    "min_mean_roc_auc": 0.6,
                    "min_worst_roc_auc": 0.5,
                    "min_mean_ef_1pct": 2.0,
                    "min_scored_fraction": 0.9,
                }
            },
            "performance": {
                "baseline_seconds_per_compound": 11.0,
                "max_seconds_per_compound": 55.0,
                "slowdown_factor": 5.0,
            },
        },
    }
    base.update(overrides)
    return base


def _redock_payload(
    *,
    success_rate: float = 78.9,
    median_rmsd: float = 1.07,
    rmsds: dict[str, float] | None = None,
    total_seconds: float = 660.0,
    n_attempted: int = 20,
    n_evaluated: int = 19,
    docking_params: dict | None = None,
) -> dict:
    rmsds = rmsds if rmsds is not None else {"1BCU": 0.07, "1E66": 0.23, "4TMN": 3.48}
    if docking_params is None:
        docking_params = {
            "exhaustiveness": 16,
            "num_modes": 9,
            "num_conformers": 20,
            "n_cpu": None,
        }
    return {
        "settings": {"docking_params": docking_params},
        "summary": {
            "vina": {
                "n_attempted": n_attempted,
                "n_evaluated": n_evaluated,
                "n_pass": 15,
                "success_rate_pct": success_rate,
                "median_rmsd_angstrom": median_rmsd,
                "total_seconds": total_seconds,
            }
        },
        "outcomes": [
            {"pdb_id": pdb, "engine": "vina", "rmsd_angstrom": value}
            for pdb, value in rmsds.items()
        ],
    }


def _screening_payload(
    *,
    mean_auc: float = 0.74,
    worst_auc: float = 0.61,
    mean_ef1: float = 4.5,
    n_scored: int = 495,
    n_total: int = 500,
    total_seconds: float = 5500.0,
) -> dict:
    return {
        "summary": {
            "overall": {
                "vina": {
                    "mean_roc_auc": mean_auc,
                    "worst_roc_auc": worst_auc,
                    "mean_ef_1pct": mean_ef1,
                }
            },
            "per_target": [
                {
                    "target": "cdk2",
                    "engine": "vina",
                    "n_compounds_in_set": n_total,
                    "n_scored": n_scored,
                    "total_seconds": total_seconds,
                    "metrics_computable": True,
                    "roc_auc": mean_auc,
                }
            ],
        }
    }


# --------------------------------------------------------------------------
# docking power
# --------------------------------------------------------------------------


def test_good_redocking_run_passes_every_gate() -> None:
    report = check_redocking(_redock_payload(), _floors())
    assert report.ok, report.render()
    assert not report.skipped


def test_success_rate_below_floor_fails() -> None:
    report = check_redocking(_redock_payload(success_rate=61.0), _floors())
    assert not report.ok
    names = [r.name for r in report.failures]
    assert "redocking.vina.success_rate" in names
    assert "61" in report.render()


def test_success_rate_exactly_on_the_floor_passes() -> None:
    """A floor is a minimum, not a strict inequality — 70.0 clears 70.0."""
    report = check_redocking(_redock_payload(success_rate=70.0), _floors())
    assert report.ok, report.render()


def test_median_rmsd_above_its_ceiling_fails_even_when_the_pass_count_holds() -> None:
    """Same number of passes, every pose half an angstrom worse: a regression."""
    report = check_redocking(
        _redock_payload(success_rate=78.9, median_rmsd=1.9), _floors()
    )
    assert not report.ok
    assert "redocking.vina.median_rmsd" in [r.name for r in report.failures]


def test_too_many_complexes_dropped_fails() -> None:
    """A run that quietly evaluates half the set must not pass on its average."""
    report = check_redocking(
        _redock_payload(n_attempted=20, n_evaluated=10), _floors()
    )
    assert not report.ok
    assert "redocking.vina.evaluated_fraction" in [r.name for r in report.failures]


def test_missing_engine_with_a_floor_fails_rather_than_being_ignored() -> None:
    payload = _redock_payload()
    payload["summary"] = {"gnina": payload["summary"]["vina"]}
    report = check_redocking(payload, _floors())
    assert not report.ok
    assert "redocking.vina.present" in [r.name for r in report.failures]


def test_a_null_floor_is_reported_as_skipped_not_as_a_pass() -> None:
    floors = _floors()
    floors["redocking"]["engines"]["vina"]["min_success_rate_pct"] = None
    report = check_redocking(_redock_payload(success_rate=5.0), floors)
    skipped = [r.name for r in report.skipped]
    assert "redocking.vina.success_rate" in skipped
    assert "Nothing is being guarded" in report.render()


def test_a_measured_value_that_is_missing_fails_against_a_real_floor() -> None:
    payload = _redock_payload()
    payload["summary"]["vina"]["success_rate_pct"] = None
    report = check_redocking(payload, _floors())
    assert not report.ok
    assert "cannot clear a gate" in report.render()


# --------------------------------------------------------------------------
# performance
# --------------------------------------------------------------------------


def test_normal_wall_clock_passes_and_a_five_times_slowdown_fails() -> None:
    fast = check_redocking_performance(_redock_payload(total_seconds=660.0), _floors())
    assert fast.ok, fast.render()

    # 20 complexes at 33 s is 660 s; six times that is 198 s each.
    slow = check_redocking_performance(_redock_payload(total_seconds=3960.0), _floors())
    assert not slow.ok
    assert "seconds_per_complex" in [r.name for r in slow.failures][0]


def test_a_four_complex_subset_gets_no_accuracy_verdict() -> None:
    """Found by running the per-PR gate end to end for the first time.

    It failed on a clean tree. Not a regression -- arithmetic. Over 4
    complexes, 3 of which produce an RMSD, the achievable success rates are
    0, 33, 67 and 100 %, so a floor of 70 % cannot be met short of perfection;
    and the set's one ligand-less entry takes the evaluated fraction to 0.75
    against a 0.9 floor whenever it is drawn. A gate that fails every PR for
    reasons no author can fix teaches people to ignore it.
    """
    subset = _redock_payload(success_rate=66.7, n_attempted=4, n_evaluated=3)

    report = check_redocking(subset, _floors())

    assert report.ok, "a subset we cannot judge must not fail the build"
    statuses = {r.name: r.status for r in report.results}
    assert statuses["redocking.vina.accuracy"] == "skip"
    assert "redocking.vina.success_rate" not in statuses
    assert "redocking.vina.evaluated_fraction" not in statuses


def test_the_full_set_still_gets_a_real_accuracy_verdict() -> None:
    """The skip is about size, not an escape hatch."""
    bad = _redock_payload(success_rate=51.0, n_attempted=20, n_evaluated=19)
    report = check_redocking(bad, _floors())
    assert not report.ok
    assert "redocking.vina.success_rate" in {r.name for r in report.failures}


def test_floors_without_a_minimum_size_still_judge_every_run() -> None:
    """An older floors file should claim less, not start failing."""
    floors = _floors()
    floors["redocking"].pop("accuracy_floors_min_complexes")
    report = check_redocking(
        _redock_payload(success_rate=51.0, n_attempted=4, n_evaluated=3), floors
    )
    assert not report.ok, "with no minimum recorded, the floors apply as before"


def test_a_cut_down_run_gets_no_wall_clock_verdict_rather_than_a_free_pass() -> None:
    """The per-PR gate runs a cheaper protocol than the baseline was measured at.

    At exhaustiveness 8 with 4 conformers a complex is faster for reasons that
    have nothing to do with a regression. Comparing that against a ceiling
    measured at exhaustiveness 16 with 20 conformers would hand out a pass for
    running a smaller benchmark, which is worse than not checking: it reads as
    evidence. The gate has to say it cannot tell.
    """
    cut_down = _redock_payload(
        total_seconds=160.0,
        n_attempted=4,
        n_evaluated=4,
        docking_params={
            "exhaustiveness": 8,
            "num_modes": 9,
            "num_conformers": 4,
            "n_cpu": 1,
        },
    )
    report = check_redocking_performance(cut_down, _floors())

    assert report.ok, "a run we cannot judge must not fail the build"
    statuses = {r.name: r.status for r in report.results}
    assert statuses["redocking.performance.seconds_per_complex"] == "skip"

    detail = [r.detail for r in report.results][0]
    assert "exhaustiveness" in detail and "num_conformers" in detail
    assert "n_cpu" in detail


def test_a_slowdown_at_the_baseline_settings_still_fails() -> None:
    """The skip must be about comparability, not an escape hatch."""
    slow = check_redocking_performance(_redock_payload(total_seconds=3960.0), _floors())
    assert not slow.ok


def test_floors_without_baseline_settings_still_compare() -> None:
    """An older floors file should claim less, not start failing."""
    floors = _floors()
    floors["redocking"]["performance"].pop("baseline_docking_params")
    report = check_redocking_performance(
        _redock_payload(total_seconds=3960.0, docking_params={"exhaustiveness": 8}),
        floors,
    )
    assert not report.ok, "with no baseline settings recorded, the ceiling applies"


def test_the_shipped_floors_record_what_the_wall_clock_baseline_was_measured_under() -> None:
    """A ceiling with no protocol beside it cannot be checked by a reviewer."""
    floors = load_floors()
    perf = floors["redocking"]["performance"]
    assert perf["baseline_docking_params"]["exhaustiveness"] == 16
    assert perf["baseline_docking_params"]["num_conformers"] == 20
    assert "GitHub-hosted runner" in perf["baseline_host"]


def test_screening_wall_clock_gate_fires_on_a_large_slowdown() -> None:
    ok = check_screening_performance(_screening_payload(total_seconds=5500.0), _floors())
    assert ok.ok, ok.render()
    slow = check_screening_performance(_screening_payload(total_seconds=40000.0), _floors())
    assert not slow.ok


def _screening_protocol_floors(**protocol) -> dict:
    """Floors whose screening ceiling records the protocol it was measured on."""
    floors = _floors()
    floors["screening"]["performance"].update(
        {
            "baseline_docking_params": {
                "exhaustiveness": 8,
                "num_modes": 9,
                "num_conformers": 20,
                "n_cpu": None,
            },
            "baseline_protocol": {
                "screening_set": "pdb_ccd_screen_v1",
                "target_keys": ["cdk2"],
                "compounds_per_target_limit": 40,
                **protocol,
            },
        }
    )
    return floors


def _screening_run(
    *,
    total_seconds: float = 440.0,
    n_total: int = 40,
    exhaustiveness: int = 8,
    screening_set: str = "pdb_ccd_screen_v1",
    target_keys: list[str] | None = None,
    limit: int | None = 40,
) -> dict:
    """A screening payload carrying the protocol fields the gate now checks."""
    payload = _screening_payload(total_seconds=total_seconds, n_total=n_total, n_scored=n_total)
    payload["screening_set"] = {"name": screening_set}
    payload["settings"] = {
        "docking_params": {
            "exhaustiveness": exhaustiveness,
            "num_modes": 9,
            "num_conformers": 20,
            "n_cpu": None,
        },
        "target_keys": target_keys if target_keys is not None else ["cdk2"],
        "compounds_per_target_limit": limit,
    }
    payload["summary"]["per_target"][0]["wall_clock_seconds"] = total_seconds
    return payload


def test_a_matching_screening_protocol_is_judged_against_the_ceiling() -> None:
    floors = _screening_protocol_floors()
    ok = check_screening_performance(_screening_run(total_seconds=440.0), floors)
    assert ok.ok, ok.render()
    assert not ok.skipped, ok.render()
    slow = check_screening_performance(_screening_run(total_seconds=4000.0), floors)
    assert not slow.ok, slow.render()


@pytest.mark.parametrize(
    "difference, expected",
    [
        ({"exhaustiveness": 16}, "exhaustiveness"),
        ({"screening_set": "some_other_set"}, "set"),
        ({"target_keys": ["cdk2", "thrombin"]}, "targets"),
        ({"limit": None}, "per-target limit"),
    ],
)
def test_a_screening_run_on_another_protocol_is_skipped_not_compared(
    difference: dict, expected: str
) -> None:
    """Composition drives this number, so a different cut is a different measurement.

    Each of these would otherwise be read as a speed-up or a slowdown. A full
    run of three targets is slower per compound than a 40-compound cut of cdk2
    for reasons that have nothing to do with a regression, and the gate must
    say so rather than congratulate itself.
    """
    floors = _screening_protocol_floors()
    report = check_screening_performance(
        _screening_run(total_seconds=40000.0, **difference), floors
    )
    assert report.ok, "an incomparable run must not fail the gate"
    assert len(report.skipped) == 1, report.render()
    detail = report.skipped[0].detail
    assert "Not comparable" in detail
    assert expected in detail


def test_an_older_floors_file_without_a_screening_protocol_still_applies_its_ceiling() -> None:
    """Recording no protocol must stop the gate over-claiming, not start failing it."""
    report = check_screening_performance(
        _screening_run(total_seconds=40000.0, exhaustiveness=16), _floors()
    )
    assert not report.ok, report.render()


# --------------------------------------------------------------------------
# determinism
# --------------------------------------------------------------------------


def test_two_identical_runs_pass_the_determinism_gate() -> None:
    payload = _redock_payload()
    report = check_determinism(payload, json.loads(json.dumps(payload)), _floors())
    assert report.ok, report.render()


def test_drift_in_the_fourth_decimal_is_tolerated_at_three_decimals() -> None:
    first = _redock_payload(rmsds={"1BCU": 1.0701, "1E66": 0.2300})
    second = _redock_payload(rmsds={"1BCU": 1.0703, "1E66": 0.2301})
    report = check_determinism(first, second, _floors())
    assert report.ok, report.render()


def test_injected_drift_in_the_third_decimal_fails() -> None:
    """The published claim is 'matched to three decimals'. Break it by 0.001."""
    first = _redock_payload(rmsds={"1BCU": 0.070, "1E66": 0.230, "4TMN": 3.480})
    second = _redock_payload(rmsds={"1BCU": 0.070, "1E66": 0.231, "4TMN": 3.480})
    report = check_determinism(first, second, _floors())
    assert not report.ok
    failure = [r for r in report.failures if r.name.endswith("rmsd_drift")][0]
    assert failure.measured == 1
    assert "1E66" in failure.detail


def test_large_injected_drift_fails_and_names_every_complex() -> None:
    first = _redock_payload(rmsds={"1BCU": 0.07, "1E66": 0.23, "4TMN": 3.48})
    second = _redock_payload(rmsds={"1BCU": 1.07, "1E66": 2.23, "4TMN": 3.48})
    report = check_determinism(first, second, _floors())
    assert not report.ok
    detail = [r for r in report.failures if r.name.endswith("rmsd_drift")][0].detail
    assert "1BCU" in detail and "1E66" in detail


def test_a_run_that_silently_drops_a_complex_fails_rather_than_agreeing() -> None:
    first = _redock_payload(rmsds={"1BCU": 0.07, "1E66": 0.23, "4TMN": 3.48})
    second = _redock_payload(rmsds={"1BCU": 0.07, "1E66": 0.23})
    report = check_determinism(first, second, _floors())
    assert not report.ok
    assert "same_complexes" in [r.name for r in report.failures][0]


def test_determinism_cannot_pass_when_one_run_has_no_rmsd_at_all() -> None:
    report = check_determinism(_redock_payload(), _redock_payload(rmsds={}), _floors())
    assert not report.ok
    assert "cannot be asserted" in report.render()


# --------------------------------------------------------------------------
# screening power
# --------------------------------------------------------------------------


def test_good_screening_run_passes() -> None:
    report = check_screening(_screening_payload(), _floors())
    assert report.ok, report.render()


def test_mean_auc_below_floor_fails() -> None:
    report = check_screening(_screening_payload(mean_auc=0.52), _floors())
    assert not report.ok
    assert "screening.vina.mean_roc_auc" in [r.name for r in report.failures]


def test_one_target_at_chance_fails_even_when_the_mean_looks_fine() -> None:
    """A good mean hiding a target at 0.5 is the lie this gate exists to catch."""
    report = check_screening(
        _screening_payload(mean_auc=0.80, worst_auc=0.44), _floors()
    )
    assert not report.ok
    failures = [r.name for r in report.failures]
    assert "screening.vina.worst_roc_auc" in failures
    assert "screening.vina.mean_roc_auc" not in failures


def test_a_library_that_mostly_failed_to_dock_fails_the_scored_fraction_gate() -> None:
    report = check_screening(
        _screening_payload(n_scored=300, n_total=500), _floors()
    )
    assert not report.ok
    assert "screening.vina.scored_fraction" in [r.name for r in report.failures]


# --------------------------------------------------------------------------
# the shipped floors file
# --------------------------------------------------------------------------


def test_shipped_floors_file_parses_and_every_entry_states_a_reason() -> None:
    floors = load_floors()
    assert floors["schema_version"] == 1
    for section in ("redocking", "screening"):
        block = floors[section]
        for engine, limits in (block.get("engines") or {}).items():
            assert limits.get("reason"), f"{section}.{engine} has no reason"
            assert limits.get("set_on"), f"{section}.{engine} has no set_on date"
        for key in ("determinism", "performance"):
            if block.get(key):
                assert block[key].get("reason"), f"{section}.{key} has no reason"
    assert floors.get("history"), "floors file must record why it changed"


def test_shipped_floors_pass_the_published_2026_12_06_numbers() -> None:
    """The committed floors must not already be failing the published run."""
    floors = load_floors()
    report = check_redocking(
        _redock_payload(success_rate=78.9, median_rmsd=1.07, n_attempted=20, n_evaluated=19),
        floors,
    )
    assert report.ok, report.render()


def test_shipped_floors_reject_a_run_half_as_good() -> None:
    floors = load_floors()
    report = check_redocking(_redock_payload(success_rate=39.0), floors)
    assert not report.ok


def test_screening_floors_are_skipped_until_measured_and_say_so() -> None:
    """Null enrichment floors must be visible as unmeasured, never silent."""
    floors = load_floors()
    report = check_screening(_screening_payload(), floors)
    skipped = {r.name for r in report.skipped}
    assert "screening.vina.mean_roc_auc" in skipped or report.ok
    # The scored-fraction gate needs no measurement and is live from the start.
    live = {r.name for r in report.results if r.status != "skip"}
    assert "screening.vina.scored_fraction" in live


def test_default_floors_path_is_inside_the_package_not_the_ci_yaml() -> None:
    assert DEFAULT_FLOORS_PATH.is_file()
    assert DEFAULT_FLOORS_PATH.name == "release_floors.json"
    ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "release_floors.json" in ci, "CI must reference the committed floors file"


# --------------------------------------------------------------------------
# evaluate() and the CLI
# --------------------------------------------------------------------------


def test_evaluate_with_no_inputs_fails_rather_than_passing_vacuously() -> None:
    report = evaluate(floors=_floors())
    assert not report.ok
    assert "no gate could run" in report.render()


def _run_cli(tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(GATE_SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )


def _write(tmp_path: Path, name: str, payload: dict) -> str:
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def test_cli_exits_zero_on_a_good_run(tmp_path: Path) -> None:
    good = _write(tmp_path, "a.json", _redock_payload())
    repeat = _write(tmp_path, "b.json", _redock_payload())
    result = _run_cli(tmp_path, "--redock", good, "--redock-repeat", repeat)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "that could run passed" in result.stdout
    assert "NO GATE RAN" not in result.stdout


def test_cli_exits_non_zero_when_a_floor_is_breached(tmp_path: Path) -> None:
    """The headline requirement: feed it a below-floor result, demand failure."""
    bad = _write(tmp_path, "bad.json", _redock_payload(success_rate=41.0))
    result = _run_cli(tmp_path, "--redock", bad)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FAILED" in result.stdout
    assert "success_rate" in result.stdout


def test_cli_exits_non_zero_on_injected_determinism_drift(tmp_path: Path) -> None:
    first = _write(tmp_path, "r1.json", _redock_payload(rmsds={"1BCU": 0.070}))
    second = _write(tmp_path, "r2.json", _redock_payload(rmsds={"1BCU": 0.073}))
    result = _run_cli(tmp_path, "--redock", first, "--redock-repeat", second)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "rmsd_drift" in result.stdout


def test_cli_writes_a_machine_readable_verdict(tmp_path: Path) -> None:
    bad = _write(tmp_path, "bad.json", _redock_payload(success_rate=10.0))
    out = tmp_path / "verdict.json"
    result = _run_cli(tmp_path, "--redock", bad, "--json-out", str(out))
    assert result.returncode == 1
    verdict = json.loads(out.read_text(encoding="utf-8"))
    assert verdict["ok"] is False
    assert verdict["n_failed"] >= 1
    assert any(r["name"].endswith("success_rate") for r in verdict["results"])


def test_cli_refuses_to_pass_when_given_nothing_to_check(tmp_path: Path) -> None:
    result = _run_cli(tmp_path)
    assert result.returncode == 2
    assert "nothing to check" in result.stderr


def test_cli_rejects_a_repeat_without_a_first_run(tmp_path: Path) -> None:
    repeat = _write(tmp_path, "b.json", _redock_payload())
    result = _run_cli(tmp_path, "--redock-repeat", repeat)
    assert result.returncode == 2


def test_cli_reports_a_missing_results_file_instead_of_crashing(tmp_path: Path) -> None:
    result = _run_cli(tmp_path, "--redock", str(tmp_path / "nope.json"))
    assert result.returncode != 0
    assert "not found" in (result.stdout + result.stderr)


def test_cli_fail_on_skip_turns_an_unset_floor_into_a_failure(tmp_path: Path) -> None:
    screening = _write(tmp_path, "s.json", _screening_payload())
    relaxed = _run_cli(tmp_path, "--screening", screening)
    strict = _run_cli(tmp_path, "--screening", screening, "--fail-on-skip")
    # With the shipped floors the enrichment gates are still null.
    if relaxed.returncode == 0 and "SKIP" in relaxed.stdout:
        assert strict.returncode == 1
    else:  # once every floor is set, both agree
        assert strict.returncode == relaxed.returncode


@pytest.mark.parametrize("flag", ["--redock", "--screening"])
def test_cli_rejects_a_results_file_that_is_not_json(tmp_path: Path, flag: str) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("not json at all", encoding="utf-8")
    result = _run_cli(tmp_path, flag, str(broken))
    assert result.returncode != 0
    assert "not valid JSON" in (result.stdout + result.stderr)


# --------------------------------------------------------------------------
# skipped is not passed, and "could not compare" is not "no floor"
# --------------------------------------------------------------------------


def test_a_null_floor_and_an_incomparable_run_skip_for_different_reasons() -> None:
    """Both skip. Only one of them means a configured gate guarded nothing."""
    no_floor = _floors()
    no_floor["screening"]["performance"] = {
        "baseline_seconds_per_compound": None,
        "max_seconds_per_compound": None,
        "slowdown_factor": 5.0,
    }
    null_report = check_screening_performance(_screening_run(), no_floor)
    assert len(null_report.skipped) == 1
    assert null_report.skipped[0].skip_kind == SKIP_NO_FLOOR
    assert null_report.incomparable == []

    mismatch = check_screening_performance(
        _screening_run(exhaustiveness=16), _screening_protocol_floors()
    )
    assert len(mismatch.skipped) == 1
    assert mismatch.skipped[0].skip_kind == SKIP_NOT_COMPARABLE
    assert len(mismatch.incomparable) == 1


def test_the_redocking_comparability_skips_are_also_classified() -> None:
    """The cut-down smoke run's two by-design skips are comparability skips."""
    report = check_redocking(_redock_payload(n_attempted=4, n_evaluated=3), _floors())
    accuracy = [r for r in report.skipped if r.name.endswith(".accuracy")]
    assert accuracy and accuracy[0].skip_kind == SKIP_NOT_COMPARABLE

    perf = check_redocking_performance(
        _redock_payload(
            docking_params={
                "exhaustiveness": 8,
                "num_modes": 9,
                "num_conformers": 4,
                "n_cpu": 1,
            }
        ),
        _floors(),
    )
    assert len(perf.incomparable) == 1


def test_a_report_where_nothing_ran_does_not_headline_as_passed() -> None:
    """The headline is the part that gets quoted out of context.

    ``ok`` stays true — a skip is not a failure and this does not change that —
    but a reader skimming the top of the output must not come away believing a
    run was guarded when every single check declined to run.
    """
    floors = {
        "screening": {
            "engines": {},
            "performance": {
                "baseline_seconds_per_compound": None,
                "max_seconds_per_compound": None,
            },
        }
    }
    report = check_screening(_screening_run(), floors)
    check_screening_performance(_screening_run(), floors, report=report)
    assert report.ok
    assert not [r for r in report.results if r.status in ("pass", "fail")]
    rendered = report.render()
    assert "NO GATE RAN" in rendered
    assert "All gates passed" not in rendered


def test_the_rendered_report_marks_an_incomparable_gate_distinctly() -> None:
    report = check_screening_performance(
        _screening_run(target_keys=["cdk2", "thrombin"]), _screening_protocol_floors()
    )
    rendered = report.render()
    assert "NOT COMPARABLE" in rendered
    assert "guards nothing for ever" in rendered


def test_the_verdict_json_counts_incomparable_gates_separately() -> None:
    report = check_screening_performance(
        _screening_run(exhaustiveness=16), _screening_protocol_floors()
    )
    payload = report.as_dict()
    assert payload["n_skipped"] == 1
    assert payload["n_incomparable"] == 1
    assert payload["results"][0]["skip_kind"] == SKIP_NOT_COMPARABLE


def test_cli_fail_on_incomparable_fires_on_a_floor_that_cannot_be_applied(
    tmp_path: Path,
) -> None:
    """The guard against a gate that reports green because it could not compare."""
    floors = _write(tmp_path, "floors.json", _screening_protocol_floors())
    run = _write(tmp_path, "screen.json", _screening_run(exhaustiveness=16))
    result = _run_cli(
        tmp_path, "--screening", run, "--floors", floors, "--fail-on-incomparable"
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "could not be applied to this run" in result.stderr
    assert "exhaustiveness" in result.stderr


def test_cli_fail_on_incomparable_tolerates_a_floor_that_is_null_on_purpose(
    tmp_path: Path,
) -> None:
    """EF@1% is null by design; that must not fail a step guarding comparability."""
    floors_payload = _screening_protocol_floors()
    floors_payload["screening"]["engines"]["vina"]["min_mean_ef_1pct"] = None
    floors = _write(tmp_path, "floors.json", floors_payload)
    run = _write(tmp_path, "screen.json", _screening_run())
    result = _run_cli(
        tmp_path, "--screening", run, "--floors", floors, "--fail-on-incomparable"
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "No floor set" in result.stdout


def test_cli_fail_on_skip_still_fires_on_a_null_floor(tmp_path: Path) -> None:
    floors_payload = _screening_protocol_floors()
    floors_payload["screening"]["engines"]["vina"]["min_mean_ef_1pct"] = None
    floors = _write(tmp_path, "floors.json", floors_payload)
    run = _write(tmp_path, "screen.json", _screening_run())
    result = _run_cli(tmp_path, "--screening", run, "--floors", floors, "--fail-on-skip")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "did not run" in result.stderr


# --------------------------------------------------------------------------
# the shipped screening wall-clock floor, measured 2026-12-28
# --------------------------------------------------------------------------


def test_the_shipped_screening_ceiling_records_the_protocol_it_was_measured_on() -> None:
    """A ceiling with no protocol beside it cannot be checked, and for screening
    the compound composition is most of the protocol."""
    perf = load_floors()["screening"]["performance"]
    assert perf["baseline_seconds_per_compound"] == 9.05
    assert perf["max_seconds_per_compound"] == 45.2
    assert perf["baseline_docking_params"]["exhaustiveness"] == 8
    assert perf["baseline_protocol"] == {
        "screening_set": "pdb_ccd_screen_v1",
        "target_keys": ["cdk2"],
        "compounds_per_target_limit": 40,
    }
    # The measured block must carry a median and a spread and no mean.
    measured = perf["measured_2026_12_28"]
    assert measured["n_repeats_counted"] >= 3
    assert measured["spread_factor"] == 1.01
    assert not any("mean" in key for key in measured)


def test_the_shipped_screening_ceiling_is_its_stated_multiple_of_its_baseline() -> None:
    """Loosening one of the two without the other would otherwise pass quietly."""
    perf = load_floors()["screening"]["performance"]
    baseline = perf["baseline_seconds_per_compound"]
    factor = perf["slowdown_factor"]
    assert perf["max_seconds_per_compound"] == pytest.approx(baseline * factor, abs=0.05)


def test_the_shipped_screening_ceiling_says_the_full_run_is_not_gated() -> None:
    """The gap is the kind a later reader must not have to rediscover."""
    perf = load_floors()["screening"]["performance"]
    assert "full" in perf["scope"].lower()
    assert "not gated" in perf["scope"].lower() or "NOT gated" in perf["scope"]


def test_a_run_at_the_measured_protocol_is_judged_by_the_shipped_floors() -> None:
    """End to end against the real floors file, in both directions.

    The numbers are the ones actually measured on 2026-12-28: 40 compounds in
    about 359 s. A run five times slower must fail.
    """
    floors = load_floors()
    ok = check_screening_performance(
        _screening_run(total_seconds=359.1, n_total=40), floors
    )
    assert ok.ok and not ok.skipped, ok.render()

    slow = check_screening_performance(
        _screening_run(total_seconds=359.1 * 6, n_total=40), floors
    )
    assert not slow.ok, slow.render()


def test_the_nightly_screening_protocol_is_skipped_by_the_shipped_floors() -> None:
    """Honest about the live gap: no CI job runs the measured protocol.

    The nightly screening job runs three targets at --limit 300 and app defaults.
    Against the shipped baseline that is not comparable, and the gate must say so
    rather than read a different protocol as a slowdown. This test exists so that
    wiring a nightly leg for the measured protocol later is a deliberate change
    with a visible diff, not something anybody assumes already happened.
    """
    report = check_screening_performance(
        _screening_run(
            total_seconds=26000.0,
            n_total=900,
            exhaustiveness=16,
            target_keys=["cdk2", "thrombin", "ca2"],
            limit=300,
        ),
        load_floors(),
    )
    assert report.ok, "an incomparable run must not fail the gate"
    assert len(report.incomparable) == 1, report.render()
    detail = report.incomparable[0].detail
    assert "targets" in detail and "per-target limit" in detail

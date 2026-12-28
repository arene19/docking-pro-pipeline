"""The timing harness: it has to void a slept-through run and refuse a thin gate.

Two properties matter more than the arithmetic here, and both are cheap to get
wrong silently:

* A run the host slept through must be **discarded**, not corrected. Q2 lost a
  set of figures to exactly this and the repair was to detect it, so the
  detection is tested in both directions and at the boundary.
* ``recommend_ceiling`` must be willing to say *no*. A gate is only worth
  setting when the spread leaves room for it; the refusal path is the one that
  stops a threshold being manufactured to fill a slot, so it is tested as
  carefully as the success path.

Nothing here docks anything. Clock readings are fabricated, which is the point:
the sleep case cannot be reproduced on demand by waiting.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from docking_pro.validation.timing_baseline import (
    CLOCK_ABSOLUTE_TOLERANCE_SECONDS,
    MIN_FALSE_ALARM_MARGIN,
    MIN_REPEATS,
    MIN_SPREAD_HEADROOM,
    ClockPair,
    Repeat,
    read_clock,
    recommend_ceiling,
    reconcile,
    summarise_repeats,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
HARNESS = REPO_ROOT / "scripts" / "measure_timing_baseline.py"


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _pair(monotonic: float, wall: float) -> ClockPair:
    return ClockPair(monotonic=monotonic, wall_epoch=wall, wall_iso=f"t+{wall:.0f}")


def _repeat(
    index: int,
    *,
    seconds: float,
    n_compounds: int = 40,
    skew: float = 0.0,
    exit_code: int = 0,
    ran_alone: bool | None = True,
) -> Repeat:
    start = _pair(1000.0, 1_700_000_000.0)
    end = _pair(1000.0 + seconds, 1_700_000_000.0 + seconds + skew)
    return Repeat(
        index=index,
        n_compounds=n_compounds,
        clock=reconcile(start, end),
        exit_code=exit_code,
        ran_alone=ran_alone,
    )


# --------------------------------------------------------------------------
# clock reconciliation
# --------------------------------------------------------------------------


def test_reading_both_clocks_gives_a_usable_pair() -> None:
    first = read_clock()
    second = read_clock()
    assert second.monotonic >= first.monotonic
    assert second.wall_epoch >= first.wall_epoch
    assert first.wall_iso.endswith("+00:00")


def test_agreeing_clocks_are_not_void() -> None:
    check = reconcile(_pair(100.0, 5000.0), _pair(400.0, 5300.0))
    assert check.agree
    assert check.monotonic_seconds == pytest.approx(300.0)
    assert check.wall_seconds == pytest.approx(300.0)
    assert "agree" in check.detail


def test_a_host_sleep_voids_the_repeat_and_says_which_direction() -> None:
    """Wall far ahead of monotonic: the VM was suspended mid-run.

    The figures are Q2's own artefact, scaled down: a chunk the monotonic clock
    put at 1198 s that the wall clock put eleven and a half hours later.
    """
    check = reconcile(_pair(100.0, 5000.0), _pair(1298.0, 5000.0 + 1198.0 + 41_400.0))
    assert not check.agree
    assert "VOID" in check.detail
    assert "suspended" in check.detail
    assert check.skew_seconds == pytest.approx(41_400.0)


def test_a_backwards_wall_clock_also_voids_but_is_described_differently() -> None:
    check = reconcile(_pair(100.0, 5000.0), _pair(400.0, 5000.0 + 120.0))
    assert not check.agree
    assert "VOID" in check.detail
    assert "stepped backwards" in check.detail
    assert check.skew_seconds < 0


@pytest.mark.parametrize(
    "skew, expected_agree",
    [
        (0.0, True),
        (CLOCK_ABSOLUTE_TOLERANCE_SECONDS / 2, True),
        (CLOCK_ABSOLUTE_TOLERANCE_SECONDS * 20, False),
        (-CLOCK_ABSOLUTE_TOLERANCE_SECONDS * 20, False),
    ],
)
def test_tolerance_absorbs_ordinary_skew_and_nothing_more(
    skew: float, expected_agree: bool
) -> None:
    check = reconcile(_pair(0.0, 0.0), _pair(300.0, 300.0 + skew))
    assert check.agree is expected_agree


def test_tolerance_grows_with_the_interval_so_long_runs_are_not_held_tighter() -> None:
    short = reconcile(_pair(0.0, 0.0), _pair(60.0, 60.0))
    long = reconcile(_pair(0.0, 0.0), _pair(36_000.0, 36_000.0))
    assert long.tolerance_seconds > short.tolerance_seconds


# --------------------------------------------------------------------------
# what disqualifies a repeat
# --------------------------------------------------------------------------


def test_a_clean_repeat_yields_seconds_per_compound() -> None:
    repeat = _repeat(1, seconds=400.0, n_compounds=40)
    assert not repeat.void
    assert repeat.seconds_per_compound == pytest.approx(10.0)


def test_a_nonzero_exit_voids_the_repeat() -> None:
    repeat = _repeat(1, seconds=400.0, exit_code=1)
    assert repeat.void
    assert "exited 1" in repeat.void_reason
    assert repeat.seconds_per_compound is None


def test_a_shared_machine_voids_the_repeat() -> None:
    repeat = _repeat(1, seconds=400.0, ran_alone=False)
    assert repeat.void
    assert "another container" in repeat.void_reason


def test_an_unknown_quiet_state_does_not_by_itself_void() -> None:
    """``unknown`` is honest ignorance, not a positive finding of contention.

    A CI runner cannot see the host's other tenants at all, so treating unknown
    as void would make the harness unusable there. Voiding is reserved for a
    confirmed ``no``.
    """
    repeat = _repeat(1, seconds=400.0, ran_alone=None)
    assert not repeat.void


def test_zero_compounds_voids_rather_than_dividing_by_zero() -> None:
    repeat = _repeat(1, seconds=400.0, n_compounds=0)
    assert repeat.void
    assert repeat.seconds_per_compound is None


# --------------------------------------------------------------------------
# median and spread
# --------------------------------------------------------------------------


def test_median_and_spread_over_clean_repeats() -> None:
    repeats = [
        _repeat(1, seconds=400.0),  # 10.0
        _repeat(2, seconds=440.0),  # 11.0
        _repeat(3, seconds=480.0),  # 12.0
    ]
    summary = summarise_repeats(repeats)
    assert summary["usable"]
    assert summary["median_seconds_per_compound"] == pytest.approx(11.0)
    assert summary["min_seconds_per_compound"] == pytest.approx(10.0)
    assert summary["max_seconds_per_compound"] == pytest.approx(12.0)
    assert summary["spread_factor"] == pytest.approx(1.2)
    assert summary["n_repeats_counted"] == 3


def test_no_mean_is_published_anywhere_in_the_summary() -> None:
    """Q2 refused to publish a mean for this measurement; so does this."""
    summary = summarise_repeats(
        [_repeat(i, seconds=400.0 + 40 * i) for i in range(1, 5)]
    )
    assert not any("mean" in key for key in summary)


def test_void_repeats_are_excluded_but_reported() -> None:
    repeats = [
        _repeat(1, seconds=400.0),
        _repeat(2, seconds=400.0, skew=41_400.0),
        _repeat(3, seconds=440.0),
        _repeat(4, seconds=480.0),
    ]
    summary = summarise_repeats(repeats)
    assert summary["n_repeats_counted"] == 3
    assert summary["n_repeats_void"] == 1
    assert summary["void_repeats"][0]["repeat"] == 2
    assert "VOID" in summary["void_repeats"][0]["reason"]
    # The slept-through repeat would have read as 10.0 s/compound, the fastest
    # of the four. Excluding it must not quietly become including it.
    assert len(summary["seconds_per_compound_values"]) == 3


def test_too_few_surviving_repeats_is_unusable_and_publishes_no_median() -> None:
    summary = summarise_repeats([_repeat(1, seconds=400.0), _repeat(2, seconds=440.0)])
    assert summary["usable"] is False
    assert summary["median_seconds_per_compound"] is None
    assert str(MIN_REPEATS) in summary["detail"]


def test_min_repeats_is_three() -> None:
    assert MIN_REPEATS == 3


# --------------------------------------------------------------------------
# the recommendation, including the refusal
# --------------------------------------------------------------------------


def test_a_tight_spread_supports_a_ceiling() -> None:
    summary = summarise_repeats(
        [_repeat(1, seconds=400.0), _repeat(2, seconds=404.0), _repeat(3, seconds=408.0)]
    )
    rec = recommend_ceiling(summary, slowdown_factor=5.0)
    assert rec["gate"] is True
    assert rec["baseline_seconds_per_compound"] == pytest.approx(10.1)
    assert rec["max_seconds_per_compound"] == pytest.approx(50.5)
    assert rec["false_alarm_margin"] >= MIN_FALSE_ALARM_MARGIN
    assert rec["spread_headroom"] >= MIN_SPREAD_HEADROOM
    assert "DO NOT GATE" not in rec["reason"]


def test_a_wide_spread_refuses_the_gate_rather_than_inventing_one() -> None:
    """Q2's own 2.8x spread under a 5x threshold: the case Q8 was written about.

    These are Q2's five per-chunk figures. The refusal must come from the
    spread, not from the ceiling sitting near the worst run: the ceiling here
    is 108.8 s/compound against a worst of 32.2, which looks like ample room
    until you notice that a 5x gate cannot resolve a 2.8x noise band at all.
    """
    repeats = [
        _repeat(1, seconds=40 * 11.5),
        _repeat(2, seconds=40 * 19.0),
        _repeat(3, seconds=40 * 24.5),
        _repeat(4, seconds=40 * 32.2),
    ]
    summary = summarise_repeats(repeats)
    assert summary["spread_factor"] == pytest.approx(2.8, abs=0.01)
    rec = recommend_ceiling(summary, slowdown_factor=5.0)
    assert rec["gate"] is False
    assert rec["baseline_seconds_per_compound"] is None
    assert rec["max_seconds_per_compound"] is None
    assert "DO NOT GATE" in rec["reason"]
    assert rec["spread_headroom"] < MIN_SPREAD_HEADROOM
    # The false-alarm margin alone would have waved this through.
    assert rec["false_alarm_margin"] > MIN_FALSE_ALARM_MARGIN


def test_the_refusal_still_reports_the_arithmetic_it_turned_on() -> None:
    summary = summarise_repeats(
        [_repeat(1, seconds=400.0), _repeat(2, seconds=800.0), _repeat(3, seconds=1200.0)]
    )
    rec = recommend_ceiling(summary, slowdown_factor=5.0)
    assert rec["gate"] is False
    assert rec["false_alarm_margin"] is not None
    assert rec["observed_spread_factor"] == pytest.approx(3.0)
    assert "detection_threshold" in rec


def test_an_unusable_summary_cannot_produce_a_ceiling() -> None:
    summary = summarise_repeats([_repeat(1, seconds=400.0)])
    rec = recommend_ceiling(summary)
    assert rec["gate"] is False
    assert rec["baseline_seconds_per_compound"] is None
    assert "No ceiling can be set" in rec["reason"]


def test_the_detection_threshold_is_stated_even_when_gating() -> None:
    """What the gate will NOT catch is part of the deliverable, not a footnote."""
    summary = summarise_repeats(
        [_repeat(1, seconds=400.0), _repeat(2, seconds=402.0), _repeat(3, seconds=404.0)]
    )
    rec = recommend_ceiling(summary, slowdown_factor=5.0)
    assert rec["gate"] is True
    assert "however real" in rec["detection_threshold"]
    assert "Nothing about correctness" in rec["detection_threshold"]
    # The honest detection figure is ceiling/min, not the nominal factor.
    assert rec["reliable_detection_factor"] > rec["slowdown_factor"]


# --------------------------------------------------------------------------
# the harness CLI, driven end to end without docking
# --------------------------------------------------------------------------


def _write_repeat(directory: Path, index: int, seconds: float, **overrides) -> None:
    repeat = _repeat(index, seconds=seconds)
    record = repeat.as_dict()
    record.update(overrides)
    (directory / f"repeat-{index:02d}.json").write_text(
        json.dumps(record, indent=2), encoding="utf-8"
    )


def test_aggregate_reads_repeat_files_and_writes_a_verdict(tmp_path: Path) -> None:
    for index, seconds in enumerate([400.0, 404.0, 408.0], start=1):
        _write_repeat(tmp_path, index, seconds, screening_set="pdb_ccd_screen_v1")
    result = subprocess.run(
        [sys.executable, str(HARNESS), "aggregate", "--out-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    assert result.returncode == 0, result.stderr
    verdict = json.loads((tmp_path / "timing_baseline.json").read_text(encoding="utf-8"))
    assert verdict["summary"]["usable"] is True
    assert verdict["summary"]["median_seconds_per_compound"] == pytest.approx(10.1)
    assert verdict["recommendation"]["gate"] is True
    assert verdict["protocols_mixed"] is False


def test_aggregate_refuses_a_median_from_two_repeats(tmp_path: Path) -> None:
    for index, seconds in enumerate([400.0, 404.0], start=1):
        _write_repeat(tmp_path, index, seconds)
    result = subprocess.run(
        [sys.executable, str(HARNESS), "aggregate", "--out-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    assert result.returncode == 0, result.stderr
    verdict = json.loads((tmp_path / "timing_baseline.json").read_text(encoding="utf-8"))
    assert verdict["summary"]["usable"] is False
    assert verdict["recommendation"]["gate"] is False


def test_aggregate_flags_a_directory_holding_two_different_protocols(
    tmp_path: Path,
) -> None:
    """A median across protocols measures nothing, so the mixture must be visible."""
    _write_repeat(tmp_path, 1, 400.0, compounds_per_target_limit=40)
    _write_repeat(tmp_path, 2, 404.0, compounds_per_target_limit=40)
    _write_repeat(tmp_path, 3, 900.0, compounds_per_target_limit=80)
    result = subprocess.run(
        [sys.executable, str(HARNESS), "aggregate", "--out-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    assert result.returncode == 0, result.stderr
    assert "did not all run the same protocol" in result.stdout
    verdict = json.loads((tmp_path / "timing_baseline.json").read_text(encoding="utf-8"))
    assert verdict["protocols_mixed"] is True


def test_require_gate_exits_nonzero_when_the_spread_forbids_one(tmp_path: Path) -> None:
    for index, seconds in enumerate([400.0, 800.0, 1600.0], start=1):
        _write_repeat(tmp_path, index, seconds)
    result = subprocess.run(
        [
            sys.executable,
            str(HARNESS),
            "aggregate",
            "--out-dir",
            str(tmp_path),
            "--require-gate",
        ],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    assert result.returncode == 1
    assert "DO NOT GATE" in result.stdout


def test_aggregate_on_an_empty_directory_is_an_error_not_an_empty_pass(
    tmp_path: Path,
) -> None:
    result = subprocess.run(
        [sys.executable, str(HARNESS), "aggregate", "--out-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    assert result.returncode == 2
    assert "no repeat-*.json" in result.stderr


def test_run_mode_records_a_void_repeat_when_the_benchmark_fails(tmp_path: Path) -> None:
    """The ``run`` path end to end, without docking anything.

    An unknown set name makes the benchmark exit before it reaches the engine,
    which is the cheapest way to prove the whole chain: both clocks read, the
    subprocess driven, the non-zero exit noticed, and a repeat file written
    anyway. A failed repeat still has to leave a record — a harness that writes
    nothing on failure makes a voided run indistinguishable from one that was
    never attempted.
    """
    result = subprocess.run(
        [
            sys.executable,
            str(HARNESS),
            "run",
            "--out-dir",
            str(tmp_path),
            "--repeat",
            "1",
            "--set",
            "no_such_screening_set_exists",
            "--compounds",
            "40",
            "--ran-alone",
            "yes",
        ],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    assert result.returncode == 0, result.stderr
    record = json.loads((tmp_path / "repeat-01.json").read_text(encoding="utf-8"))
    assert record["void"] is True
    assert "did not finish the set" in record["void_reason"]
    assert record["seconds_per_compound"] is None
    assert record["clock"]["agree"] is True, "the clocks themselves were fine"
    assert record["notes"]["protocol_args"][:2] == ["--set", "no_such_screening_set_exists"]

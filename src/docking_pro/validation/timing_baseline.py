"""Timing baseline: measure wall clock honestly, then decide whether to gate on it.

``docs/reviews/PROMPT-Q8-timing-baseline.txt`` exists because the screening-power
benchmark (Q2) had to write off its own wall-clock figures, leaving
``release_floors.json``'s ``screening.performance`` null — and a null floor
reports as *skip*, never as *pass*, so nothing is being gated at all. This
module is the logic Q8 needs; ``scripts/measure_timing_baseline.py`` is the
command that drives it and ``docs/decisions/SCREENING_TIMING_BASELINE.md``
records what was decided from the numbers it produced.

Three jobs, each separable and each unit-tested without docking anything:

1. **Reconcile two clocks, and void a run when they disagree.**
   ``time.monotonic()`` does not advance while the Docker Desktop VM is
   suspended, while the wall clock is re-synced to the host on resume. One set
   of Q2's figures was already corrupted this way — a single ligand absorbed an
   11½-hour sleep as its own docking time. A disagreement is not a number to
   correct; it means real time passed that the measurement cannot account for,
   so the repeat is discarded.

2. **Summarise repeats as a median and a spread, never a mean.** One run gives
   a number with no way to tell whether it is Q2's 11.5 or its 32.2.

3. **Say whether the spread leaves room for a gate at all.** A ceiling whose
   false-alarm margin is thin will fire on a busy afternoon, and a gate that
   cries wolf is worse than the null it replaced. ``recommend_ceiling`` can and
   does return "do not gate".

Nothing here reads a clock on its own account except :func:`read_clock`, so the
arithmetic is testable with fabricated readings.
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Sequence

#: Fewer repeats than this cannot support a median: with two, there is no
#: middle value, and the "spread" is a single difference that might be either
#: endpoint. Q8 requires at least three runs of the whole set.
MIN_REPEATS = 3

#: Absolute slack allowed between the monotonic and wall-clock deltas, in
#: seconds. NTP disciplines a clock by slewing at no more than 500 ppm, which
#: over a five-minute repeat is 0.15 s, so two seconds sits two orders of
#: magnitude above ordinary correction and three below any suspension worth
#: catching (the artefact on record was 11.5 hours). It also absorbs the
#: scheduling gap between reading one clock and the other.
CLOCK_ABSOLUTE_TOLERANCE_SECONDS = 2.0

#: Proportional slack, added to the absolute figure, so the tolerance does not
#: become tight on a long run for no reason.
CLOCK_RELATIVE_TOLERANCE = 0.01

#: ``ceiling / worst observed repeat``. Below this a ceiling sits too close to
#: what a quiet machine already produces, so it would fire on noise rather than
#: on a regression.
MIN_FALSE_ALARM_MARGIN = 2.0

#: How many times the observed run-to-run spread the detection threshold must
#: be. This is Q8's own criterion, restated: Q2 measured a 2.8x spread and
#: proposed a 5x gate, and Q8 rejects it because "a gate whose noise floor is
#: half its threshold cannot distinguish a real regression from a busy
#: afternoon". Requiring the threshold to be at least twice the spread is that
#: sentence as arithmetic (2.8 x 2 = 5.6 > 5, so Q2's gate is refused).
#:
#: Both figures are judgements rather than measurements. The arithmetic they
#: are applied to is reported beside them, so a later reader can disagree with
#: the constants without re-deriving the run.
MIN_SPREAD_HEADROOM = 2.0


@dataclass(frozen=True)
class ClockPair:
    """Both clocks, read as close together as the interpreter allows."""

    monotonic: float
    wall_epoch: float
    wall_iso: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "monotonic": round(self.monotonic, 6),
            "wall_epoch": round(self.wall_epoch, 6),
            "wall_iso": self.wall_iso,
        }


def read_clock() -> ClockPair:
    """Read the monotonic and wall clocks together.

    The monotonic reading is taken between the two wall readings so that any
    delay in the call itself is inside, not outside, the pair.
    """
    before = time.time()
    monotonic = time.monotonic()
    after = time.time()
    wall_epoch = (before + after) / 2.0
    return ClockPair(
        monotonic=monotonic,
        wall_epoch=wall_epoch,
        wall_iso=datetime.fromtimestamp(wall_epoch, tz=timezone.utc).isoformat(),
    )


@dataclass(frozen=True)
class ClockCheck:
    """What the two clocks say about one interval, and whether they agree."""

    monotonic_seconds: float
    wall_seconds: float
    skew_seconds: float
    tolerance_seconds: float
    agree: bool
    detail: str
    started_at: str = ""
    ended_at: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "monotonic_seconds": round(self.monotonic_seconds, 3),
            "wall_seconds": round(self.wall_seconds, 3),
            "skew_seconds": round(self.skew_seconds, 3),
            "tolerance_seconds": round(self.tolerance_seconds, 3),
            "agree": self.agree,
            "detail": self.detail,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
        }


def reconcile(
    start: ClockPair,
    end: ClockPair,
    *,
    absolute_tolerance: float = CLOCK_ABSOLUTE_TOLERANCE_SECONDS,
    relative_tolerance: float = CLOCK_RELATIVE_TOLERANCE,
) -> ClockCheck:
    """Compare the monotonic and wall-clock deltas over one interval.

    The sign of the disagreement is kept in the detail text because the two
    directions mean different things. Wall ahead of monotonic is the suspension
    case: real time passed that the measurement did not see, so a
    seconds-per-compound figure computed from the monotonic delta is too small
    and flatters the machine. Monotonic ahead of wall means the wall clock was
    stepped backwards — an NTP correction large enough to be a step rather than
    a slew — which says nothing about the work but does mean the recorded
    start and end times are not the ones the work ran between.

    Either way the verdict is the same: void. A clock disagreement is not a
    measurement to patch.
    """
    monotonic_seconds = end.monotonic - start.monotonic
    wall_seconds = end.wall_epoch - start.wall_epoch
    skew = wall_seconds - monotonic_seconds
    tolerance = absolute_tolerance + relative_tolerance * max(
        abs(monotonic_seconds), abs(wall_seconds)
    )
    agree = abs(skew) <= tolerance
    if agree:
        detail = (
            f"monotonic {monotonic_seconds:.1f} s and wall clock "
            f"{wall_seconds:.1f} s agree to {abs(skew):.2f} s "
            f"(tolerance {tolerance:.2f} s)."
        )
    elif skew > 0:
        detail = (
            f"VOID: the wall clock advanced {wall_seconds:.1f} s while the "
            f"monotonic clock advanced {monotonic_seconds:.1f} s — "
            f"{skew:.1f} s of real time the measurement cannot account for, "
            f"against a tolerance of {tolerance:.2f} s. time.monotonic() does "
            "not advance while the Docker Desktop VM is suspended, so this is "
            "the signature of the host sleeping mid-run. Discard the repeat; "
            "do not correct it."
        )
    else:
        detail = (
            f"VOID: the monotonic clock advanced {monotonic_seconds:.1f} s "
            f"while the wall clock advanced only {wall_seconds:.1f} s "
            f"({skew:.1f} s), against a tolerance of {tolerance:.2f} s. The "
            "wall clock was stepped backwards during the run, so the recorded "
            "start and end times are not the interval the work ran in."
        )
    return ClockCheck(
        monotonic_seconds=monotonic_seconds,
        wall_seconds=wall_seconds,
        skew_seconds=skew,
        tolerance_seconds=tolerance,
        agree=agree,
        detail=detail,
        started_at=start.wall_iso,
        ended_at=end.wall_iso,
    )


@dataclass
class Repeat:
    """One run of the whole fixed set, and whether it may be counted."""

    index: int
    n_compounds: int
    clock: ClockCheck
    exit_code: int = 0
    payload_wall_clock_seconds: float | None = None
    ran_alone: bool | None = None
    extra_void_reason: str | None = None
    notes: dict[str, Any] = field(default_factory=dict)

    @property
    def void_reason(self) -> str | None:
        """Why this repeat may not be counted, or ``None`` when it may.

        Order matters only for the message; any one of these is disqualifying.
        """
        if self.exit_code != 0:
            return f"the benchmark exited {self.exit_code}, so it did not finish the set"
        if not self.clock.agree:
            return self.clock.detail
        if self.ran_alone is False:
            return (
                "another container was running, so this is not a measurement of a "
                "quiet machine"
            )
        if self.n_compounds <= 0:
            return "no compounds were screened"
        if self.extra_void_reason:
            return self.extra_void_reason
        return None

    @property
    def void(self) -> bool:
        return self.void_reason is not None

    @property
    def seconds_per_compound(self) -> float | None:
        """Wall clock per compound, from the monotonic delta.

        The monotonic delta is the right numerator *once the two clocks agree*:
        it is immune to a clock step, and when it disagrees with the wall clock
        the repeat is void and this value is never used.
        """
        if self.void or self.n_compounds <= 0:
            return None
        return self.clock.monotonic_seconds / self.n_compounds

    def as_dict(self) -> dict[str, Any]:
        return {
            "repeat": self.index,
            "n_compounds": self.n_compounds,
            "exit_code": self.exit_code,
            "ran_alone": self.ran_alone,
            "clock": self.clock.as_dict(),
            "payload_wall_clock_seconds": self.payload_wall_clock_seconds,
            "seconds_per_compound": (
                round(self.seconds_per_compound, 3)
                if self.seconds_per_compound is not None
                else None
            ),
            "void": self.void,
            "void_reason": self.void_reason,
            "notes": dict(self.notes),
        }


def summarise_repeats(
    repeats: Sequence[Repeat], *, min_repeats: int = MIN_REPEATS
) -> dict[str, Any]:
    """Median and spread over the repeats that may be counted.

    Deliberately no mean. Q2 refused to publish one for this measurement and
    the reason has not changed: the distribution is a handful of samples with
    a long tail towards "something else was running", and a mean reports that
    tail as though it were the machine.

    ``usable`` is the single field a caller should branch on. It is false when
    fewer than ``min_repeats`` repeats survived, and the summary then carries
    the figures it does have so the failure is legible, but no median — a
    median of two is one of the two numbers chosen by rounding.
    """
    counted = [r for r in repeats if not r.void]
    voided = [r for r in repeats if r.void]
    rates = sorted(
        r.seconds_per_compound for r in counted if r.seconds_per_compound is not None
    )

    summary: dict[str, Any] = {
        "n_repeats_attempted": len(repeats),
        "n_repeats_counted": len(rates),
        "n_repeats_void": len(voided),
        "min_repeats_required": min_repeats,
        "void_repeats": [
            {"repeat": r.index, "reason": r.void_reason} for r in voided
        ],
        "seconds_per_compound_values": [round(v, 3) for v in rates],
    }

    if len(rates) < min_repeats:
        summary.update(
            {
                "usable": False,
                "median_seconds_per_compound": None,
                "min_seconds_per_compound": round(rates[0], 3) if rates else None,
                "max_seconds_per_compound": round(rates[-1], 3) if rates else None,
                "spread_factor": None,
                "detail": (
                    f"{len(rates)} repeat(s) survived, and at least {min_repeats} "
                    "are needed. A median needs a middle value and a spread needs "
                    "something to span; with fewer there is no way to tell a slow "
                    "run from a slow machine."
                ),
            }
        )
        return summary

    median = statistics.median(rates)
    lowest, highest = rates[0], rates[-1]
    summary.update(
        {
            "usable": True,
            "median_seconds_per_compound": round(median, 3),
            "min_seconds_per_compound": round(lowest, 3),
            "max_seconds_per_compound": round(highest, 3),
            "spread_factor": round(highest / lowest, 3) if lowest > 0 else None,
            "max_over_median": round(highest / median, 3) if median > 0 else None,
            "detail": (
                f"Median {median:.2f} s/compound over {len(rates)} counted "
                f"repeats, range {lowest:.2f}-{highest:.2f} "
                f"({highest / lowest:.2f}x). Median and range, never a mean."
            ),
        }
    )
    return summary


def recommend_ceiling(
    summary: dict[str, Any],
    *,
    slowdown_factor: float = 5.0,
    min_false_alarm_margin: float = MIN_FALSE_ALARM_MARGIN,
    min_spread_headroom: float = MIN_SPREAD_HEADROOM,
) -> dict[str, Any]:
    """Turn a median and a spread into a ceiling, or into a refusal.

    The ceiling itself is arithmetic: ``median x slowdown_factor``, the shape
    ``release_floors.json`` already uses for redocking. The judgement is whether
    to set one at all, and two conditions have to hold.

    **The threshold must clear the noise floor.** With a run-to-run spread of
    ``S`` and healthy runs landing anywhere in ``[min, max]``, a uniform
    regression of factor ``R`` lands in ``[R x min, R x max]``. A ceiling that
    both stays clear of healthy runs and catches every regressed one needs
    ``max < ceiling < R x min``, which is only possible when ``R > max / min``:
    *the smallest regression a gate can reliably catch is the spread factor
    itself*. A nominal 5x threshold on a 2.8x spread is therefore not a 5x gate
    at all. ``min_spread_headroom`` is Q8's own complaint about that gate
    turned into a test.

    **The ceiling must sit clear of what the machine already does.** With three
    to five samples the observed maximum is a weak estimate of the tail —
    especially when the variation comes from other tenants on the machine,
    which have no ceiling — so ``false_alarm_margin`` (ceiling over the worst
    counted repeat) is required to leave room above everything that was seen.

    Fail either and this returns ``gate: False`` and says so. "This cannot be
    gated reliably on this hardware" is a complete answer and must not be
    dressed up as a number.

    ``reliable_detection_factor`` is reported whether or not a gate is
    recommended, because it is what the gate does *not* catch: not the nominal
    ``slowdown_factor``, but ``ceiling / min``, the slowdown at which even the
    fastest healthy repeat would have tripped it. Anything smaller passes on
    some runs and fails on others.
    """
    if not summary.get("usable"):
        return {
            "gate": False,
            "reason": (
                "No ceiling can be set: "
                + str(summary.get("detail", "the repeats did not produce a usable median."))
            ),
            "baseline_seconds_per_compound": None,
            "max_seconds_per_compound": None,
            "slowdown_factor": slowdown_factor,
            "false_alarm_margin": None,
            "min_false_alarm_margin": min_false_alarm_margin,
            "observed_spread_factor": summary.get("spread_factor"),
            "min_spread_headroom": min_spread_headroom,
            "spread_headroom": None,
            "reliable_detection_factor": None,
            "detection_threshold": (
                "No ceiling, so nothing is detected. The floor stays null and "
                "reports as skipped."
            ),
        }

    median = float(summary["median_seconds_per_compound"])
    lowest = float(summary["min_seconds_per_compound"])
    worst = float(summary["max_seconds_per_compound"])
    spread = float(summary["spread_factor"]) if summary.get("spread_factor") else None

    ceiling = median * slowdown_factor
    margin = (ceiling / worst) if worst > 0 else None
    headroom = (slowdown_factor / spread) if spread else None
    reliable = (ceiling / lowest) if lowest > 0 else None

    margin_ok = margin is not None and margin >= min_false_alarm_margin
    headroom_ok = headroom is not None and headroom >= min_spread_headroom
    gate = margin_ok and headroom_ok

    recommendation: dict[str, Any] = {
        "gate": gate,
        "baseline_seconds_per_compound": round(median, 2) if gate else None,
        "max_seconds_per_compound": round(ceiling, 2) if gate else None,
        "slowdown_factor": slowdown_factor,
        "false_alarm_margin": round(margin, 2) if margin is not None else None,
        "min_false_alarm_margin": min_false_alarm_margin,
        "observed_spread_factor": summary.get("spread_factor"),
        "spread_headroom": round(headroom, 2) if headroom is not None else None,
        "min_spread_headroom": min_spread_headroom,
        "reliable_detection_factor": round(reliable, 2) if reliable is not None else None,
        "detection_threshold": (
            f"A ceiling of {ceiling:.1f} s/compound fires on every healthy repeat "
            f"only once the figure rises {reliable:.2f}x "
            f"(ceiling over the fastest counted repeat, {lowest:.2f} s/compound), "
            f"not the nominal {slowdown_factor:g}x. Between "
            f"{slowdown_factor:g}x and {reliable:.2f}x a regression trips the gate "
            "on some runs and not others; below that it passes, however real. "
            "Nothing about correctness is checked here at all."
            if reliable is not None
            else "Anything smaller than the ceiling passes, however real."
        ),
    }

    if gate:
        recommendation["reason"] = (
            f"Ceiling {ceiling:.1f} s/compound = median {median:.2f} x "
            f"{slowdown_factor:g}. Run-to-run spread was {spread:.2f}x, so the "
            f"threshold clears the noise floor {headroom:.2f}x over "
            f"(required {min_spread_headroom:g}x), and the ceiling sits "
            f"{margin:.2f}x above the worst counted repeat, {worst:.2f} s/compound "
            f"(required {min_false_alarm_margin:g}x)."
        )
        return recommendation

    reasons: list[str] = []
    if not headroom_ok:
        reasons.append(
            f"run-to-run spread was {spread:.2f}x against a {slowdown_factor:g}x "
            f"threshold, only {headroom:.2f}x clear of the noise floor where "
            f"{min_spread_headroom:g}x is required. The smallest regression a gate "
            f"can reliably catch is the spread itself, so this would not be a "
            f"{slowdown_factor:g}x gate however it was labelled"
            if headroom is not None
            else "the run-to-run spread could not be computed"
        )
    if not margin_ok:
        reasons.append(
            f"a ceiling of {ceiling:.1f} s/compound sits only {margin:.2f}x above "
            f"the worst repeat this quiet machine already produced "
            f"({worst:.2f} s/compound), against a required "
            f"{min_false_alarm_margin:g}x"
            if margin is not None
            else "the false-alarm margin could not be computed"
        )
    recommendation["reason"] = (
        "DO NOT GATE. "
        + "; and ".join(reasons)
        + ". A gate that close to the noise fires on a busy afternoon, and a gate "
        "that cries wolf is worse than the null it would replace. Leave the floor "
        "null and say why."
    )
    return recommendation

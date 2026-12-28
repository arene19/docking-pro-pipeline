"""Release gate: turn benchmark results into a pass/fail verdict.

``scripts/check_release_gates.py`` is the command; this module is the logic, so
the rules are unit-testable without running a benchmark. Floors come from
``release_floors.json`` — a versioned file, not inline CI YAML, so loosening
one shows up as a reviewable diff with a reason attached.

Four independent checks, each of which can fail a build on its own:

1. **Docking power** — success rate and median RMSD against committed floors.
2. **Screening power** — mean and worst per-target ROC-AUC, mean EF@1 %, and
   the fraction of the library that produced a score at all.
3. **Determinism** — two runs of the same set must agree on every RMSD to the
   committed number of decimals. Three bugs had to be fixed to earn that
   property; this is what stops it being lost silently.
4. **Performance** — seconds per complex / per compound against a committed
   baseline times a slowdown factor.

A floor of ``null`` is *skipped and reported as skipped*, never treated as
passing quietly: an unmeasured gate must be visible as unmeasured.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: The committed floors shipped with the package.
DEFAULT_FLOORS_PATH = Path(__file__).resolve().parent / "release_floors.json"


#: A gate skipped because its floor is still ``null``. Nothing was measured
#: against, and the fix is to measure and set a floor.
SKIP_NO_FLOOR = "no_floor"

#: A gate skipped because the run it was given cannot be compared with the one
#: the floor was measured on. The floor exists; it just does not apply here.
#: This is the dangerous one, and it is kept separate from ``SKIP_NO_FLOOR`` for
#: that reason: a floor that no run ever matches would skip forever while every
#: build went green, which is worse than the null floor it replaced. CI can fail
#: on this kind alone, with ``--fail-on-incomparable``, without also failing on
#: the floors that are null on purpose.
SKIP_NOT_COMPARABLE = "not_comparable"


@dataclass
class GateResult:
    """One check's verdict."""

    name: str
    status: str  # "pass" | "fail" | "skip"
    detail: str
    measured: Any = None
    floor: Any = None
    skip_kind: str = ""  # SKIP_NO_FLOOR | SKIP_NOT_COMPARABLE, when skipped

    @property
    def failed(self) -> bool:
        return self.status == "fail"

    @property
    def incomparable(self) -> bool:
        """Skipped because the run did not match the floor's protocol."""
        return self.status == "skip" and self.skip_kind == SKIP_NOT_COMPARABLE

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "detail": self.detail,
            "measured": self.measured,
            "floor": self.floor,
            "skip_kind": self.skip_kind,
        }


@dataclass
class GateReport:
    """Every check that ran, and whether the build should fail."""

    results: list[GateResult] = field(default_factory=list)

    @property
    def failures(self) -> list[GateResult]:
        return [r for r in self.results if r.failed]

    @property
    def skipped(self) -> list[GateResult]:
        return [r for r in self.results if r.status == "skip"]

    @property
    def incomparable(self) -> list[GateResult]:
        """Gates that had a floor but could not be applied to this run.

        Separate from :attr:`skipped` because the two need different responses.
        A null floor is a known gap. A floor that cannot be compared is a gate
        that looks configured and guards nothing, and if the protocol it was
        measured on is never run, it never will.
        """
        return [r for r in self.results if r.incomparable]

    @property
    def ok(self) -> bool:
        return not self.failures

    def add(self, result: GateResult) -> GateResult:
        self.results.append(result)
        return result

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "n_checks": len(self.results),
            "n_failed": len(self.failures),
            "n_skipped": len(self.skipped),
            "n_incomparable": len(self.incomparable),
            "results": [r.as_dict() for r in self.results],
        }

    def render(self) -> str:
        symbols = {"pass": "PASS", "fail": "FAIL", "skip": "SKIP"}
        lines = ["Release gate", "============", ""]
        for result in self.results:
            lines.append(f"[{symbols.get(result.status, '????'):4}] {result.name}")
            lines.append(f"        {result.detail}")
        lines.append("")
        evaluated = [r for r in self.results if r.status in ("pass", "fail")]
        if self.failures:
            lines.append(f"{len(self.failures)} gate(s) FAILED:")
            for result in self.failures:
                lines.append(f"  - {result.name}: {result.detail}")
        elif evaluated:
            lines.append(f"All {len(evaluated)} gate(s) that could run passed.")
        else:
            # Never "All gates passed." when none of them ran. A report where
            # every check skipped is a report that guarded nothing, and the
            # headline is the part that gets quoted.
            lines.append(
                "NO GATE RAN. Every check skipped, so this run was not guarded "
                "by anything."
            )
        if self.skipped:
            lines.append("")
            lines.append(
                f"{len(self.skipped)} gate(s) skipped. A skipped gate guards "
                "nothing; each line above says why it was skipped."
            )
            for result in self.skipped:
                suffix = " (floor set, but NOT COMPARABLE with this run)" if (
                    result.incomparable
                ) else ""
                lines.append(f"  - {result.name}{suffix}")
        if self.incomparable:
            lines.append("")
            lines.append(
                f"{len(self.incomparable)} gate(s) have a floor that could not be "
                "applied to this run. If no run ever matches the protocol a floor "
                "was measured on, that floor guards nothing for ever while every "
                "build reports green. Either run the protocol it was measured on, "
                "or re-measure the one you are running."
            )
        return "\n".join(lines)


def load_floors(path: str | Path | None = None) -> dict[str, Any]:
    """Load the committed floors file."""
    resolved = Path(path) if path else DEFAULT_FLOORS_PATH
    payload = json.loads(resolved.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Floors file {resolved} is not a JSON object")
    return payload


def _number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) or math.isinf(number) else number


def _check_min(
    report: GateReport,
    *,
    name: str,
    measured: Any,
    floor: Any,
    unit: str = "",
    what: str = "",
) -> None:
    """Fail when ``measured`` is below ``floor``; skip when the floor is null."""
    floor_value = _number(floor)
    if floor_value is None:
        report.add(
            GateResult(
                name=name,
                status="skip",
                detail=f"No floor set for {what or name}. Nothing is being guarded here.",
                measured=_number(measured),
                floor=None,
                skip_kind=SKIP_NO_FLOOR,
            )
        )
        return
    measured_value = _number(measured)
    if measured_value is None:
        report.add(
            GateResult(
                name=name,
                status="fail",
                detail=(
                    f"{what or name} was not measured, but a floor of "
                    f"{floor_value}{unit} is set. A missing number cannot clear a gate."
                ),
                measured=None,
                floor=floor_value,
            )
        )
        return
    passed = measured_value >= floor_value
    report.add(
        GateResult(
            name=name,
            status="pass" if passed else "fail",
            detail=(
                f"{what or name} {measured_value:g}{unit} "
                f"{'>=' if passed else '<'} floor {floor_value:g}{unit}"
            ),
            measured=measured_value,
            floor=floor_value,
        )
    )


def _check_max(
    report: GateReport,
    *,
    name: str,
    measured: Any,
    ceiling: Any,
    unit: str = "",
    what: str = "",
) -> None:
    """Fail when ``measured`` is above ``ceiling``; skip when the ceiling is null."""
    ceiling_value = _number(ceiling)
    if ceiling_value is None:
        report.add(
            GateResult(
                name=name,
                status="skip",
                detail=f"No ceiling set for {what or name}. Nothing is being guarded here.",
                measured=_number(measured),
                floor=None,
                skip_kind=SKIP_NO_FLOOR,
            )
        )
        return
    measured_value = _number(measured)
    if measured_value is None:
        report.add(
            GateResult(
                name=name,
                status="fail",
                detail=(
                    f"{what or name} was not measured, but a ceiling of "
                    f"{ceiling_value}{unit} is set."
                ),
                measured=None,
                floor=ceiling_value,
            )
        )
        return
    passed = measured_value <= ceiling_value
    report.add(
        GateResult(
            name=name,
            status="pass" if passed else "fail",
            detail=(
                f"{what or name} {measured_value:g}{unit} "
                f"{'<=' if passed else '>'} ceiling {ceiling_value:g}{unit}"
            ),
            measured=measured_value,
            floor=ceiling_value,
        )
    )


# ---------------------------------------------------------------- redocking


def check_redocking(
    payload: dict[str, Any], floors: dict[str, Any], *, report: GateReport | None = None
) -> GateReport:
    """Docking-power gates for every engine with a floor."""
    report = report or GateReport()
    config = (floors.get("redocking") or {}).get("engines") or {}
    summary = payload.get("summary") or {}

    if not config:
        report.add(
            GateResult(
                name="redocking.floors",
                status="skip",
                detail="No redocking floors are configured.",
                skip_kind=SKIP_NO_FLOOR,
            )
        )
        return report

    required = _number((floors.get("redocking") or {}).get("accuracy_floors_min_complexes"))

    for engine, limits in sorted(config.items()):
        row = summary.get(engine)
        if not row:
            report.add(
                GateResult(
                    name=f"redocking.{engine}.present",
                    status="fail",
                    detail=(
                        f"Engine {engine!r} has floors but produced no summary in the "
                        "results. Either the run did not include it or it failed."
                    ),
                )
            )
            continue

        attempted_now = _number(row.get("n_attempted")) or 0.0
        if required is not None and attempted_now < required:
            report.add(
                GateResult(
                    name=f"redocking.{engine}.accuracy",
                    status="skip",
                    detail=(
                        f"Not comparable: {int(attempted_now)} complexes attempted, "
                        f"and these floors were measured over {int(required)}. On a "
                        "handful of complexes the achievable success rates are a "
                        "coarse ladder -- with 3 evaluated it can only be 0, 33, 67 "
                        "or 100 % -- so a 70 % floor is unmeetable short of "
                        "perfection, and one complex without a ligand drops the "
                        "evaluated fraction below any sensible floor. The cut-down "
                        "run is gated on determinism, which does not care how many "
                        "complexes it saw."
                    ),
                    measured=attempted_now,
                    floor=required,
                    skip_kind=SKIP_NOT_COMPARABLE,
                )
            )
            continue

        _check_min(
            report,
            name=f"redocking.{engine}.success_rate",
            measured=row.get("success_rate_pct"),
            floor=limits.get("min_success_rate_pct"),
            unit=" %",
            what=f"{engine} success rate",
        )
        _check_max(
            report,
            name=f"redocking.{engine}.median_rmsd",
            measured=row.get("median_rmsd_angstrom"),
            ceiling=limits.get("max_median_rmsd_angstrom"),
            unit=" A",
            what=f"{engine} median RMSD",
        )

        attempted = _number(row.get("n_attempted")) or 0.0
        evaluated = _number(row.get("n_evaluated")) or 0.0
        fraction = (evaluated / attempted) if attempted else None
        _check_min(
            report,
            name=f"redocking.{engine}.evaluated_fraction",
            measured=fraction,
            floor=limits.get("min_evaluated_fraction"),
            what=(
                f"{engine} fraction of complexes that produced an RMSD "
                f"({int(evaluated)}/{int(attempted)})"
            ),
        )
    return report


def _settings_mismatch(
    payload: dict[str, Any], baseline_params: Any
) -> list[str]:
    """Describe how a run's docking parameters differ from the baseline's.

    A wall-clock ceiling measured at one set of docking parameters says nothing
    about a run made at another: halving exhaustiveness halves the work, and a
    gate that called that a pass would be congratulating itself for running a
    cheaper benchmark. This file's own policy already says a floor is only
    meaningful against the protocol it was measured under, so the comparison is
    checked rather than assumed.

    Returns an empty list when the run is comparable, including when the floors
    file records no baseline parameters -- an older floors file should not start
    failing, only stop claiming more than it knows.
    """
    if not isinstance(baseline_params, dict) or not baseline_params:
        return []
    run_params = ((payload.get("settings") or {}).get("docking_params")) or {}
    differences: list[str] = []
    for key, expected in baseline_params.items():
        actual = run_params.get(key)
        if actual == expected:
            continue
        differences.append(f"{key} {actual!r} vs baseline {expected!r}")
    return differences


def check_redocking_performance(
    payload: dict[str, Any], floors: dict[str, Any], *, report: GateReport | None = None
) -> GateReport:
    """Wall-clock gate: a large slowdown is a customer-facing defect."""
    report = report or GateReport()
    config = (floors.get("redocking") or {}).get("performance") or {}
    if not config:
        report.add(
            GateResult(
                name="redocking.performance",
                status="skip",
                detail="No redocking performance ceiling is configured.",
                skip_kind=SKIP_NO_FLOOR,
            )
        )
        return report

    mismatch = _settings_mismatch(payload, config.get("baseline_docking_params"))
    if mismatch:
        report.add(
            GateResult(
                name="redocking.performance.seconds_per_complex",
                status="skip",
                detail=(
                    "Not comparable: this run's docking parameters differ from the "
                    "ones the ceiling was measured under ("
                    + "; ".join(mismatch)
                    + "). A cheaper protocol is faster per complex for reasons "
                    "that are not a regression, so no verdict is given."
                ),
                skip_kind=SKIP_NOT_COMPARABLE,
            )
        )
        return report

    summary = payload.get("summary") or {}
    total_seconds = 0.0
    total_attempts = 0
    untimed_rows: list[str] = []
    for key, row in summary.items():
        seconds = _number((row or {}).get("total_seconds"))
        if seconds is None:
            untimed_rows.append(str(key))
            continue
        total_seconds += seconds
        total_attempts += int((row or {}).get("n_attempted") or 0)
    if untimed_rows:
        # Same defect as the screening ceiling above: 0.0 for an untimed row let a
        # payload with no timing pass the gate it was meant to be judged by.
        report.add(
            GateResult(
                name="redocking.performance.seconds_per_complex",
                status="skip",
                detail=(
                    "No timing was recorded for "
                    + ", ".join(untimed_rows)
                    + ". An untimed run is unmeasured, not instant, so no verdict is given."
                ),
                skip_kind=SKIP_NOT_COMPARABLE,
            )
        )
        return report
    measured = (total_seconds / total_attempts) if total_attempts else None

    ceiling = _number(config.get("max_seconds_per_complex"))
    if ceiling is None:
        baseline = _number(config.get("baseline_seconds_per_complex"))
        factor = _number(config.get("slowdown_factor"))
        ceiling = baseline * factor if baseline is not None and factor is not None else None

    _check_max(
        report,
        name="redocking.performance.seconds_per_complex",
        measured=measured,
        ceiling=ceiling,
        unit=" s",
        what="seconds per complex",
    )
    return report


# ---------------------------------------------------------------- determinism


def rmsd_by_key(payload: dict[str, Any]) -> dict[tuple[str, str], float]:
    """``(pdb_id, engine) -> RMSD`` for every complex that produced one."""
    out: dict[tuple[str, str], float] = {}
    for row in payload.get("outcomes") or []:
        value = _number(row.get("rmsd_angstrom"))
        if value is None:
            continue
        out[(str(row.get("pdb_id", "")), str(row.get("engine", "")))] = value
    return out


def check_determinism(
    first: dict[str, Any],
    second: dict[str, Any],
    floors: dict[str, Any],
    *,
    report: GateReport | None = None,
) -> GateReport:
    """Two runs of the same set must agree on every RMSD to N decimals.

    Also fails when the two runs evaluated *different* complexes: a run that
    silently dropped a complex would otherwise agree trivially on the rest.
    """
    report = report or GateReport()
    config = (floors.get("redocking") or {}).get("determinism") or {}
    decimals = int(config.get("rmsd_decimals") or 3)
    max_drift = int(config.get("max_drifted_complexes") or 0)

    left = rmsd_by_key(first)
    right = rmsd_by_key(second)

    if not left or not right:
        report.add(
            GateResult(
                name="redocking.determinism.coverage",
                status="fail",
                detail=(
                    "One of the two runs produced no RMSD at all "
                    f"({len(left)} and {len(right)} complexes), so determinism "
                    "cannot be asserted."
                ),
            )
        )
        return report

    only_left = sorted(f"{k[0]}/{k[1]}" for k in left.keys() - right.keys())
    only_right = sorted(f"{k[0]}/{k[1]}" for k in right.keys() - left.keys())
    if only_left or only_right:
        report.add(
            GateResult(
                name="redocking.determinism.same_complexes",
                status="fail",
                detail=(
                    "The two runs did not evaluate the same complexes. "
                    f"Only in run 1: {only_left or 'none'}. "
                    f"Only in run 2: {only_right or 'none'}."
                ),
            )
        )
    else:
        report.add(
            GateResult(
                name="redocking.determinism.same_complexes",
                status="pass",
                detail=f"Both runs evaluated the same {len(left)} complex/engine pairs.",
                measured=len(left),
            )
        )

    shared = left.keys() & right.keys()
    drifted: list[str] = []
    worst_delta = 0.0
    for key in sorted(shared):
        a = round(left[key], decimals)
        b = round(right[key], decimals)
        worst_delta = max(worst_delta, abs(left[key] - right[key]))
        if a != b:
            drifted.append(f"{key[0]}/{key[1]}: {a} vs {b}")

    passed = len(drifted) <= max_drift
    report.add(
        GateResult(
            name="redocking.determinism.rmsd_drift",
            status="pass" if passed else "fail",
            detail=(
                f"{len(drifted)} of {len(shared)} "
                f"complex/engine pairs differ at {decimals} decimals "
                f"(allowed: {max_drift}; largest raw difference {worst_delta:.6f} A)"
                + (f". Drifted: {'; '.join(drifted[:10])}" if drifted else "")
            ),
            measured=len(drifted),
            floor=max_drift,
        )
    )
    return report


# ---------------------------------------------------------------- screening


def check_screening(
    payload: dict[str, Any], floors: dict[str, Any], *, report: GateReport | None = None
) -> GateReport:
    """Screening-power gates for every engine with a floor."""
    report = report or GateReport()
    config = (floors.get("screening") or {}).get("engines") or {}
    summary = payload.get("summary") or {}
    overall = summary.get("overall") or {}
    per_target = summary.get("per_target") or []

    if not config:
        report.add(
            GateResult(
                name="screening.floors",
                status="skip",
                detail="No screening floors are configured.",
                skip_kind=SKIP_NO_FLOOR,
            )
        )
        return report

    for engine, limits in sorted(config.items()):
        row = overall.get(engine)
        if not row:
            report.add(
                GateResult(
                    name=f"screening.{engine}.present",
                    status="fail",
                    detail=(
                        f"Engine {engine!r} has floors but produced no screening "
                        "summary in the results."
                    ),
                )
            )
            continue

        _check_min(
            report,
            name=f"screening.{engine}.mean_roc_auc",
            measured=row.get("mean_roc_auc"),
            floor=limits.get("min_mean_roc_auc"),
            what=f"{engine} mean per-target ROC-AUC",
        )
        _check_min(
            report,
            name=f"screening.{engine}.worst_roc_auc",
            measured=row.get("worst_roc_auc"),
            floor=limits.get("min_worst_roc_auc"),
            what=(
                f"{engine} worst per-target ROC-AUC — a mean can hide one target "
                "at chance, so the worst target is gated separately"
            ),
        )
        _check_min(
            report,
            name=f"screening.{engine}.mean_ef_1pct",
            measured=row.get("mean_ef_1pct"),
            floor=limits.get("min_mean_ef_1pct"),
            what=f"{engine} mean EF@1%",
        )

        engine_targets = [t for t in per_target if t.get("engine") == engine]
        total = sum(int(t.get("n_compounds_in_set") or 0) for t in engine_targets)
        scored = sum(int(t.get("n_scored") or 0) for t in engine_targets)
        fraction = (scored / total) if total else None
        _check_min(
            report,
            name=f"screening.{engine}.scored_fraction",
            measured=fraction,
            floor=limits.get("min_scored_fraction"),
            what=(
                f"{engine} fraction of the library that produced a score "
                f"({scored}/{total})"
            ),
        )
    return report


def _screening_comparability(
    payload: dict[str, Any], config: dict[str, Any]
) -> list[str]:
    """Describe how a screening run differs from the one the ceiling was measured on.

    Seconds per compound for a screening run is not a property of the code
    alone. Q2 measured per-chunk throughput against the chunk's mean heavy-atom
    count at r = +0.92: Vina costs more on bigger, floppier molecules, so the
    figure depends on *which* molecules the run contained at least as much as on
    how fast the machine was. That makes the compound composition part of the
    protocol, not an incidental detail, and it is why this check is stricter
    than the redocking one — matching the docking parameters is necessary but
    not sufficient.

    Four things have to match: the docking parameters, the set, the targets
    drawn from it, and the per-target cut. The last three together pin the
    composition. The per-PR smoke protocol (``--targets cdk2 --limit 40
    --exhaustiveness 8``) differs from a full run on all four, and comparing a
    40-compound cut of one target against a 1416-compound three-target baseline
    would be meaningless in both directions.

    Returns an empty list when the run is comparable, including when the floors
    file records no baseline protocol at all — an older floors file should stop
    claiming more than it knows, not start failing.
    """
    differences: list[str] = []
    settings = (payload.get("settings") or {})

    baseline_params = config.get("baseline_docking_params")
    if isinstance(baseline_params, dict) and baseline_params:
        run_params = settings.get("docking_params") or {}
        for key, expected in baseline_params.items():
            actual = run_params.get(key)
            if actual != expected:
                differences.append(f"{key} {actual!r} vs baseline {expected!r}")

    protocol = config.get("baseline_protocol")
    if isinstance(protocol, dict) and protocol:
        if "screening_set" in protocol:
            actual_set = (payload.get("screening_set") or {}).get("name")
            if actual_set != protocol["screening_set"]:
                differences.append(
                    f"set {actual_set!r} vs baseline {protocol['screening_set']!r}"
                )
        if "target_keys" in protocol:
            actual_targets = settings.get("target_keys")
            expected_targets = protocol["target_keys"]
            if list(actual_targets or []) != list(expected_targets or []):
                differences.append(
                    f"targets {actual_targets!r} vs baseline {expected_targets!r}"
                )
        if "compounds_per_target_limit" in protocol:
            actual_limit = settings.get("compounds_per_target_limit")
            if actual_limit != protocol["compounds_per_target_limit"]:
                differences.append(
                    f"per-target limit {actual_limit!r} vs baseline "
                    f"{protocol['compounds_per_target_limit']!r}"
                )
    return differences


def check_screening_performance(
    payload: dict[str, Any], floors: dict[str, Any], *, report: GateReport | None = None
) -> GateReport:
    """Wall-clock gate for the screening benchmark."""
    report = report or GateReport()
    config = (floors.get("screening") or {}).get("performance") or {}
    if not config:
        report.add(
            GateResult(
                name="screening.performance",
                status="skip",
                detail="No screening performance ceiling is configured.",
                skip_kind=SKIP_NO_FLOOR,
            )
        )
        return report

    mismatch = _screening_comparability(payload, config)
    if mismatch:
        report.add(
            GateResult(
                name="screening.performance.seconds_per_compound",
                status="skip",
                detail=(
                    "Not comparable: this run's protocol differs from the one the "
                    "ceiling was measured on ("
                    + "; ".join(mismatch)
                    + "). Seconds per compound tracks the size and flexibility of "
                    "the molecules a run contains (r = +0.92 against mean heavy-atom "
                    "count on the first full run), so a different set, target or cut "
                    "is a different measurement, not a faster or slower one. No "
                    "verdict is given."
                ),
                skip_kind=SKIP_NOT_COMPARABLE,
            )
        )
        return report

    per_target = ((payload.get("summary") or {}).get("per_target")) or []
    # Wall clock, not engine time: the ceiling guards what a customer waits.
    # Older payloads only carry total_seconds, so fall back to it.
    #
    # A target that recorded NO timing is unmeasured, not instant. Summing it as
    # 0.0 made a payload with no timing key at all report
    # "[PASS] seconds per compound 0 s <= ceiling 45.2 s" and exit 0, so the gate
    # was loudest exactly when it knew least (found 2026-12-28, reviewing #132).
    total_seconds = 0.0
    total_compounds = 0
    untimed: list[str] = []
    for index, target in enumerate(per_target):
        seconds = (
            _number(target.get("wall_clock_seconds"))
            or _number(target.get("engine_seconds"))
            or _number(target.get("total_seconds"))
        )
        if seconds is None:
            untimed.append(str(target.get("target_key") or f"target[{index}]"))
            continue
        total_seconds += seconds
        total_compounds += int(target.get("n_compounds_in_set") or 0)
    if untimed:
        report.add(
            GateResult(
                name="screening.performance.seconds_per_compound",
                status="skip",
                detail=(
                    "No wall-clock timing was recorded for "
                    + ", ".join(untimed)
                    + ". An untimed run is unmeasured, not instant, so no verdict is "
                    "given: a missing number must never clear a ceiling."
                ),
                skip_kind=SKIP_NOT_COMPARABLE,
            )
        )
        return report
    measured = (total_seconds / total_compounds) if total_compounds else None

    ceiling = _number(config.get("max_seconds_per_compound"))
    if ceiling is None:
        baseline = _number(config.get("baseline_seconds_per_compound"))
        factor = _number(config.get("slowdown_factor"))
        ceiling = baseline * factor if baseline is not None and factor is not None else None

    _check_max(
        report,
        name="screening.performance.seconds_per_compound",
        measured=measured,
        ceiling=ceiling,
        unit=" s",
        what="seconds per compound",
    )
    return report


# ---------------------------------------------------------------- all


def evaluate(
    *,
    floors: dict[str, Any],
    redocking: dict[str, Any] | None = None,
    redocking_repeat: dict[str, Any] | None = None,
    screening: dict[str, Any] | None = None,
) -> GateReport:
    """Run every gate for which results were supplied."""
    report = GateReport()
    if redocking is not None:
        check_redocking(redocking, floors, report=report)
        check_redocking_performance(redocking, floors, report=report)
        if redocking_repeat is not None:
            check_determinism(redocking, redocking_repeat, floors, report=report)
    if screening is not None:
        check_screening(screening, floors, report=report)
        check_screening_performance(screening, floors, report=report)
    if not report.results:
        report.add(
            GateResult(
                name="gate.inputs",
                status="fail",
                detail="No benchmark results were supplied, so no gate could run.",
            )
        )
    return report

"""An untimed run is unmeasured, not instant.

Both wall-clock gates summed a missing timing key as ``0.0``, so a comparable
payload that recorded no timing at all reported
``[PASS] seconds per compound 0 s <= ceiling 45.2 s`` and exited 0 — the gate was
most confident exactly when it knew least. Found reviewing PR #132 on 2026-12-28,
the same day that ceiling was first set.

``_check_max`` already refuses to judge a ``None``; the defect was that the value
never reached it as ``None``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from docking_pro.validation.release_gate import (
    check_redocking_performance,
    check_screening_performance,
)

FLOORS = json.loads(
    (
        Path(__file__).resolve().parents[1]
        / "src"
        / "docking_pro"
        / "validation"
        / "release_floors.json"
    ).read_text(encoding="utf-8")
)


def _comparable_payload(per_target: list[dict[str, Any]]) -> dict[str, Any]:
    """A payload the comparability check accepts, so only timing is under test."""
    performance = (FLOORS.get("screening") or {}).get("performance") or {}
    protocol = performance["baseline_protocol"]
    return {
        "screening_set": {"name": protocol["screening_set"]},
        "settings": {
            "docking_params": performance["baseline_docking_params"],
            "target_keys": protocol["target_keys"],
            "compounds_per_target_limit": protocol["compounds_per_target_limit"],
        },
        "summary": {"per_target": per_target},
    }


def _result(report: Any, name: str) -> Any:
    return next(r for r in report.results if r.name == name)


def test_screening_run_with_no_timing_is_not_a_pass() -> None:
    payload = _comparable_payload([{"target_key": "cdk2", "n_compounds_in_set": 40}])
    result = _result(
        check_screening_performance(payload, FLOORS),
        "screening.performance.seconds_per_compound",
    )
    assert result.status == "skip", f"{result.status}: {result.detail}"
    assert result.measured is None
    assert "cdk2" in result.detail


def test_one_untimed_target_does_not_dilute_the_others() -> None:
    """Averaging a timed target with an untimed one halves the figure silently."""
    payload = _comparable_payload(
        [
            {"target_key": "cdk2", "n_compounds_in_set": 40, "wall_clock_seconds": 360.0},
            {"target_key": "thrombin", "n_compounds_in_set": 40},
        ]
    )
    result = _result(
        check_screening_performance(payload, FLOORS),
        "screening.performance.seconds_per_compound",
    )
    assert result.status == "skip", f"{result.status}: {result.detail}"
    assert "thrombin" in result.detail


def test_a_timed_screening_run_is_still_judged() -> None:
    payload = _comparable_payload(
        [{"target_key": "cdk2", "n_compounds_in_set": 40, "wall_clock_seconds": 360.0}]
    )
    result = _result(
        check_screening_performance(payload, FLOORS),
        "screening.performance.seconds_per_compound",
    )
    assert result.status == "pass", f"{result.status}: {result.detail}"
    assert result.measured is not None and 8.9 < result.measured < 9.1


def test_redocking_run_with_no_timing_is_not_a_pass() -> None:
    # The run has to be comparable first. Without docking_params the gate skips
    # as "not comparable" before it looks at any timing, so this test would pass
    # whatever the untimed-row handling does (found reviewing PR #136).
    baseline = FLOORS["redocking"]["performance"]["baseline_docking_params"]
    payload = {
        "settings": {"docking_params": dict(baseline)},
        "summary": {"1abc": {"n_attempted": 19}},
    }
    result = _result(
        check_redocking_performance(payload, FLOORS),
        "redocking.performance.seconds_per_complex",
    )
    # Exactly a skip: a pass is the defect, and a fail would mean the untimed
    # rows were not recognised as untimed.
    assert result.status == "skip", f"{result.status}: {result.detail}"
    assert result.measured is None
    assert "1abc" in result.detail and "No timing was recorded" in result.detail
    assert "Not comparable" not in result.detail, "skipped before reaching the untimed rows"

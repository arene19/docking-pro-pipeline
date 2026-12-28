#!/usr/bin/env python
"""Fail a release when a measured benchmark number falls below its floor.

This is the half of the validation work that keeps working after everyone has
stopped looking at it. ``docs/VALIDATION.md`` publishes what the app was
measured to do; this script is what notices when it stops doing it.

Floors live in ``src/docking_pro/validation/release_floors.json`` — a
versioned file, so loosening a gate is a reviewable diff with a stated reason,
not an edit buried in CI YAML.

Examples
--------
    # Docking power + determinism (two runs of the same set) + wall clock
    python scripts/check_release_gates.py \\
        --redock out/a/results.json --redock-repeat out/b/results.json

    # Screening power
    python scripts/check_release_gates.py --screening out/screen/results.json

    # Everything, writing a machine-readable verdict for the CI summary
    python scripts/check_release_gates.py \\
        --redock a.json --redock-repeat b.json --screening s.json \\
        --json-out gate.json --github-summary

Exit status is 0 when every gate that ran passed, 1 when any failed, and 2 on
a usage or input error. ``--fail-on-skip`` also fails when any gate was skipped.
``--fail-on-incomparable`` fails only on the dangerous kind — a gate that *has*
a floor but could not apply it to this run — while still tolerating floors that
are null on purpose. A floor whose protocol no run ever matches would otherwise
skip for ever while every build reported green, which is worse than the null it
replaced.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))


def _load(path: str | None, label: str) -> dict | None:
    if not path:
        return None
    resolved = Path(path)
    if not resolved.is_file():
        raise SystemExit(f"{label} results not found: {resolved}")
    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{label} results are not valid JSON ({resolved}): {exc}") from exc
    if not isinstance(payload, dict):
        raise SystemExit(f"{label} results are not a JSON object: {resolved}")
    return payload


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--redock", default=None, help="results.json from the redocking benchmark")
    parser.add_argument(
        "--redock-repeat",
        default=None,
        help="results.json from a SECOND redocking run of the same set, for the "
        "determinism gate",
    )
    parser.add_argument("--screening", default=None, help="results.json from the screening benchmark")
    parser.add_argument(
        "--floors",
        default=None,
        help="Floors file (default: src/docking_pro/validation/release_floors.json)",
    )
    parser.add_argument("--json-out", default=None, help="Write the verdict as JSON here")
    parser.add_argument(
        "--github-summary",
        action="store_true",
        help="Append a table to $GITHUB_STEP_SUMMARY when it is set",
    )
    parser.add_argument(
        "--fail-on-skip",
        action="store_true",
        help="Treat ANY skipped gate as a failure — both a null floor and a run "
        "that could not be compared. Use once every floor is meant to be set.",
    )
    parser.add_argument(
        "--fail-on-incomparable",
        action="store_true",
        help="Fail when a gate HAS a floor but could not apply it to this run, "
        "while still tolerating floors that are null on purpose. Pass this on a "
        "step whose run is supposed to match a floor's protocol: without it, a "
        "floor no run ever matches skips for ever and every build reports green. "
        "Do NOT pass it on the cut-down smoke steps, which skip the full-set "
        "accuracy and wall-clock gates by design.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    if not (args.redock or args.screening):
        print(
            "ERROR: pass --redock and/or --screening. With neither there is "
            "nothing to check, and a gate that checks nothing must not pass.",
            file=sys.stderr,
        )
        return 2
    if args.redock_repeat and not args.redock:
        print("ERROR: --redock-repeat needs --redock to compare against", file=sys.stderr)
        return 2

    from docking_pro.validation.release_gate import evaluate, load_floors

    floors = load_floors(args.floors)
    report = evaluate(
        floors=floors,
        redocking=_load(args.redock, "Redocking"),
        redocking_repeat=_load(args.redock_repeat, "Redocking repeat"),
        screening=_load(args.screening, "Screening"),
    )

    print(report.render())

    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report.as_dict(), indent=2), encoding="utf-8")
        print(f"\nWrote verdict: {out}")

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if args.github_summary and summary_path:
        lines = ["## Validation release gate", "", "| Gate | Result | Detail |", "|---|---|---|"]
        for result in report.results:
            detail = result.detail.replace("|", "/")
            lines.append(f"| `{result.name}` | {result.status.upper()} | {detail} |")
        lines.append("")
        lines.append(
            "Floors are committed in "
            "`src/docking_pro/validation/release_floors.json`; changing one is a "
            "reviewable diff with a reason."
        )
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")

    if report.failures:
        return 1
    if args.fail_on_skip and report.skipped:
        print(
            f"\n--fail-on-skip: {len(report.skipped)} gate(s) did not run.",
            file=sys.stderr,
        )
        return 1
    if args.fail_on_incomparable and report.incomparable:
        print(
            f"\n--fail-on-incomparable: {len(report.incomparable)} gate(s) have a "
            "floor that could not be applied to this run:",
            file=sys.stderr,
        )
        for result in report.incomparable:
            print(f"  - {result.name}: {result.detail}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

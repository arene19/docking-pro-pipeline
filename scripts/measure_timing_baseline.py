#!/usr/bin/env python
"""Measure how long the screening benchmark takes, repeatably, and say whether
that can be gated. See docs/decisions/SCREENING_TIMING_BASELINE.md.

``release_floors.json`` carries ``screening.performance`` as null, and a null
floor reports as *skip* rather than *pass*, so the screening benchmark's wall
clock is not guarded at all. Q2 left it null on purpose: its one run varied
3.1-4.9x between chunks, and two of its per-compound runtimes were clock
artefacts from the host sleeping. This command produces the figure Q2 would not
invent — a median over repeats, with the spread beside it and void runs thrown
away rather than patched.

Two modes, because a repeat that voids should be cheap to redo:

    # one repeat, written to its own file
    python scripts/measure_timing_baseline.py run \\
        --out-dir out/timing --repeat 1 \\
        --targets cdk2 --limit 40 --exhaustiveness 8

    # once every repeat is in, median + spread + the gate recommendation
    python scripts/measure_timing_baseline.py aggregate --out-dir out/timing

Each ``run`` reads ``time.monotonic()`` *and* the wall clock either side of the
benchmark and reconciles them. The Docker Desktop VM's monotonic clock does not
advance while the host is suspended, so a disagreement means real time passed
that the measurement cannot see: the repeat is marked void and excluded, never
corrected. ``aggregate`` refuses to publish a median from fewer than three
surviving repeats.

Quiet-machine facts the container cannot see for itself are passed in:
``--ran-alone`` records whether the host confirmed nothing else was running,
and ``--machine`` / ``--cores`` label the box. A repeat with
``--ran-alone no`` is void: a timing taken against someone else's docker run is
not a measurement.

Run each repeat in its own container, with a private DOCKING_PRO_ROOT and a
container-internal TMPDIR, and the tree mounted at /app. Needs
DOCKING_PRO_TIER=pro, same as the benchmark it drives.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

BENCHMARK = REPO_ROOT / "scripts" / "run_screening_benchmark.py"
REPEAT_GLOB = "repeat-*.json"


def _protocol_args(args: argparse.Namespace) -> list[str]:
    """The benchmark arguments that define the protocol being timed.

    Every repeat must run exactly these: seconds per compound depends on which
    molecules a run contains at least as much as on the code (Q2 measured per
    chunk throughput against mean heavy-atom count at r = +0.92), so the set,
    the targets and the cut are part of the measurement, not incidental to it.
    """
    protocol = ["--set", args.screening_set, "--engines", args.engines]
    if args.targets:
        protocol += ["--targets", args.targets]
    if args.limit is not None:
        protocol += ["--limit", str(args.limit)]
    if args.exhaustiveness is not None:
        protocol += ["--exhaustiveness", str(args.exhaustiveness)]
    if args.num_conformers is not None:
        protocol += ["--num-conformers", str(args.num_conformers)]
    if args.seed is not None:
        protocol += ["--seed", str(args.seed)]
    if args.n_cpu is not None:
        protocol += ["--n-cpu", str(args.n_cpu)]
    return protocol


def _compound_count(payload: dict) -> int:
    per_target = ((payload.get("summary") or {}).get("per_target")) or []
    return sum(int(row.get("n_compounds_in_set") or 0) for row in per_target)


def _payload_wall_clock(payload: dict) -> float | None:
    value = payload.get("wall_clock_seconds")
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _do_run(args: argparse.Namespace) -> int:
    from docking_pro.validation.timing_baseline import Repeat, read_clock, reconcile

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    run_dir = out_dir / f"repeat-{args.repeat:02d}-run"
    workspace = Path(args.workspace) if args.workspace else out_dir / f"ws-{args.repeat:02d}"

    protocol = _protocol_args(args)
    command = [
        sys.executable,
        str(BENCHMARK),
        *protocol,
        "--workspace",
        str(workspace),
        "--out",
        str(run_dir),
    ]
    if not args.no_fresh:
        # A published figure comes from a clean workspace, and every repeat has
        # to do the same work: without --fresh, repeat 2 inherits repeat 1's
        # prepared receptor and measures a different job.
        command.append("--fresh")

    if args.warmup:
        # Downloading a structure is network time, not docking time, and it
        # happens once. --fresh keeps the download and clears everything
        # derived from it, so an untimed warm-up leaves every timed repeat
        # doing identical work with nothing to fetch.
        print(f"Warm-up (untimed): {' '.join(command)}", flush=True)
        subprocess.run(command, cwd=str(REPO_ROOT), check=False)

    print(f"Repeat {args.repeat}: {' '.join(command)}", flush=True)
    started = read_clock()
    completed = subprocess.run(command, cwd=str(REPO_ROOT), check=False)
    ended = read_clock()

    clock = reconcile(started, ended)

    results_path = run_dir / "results.json"
    payload: dict = {}
    if results_path.is_file():
        try:
            payload = json.loads(results_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            print(f"WARNING: {results_path} is not valid JSON: {exc}", file=sys.stderr)

    n_compounds = args.compounds if args.compounds is not None else _compound_count(payload)

    ran_alone = {"yes": True, "no": False, "unknown": None}[args.ran_alone]
    repeat = Repeat(
        index=args.repeat,
        n_compounds=n_compounds,
        clock=clock,
        exit_code=completed.returncode,
        payload_wall_clock_seconds=_payload_wall_clock(payload),
        ran_alone=ran_alone,
        notes={
            "protocol_args": protocol,
            "results_json": str(results_path) if results_path.is_file() else None,
            "machine": args.machine,
            "cores": args.cores,
            "image": args.image,
            "host_wall_start": args.host_wall_start,
            "host_wall_end": args.host_wall_end,
            "concurrent": args.concurrent,
        },
    )

    record = repeat.as_dict()
    record["settings_docking_params"] = (payload.get("settings") or {}).get("docking_params")
    record["screening_set"] = (payload.get("screening_set") or {}).get("name")
    record["target_keys"] = (payload.get("settings") or {}).get("target_keys")
    record["compounds_per_target_limit"] = (payload.get("settings") or {}).get(
        "compounds_per_target_limit"
    )

    destination = out_dir / f"repeat-{args.repeat:02d}.json"
    destination.write_text(json.dumps(record, indent=2), encoding="utf-8")

    print("")
    print(clock.detail)
    if repeat.void:
        print(f"REPEAT {args.repeat} IS VOID: {repeat.void_reason}")
    else:
        print(
            f"Repeat {args.repeat}: {clock.monotonic_seconds:.1f} s over "
            f"{n_compounds} compounds = {repeat.seconds_per_compound:.2f} s/compound"
        )
    print(f"Wrote: {destination}")

    # A void repeat is a successful measurement of nothing; the caller decides
    # whether to re-run it. Only a harness fault is a non-zero exit.
    return 0


def _do_aggregate(args: argparse.Namespace) -> int:
    from docking_pro.validation.timing_baseline import (
        ClockCheck,
        Repeat,
        recommend_ceiling,
        summarise_repeats,
    )

    out_dir = Path(args.out_dir)
    files = sorted(out_dir.glob(REPEAT_GLOB))
    if not files:
        print(f"ERROR: no {REPEAT_GLOB} under {out_dir}", file=sys.stderr)
        return 2

    repeats: list[Repeat] = []
    protocols: set[str] = set()
    for path in files:
        record = json.loads(path.read_text(encoding="utf-8"))
        clock_raw = record.get("clock") or {}
        clock = ClockCheck(
            monotonic_seconds=float(clock_raw.get("monotonic_seconds") or 0.0),
            wall_seconds=float(clock_raw.get("wall_seconds") or 0.0),
            skew_seconds=float(clock_raw.get("skew_seconds") or 0.0),
            tolerance_seconds=float(clock_raw.get("tolerance_seconds") or 0.0),
            agree=bool(clock_raw.get("agree")),
            detail=str(clock_raw.get("detail") or ""),
            started_at=str(clock_raw.get("started_at") or ""),
            ended_at=str(clock_raw.get("ended_at") or ""),
        )
        repeats.append(
            Repeat(
                index=int(record.get("repeat") or 0),
                n_compounds=int(record.get("n_compounds") or 0),
                clock=clock,
                exit_code=int(record.get("exit_code") or 0),
                payload_wall_clock_seconds=record.get("payload_wall_clock_seconds"),
                ran_alone=record.get("ran_alone"),
                notes=record.get("notes") or {},
            )
        )
        protocols.add(
            json.dumps(
                {
                    "protocol_args": (record.get("notes") or {}).get("protocol_args"),
                    "screening_set": record.get("screening_set"),
                    "target_keys": record.get("target_keys"),
                    "compounds_per_target_limit": record.get("compounds_per_target_limit"),
                    "docking_params": record.get("settings_docking_params"),
                },
                sort_keys=True,
            )
        )

    summary = summarise_repeats(repeats, min_repeats=args.min_repeats)
    recommendation = recommend_ceiling(summary, slowdown_factor=args.slowdown_factor)

    # Repeats of different protocols do not form a distribution of anything.
    # Reported rather than crashed on, so a mixed directory is visible.
    mixed = len(protocols) > 1

    verdict = {
        "schema_version": 1,
        "kind": "screening_timing_baseline",
        "repeats": [r.as_dict() for r in repeats],
        "summary": summary,
        "recommendation": recommendation,
        "protocols_seen": (
            sorted((json.loads(p) for p in protocols), key=json.dumps)
            if mixed
            else json.loads(next(iter(protocols)))
        ),
        "protocols_mixed": mixed,
        "machine": sorted(
            {str((r.notes or {}).get("machine")) for r in repeats if (r.notes or {}).get("machine")}
        ),
        "cores": sorted(
            {str((r.notes or {}).get("cores")) for r in repeats if (r.notes or {}).get("cores")}
        ),
        "concurrent": sorted(
            {
                str((r.notes or {}).get("concurrent"))
                for r in repeats
                if (r.notes or {}).get("concurrent")
            }
        ),
    }

    destination = out_dir / "timing_baseline.json"
    destination.write_text(json.dumps(verdict, indent=2), encoding="utf-8")

    print("Screening timing baseline")
    print("=========================")
    print("")
    for repeat in repeats:
        if repeat.void:
            print(f"  repeat {repeat.index}: VOID — {repeat.void_reason}")
        else:
            print(
                f"  repeat {repeat.index}: {repeat.clock.monotonic_seconds:8.1f} s / "
                f"{repeat.n_compounds} compounds = "
                f"{repeat.seconds_per_compound:6.2f} s/compound"
            )
    print("")
    if mixed:
        print(
            "WARNING: these repeats did not all run the same protocol. Seconds "
            "per compound depends on which molecules a run contains, so a median "
            "across protocols measures nothing."
        )
        print("")
    print(summary["detail"])
    print("")
    print(recommendation["reason"])
    print(recommendation.get("detection_threshold", ""))
    print("")
    print(f"Wrote: {destination}")

    if args.require_gate and not recommendation["gate"]:
        return 1
    return 0


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="mode", required=True)

    run = sub.add_parser("run", help="Time one repeat of the fixed protocol")
    run.add_argument("--out-dir", required=True, help="Directory for repeat-NN.json")
    run.add_argument("--repeat", type=int, required=True, help="Repeat index (1-based)")
    run.add_argument("--set", dest="screening_set", default="pdb_ccd_screen_v1")
    run.add_argument("--engines", default="vina")
    run.add_argument("--targets", default="")
    run.add_argument("--limit", type=int, default=None)
    run.add_argument("--exhaustiveness", type=int, default=None)
    run.add_argument("--num-conformers", type=int, default=None)
    run.add_argument("--seed", type=int, default=None)
    run.add_argument("--n-cpu", type=int, default=None)
    run.add_argument("--workspace", default=None)
    run.add_argument(
        "--no-fresh",
        action="store_true",
        help="Do not clear derived artifacts first. Measures a warm workspace, "
        "which is not what CI does and not publishable.",
    )
    run.add_argument(
        "--warmup",
        action="store_true",
        help="Run the protocol once, untimed, before timing it. Use on the first "
        "repeat so structure downloads are not inside a measured interval.",
    )
    run.add_argument(
        "--ran-alone",
        choices=("yes", "no", "unknown"),
        default="unknown",
        help="Did the host confirm nothing else was running? 'no' voids the repeat.",
    )
    run.add_argument("--machine", default="", help="Label for the box this ran on")
    run.add_argument("--cores", default="", help="Cores visible to the container")
    run.add_argument("--image", default="", help="Container image tag")
    run.add_argument("--host-wall-start", default="", help="Host wall clock before the repeat")
    run.add_argument("--host-wall-end", default="", help="Host wall clock after the repeat")
    run.add_argument(
        "--concurrent",
        default="",
        help="What else was on the machine, if anything. Recorded verbatim.",
    )
    run.add_argument(
        "--compounds",
        type=int,
        default=None,
        help="Override the compound count. Only for testing the harness; the real "
        "count comes from the benchmark's own results.json.",
    )

    agg = sub.add_parser("aggregate", help="Median, spread and gate recommendation")
    agg.add_argument("--out-dir", required=True)
    agg.add_argument("--min-repeats", type=int, default=3)
    agg.add_argument("--slowdown-factor", type=float, default=5.0)
    agg.add_argument(
        "--require-gate",
        action="store_true",
        help="Exit non-zero when the spread does not support a ceiling. Off by "
        "default: 'do not gate' is a result, not a failure.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    os.environ.setdefault("MPLBACKEND", "Agg")
    if args.mode == "run":
        return _do_run(args)
    return _do_aggregate(args)


if __name__ == "__main__":
    raise SystemExit(main())

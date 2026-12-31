#!/usr/bin/env python3
"""Run one pose-accuracy lever arm, or score the arms already run.

Every arm runs on the **tuning** subset of ``casf2013_pose_v1``; the harness
refuses a held-out id rather than warning about it.  The one exception is the
benchmark itself, ``dock --subset held-out``, which needs an explicit
authorisation token and can run only while the split still records the
held-out half as ``UNMEASURED`` - afterwards that gate is shut for good.

Like ``scripts/run_validation_benchmark.py``, this points ``DOCKING_PRO_ROOT``
at an isolated workspace so a lever run never touches a user's projects.

    # one generation arm (docks, keeps every pose)
    python scripts/run_pose_levers.py dock --arm baseline

    # bring an arm's RMSD column up to the metric in force now: no re-docking
    python scripts/run_pose_levers.py remeasure --arm baseline

    # re-selection levers over an arm's poses: no re-docking
    python scripts/run_pose_levers.py rescore --arm baseline
    python scripts/run_pose_levers.py validity --arm baseline

    # the table
    python scripts/run_pose_levers.py report --out results/levers.md
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))


def _workspace(args: argparse.Namespace) -> Path:
    workspace = Path(args.workspace) if args.workspace else REPO_ROOT / "workspaces" / "_pose_levers"
    workspace.mkdir(parents=True, exist_ok=True)
    os.environ["DOCKING_PRO_ROOT"] = str(workspace)
    return workspace


def _arm_path(args: argparse.Namespace, arm: str) -> Path:
    out_dir = Path(args.out_dir) if args.out_dir else _workspace(args) / "arms"
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir / f"{arm}.json"


def cmd_dock(args: argparse.Namespace) -> int:
    workspace = _workspace(args)
    from docking_pro.validation.pose_levers import atomic_write_text, load_split, run_arm

    split = load_split()
    if args.subset == "held-out":
        # The held-out subset is the benchmark, and it gets exactly one run.
        # --limit and --only are refused rather than honoured: a partial run
        # spends the set's independence as finally as a whole one does, and
        # "just the first five, to check the harness" is the most plausible
        # way this gets spent by accident. Check the harness on tuning.
        if not args.held_out_authorisation:
            print("The held-out subset needs --held-out-authorisation: it is "
                  "the owner's one authorised benchmark run, not an arm.",
                  file=sys.stderr)
            return 2
        if args.limit or args.only:
            print("--limit and --only are refused on the held-out subset: a "
                  "partial run spends its independence as finally as a whole "
                  "one. Exercise the harness on --subset tuning.",
                  file=sys.stderr)
            return 2
        pdb_ids = [p.upper() for p in split["held_out"]]
    else:
        pdb_ids = [p.upper() for p in split["tuning"]]
    if args.limit:
        pdb_ids = pdb_ids[: args.limit]
    if args.only:
        wanted = {p.strip().upper() for p in args.only.split(",") if p.strip()}
        pdb_ids = [p for p in pdb_ids if p in wanted]

    dock_overrides: dict[str, object] = {}
    for name, value in (("exhaustiveness", args.exhaustiveness), ("num_modes", args.num_modes),
                        ("num_conformers", args.num_conformers), ("n_cpu", args.n_cpu)):
        if value is not None:
            dock_overrides[name] = value
    if args.engine:
        dock_overrides["scoring_engine"] = args.engine
    if args.dock_overrides:
        dock_overrides.update(json.loads(args.dock_overrides))
    prep_overrides = json.loads(args.prep_overrides) if args.prep_overrides else {}
    workflow = json.loads(args.workflow) if args.workflow else {}

    print(f"Workspace : {workspace}")
    print(f"Arm       : {args.arm}")
    print(f"Complexes : {len(pdb_ids)}")
    print(f"Overrides : dock={dock_overrides} prep={prep_overrides} workflow={workflow}")
    path = _arm_path(args, args.arm)
    print(f"Checkpoint: {path} (rewritten after every complex)")
    payload = run_arm(
        pdb_ids,
        arm=args.arm,
        padding=args.padding,
        box_offset_angstrom=args.box_offset,
        box_offset_axis=args.box_offset_axis,
        force_cubic_size=args.cubic_size,
        dock_overrides=dock_overrides or None,
        prep_overrides=prep_overrides or None,
        workflow=workflow or None,
        progress=lambda message: print(message, flush=True),
        checkpoint_path=path,
        fail_fast=not args.no_fail_fast,
        held_out_authorisation=args.held_out_authorisation or None,
    )
    atomic_write_text(path, json.dumps(payload, indent=1) + "\n")
    print(f"\nwrote {path}")
    return 0


def cmd_remeasure(args: argparse.Namespace) -> int:
    _workspace(args)
    from docking_pro.validation.pose_levers import (
        atomic_write_text,
        remeasure_arm,
        rmsd_metric_identity,
    )

    path = _arm_path(args, args.arm)
    payload = json.loads(path.read_text(encoding="utf-8"))
    print(f"metric now: {json.dumps(rmsd_metric_identity())}")
    print(f"metric before: {json.dumps(payload.get('rmsd_metric') or 'unrecorded')}")
    payload = remeasure_arm(
        payload,
        repair_receptors=not args.no_repair_receptors,
        progress=lambda message: print(message, flush=True),
        checkpoint_path=path,
    )
    atomic_write_text(path, json.dumps(payload, indent=1) + "\n")
    last = payload["remeasurements"][-1]
    print(f"re-measured {len(payload['runs'])} complexes -> {path}")
    print(f"  poses whose RMSD changed : {last['poses_whose_value_changed']}")
    print(f"  receptor paths repaired  : {last['receptors_repaired']}")
    failed = payload.get("remeasure_complexes_failed") or []
    if failed:
        reasons = sorted({r.get("remeasure_skipped", "?") for r in payload["runs"]
                          if r.get("remeasure_skipped")})
        print(f"  NOT RE-MEASURED {len(failed)}: {', '.join(failed)}")
        print(f"  reason(s): {'; '.join(reasons)}")
    if last["poses_whose_value_changed"] == 0:
        # Zero is a legitimate answer only when the metric did not change.  Said
        # out loud, because "nothing changed" and "nothing ran" print the same.
        print("  no pose's RMSD changed - either the metric is the one this arm "
              "was measured with, or nothing was re-measured. Check the counts "
              "above before reporting this arm as re-measured.")
    return 0


def cmd_rescore(args: argparse.Namespace) -> int:
    _workspace(args)
    from docking_pro.validation.pose_levers import atomic_write_text, rescore_arm

    path = _arm_path(args, args.arm)
    payload = json.loads(path.read_text(encoding="utf-8"))
    engines = [e.strip() for e in args.engines.split(",") if e.strip()]
    payload = rescore_arm(
        payload,
        engines=engines,
        progress=lambda message: print(message, flush=True),
        checkpoint_path=path,
    )
    atomic_write_text(path, json.dumps(payload, indent=1) + "\n")
    scored = payload.get("rescore_complexes_scored", 0)
    skipped = payload.get("rescore_complexes_skipped") or []
    print(f"rescored {scored}/{len(payload['runs'])} complexes with {engines} -> {path}")
    if skipped:
        # The count that matters is what was scored, not what was iterated over.
        reasons = sorted({r.get("rescore_skipped", "?") for r in payload["runs"]
                          if r.get("rescore_skipped")})
        print(f"  SKIPPED {len(skipped)}: {', '.join(skipped)}")
        print(f"  reason(s): {'; '.join(reasons)}")
    if not scored:
        print("  NOTHING WAS RESCORED - do not report this arm's rescore-dependent "
              "policies as a measured result.")
        return 1
    return 0


def cmd_validity(args: argparse.Namespace) -> int:
    _workspace(args)
    from docking_pro.validation.pose_levers import atomic_write_text, validate_arm

    path = _arm_path(args, args.arm)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload = validate_arm(
        payload,
        compute_strain=not args.no_strain,
        progress=lambda message: print(message, flush=True),
        checkpoint_path=path,
    )
    atomic_write_text(path, json.dumps(payload, indent=1) + "\n")
    print(f"checked poses with {payload.get('pose_validity_checker')} -> {path}")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    _workspace(args)
    from docking_pro.validation.pose_levers import atomic_write_text, summarize_arm

    out_dir = Path(args.out_dir) if args.out_dir else _workspace(args) / "arms"
    summaries = []
    for path in sorted(out_dir.glob("*.json")):
        if path.name == "summary.json":
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        summaries.append(summarize_arm(payload))
    target = Path(args.out) if args.out else out_dir / "summary.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(target, json.dumps(summaries, indent=1) + "\n")
    print(json.dumps(
        [{"arm": s["arm"],
          **{p: s["policies"][p]["success_rate_pct"] for p in s["policies"]},
          "median_s": s["cost"]["dock_seconds_median_per_complex"]}
         for s in summaries], indent=1))
    print(f"\nwrote {target}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    # --workspace / --out-dir belong to every subcommand, not before it, so
    # `dock --arm X --workspace Y` reads the way it is written in the docs.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--workspace", default=None)
    common.add_argument("--out-dir", default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    dock = sub.add_parser("dock", parents=[common],
                          help="Dock the tuning subset once and keep every pose")
    dock.add_argument("--arm", required=True)
    dock.add_argument("--subset", default="tuning", choices=["tuning", "held-out"],
                      help="Which half of the split to dock. held-out is the "
                           "benchmark itself and runs once, ever.")
    dock.add_argument("--held-out-authorisation", default=None,
                      help="Required for --subset held-out: the owner's "
                           "authorisation token for the single benchmark run, "
                           "recorded in the arm file and afterwards in the "
                           "split's held_out_status.")
    dock.add_argument("--padding", type=float, default=6.0)
    dock.add_argument("--box-offset", type=float, default=0.0,
                      help="Displace the box centre off the co-crystal ligand, in A")
    dock.add_argument("--box-offset-axis", default="x", choices=["x", "y", "z"])
    dock.add_argument("--cubic-size", type=float, default=None,
                      help="Force a cubic box of this edge, in A")
    dock.add_argument("--exhaustiveness", type=int, default=None)
    dock.add_argument("--num-modes", type=int, default=None)
    dock.add_argument("--num-conformers", type=int, default=None)
    dock.add_argument("--n-cpu", type=int, default=None)
    dock.add_argument("--engine", default=None)
    dock.add_argument("--dock-overrides", default=None,
                      help="JSON merged into the docking params, e.g. '{\"energy_range\": 6.0}'")
    dock.add_argument("--prep-overrides", default=None, help="JSON merged into receptor_info")
    dock.add_argument("--workflow", default=None, help="JSON merged into the workflow")
    dock.add_argument("--limit", type=int, default=None)
    dock.add_argument("--only", default=None, help="Comma-separated PDB ids (tuning subset only)")
    dock.add_argument("--no-fail-fast", action="store_true",
                      help="Keep going when the first complex produces no pose")
    dock.set_defaults(func=cmd_dock)

    remeasure = sub.add_parser(
        "remeasure", parents=[common],
        help="Re-measure an arm's stored poses with the RMSD metric in force now "
             "- no re-docking")
    remeasure.add_argument("--arm", required=True)
    remeasure.add_argument("--no-repair-receptors", action="store_true",
                           help="Leave receptor_pdbqt as the arm recorded it")
    remeasure.set_defaults(func=cmd_remeasure)

    rescore = sub.add_parser("rescore", parents=[common], help="Rescore an arm's stored poses - no re-docking")
    rescore.add_argument("--arm", required=True)
    rescore.add_argument("--engines", default="vinardo")
    rescore.set_defaults(func=cmd_rescore)

    validity = sub.add_parser("validity", parents=[common], help="Pose-validity check an arm's stored poses")
    validity.add_argument("--arm", required=True)
    validity.add_argument("--no-strain", action="store_true")
    validity.set_defaults(func=cmd_validity)

    report = sub.add_parser("report", parents=[common], help="Score every selection policy against every arm")
    report.add_argument("--out", default=None)
    report.set_defaults(func=cmd_report)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

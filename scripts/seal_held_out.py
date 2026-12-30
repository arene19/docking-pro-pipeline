#!/usr/bin/env python3
"""Close the held-out subset after its one authorised run.

This exists because the seal's permanence depended on a hand edit nobody had
specified.  ``build_pose_benchmark_set.py`` writes ``held_out_status`` once, as
the literal ``UNMEASURED``, and nothing else ever wrote it - so "the gate shuts
once the run's commit lands there" was a sentence, not a mechanism, and both
ways of getting it wrong were live:

* forget the edit, and the subset stays dockable by any token;
* write it in some other wording, and the rate gate stops recognising the
  authorised arm, which locks the published figure out of its own provenance
  while looking exactly like the seal working.

So the status text is built by ``pose_levers.held_out_status_text`` - the same
function the gate matches against - and written here, atomically, once.

    python scripts/seal_held_out.py --token heldout58-2026-12-30 \\
        --date 2026-12-30 --commit <sha> [--arm-file <path>]

Refuses if the subset is already sealed, unless ``--force`` is given, because
re-sealing is how a second run would be laundered into looking like the first.

Exit codes: 0 sealed and the gate verified; 3 already sealed; 4 the arm file's
token does not match ``--token``; 5 the arm file is not a held-out arm; 6 the
written status would lock the authorised arm out of its own figure (reverted);
7 the token is malformed or has drifted; **8 the gate check could not be built,
so it would have reported success without checking anything** - no ``pdb_ids``
in the arm file, or a probe id outside the held-out half. Without
``--arm-file`` nothing is verified and that is said on stderr.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--token", required=True,
                        help="The authorisation token the run recorded in its arm file.")
    parser.add_argument("--date", required=True, help="ISO date of the run, e.g. 2026-12-30.")
    parser.add_argument("--commit", required=True, help="The commit the run was made at.")
    parser.add_argument("--arm-file", default=None,
                        help="The arm file, checked to carry this exact token.")
    parser.add_argument("--split", default=None, help="Path to the split file.")
    parser.add_argument("--force", action="store_true",
                        help="Re-seal an already-sealed subset. Almost never right.")
    args = parser.parse_args()

    from docking_pro.validation.pose_levers import (
        BENCHMARK_SETS_DIR,
        atomic_write_text,
        held_out_status_text,
        refuse_held_out,
        validate_held_out_token,
    )

    # Rejected, not repaired: the gate and this script must agree byte for
    # byte, and a token needing repair is one whose copies already diverged.
    try:
        token = validate_held_out_token(args.token)
    except ValueError as exc:
        print(f"Refusing: {exc}", file=sys.stderr)
        return 7

    split_path = Path(args.split) if args.split else (
        BENCHMARK_SETS_DIR / "casf2013_pose_v1_split.json")
    split = json.loads(split_path.read_text(encoding="utf-8"))
    current = str(split.get("held_out_status") or "").strip()

    if current.upper() != "UNMEASURED" and not args.force:
        print(f"Refusing: held_out_status already reads {current!r}. The subset "
              "has had its one authorised run; sealing it again is how a second "
              "run gets laundered into looking like the first.", file=sys.stderr)
        return 3

    # The arm file must carry the token this status is about to name, or the
    # two artefacts disagree and the figure loses its provenance.
    if args.arm_file:
        arm = json.loads(Path(args.arm_file).read_text(encoding="utf-8"))
        got = str(arm.get("held_out_authorisation") or "")
        if got.strip() != token:
            print(f"Refusing: {args.arm_file} carries held_out_authorisation "
                  f"{got!r}, not {token!r}.", file=sys.stderr)
            return 4
        if got != token:
            print(f"Refusing: {args.arm_file} carries {got!r}, which differs "
                  f"from {token!r} only in whitespace. That is the drift this "
                  "script exists to stop, not something to normalise away.",
                  file=sys.stderr)
            return 7
        if arm.get("subset") != "held_out":
            print(f"Refusing: {args.arm_file} is labelled subset "
                  f"{arm.get('subset')!r}, not 'held_out'.", file=sys.stderr)
            return 5

    status = held_out_status_text(token, args.date, args.commit)

    # Not a phrase check against the template this status was built from - that
    # version could only ever pass, because the phrase is a substring of the
    # template by construction (44 token/date/commit combinations, none of them
    # able to fire it). The non-tautological check is the REAL gate, called the
    # way a reader will call it: with the token exactly as the arm payload
    # carries it, against the status as written.
    probe_ids = list(arm.get("pdb_ids") or [])[:1] if args.arm_file else []
    probe_token = str(arm.get("held_out_authorisation")) if args.arm_file else token

    # A PROBE THAT CHECKS NOTHING REPORTS SUCCESS. refuse_held_out([]) returns
    # [] without raising -- an empty id list cannot leak -- so if pdb_ids were
    # missing or empty, both checks below used to be skipped by `if probe_ids:`
    # and this script sealed at rc 0 without even printing its own "verified"
    # line. The seal is the irreversible step: the docking gate shuts on the
    # flip for every token. So an unbuildable probe is now a refusal, not a
    # skip. A probe id that is NOT in the held-out half is equally vacuous --
    # nothing leaks, so the gate accepts whatever token it is handed -- and is
    # refused for the same reason.
    if args.arm_file:
        held = {str(x).upper() for x in split.get("held_out") or []}
        if not probe_ids:
            print("Refusing: the arm file carries no 'pdb_ids', so the gate "
                  "check would run on an empty list, which cannot fail. "
                  "Nothing written.", file=sys.stderr)
            return 8
        if str(probe_ids[0]).upper() not in held:
            print(f"Refusing: probe id {probe_ids[0]!r} is not in the held-out "
                  f"half, so the gate would accept any token for it and the "
                  f"check would prove nothing. Nothing written.", file=sys.stderr)
            return 8
    else:
        print("WARNING: no --arm-file, so NO gate verification ran; the status "
              "is being written unchecked.", file=sys.stderr)

    candidate = {**split, "held_out_status": status}
    if probe_ids:
        try:
            refuse_held_out(probe_ids, candidate, authorisation=probe_token)
        except ValueError as exc:
            print(f"Refusing: with this status the rate gate would REFUSE the "
                  f"authorised arm its own figure. {exc}", file=sys.stderr)
            return 6

    split["held_out_status"] = status
    atomic_write_text(split_path, json.dumps(split, indent=1) + "\n")

    # And again from disk, because what was checked in memory is not what a
    # later reader loads.
    if probe_ids:
        written = json.loads(split_path.read_text(encoding="utf-8"))
        try:
            refuse_held_out(probe_ids, written, authorisation=probe_token)
        except ValueError as exc:
            split["held_out_status"] = current or "UNMEASURED"
            atomic_write_text(split_path, json.dumps(split, indent=1) + "\n")
            print(f"Refusing: the status on disk locks the authorised arm out "
                  f"of its own figure; reverted. {exc}", file=sys.stderr)
            return 6
        print(f"verified: the rate gate accepts the arm against the written status")

    print(f"held_out_status := {status}")
    print(f"wrote {split_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

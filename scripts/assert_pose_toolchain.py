#!/usr/bin/env python3
"""Refuse to benchmark on a toolchain that is not the one being compared with.

This is the hazard ``fail_fast`` cannot see.  ``protein_prep`` catches an
``ImportError`` for pdbfixer/openmm and falls back to OpenBabel protonation,
which rebuilds no missing residues or side chains.  **That run still produces
poses**, and ``run_arm``'s ``fail_fast`` only trips when the first complex
produces *none* - so a benchmark launched in the wrong shell measures a
different pipeline while its recorded settings still read
``prep_rebuild_missing_loops: true``.  On a one-shot run there is no second
chance to notice.

The expected values are not a guess: they are what the ``repeat`` and ``seed7``
arms recorded in ``docs/validation/2026-12-30-selection-levers/``, so passing
this asserts "the same toolchain and the same RMSD metric as the arms this run
will be compared with".  (``baseline`` recorded ``prep_path_versions: null`` -
it predates the field - and all three agree on the metric sha.)

    python scripts/assert_pose_toolchain.py

Exit 0 if it matches, 9 if it does not, and it prints both sides either way.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

EXPECTED_PREP_PATHS = {
    "pdbfixer": "1.12.0",
    "openmm": "8.6.1",
    "prepare_receptor": "/usr/local/bin/prepare_receptor",
}
EXPECTED_METRIC_SHA = "57aaeae3016f"


def main() -> int:
    from docking_pro.validation.pose_levers import (
        prep_path_versions,
        rmsd_metric_identity,
    )

    got_paths = prep_path_versions()
    identity = rmsd_metric_identity()
    got_sha = identity.get("source_sha256_12")

    print("prep_path_versions expected:", json.dumps(EXPECTED_PREP_PATHS, sort_keys=True))
    print("prep_path_versions actual  :", json.dumps(got_paths, sort_keys=True))
    print("rmsd metric expected:", EXPECTED_METRIC_SHA)
    print("rmsd metric actual  :", got_sha)
    print("rmsd metric function:", identity.get("function"))

    # Count the comparisons and print the count beside the mismatches. A check
    # that compares nothing prints "0 mismatches" and reads as a pass -- the
    # oversight review's own arm comparison did exactly that, reading a key
    # that did not exist and reporting MISMATCHES: 0 over mutated inputs. A
    # zero here is only meaningful next to a non-zero there.
    comparisons = len(EXPECTED_PREP_PATHS) + 1
    problems = []
    if got_paths != EXPECTED_PREP_PATHS:
        for key, want in EXPECTED_PREP_PATHS.items():
            have = got_paths.get(key)
            if have != want:
                problems.append(f"{key}: expected {want!r}, got {have!r}")
        for key in got_paths:
            if key not in EXPECTED_PREP_PATHS:
                problems.append(f"{key}: unexpected key, got {got_paths[key]!r}")
    if got_sha != EXPECTED_METRIC_SHA:
        problems.append(
            f"rmsd metric sha: expected {EXPECTED_METRIC_SHA!r}, got {got_sha!r}"
        )

    print()
    print(f"comparisons made: {comparisons}; mismatches: {len(problems)}")

    if problems:
        print()
        print("TOOLCHAIN ASSERT FAILED:")
        for p in problems:
            print(f"  - {p}")
        print()
        print("A pdbfixer/openmm that is 'not importable' means OpenBabel "
              "protonation and no rebuilt residues. That run would still "
              "produce poses, which is why this is checked rather than left "
              "to fail_fast.")
        return 9

    print("TOOLCHAIN ASSERT OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

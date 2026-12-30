#!/usr/bin/env python
"""Re-derive every structural claim `casf2013_pose_v1_split.json` makes.

The held-out figure's 95 % interval is a per-complex binomial, and that is
defensible only because the 58 held-out complexes are 58 independent protein
systems, one each. This script re-derives that property, and the split's five
other stated counts, from the two committed data files — not from the prose
that asserts them.

Run against committed blobs, never a working tree:

    git show origin/main:src/docking_pro/validation/benchmark_sets/casf2013_pose_v1.json > /tmp/set.json
    git show origin/main:src/docking_pro/validation/benchmark_sets/casf2013_pose_v1_split.json > /tmp/split.json
    python -I verify_split_claims.py /tmp/set.json /tmp/split.json

Each check prints its own negative control — the value a broken instrument
would return — because a check that cannot fail prints a false green. Exit 1
if any check fails.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

FAILURES: list[str] = []


def check(label: str, got, want, *, control: str = "") -> None:
    ok = got == want
    if not ok:
        FAILURES.append(label)
    line = f"  {'ok  ' if ok else 'FAIL'} {label}: {got!r}"
    if not ok:
        line += f"  (expected {want!r})"
    print(line)
    if control:
        print(f"         control: {control}")


def median(values):
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("set_file")
    ap.add_argument("split_file")
    a = ap.parse_args()

    st = json.loads(Path(a.set_file).read_text(encoding="utf-8"))
    sp = json.loads(Path(a.split_file).read_text(encoding="utf-8"))

    # A floor before any per-claim check runs. Without it an empty or
    # wrong-shaped file reported some checks "ok" vacuously - "no held-out
    # system carries two complexes: {}" is true of a set with no complexes in
    # it - and then died on a KeyError partway through, leaving a half-written
    # verdict on screen. Every key the checks below read is required here, by
    # name, so a schema mismatch says so instead of being discovered one claim
    # at a time.
    required_set = ["complexes"]
    required_split = ["held_out", "tuning", "held_out_systems",
                      "tuning_systems", "stratification_check"]
    missing = ([f"{a.set_file}:{k}" for k in required_set if not st.get(k)]
               + [f"{a.split_file}:{k}" for k in required_split if not sp.get(k)])
    if missing:
        raise SystemExit(
            "Refusing before any check runs - missing or empty: "
            + ", ".join(missing)
            + ". An empty collection makes several of the checks below true "
              "vacuously, so a partial pass here would be worse than no run."
        )

    by = {c["pdb_id"].upper(): c for c in st["complexes"]}
    held = [p.upper() for p in sp["held_out"]]
    tune = [p.upper() for p in sp["tuning"]]

    print(f"set file  : {a.set_file}  ({len(by)} complexes)")
    print(f"split file: {a.split_file}  (frozen {sp.get('frozen_at')})")
    print(f"held_out_status as committed: {sp.get('held_out_status')!r}")

    print("\n--- membership ---")
    check("held_out size", len(held), 58)
    check("held_out ids unique", len(set(held)), 58)
    check("tuning size", len(tune), 36)
    check(
        "every split id is in the set file",
        sorted(set(held) | set(tune)),
        sorted(by),
        control="a typo'd id would make these lists differ, not merely shorten one",
    )
    check("halves disjoint", sorted(set(held) & set(tune)), [])

    print("\n--- the property the binomial interval rests on ---")
    held_systems = [by[p]["protein_system"] for p in held]
    check(
        "distinct protein systems among the 58",
        len(set(held_systems)),
        58,
        control="any system appearing twice would read < 58 here",
    )
    repeats = {
        s: [p for p in held if by[p]["protein_system"] == s]
        for s in set(held_systems)
        if held_systems.count(s) > 1
    }
    check("no held-out system carries two complexes", repeats, {})
    tune_systems = set(by[p]["protein_system"] for p in tune)
    check("tuning protein systems", len(tune_systems), 13)
    check("no system in both halves", sorted(tune_systems & set(held_systems)), [])
    check(
        "split's own held_out_systems list agrees",
        sorted(sp["held_out_systems"]),
        sorted(set(held_systems)),
    )
    check(
        "split's own tuning_systems list agrees",
        sorted(sp["tuning_systems"]),
        sorted(tune_systems),
    )

    print("\n--- where the 58 systems are ASSERTED rather than derived ---")
    # The grouping rule is "connected components over shared UniProt
    # accessions". An entry with no accession cannot be joined to anything by
    # that rule, so it is given a synthetic per-entry system id and counted as
    # independent by construction. That is not the same evidence as the other
    # systems have, and it is worth naming rather than averaging away.
    synthetic = [
        (p, by[p]["protein_system"], by[p]["protein"])
        for p in held
        if str(by[p]["protein_system"]).startswith("noUniProt")
    ]
    print(f"  synthetic (no-accession) systems in held_out: {len(synthetic)}")
    for pdb_id, system, protein in synthetic:
        print(f"    {pdb_id}  {system}  {protein}")
    print(
        "  derived from a shared accession: "
        f"{58 - len(synthetic)} of 58; asserted by a missing accession: {len(synthetic)}"
    )

    print("\n--- published 19 ---")
    p19 = [p for p, c in by.items() if c.get("in_published_19")]
    check("entries flagged in_published_19", len(p19), 19)
    check(
        "none of the 19 is held out",
        sorted(set(p19) & set(held)),
        [],
        control="the split's stated rule puts all 19 in tuning; a leak would list ids here",
    )

    print("\n--- stratification_check, recomputed ---")
    recomputed = {
        "tuning_metal_coordinated": sum(1 for p in tune if by[p]["metal_coordinated"]),
        "held_out_metal_coordinated": sum(1 for p in held if by[p]["metal_coordinated"]),
        "tuning_median_heavy_atoms": median(by[p]["ligand_heavy_atoms"] for p in tune),
        "held_out_median_heavy_atoms": median(by[p]["ligand_heavy_atoms"] for p in held),
        "tuning_median_resolution": median(by[p]["resolution_angstrom"] for p in tune),
        "held_out_median_resolution": median(by[p]["resolution_angstrom"] for p in held),
    }
    for key, stated in sp["stratification_check"].items():
        check(f"stratification {key}", recomputed[key], stated)

    print(f"\nFAILURES: {len(FAILURES)}{'  ' + repr(FAILURES) if FAILURES else ''}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())

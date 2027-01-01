#!/usr/bin/env python
"""Compare two lever arms as PAIRED data, which is what they are.

Two arms over the same complexes are not two independent samples, so the
difference between their rates is not two binomial intervals side by side: what
carries the uncertainty is the *discordant pairs* — the complexes whose verdict
changed. Reporting "N complexes flipped" without their direction invites the
reading "noise around the 2.0 A threshold", which a one-directional 5-0 split
is not.

Prints, per policy: pass->fail and fail->pass with the ids, the concordant
count, the exact McNemar p, and how many RMSDs moved at all — the last because
a verdict count hides a set that moved everywhere without crossing 2.0 A.

    python -I paired_arm_comparison.py baseline_arm.json seed7_arm.json

Imports nothing from docking_pro. A run of two arms known to be identical is
the control that the instrument can report "no difference": pass
baseline_arm.json and repeat_arm.json, which must come back 0 discordant and 0
RMSDs moved on every policy.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

SUCCESS_RMSD = 2.0


def chosen_rmsd(run: dict, policy: str) -> float | None:
    poses = run.get("poses") or []
    if not poses:
        return None
    if policy == "vina_top":
        return poses[0].get("rmsd_angstrom")
    if policy == "oracle":
        vals = [p["rmsd_angstrom"] for p in poses if p.get("rmsd_angstrom") is not None]
        return min(vals) if vals else None
    raise ValueError(f"policy {policy!r} not supported here; use score_arm_policies.py")


def verdicts(path: Path, policy: str) -> dict[str, tuple[bool, float]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, tuple[bool, float]] = {}
    for run in payload["runs"]:
        if run["status"] == "no_native_ligand":
            continue
        value = chosen_rmsd(run, policy)
        if value is None:
            continue
        out[run["pdb_id"]] = (float(value) < SUCCESS_RMSD, float(value))
    return out


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar on the discordant pairs only."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = 2.0 * math.fsum(math.comb(n, i) * 0.5**n for i in range(k + 1))
    return min(p, 1.0)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("arm_a")
    ap.add_argument("arm_b")
    ap.add_argument("--policies", default="vina_top,oracle")
    a = ap.parse_args()

    pa, pb = Path(a.arm_a), Path(a.arm_b)
    name_a = json.loads(pa.read_text(encoding="utf-8"))["arm"]
    name_b = json.loads(pb.read_text(encoding="utf-8"))["arm"]

    for policy in [p.strip() for p in a.policies.split(",") if p.strip()]:
        A, B = verdicts(pa, policy), verdicts(pb, policy)
        common = sorted(set(A) & set(B))
        pass_fail = [k for k in common if A[k][0] and not B[k][0]]
        fail_pass = [k for k in common if not A[k][0] and B[k][0]]
        moved = [k for k in common if abs(A[k][1] - B[k][1]) > 0.05]
        n_a = sum(1 for k in common if A[k][0])
        n_b = sum(1 for k in common if B[k][0])
        print(f"--- {policy}: {name_a} vs {name_b} ---")
        print(f"  paired complexes   : {len(common)}")
        if not common:
            raise SystemExit(
                f"{policy}: the two arms share no complex, so there is no paired "
                f"comparison to make. Refusing rather than reporting 0 discordant "
                f"pairs, which is what no data and perfect agreement look like alike."
            )
        print(f"  {name_a} -> {name_b}    : {n_a}/{len(common)} -> {n_b}/{len(common)}"
              f"  ({100*n_a/len(common):.1f} % -> {100*n_b/len(common):.1f} %)")
        print(f"  pass -> fail       : {len(pass_fail)} {pass_fail}")
        print(f"  fail -> pass       : {len(fail_pass)} {fail_pass}")
        print(f"  concordant         : {len(common) - len(pass_fail) - len(fail_pass)}")
        print(f"  exact McNemar p    : {mcnemar_exact(len(pass_fail), len(fail_pass)):.4f}"
              f"   (floor for {len(pass_fail)+len(fail_pass)} discordant pairs: "
              f"{mcnemar_exact(len(pass_fail)+len(fail_pass), 0):.4f})")
        print(f"  RMSD moved > 0.05 A: {len(moved)} of {len(common)}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

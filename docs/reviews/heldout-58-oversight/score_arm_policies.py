#!/usr/bin/env python
"""Re-derive a pose-lever arm's six policy rates from its per-pose rows.

Second implementation of `pose_levers.select_pose` / `score_policy`, written
from their docstrings, importing nothing from `docking_pro`. The point is to
check a published rate against *different code reading the same rows*, not
against the same code run twice: two readings of one artefact by one
implementation are one measurement.

    python -I score_arm_policies.py baseline_arm.json [more_arm.json ...]
    python -I score_arm_policies.py --expect-summary summary.json baseline_arm.json ...

With --expect-summary, every rate is compared against the committed summary and
the script exits 1 on any disagreement, so it can fail as well as pass.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path

SUCCESS_RMSD = 2.0
POLICIES = ("vina_top", "vinardo_top", "consensus", "valid_vina_top", "valid_consensus", "oracle")


def _binom_cdf(k: int, n: int, p: float) -> float:
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    return math.fsum(math.comb(n, i) * p**i * (1.0 - p) ** (n - i) for i in range(k + 1))


def clopper_pearson(passed: int, total: int, alpha: float = 0.05) -> list[float]:
    if total <= 0:
        return [0.0, 0.0]

    def bisect(f) -> float:
        lo, hi = 1e-15, 1.0 - 1e-15
        for _ in range(300):
            mid = 0.5 * (lo + hi)
            if f(lo) * f(mid) <= 0:
                hi = mid
            else:
                lo = mid
        return 0.5 * (lo + hi)

    lower = 0.0
    if passed > 0:
        lower = bisect(lambda p: (1.0 - _binom_cdf(passed - 1, total, p)) - alpha / 2.0)
    upper = 1.0
    if passed < total:
        upper = bisect(lambda p: _binom_cdf(passed, total, p) - alpha / 2.0)
    return [round(100 * lower, 1), round(100 * upper, 1)]


def ranks(values: list[float | None]) -> list[int | None]:
    """Ordinal ranks, smallest value = rank 1; None keeps None."""
    order = sorted(
        (i for i, v in enumerate(values) if v is not None), key=lambda i: values[i]
    )
    out: list[int | None] = [None] * len(values)
    for position, i in enumerate(order, start=1):
        out[i] = position
    return out


def invalid(pose: dict) -> bool:
    return (pose.get("validity") or {}).get("valid") is False


def select(run: dict, policy: str) -> int | None:
    poses = run.get("poses") or []
    if not poses:
        return None
    if policy == "vina_top":
        return 0
    if policy == "oracle":
        scored = [(i, p["rmsd_angstrom"]) for i, p in enumerate(poses) if p.get("rmsd_angstrom") is not None]
        return min(scored, key=lambda ip: ip[1])[0] if scored else None
    if policy == "vinardo_top":
        scored = [(i, (p.get("rescores") or {}).get("vinardo")) for i, p in enumerate(poses)]
        scored = [(i, v) for i, v in scored if v is not None]
        return min(scored, key=lambda ip: ip[1])[0] if scored else None
    if policy == "valid_vina_top":
        for i, pose in enumerate(poses):
            if not invalid(pose):
                return i
        return 0
    if policy in ("consensus", "valid_consensus"):
        candidates = list(range(len(poses)))
        if policy == "valid_consensus":
            candidates = [i for i in candidates if not invalid(poses[i])] or candidates
        vina = [poses[i].get("vina_affinity") for i in candidates]
        vinardo = [(poses[i].get("rescores") or {}).get("vinardo") for i in candidates]
        if all(v is None for v in vinardo):
            return candidates[0] if candidates else None
        vr, dr = ranks(vina), ranks(vinardo)
        best_index = best_key = None
        for slot, pose_index in enumerate(candidates):
            parts = [r for r in (vr[slot], dr[slot]) if r is not None]
            if not parts:
                continue
            key = (statistics.fmean(parts), pose_index)
            if best_key is None or key < best_key:
                best_key, best_index = key, pose_index
        return best_index
    raise ValueError(policy)


def score(payload: dict, policy: str) -> dict:
    rmsds: list[float] = []
    unevaluated: list[str] = []
    no_ligand: list[str] = []
    for run in payload["runs"]:
        if run["status"] == "no_native_ligand":
            no_ligand.append(run["pdb_id"])
            continue
        index = select(run, policy)
        poses = run.get("poses") or []
        chosen = poses[index] if index is not None and 0 <= index < len(poses) else None
        value = chosen.get("rmsd_angstrom") if chosen else None
        if value is None:
            unevaluated.append(run["pdb_id"])
            continue
        rmsds.append(float(value))
    n_pass = sum(1 for v in rmsds if v < SUCCESS_RMSD)
    n_eval = len(rmsds)
    n_set = len(payload.get("pdb_ids") or payload["runs"])
    return {
        "n_in_set": n_set,
        "n_evaluated": n_eval,
        "n_pass": n_pass,
        "rate_over_evaluated_pct": round(100 * n_pass / n_eval, 1) if n_eval else None,
        "rate_over_set_pct": round(100 * n_pass / n_set, 1) if n_set else None,
        "ci95_cp_over_evaluated": clopper_pearson(n_pass, n_eval),
        "ci95_cp_over_set": clopper_pearson(n_pass, n_set),
        "median_rmsd": round(statistics.median(rmsds), 2) if rmsds else None,
        "unevaluated": sorted(unevaluated),
        "no_ligand": sorted(no_ligand),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("arms", nargs="+")
    ap.add_argument("--expect-summary", help="committed summary.json to check against")
    a = ap.parse_args()

    expected = {}
    if a.expect_summary:
        _doc = json.loads(Path(a.expect_summary).read_text(encoding="utf-8"))
        # Two committed shapes: the lever sweep writes a list of arm entries,
        # the held-out run writes one object. Accept both rather than index a
        # dict by integer and get a KeyError that reads like missing data.
        for entry in (_doc if isinstance(_doc, list) else [_doc]):
            # The key is "policies". An earlier version of this script guessed
            # "results", found nothing, compared nothing, and printed
            # "MISMATCHES: 0" — a check that could only pass, on a guessed key
            # name. Hence the hard failure below rather than a quiet default:
            # a comparison tool that finds no comparands must say so, not
            # report agreement.
            block = entry.get("policies")
            if not isinstance(block, dict) or not block:
                raise SystemExit(
                    f"--expect-summary: arm {entry.get('arm')!r} has no usable "
                    f"'policies' block (keys present: {sorted(entry)}). Refusing "
                    "to report agreement from an empty comparison."
                )
            expected[entry["arm"]] = block

    mismatches = []
    compared = 0
    for path in a.arms:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        arm = payload["arm"]
        print(f"\n=== {arm}  (set {payload['set']}, subset {payload.get('subset')}, "
              f"n_done {payload.get('n_done')}, complete {payload.get('complete')}) ===")
        print(f"    seed {payload['settings']['docking_params']['random_seed']}, "
              f"n_cpu {payload['settings']['docking_params']['n_cpu']}, "
              f"effective_n_cpu {(payload.get('effective_n_cpu') or {}).get('effective', 'NOT RECORDED')}")
        print(f"    rmsd_metric {(payload.get('rmsd_metric') or {}).get('rdkit_rmsd_calls', 'NOT RECORDED')}")
        for policy in POLICIES:
            got = score(payload, policy)
            line = (f"    {policy:16} {got['n_pass']:>2}/{got['n_evaluated']:<2} "
                    f"= {got['rate_over_evaluated_pct']:>5}%  CI {got['ci95_cp_over_evaluated']}")
            if a.expect_summary and (arm not in expected or policy not in expected[arm]):
                mismatches.append(f"{arm}/{policy}:NOT-IN-SUMMARY")
                line += "  [NOT IN SUMMARY - nothing to compare against]"
            elif arm in expected and policy in expected[arm]:
                compared += 1
                want = expected[arm][policy]
                same = (
                    got["n_pass"] == want.get("n_pass")
                    and got["n_evaluated"] == want.get("n_evaluated")
                    and got["rate_over_evaluated_pct"] == want.get("success_rate_pct")
                    and got["ci95_cp_over_evaluated"] == want.get("success_rate_ci95_clopper_pearson_pct")
                )
                line += "  [reproduces]" if same else (
                    f"  [MISMATCH: committed {want.get('n_pass')}/{want.get('n_evaluated')} "
                    f"= {want.get('success_rate_pct')}% CI {want.get('success_rate_ci95_clopper_pearson_pct')}]"
                )
                if not same:
                    mismatches.append(f"{arm}/{policy}")
            print(line)

    if a.expect_summary:
        print(f"\nCOMPARISONS MADE: {compared}")
        print(f"MISMATCHES: {len(mismatches)}{'  ' + repr(mismatches) if mismatches else ''}")
        if compared == 0:
            print("REFUSING to report agreement: no comparison was made.")
            return 1
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())

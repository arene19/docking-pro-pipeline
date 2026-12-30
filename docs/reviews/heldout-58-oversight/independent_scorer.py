#!/usr/bin/env python
"""Independent scorer and interval for a redocking benchmark results.json.

Written for the held-out-58 oversight review. Deliberately does NOT import
anything from docking_pro: the point is a second implementation, so a figure
that reproduces here reproduces against different code.

Rates are reported over BOTH denominators, because which one a published
sentence means is the thing most easily lost:
  evaluated  = complexes that produced an RMSD   (the repo's success_rate_pct)
  attempted  = every complex the set asked for   (what "on the held-out 58" says)
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

SUCCESS_RMSD = 2.0


# --- interval, from scratch -------------------------------------------------

def _binom_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k), X ~ Bin(n, p)."""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    return math.fsum(
        math.comb(n, i) * p**i * (1.0 - p) ** (n - i) for i in range(k + 1)
    )


def clopper_pearson(passed: int, total: int, alpha: float = 0.05) -> tuple[float, float]:
    """Exact 95% Clopper-Pearson interval, in percent.

    Solved by bisection on the binomial CDF. Independent of the repo's
    implementation (which also bisects) only in the sense that it is written
    here from the definition; cross-checked against scipy.stats.beta.ppf in
    --selftest when scipy is importable, which is the stronger check.
    """
    if total <= 0:
        return (0.0, 0.0)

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
    return (round(100 * lower, 1), round(100 * upper, 1))


def wilson(passed: int, total: int, z: float = 1.959963985) -> tuple[float, float]:
    if total == 0:
        return (0.0, 0.0)
    ph = passed / total
    den = 1 + z * z / total
    centre = (ph + z * z / (2 * total)) / den
    half = z * math.sqrt(ph * (1 - ph) / total + z * z / (4 * total * total)) / den
    return (round(100 * max(0.0, centre - half), 1), round(100 * min(1.0, centre + half), 1))


# --- scoring ----------------------------------------------------------------

def score(path: Path, restrict: set[str] | None = None) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = payload.get("outcomes") or []
    if not rows:
        # Fed a payload with no "outcomes", this used to print three nulls and
        # exit 0 - a vacuous pass on the instrument Part 2d depends on. It is
        # not a hypothetical: a `pose_levers` arm file keys its rows "runs",
        # not "outcomes", so pointing this at the CORRECT held-out arm file
        # produced a clean-looking empty report. Refuse, and name both sides.
        raise SystemExit(
            f"{path}: no 'outcomes' rows to score. Top-level keys present: "
            f"{sorted(payload)}. If this is a pose_levers arm payload (rows "
            f"under 'runs'), score it with score_arm_policies.py; this script "
            f"reads benchmark_redocking output. Refusing to report a rate "
            f"computed over nothing."
        )
    out: dict = {}
    engines = sorted({str(r.get("engine")) for r in rows if r.get("engine")})
    for engine in engines:
        items = [r for r in rows if r.get("engine") == engine]
        if restrict is not None:
            items = [r for r in items if str(r.get("pdb_id", "")).upper() in restrict]
        rmsds = {
            str(r["pdb_id"]).upper(): float(r["rmsd_angstrom"])
            for r in items
            if r.get("rmsd_angstrom") is not None
        }
        # success recomputed from the RMSD, never read from the row's own flag
        passed = sorted(k for k, v in rmsds.items() if v < SUCCESS_RMSD)
        n_att, n_ev, n_pass = len(items), len(rmsds), len(passed)
        by_status: dict[str, list[str]] = {}
        for r in items:
            by_status.setdefault(str(r.get("status")), []).append(str(r.get("pdb_id")).upper())
        vals = sorted(rmsds.values())
        out[engine] = {
            "n_attempted": n_att,
            "n_evaluated": n_ev,
            "n_pass": n_pass,
            "statuses": {k: sorted(v) for k, v in sorted(by_status.items())},
            "rate_over_evaluated_pct": round(100 * n_pass / n_ev, 1) if n_ev else None,
            "rate_over_attempted_pct": round(100 * n_pass / n_att, 1) if n_att else None,
            "ci95_cp_over_evaluated": clopper_pearson(n_pass, n_ev),
            "ci95_cp_over_attempted": clopper_pearson(n_pass, n_att),
            "ci95_wilson_over_evaluated": wilson(n_pass, n_ev),
            "median_rmsd": round(statistics.median(vals), 2) if vals else None,
            "mean_rmsd": round(statistics.fmean(vals), 2) if vals else None,
            "best_rmsd": round(vals[0], 2) if vals else None,
            "worst_rmsd": round(vals[-1], 2) if vals else None,
            "passed": passed,
            "missed": sorted(k for k, v in rmsds.items() if v >= SUCCESS_RMSD),
            "unevaluated": sorted(
                str(r.get("pdb_id")).upper() for r in items if r.get("rmsd_angstrom") is None
            ),
            # provenance fields that a one-shot run cannot recover later
            "prep_tools": _tally(items, "receptor_prep_tool"),
            "protonation": _tally(items, "protonation_engine"),
            "chemistry_source": _tally(items, "ligand_chemistry_source"),
            "missing_source_sha": sorted(
                str(r.get("pdb_id")).upper() for r in items if not r.get("source_pdb_sha256")
            ),
        }
    out["_settings"] = payload.get("settings")
    out["_environment"] = payload.get("environment")
    out["_stated_summary"] = payload.get("summary")
    return out


def _tally(items, key) -> dict[str, int]:
    t: dict[str, int] = {}
    for r in items:
        t[str(r.get(key) or "")] = t.get(str(r.get(key) or ""), 0) + 1
    return dict(sorted(t.items()))


# --- self-test: show the instrument can go either way -----------------------

def selftest() -> int:
    fails = []

    def check(label, got, want):
        ok = got == want
        print(f"  {'ok  ' if ok else 'FAIL'} {label}: got {got}, want {want}")
        if not ok:
            fails.append(label)

    print("Clopper-Pearson against values this repo publishes:")
    # CLAUDE.md: "exact is 54.4-93.9 %" for 15/19
    check("CP 15/19", clopper_pearson(15, 19), (54.4, 93.9))
    # POSE_ACCURACY_LEVERS.md 4.1: 29/35 -> 66.4-93.4
    check("CP 29/35", clopper_pearson(29, 35), (66.4, 93.4))
    # 4.1 oracle: 33/35 -> 80.8-99.3
    check("CP 33/35", clopper_pearson(33, 35), (80.8, 99.3))
    print("Wilson, to show the two estimators differ as documented:")
    # CLAUDE.md / pose_levers docstring: Wilson 15/19 is 56.7-91.5
    check("Wilson 15/19", wilson(15, 19), (56.7, 91.5))

    print("Degenerate ends (an interval that cannot reach 0 or 100 is broken):")
    check("CP 0/58 lower", clopper_pearson(0, 58)[0], 0.0)
    check("CP 58/58 upper", clopper_pearson(58, 58)[1], 100.0)

    print("Negative control - a wrong answer must NOT be returned:")
    bad = clopper_pearson(15, 19) == (56.7, 91.5)
    print(f"  {'FAIL' if bad else 'ok  '} CP 15/19 does not equal Wilson's 56.7-91.5")
    if bad:
        fails.append("CP/Wilson conflated")

    try:
        from scipy.stats import beta  # type: ignore

        lo = round(100 * beta.ppf(0.025, 15, 19 - 15 + 1), 1)
        hi = round(100 * beta.ppf(0.975, 15 + 1, 19 - 15), 1)
        check("CP 15/19 vs scipy beta.ppf", clopper_pearson(15, 19), (lo, hi))
    except Exception as exc:  # noqa: BLE001
        print(f"  skip scipy cross-check ({exc.__class__.__name__}): not importable here")

    print("FAILURES:", len(fails), fails if fails else "")
    return 1 if fails else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("results", nargs="?", help="path to results.json")
    ap.add_argument("--split", help="path to casf2013_pose_v1_split.json")
    ap.add_argument("--subset", choices=["held_out", "tuning"], help="restrict to this subset")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.results:
        ap.error("results.json required unless --selftest")
    restrict = None
    if a.subset:
        if not a.split:
            ap.error("--subset needs --split")
        split = json.loads(Path(a.split).read_text(encoding="utf-8"))
        restrict = {str(p).upper() for p in split[a.subset]}
        print(f"# restricted to {a.subset}: {len(restrict)} ids from {a.split}")
    print(json.dumps(score(Path(a.results), restrict), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

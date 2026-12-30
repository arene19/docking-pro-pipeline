#!/usr/bin/env python
"""Re-derive the seed effect published in SEED_SENSITIVITY from the committed arms.

    python -I docs/reviews/publication-framing/rederive_seed_effect.py

Reads only files tracked in this repository, so it answers the same way for
anyone. The figures were first reported in PR #301
(docs/reviews/HELD-OUT-58-OVERSIGHT-2026-12-30.md); this re-derives them rather
than relaying them, which is why the constant could be published.

The control that the pass rule is the right one is that reconstructing it
reproduces summary.json's own n_pass for all three arms. The control that the
paired comparison can report *no* difference is the baseline/repeat pair, which
ran at the same seed.
"""
from __future__ import annotations

import json
from math import comb
from pathlib import Path

ARMS = Path(__file__).resolve().parents[3] / "docs" / "validation" / "2026-12-30-selection-levers"


def rmsds(arm: str) -> dict[str, float]:
    payload = json.loads((ARMS / f"{arm}_arm.json").read_text(encoding="utf-8"))
    return {
        run["pdb_id"]: run["top_rmsd_angstrom"]
        for run in payload["runs"]
        if run.get("top_rmsd_angstrom") is not None
    }


def mcnemar(a: dict[str, bool], b: dict[str, bool]) -> tuple[list[str], list[str], float]:
    shared = sorted(set(a) & set(b))
    p2f = [k for k in shared if a[k] and not b[k]]
    f2p = [k for k in shared if b[k] and not a[k]]
    n, k = len(p2f) + len(f2p), min(len(p2f), len(f2p))
    p = min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2**n) if n else 1.0
    return p2f, f2p, p


def main() -> None:
    summary = {row["arm"]: row for row in json.loads((ARMS / "summary.json").read_text("utf-8"))}
    r = {arm: rmsds(arm) for arm in ("baseline", "repeat", "seed7")}
    passes = {arm: {k: v < 2.0 for k, v in m.items()} for arm, m in r.items()}

    print("control - the pass rule (< 2.0 A) must reproduce summary.json's stored counts:")
    for arm in ("baseline", "repeat", "seed7"):
        stored = summary[arm]["policies"]["vina_top"]
        got = (sum(passes[arm].values()), len(passes[arm]))
        print(f"  {arm:<9} reconstructed {got[0]}/{got[1]}   stored "
              f"{stored['n_pass']}/{stored['n_evaluated']}   "
              f"{'OK' if got == (stored['n_pass'], stored['n_evaluated']) else 'MISMATCH'}")

    for label, a, b in (("baseline vs seed7 (seed 42 -> 7)", "baseline", "seed7"),
                        ("baseline vs repeat (same seed, CONTROL)", "baseline", "repeat")):
        p2f, f2p, p = mcnemar(passes[a], passes[b])
        shared = sorted(set(r[a]) & set(r[b]))
        moved = sum(1 for k in shared if abs(r[a][k] - r[b][k]) > 0.05)
        print(f"\n{label}")
        print(f"  paired complexes : {len(shared)}")
        print(f"  pass -> fail     : {len(p2f)} {sorted(p2f)}")
        print(f"  fail -> pass     : {len(f2p)} {sorted(f2p)}")
        print(f"  exact McNemar p  : {p:.4f}")
        print(f"  RMSD moved>0.05 A: {moved} of {len(shared)}")

    for pol in ("vina_top", "oracle"):
        base = summary["baseline"]["policies"][pol]["success_rate_pct"]
        alt = summary["seed7"]["policies"][pol]["success_rate_pct"]
        print(f"\n{pol:<9} {base} % -> {alt} %   moved {round(base - alt, 1)} points")


if __name__ == "__main__":
    main()

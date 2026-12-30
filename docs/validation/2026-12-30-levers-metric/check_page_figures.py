"""Assert that section 4.6's printed figures are the ones in scored_tuning36.json.

A document and the JSON behind it drift the moment either is edited by hand, and
a drifted number looks exactly like a measured one.  Run from the repository
root; exits non-zero on any mismatch.

The last line is a control: a figure one point away from the measured top-1 rate
must NOT be found in the section.  If it is, the matcher is matching anything and
the OK lines above it mean nothing.
"""
from __future__ import annotations

import io
import json
import re
import sys

PAGE = "docs/decisions/POSE_ACCURACY_LEVERS.md"
DATA = "docs/validation/2026-12-30-levers-metric/scored_tuning36.json"


def main() -> int:
    page = io.open(PAGE, encoding="utf-8").read()
    section = page[page.index("### 4.6 Re-measured"):page.index("### 4.7 What this arm")]
    flat = re.sub(r"\s+", " ", section)
    sc = json.load(open(DATA, encoding="utf-8"))

    checks = []
    for key in ("B", "D"):
        g = sc["columns"][key]
        for policy in ("vina_top", "oracle"):
            r = g[policy]
            checks.append((f"{key} {policy} rate",
                           f"{r['success_rate_pct']} % ({r['passed']}/{r['evaluated']})"))
    d = sc["columns"]["D"]
    for policy in ("vina_top", "oracle"):
        lo, hi = d[policy]["ci95_clopper_pearson_pct"]
        checks.append((f"D {policy} CI", f"{lo} - {hi} %"))
        checks.append((f"D {policy} median", f"{d[policy]['median']} A"))
    for col, field in (("D", "classification_under_D"), ("B", "classification_under_B")):
        for group in ("selection_miss", "search_failure"):
            checks.append((f"{col} {group}", ", ".join(sc[field][group])))

    bad = 0
    for name, expected in checks:
        present = expected in flat
        if not present and "," in expected:
            present = all(part.strip() in flat for part in expected.split(","))
        print(f"{'OK  ' if present else 'MISS'} {name}: {expected}")
        bad += 0 if present else 1

    r = d["vina_top"]
    wrong = f"{r['success_rate_pct'] + 1.0} % ({r['passed']}/{r['evaluated']})"
    if wrong in flat:
        print(f"CONTROL FAILED: a deliberately wrong figure ({wrong}) was 'found'")
        bad += 1
    else:
        print(f"control OK: the wrong figure {wrong} is absent, so the matcher discriminates")

    print(f"mismatches: {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())

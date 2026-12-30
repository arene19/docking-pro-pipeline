"""Assert that section 4.6's printed figures are the ones in scored_tuning36.json.

A document and the JSON behind it drift the moment either is edited by hand, and
a drifted number looks exactly like a measured one.  Run from the repository
root; exits non-zero on any mismatch.

Two controls run at the end, because the two kinds of check fail differently:
a figure one point away from the measured top-1 rate must NOT be found, and a
partition with one complex moved between the groups MUST be rejected.  The
second exists because an earlier version of this script tested each id
*anywhere* in the section; every id appears in the per-complex table, so any
partition satisfied that, and swapping two complexes between selection_miss and
search_failure passed with zero mismatches while the rate control still printed
that the matcher discriminates.
"""
from __future__ import annotations

import io
import json
import re
import sys

PAGE = "docs/decisions/POSE_ACCURACY_LEVERS.md"
DATA = "docs/validation/2026-12-30-levers-metric/scored_tuning36.json"


def parse_table_classes(flat: str) -> dict:
    """Group the per-complex table's PDB ids by the class cell of their own row."""
    groups = {"selection_miss": set(), "search_failure": set()}
    for m in re.finditer(r"\| `([0-9A-Z]{4})` \|([^|]*\|){8}\s*([a-z ]+?)\s*\|", flat):
        cls = m.group(3).strip().replace(" ", "_")
        if cls in groups:
            groups[cls].add(m.group(1))
    return groups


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
    # The B lists are short enough to be written as one comma-joined run, so the
    # exact string is required.  No text normalisation is applied: an earlier
    # version normalised the serial "and" on the theory that it was what stopped
    # D's eight from matching, and that was wrong -- raw and normalised give
    # identical results on all four lists.  D's eight never match as a string
    # because 4.6 never writes them as one list; it gives three carried over from
    # 4.2 and five that are new, which is the better exposition and is why the
    # partition is parsed from the table instead.
    for group in ("selection_miss", "search_failure"):
        ids = sc["classification_under_B"][group]
        assert ids, f"classification_under_B/{group} is empty; an empty string matches anything"
        checks.append((f"B {group}", ", ".join(ids)))

    bad = 0
    for name, expected in checks:
        present = expected in flat
        print(f"{'OK  ' if present else 'MISS'} {name}: {expected}")
        bad += 0 if present else 1

    # D's partition is checked against the generated per-complex table -- the rows
    # a reader actually reads -- as an exact set, not as ids found somewhere.
    page_groups = parse_table_classes(flat)
    for group in ("selection_miss", "search_failure"):
        want = set(sc["classification_under_D"][group])
        got = page_groups[group]
        assert want, f"classification_under_D/{group} is empty"
        ok = want == got
        print(f"{'OK  ' if ok else 'MISS'} D {group} (exact set, {len(want)}): "
              f"{', '.join(sorted(want))}"
              + ("" if ok else f"  <- table says {', '.join(sorted(got))}"))
        bad += 0 if ok else 1

    r = d["vina_top"]
    wrong = f"{r['success_rate_pct'] + 1.0} % ({r['passed']}/{r['evaluated']})"
    if wrong in flat:
        print(f"CONTROL FAILED: a deliberately wrong figure ({wrong}) was 'found'")
        bad += 1
    else:
        print(f"control OK: the wrong figure {wrong} is absent, so the matcher discriminates")

    # Control for the partition check.  An earlier version of this control took the
    # parse, removed one id and compared it to the JSON -- but the check above has
    # already asserted page == JSON, so a seven-element set could never equal an
    # eight-element one and it printed OK even on a tree whose partition check had
    # just failed.  This one edits the PAGE instead, so the parser and the
    # comparison both have to work for it to pass.
    victim = sorted(page_groups["selection_miss"])[0]
    mutated = re.sub(rf"(\| `{victim}` \|(?:[^|]*\|){{8}}\s*)selection miss(\s*\|)",
                     r"\1search failure\2", flat, count=1)
    if mutated == flat:
        print(f"CONTROL FAILED: could not edit {victim}'s class cell, so the "
              f"control did not exercise the parser")
        bad += 1
    else:
        reparsed = parse_table_classes(mutated)
        if reparsed["selection_miss"] == set(sc["classification_under_D"]["selection_miss"]):
            print(f"CONTROL FAILED: reclassifying {victim} in the table was not noticed")
            bad += 1
        else:
            print(f"control OK: reclassifying {victim} in the table itself is "
                  f"detected, so the parse and the set comparison both work")

    print(f"mismatches: {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())

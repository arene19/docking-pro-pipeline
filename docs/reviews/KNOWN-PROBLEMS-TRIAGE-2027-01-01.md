# The 44 "live but not fixed" rows, re-checked on origin/main 286cd04 (2027-01-01)

Only these rows were re-read against current main today: #6, #26, #52 (the three fixed here),
#142, #20, #88, #104, #126, #172, #273 (code or text read; none run). #105: the probe I tried errored,
so the audit's wording is carried. **Every other row, and every reason given for it, is carried
forward from the audit of 2026-12-31 unverified**; the "can wait" and "owner decision" verdicts for
them rest on the audit's own reasons.


## Fix now (a lab can hit it, or paid tier loses data / is told the wrong direction)
- #6 GNINA runs: the Results overview says "lower / more negative = stronger" even when the score is a pK (higher is better). Confirmed still on main (ResultsOverviewPanel.tsx). Pro+ only.
- #26 Local batch: the worker is marked "launched" before its thread starts, so a status/cancel poll in that instant can drop a live batch from the registry. Confirmed in batch_routes.py. Pro.
- #52 Enterprise audit CSV drops the `user_source` column (whether the user name was verified); JSONL keeps it. Confirmed in audit_events.py. Data missing from a compliance export.

## Needs the owner's decision
- #3 H-bond wording in PLIP panels (threshold wording is the owner's). #74 F2 names under 3 chars (owner left open).
- #23(b) which run counts as "latest". #142 descriptors on parent vs docked species (stereo R/S lost in export: confirmed still in report_export.py, would change what the numbers mean). #178 single-job flexible/reprotonation flags (science).
- #155, #159, #298, #305 published accuracy figures / validation wording. #116 publish the first release (HTTP 404 on update check until then).
- #169 SCIM unreadable quota treated as unlimited and #172 licence notice wording: licence area, off limits for this task.
- #306 (ships VALIDATION.md in every pack).

## Needs a separate Opus 5 chat (pipeline/viz code), can wait
- #20 ChimeraX export KeyError for uploaded receptor (Pro figures give a 400). #23(a) PLIP backfill T1 vs T10. #45 pyplot globals in analysis plots.

## Can wait (developer-only, cosmetic, or not shipped in the Academic pack)
#1, #11, #15, #32, #54, #64, #72, #75, #76, #85, #87 (no runtime caller), #94, #104, #105, #165, #219, #229, #252, #273, #274, #292 (Enterprise only, no Academic leak), #74 F1, #88 (narrow: project vanishes mid-session), #125, #126, #254 (F12, Linux/Mac, overlaps open #304), #304 (other chat's open PR).

## Already fixed
None of the 44 is wholly fixed; the original mistakes in #72, #85, #105 (matcher), #116, #155 and #172 (gate) were fixed on main already, only the listed sibling remains.

# The 44 "live but not fixed" rows: ledger (2027-01-01)

Base: origin/main 286cd04. PR #364. **Only the rows marked "read" or "ran" were re-checked against
current main by this chat; every other verdict is carried from the audit of 2026-12-31 unverified.**
"Test" means a test that fails without the fix (shown red, then green). Host pytest cannot run the
symlink tests on this Windows box, so #87 was run on WSL; the merge gate runs the container suite.

## Fixed in PR #364 (code, each with a test)
| Row | What changed | Evidence |
|---|---|---|
| #6 | Results caption follows the score direction (GNINA pK = higher is stronger) | vitest, red without |
| #11 | Pinned-host adapter also pins behind HTTPS_PROXY | pytest, red without |
| #15 | "Saved login could not be removed" now shows on the login page; token/discovery calls time out at 30 s | vitest red/green; **Rust edited, not compiled here** (CI `desktop-cargo-check`) |
| #26 | Batch worker marked launched only after its thread starts | pytest, red without |
| #32 | A stray `/callback?code=x` (no state) no longer ends desktop sign-in | **Rust test added, not compiled here** |
| #52 | Audit CSV carries `user_source` | pytest, red without |
| #72 | `release.sh --pull/--promote` need no maintenance window | run on WSL with a fake `gh`, red without |
| #76 | `--promote` sets `manifest_url` to the stable manifest before re-signing | same |
| #75 | Report Lambda bounds gzip inflation | pytest, red without (ReservedConcurrentExecutions still needs AWS: owner) |
| #85, #104 | build-image action pins Node 24 like ci.yml | config only, no test |
| #87 | Update rollback when restart/health check raises; truncated download refused cleanly | run on WSL, red without (the CDN-redirect refusal is a security choice: owner) |
| #88 | Link to Projects when the project vanishes mid-session | vitest, red without |
| #94 | `check-ui-everywhere.ps1` native stderr no longer throws under Stop | shown in PowerShell 5.1 + text pin test |
| #105, #252 | git guard sees `git -C x stash`, `+refspec`, `gh pr merge -s/-r/-d`; test pins the settings matcher | guard test, matcher revert shown red |
| #126 | Manifest says all cores when n_cpu is 0/-1/nonsense | pytest, red without |
| #165 | Runbook: missing RDKit is a fail, not a skip (the skip<=1 test on hosts without fastapi: not done) | doc only |
| #169 | Unreadable seat quota refuses a billable SCIM user | pytest, red without |
| #219 | `+12m` resolves from any directory (release, update-customer, generate-customer-license) | run on WSL, red without (release.sh only; the other two share the one-line change) |
| #229, #273 | Docstring and skill text corrected | text |
| #254 F12, #304 | F12 was already fixed (start.sh only removes its own containers); the port-8000 message no longer blames a container it never touched. #304's missing `.bat` already ships. | pytest pin |
| #64 | Webhook test polls with the real sleep (the patch replaced the global one) | **no deterministic red**: frequency of the flake was never measured |
| #74 F1 | A ligand named only in the station config is pseudonymised | pytest, red without |
| #142 (owner said yes, 2027-01-01) | R/S labels come from the docked species when the station holds its structure; descriptors stay on the parent. If the station holds no structure for the species the parent's label still shows. | pytest, red without |
| #23(b) (owner said newest completed, 2027-01-01) | `latest_run_id` returns the newest completed run (newest run of any kind if none completed); affects every default-to-latest panel and export. Host failures in the 6 test files that use it are the same 20 names with and without the change. | pytest, red without |
| #178 (owner said honour them, 2027-01-01) | Single-job route and job recovery resolve flexible / re-protonation / report-scope as explicit request value, else `workflow.run_*`, else the documented default (fields are now `null` unless sent). | tests written; **host cannot import the API layer (`fcntl`), so they ran on neither side here: the container gate is the first run, and no red control was shown** |
| #3 (owner said "H-bond contact", 2027-01-01) | Web interaction card and PDF table label read "H-bond contact". The interaction picture's legend (viz code) is unchanged. | vitest + pytest pins |
| #54 (owner said yes, 2027-01-01) | `/admin/runs/history` returns `runs_missing_audit_log` (Enterprise only) and the Admin history page shows a warning naming the runs. | pytest red without; vitest on the wording |
| #159 (owner approved the exact sentence, 2027-01-01, both sentences) | VALIDATION_FOR_LABS §7: repeat-check bullet reworded, and a sentence added saying the nightly floors are not currently met (52.6 % / 1.65 Å, figures as in docs/VALIDATION.md). | text pin test |
| #298 (owner approved both exact sentences, 2027-01-01) | Selection-levers README: "three docking arms" now says repeat is identical to baseline;  "Neither lever gains a complex on any arm" (and its echo "neither lever ever gains") reworded to "raises the top-1 count". | text pin test |
| #155 (owner approved the exact sentence, 2027-01-01) | levers-tuning README says the RMSDs in the two JSON files are unlabelled superseded values that must not be quoted. JSON files untouched. | text pin test |
| #305 (owner approved the exact clause, 2027-01-01) | By now the held-out figure is published (58.6 %, 34/58, in VALIDATION.md). The tuning-half spread numbers in VALIDATION.md now say they are not the product's accuracy. I did not re-audit the other #305 items (50.0 % headline, evaluated-count, #308) against today's text. | text pin test |
| #87 CDN redirect (owner said GitHub hosts only, 2027-01-01) | A manifest-named `github.com` may redirect once to `*.githubusercontent.com` over HTTPS; everything else is still refused; payload still checked against the signed SHA-256. | pytest, red without |
| #74 F2 (owner said keep) | Names under 3 characters stay unhidden in bug-report bundles. No change. | decision |
| #172 banner (owner said hide for plain Academic, 2027-01-01) | `first_run_licence_notice()` returns None when Academic is requested and no key exists; refused keys and Pro/Enterprise-without-key still warn. (Stale "DOCKING_PRO_TIER grants" wording in docs/scripts still unswept.) | pytest, red without (the one failing test in that file is the host `fcntl` baseline) |
| #306 (owner said keep shipping VALIDATION.md in every tier, 2027-01-01) | No change. | decision |
| #292 | Report preview/download returns only the names actually replaced, not every station folder | pytest |

## Not fixed
- **#20, #23(a), #45 (pipeline/viz, need an Opus 5 chat):** I tried to start one as asked; auto mode refused the session start because the request reached me from another chat, not from you. Not retried; the fixes are not started. Details of each are in the audit rows.
- **#125** (tautomer refusal not in Run Caveats; Streamlit rollback UI): API/hand-edited-config only and reaches `report_export`/pipeline code. Not started.
- **#172** stale "DOCKING_PRO_TIER grants" wording in docs/scripts: not swept.
- **#274:** not reproduced (this git prints an absolute `--git-common-dir` from a subdirectory); no change made.
- **#1:** the PLIP/ADMET assertion was already fixed (the script skips them on Academic); the pack-from-a-worktree `.env.customer` gap is dev-only and unchanged.

## Needs you (one line each, with my recommendation)
1. ~~#3~~ answered; done (see above).
2. ~~#23(b)~~ answered; done (see above).
3. ~~#74 F2~~ answered: keep.
4. ~~#142~~ answered yes; done (see above).
5. ~~#178~~ answered; done (see above).
6. ~~#54~~ answered; done (see above).
7. ~~#172 banner~~ answered; done.
8. ~~#87~~ answered; done (see above).
9. ~~#306~~ answered: keep.
10. #116 No release is published, so "Check for updates" says HTTP 404. Yours alone.

## Wording for you to approve (published figures: I will not edit these)
- **#159** VALIDATION_FOR_LABS §7, replace "On every code change: … This guards reproducibility, the strongest claim the product makes." with: *"When automated checks run on a change: four redocking complexes are run twice from scratch and the check fails if any result differs at the third decimal place. This shows a run is repeatable; it does not show it is accurate."* And add after the nightly floors: *"The redocking floors (at least 70 % success, median error at most 1.6 Å) are targets the current build does not meet (last measured: 52.6 %, 1.65 Å); the gate reports that failure rather than hiding it."* (figures per the owner's 2026-12-30 decision; not re-measured by me)
- **#298** selection-levers README: "Neither lever gains a complex on any arm" → *"Neither lever gains a complex on net on any arm; individual complexes move both ways (see the paired list)."* and "three arms" → *"two distinct arms (the repeat arm is bit-identical)"* — per the audit's recomputation; I did not recompute it.
- **#155** add to the README beside `baseline_arm.json` / `summary.json`: *"These files hold figures from the superseded GetBestRMS metric; use the figures in this README."*
- **#305:** I could not draft an exact sentence without reading that PR's figures again; say if you want it.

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
| #165 | Runbook: missing RDKit is a fail, not a skip. Second half, in PR #373: the `skip <= 1` IQ summary test counted the host (a venv without FastAPI and PoseBusters reports skip=2) and now asserts what it meant | doc; test red on the bare-venv case without the change |
| #169 | Unreadable seat quota refuses a billable SCIM user | pytest, red without |
| #219 | `+12m` resolves from any directory (release, update-customer, generate-customer-license) | run on WSL, red without (release.sh only; the other two share the one-line change) |
| #229, #273 | Docstring and skill text corrected | text |
| #254 F12, #304 | F12 was already fixed (start.sh only removes its own containers); the port-8000 message no longer blames a container it never touched. #304's missing `.bat` already ships. | pytest pin |
| #64 | Webhook test polls with the real sleep (the patch replaced the global one) | **no deterministic red**: frequency of the flake was never measured |
| #74 F1 | A ligand named only in the station config is pseudonymised | pytest, red without |
| #142 (owner said yes, 2027-01-01) | R/S labels come from the docked species when the station holds its structure; descriptors stay on the parent. If the station holds no structure for the species the parent's label still shows. | pytest, red without |
| #23(b) (owner said newest completed, 2027-01-01) | `latest_run_id` returns the newest completed run, and **None when no run has completed** (first install, or every run failed or is still going): the old fall-back to a failed run is gone, the "latest" and default "comparable" views come up empty (web: "No completed run in this scope — finish a docking run first."). **A running job is never "latest"** (pinned in a test). A manifest with no status at all (older than the field) counts as completed. Every run stays in the run history. 15 related host test files: 237 passed, 0 failed, with and without the change (the earlier "20 host failures" were in a wider file set). | pytest, red without (3 of 8 new tests fail on the old code) |
| #178 (owner said honour them, 2027-01-01) | Single-job route and job recovery resolve flexible / re-protonation / report-scope as explicit request value, else `workflow.run_*`, else the documented default (fields are now `null` unless sent). | tests written; **host cannot import the API layer (`fcntl`), so they ran on neither side here: the container gate is the first run, and no red control was shown** |
| #3 (owner, 2027-01-01: first "H-bond contact" here, then "H-bond candidate (donor–acceptor ≤ 4.1 Å)" in the other chat; asked again here, **the 4.1 Å label stands**) | Web card: "H-bond candidate (donor–acceptor ≤ 4.1 Å)". PDF: the same in ASCII ("<= 4.1 A", because the PDF fonts are Latin-1). Label only, no cutoff changed. **Bug in my first #3 commit, fixed:** the PDF used its label to find "H-bond:" in saved `Key_Interactions_PLIP` text, so renaming it would have silently dropped those residues; it now reads both the old and the printed marker. **Not changed, and nobody has them:** the Opus chat declined (its brief is #20/#23(a)/#45; the owner's choice reached it only as a relay). (1) The `("H-bond", "H_Bond_Residues")` pairing in `pipeline/analysis.py` decides the text saved into `Key_Interactions_PLIP` for new runs, a stored-data change; the PDF now reads old and new, so nothing breaks by leaving it. The Opus chat recommends waiting until the beta passes twice and is raising it with the owner. (2) The residue-contact bar chart in `viz/publication_plots.py` labels its series "Hydrogen Bonds" (not "H-bond"; I earlier called this "the legend" without checking it). Both are pipeline/viz, so an Opus 5 chat if wanted. The 4.1 Å is the constant in `viz/pose_interactions.py`; for the PLIP card it is PLIP's own default, which this repo does not override (I could not import `plip` here to read it). | vitest + pytest pins, red without |
| #54 (owner said yes, 2027-01-01) | `/admin/runs/history` returns `runs_missing_audit_log` (Enterprise only) and the Admin history page shows a warning naming the runs. | pytest red without; vitest on the wording |
| #159 (owner approved, 2027-01-01; see "Published-document edits") | VALIDATION_FOR_LABS §7: repeat-check bullet reworded; a paragraph added saying the redocking floors are not met, naming its set (`casf2013_core_subset20`) and date. | text pin test |
| #298 (owner approved, 2027-01-01) | Selection-levers README (a dated folder). The committed sentence names 1H23, so I checked it against `summary.json`, not the README: consensus gains 1H23 and loses 2XDL on `baseline` and `repeat` (net 0) and gains nothing and loses 1HFS and 2XDL on `seed7` (net -2); `valid_vina_top` moves no complex on any arm. Pinned in a test that reads the JSON. "three docking arms" now says repeat is identical to baseline; "Neither lever gains a complex on any arm" (and its echo) reworded. | text pin test |
| #155 (owner approved, 2027-01-01) | levers-tuning README (a dated folder) says the RMSDs in the two JSON files are unlabelled superseded values that must not be quoted. JSON files untouched. | text pin test |
| #305 (owner approved the exact clause, 2027-01-01) | By now the held-out figure is published (58.6 %, 34/58, in VALIDATION.md). The tuning-half spread numbers in VALIDATION.md now say they are not the product's accuracy. I did not re-audit the other #305 items (50.0 % headline, evaluated-count, #308) against today's text. | text pin test |
| #87 CDN redirect (owner said GitHub hosts only, 2027-01-01) | A manifest-named `github.com` may redirect once to `*.githubusercontent.com` over HTTPS; everything else is still refused; payload still checked against the signed SHA-256. | pytest, red without |
| #74 F2 (owner said keep) | Names under 3 characters stay unhidden in bug-report bundles. No change. | decision |
| #172 banner (owner said hide for plain Academic, 2027-01-01) | `first_run_licence_notice()` returns None when Academic is requested and no key exists; refused keys and Pro/Enterprise-without-key still warn. (Stale "DOCKING_PRO_TIER grants" wording in docs/scripts still unswept.) | pytest, red without (the one failing test in that file is the host `fcntl` baseline) |
| #306 (owner said keep shipping VALIDATION.md in every tier, 2027-01-01) | No change. | decision |
| #292 | Report preview/download returns only the names actually replaced, not every station folder | pytest |

## Not fixed
- **#20, #23(a), #45 (pipeline/viz): handed over.** You started the Opus 5 chat yourself (`local_a5e3527c-cda1-4f98-96f6-e9f3a3c33075`); I do not touch its branch. The #3 leftovers above (viz legend, `analysis.py` pairing) are also its. Details of each are in the audit rows.
- **#125: tautomer half done in PR 365, not here.** Per the Opus chat `local_a5e3527c-cda1-4f98-96f6-e9f3a3c33075` (commits 9522a3e and f85da1d on `claude/interesting-tereshkova-d295a4`, which I confirmed exist; I did not run its tests): a tier-refused tautomer request is now written to the run manifest warnings, which `build_run_caveats` already reads, so no `report_export.py` edit was needed (my first note said it would be; that was wrong). **Streamlit half: open, not cosmetic.** The Streamlit UI (`ui/app.py`, the `run_enable_plip = effective_enable_plip(` call that feeds `_start_pipeline_subprocess`) can still hide a PLIP tier refusal. It is reachable, opt-in: `docker-compose.customer.yml` has it under `profiles: ["streamlit"]`. Disclosing it needs a flag threaded UI -> subprocess -> CLI -> run_pipeline, a surface change, for a UI the React bundle replaced. (My earlier "ui/app.py ~3651-3672" cited the wrong lines: those are the H-bond pharmacophore widgets.)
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

## Published-document edits (all owner-approved; nothing here changes a figure)
**Dated folders edited:** `docs/validation/2026-12-30-selection-levers/README.md` (#298) and
`docs/validation/2026-12-28-levers-tuning/README.md` (#155). Both are record folders; the edits are a
wording correction and a warning label, and no number, data file or JSON changed.

Exact text, as shown to the owner in this chat and approved ("Approve this wording / text"):
- **#159a** VALIDATION_FOR_LABS §7, third bullet: *"When automated checks run on a change: four redocking complexes are run twice from scratch and the check fails if any result differs at the third decimal place. This shows a run is repeatable; it does not show it is accurate."*
- **#159b** paragraph after the Nightly bullet, **second version** (the first, "These floors are targets the current build does not meet…", named no set and covered the screening floors too; it was replaced): *"The redocking floors above (at least 70 % success, median error at most 1.6 Å) are not met by the current build. The last measurement, on the 20-complex redocking set (`casf2013_core_subset20`, 2026-12-30), had 10 of the 19 evaluated complexes within 2 Å (52.6 %) and a median error of 1.65 Å; one complex has no usable ligand and is not counted, receptor preparation used two toolchains (Meeko for 15 complexes, ADFR for 4), and several complexes share a protein. It is a different measurement, on a different set, from the held-out figure in `VALIDATION.md`. The release check reports the unmet floors as a failure rather than hiding it."* Checked against `docs/validation/2026-12-30/default_summary.md`, `docs/validation/latest.json` and `release_floors.json` on this branch (identical to origin/main for those three files). The owner-relayed instruction in the parent chat was "Keep it, name the set".
- **#298a** levers README summary: *"Neither lever raises the top-1 count on any arm: what consensus recovers (1H23, on baseline and repeat) it gives back elsewhere."* **This is not the sentence drafted earlier in this ledger** ("…gains a complex on net on any arm; individual complexes move both ways (see the paired list)."). The one in the README is the one quoted to the owner in this chat. The parent chat reported that it put the earlier draft to the owner; I have not seen that exchange.
- **#298b** *"(repeat is pose-for-pose identical to baseline, so two are independent)"* after "three docking arms".
- **#155** *"The RMSD values inside `baseline_arm.json` and `summary.json` are not labelled in the files themselves; they are the superseded superimposing (`GetBestRMS`) values described above and must not be quoted."*
- **#305** clause in VALIDATION.md: *"(numbers shown only to illustrate spread; they are not the product's accuracy)"*.

## Where each answer came from (for audit)
- **Asked in this chat, answered by the owner in this chat** (AskUserQuestion): #142, #23(b), #178, #3, #54, #159 (three questions), #298 (two), #155, #305, #74 F2, #87, #172, #306.
- **Also put to the owner in the parent chat and relayed to me with quoted words** (per the parent chat; I did not see those exchanges): #142, #23(b), #178, #3, #159, #74 F2. Where the two differed I asked again here: #3 ("H-bond contact" here first, "H-bond candidate (donor–acceptor ≤ 4.1 Å)" there; the second was chosen here). #54 was, per the parent chat, not in its chat.
- **Not decided by anyone:** the Enterprise multi-station scoping question beside #178.

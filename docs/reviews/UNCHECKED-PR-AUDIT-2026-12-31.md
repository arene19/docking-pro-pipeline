# Unchecked-PR audit, 2026-12-31: what was checked, so nobody checks it again

Draft. Base: `origin/main` 408283e (the merge of #307). Source: the audit ledger written by the
checker chats; every verdict below is the ledger's LATEST statement for that PR (a redo replaces
a first round; a second check that corrected a verdict replaces both). Nothing here was run as a
real test suite. PRs after #307 are out of scope.

## For the owner, in plain words

- **What was checked:** the 178 PRs up to #307 that had no merge-check PASS, no review that ran
  anything, and some code in them (docs-only PRs are listed separately). Fresh chats read each one
  against `origin/main` and ran light probes; second chats re-checked the claimed mistakes and a
  sample of the GOODs. Per them:
  112 good, 14 had a real mistake that now has a fix on a branch, 49 are live but not fixed,
  3 could not be told.
- **What a professor on the Academic pack could have hit (per checkers):** upload errors showing raw
  JSON with no Report button (#81); the wizard snapping back to "Docking finished" on every revisit
  (#31); a Methods paragraph that said nothing about flexible-receptor docking (#113); docs saying
  the API key is remembered "once per browser" when the default forgets it (#18); the backup script
  refusing with "holds 2 of 3" when Windows hidden files were present (#145, failed closed).
- **Still live for a professor, not fixable by code:** "Check for updates" says "HTTP 404" until the
  owner publishes a first release (#116, owner-only).
- **Where the fixes are:** 17 small units, each on its own LOCAL branch off 408283e (table below),
  each built by one chat and reviewed by a second one. Nothing is pushed, no PR is open for any of
  them (`PR #TBD`). They were verified by reading, light probes and stand-in runners only. The real
  test run under the suite lock had NOT happened when this draft was written.
- **Not fixed:** items that need the owner (published validation figures, a security default, a schema
  change); the #162/#156 pair (pipeline file, Opus 5 chat), in progress; and queued units that were never
  started (#164, #52/#54, #125, #140/#160, the other unforwarded env names from #79, the #76 promote
  fix). Small dev-only or cosmetic items carry their reason in the row.
- **Other chats' PRs** (#304, #305, #306, open at the time): listed with their mistakes, never edited.

RUN STATUS: <fill in at merge time>

## How to use this page

1. A PR in the table below or in the excluded lists is done: do not re-check it (a `couldn't tell` row names what would settle it).
2. Re-check one only if a file it changed was touched after 408283e (`git log 408283e..origin/main -- <file>`).
3. A `fixed` row means a branch exists, not that it is merged: read the run status line first.

## Verdict key

`good` = no live problem at 408283e (a mistake already fixed on main by a later PR is named in the note).
`fixed` = real mistake with a verified-by-reading fix on a local branch (a residual live sibling is named).
`live but not fixed` = real problem, reason in the brackets. `couldn't tell` = why in the brackets.

## The 178 checked PRs

| # | PR title (shortened) | verdict | note |
|---|---|---|---|
| #1 | chore: add Cursor reliability setup | live but not fixed (DEV-ONLY) | Per checker + 2nd: merge 681c91a is not in main's history (re-root). scripts/verify_pipeline_e2e.py asserts PLIP/ADMET, which Academic withholds, so it fails on Academic; a pack built from a worktree ships no .env.customer template. Not run. |
| #2 | fix: port PC science and professor-handoff checks | good | Closed, moot: body claims already on main by another route; its only unmerged diff (inline ligand-row preview) nothing depends on. |
| #3 | fix: type PLIP figures as H-bond ≤3.5 Å vs aromatic packing | live but not fixed (OWNER-DECISION; COSMETIC) | PR closed, never merged (no merge-base). 'H-bond' labels in plip panel/figure/PDF/web card are unqualified (per checker PLIP counts to 4.1 A; figure not independently verified); Pro only. Threshold wording is the owner's. Do not merge #3 as-is. |
| #4 | Build Linux desktop bundles from WSL; packs find them | good |  |
| #5 | Station isolation: resolve the station from the ContextVar, not the env... | good |  |
| #6 | Fix GNINA score direction: CNN affinity is higher-is-better (cluster D2) | live but not fixed (COSMETIC) | GNINA Pro+ only: Results overview caption 'lower / more negative = stronger' and column Best_Affinity_kcal_mol are wrong on pK runs. Vina (Academic) unaffected. |
| #7 | Compliance retention: never lose audit events, e-signatures or held run... | good | Enterprise-only. |
| #8 | PR 4: docking hangs and stale conjugates (07#1, 07#11, 07#3, 07#4, 07#7... | good | Gaps: the real mk_prepare_ligand was never run; ligand_prep output .exists() is not a usability check (empty PDBQT after obabel exit 0 untested). |
| #9 | PR 5: Upgrade safety (review 16#1-16#4) | good | Design caveat: updated installs keep old config/data, so a changed default would need an owner decision. |
| #10 | PR 6: Path containment — central name validator + rel() containment (D3... | good |  |
| #11 | PR 8: SSRF and credential forwarding (11#1-#4) | live but not fixed (DEV-ONLY) | Minor, confirmed by probe: pinned-host adapter sets hostname pin only in init_poolmanager, so a webhook/ELN push behind HTTPS_PROXY fails certificate verification. Enterprise/Pro only. |
| #12 | PR 9: Export correctness (03#2, 03#3, 03#4, D8) | good |  |
| #13 | PR 7: Run lock and cancel — per-run lock owner and per-run cancel state... | good | Nit: a batch cancel sent before the worker enters its scope is silently dropped (Pro only). |
| #14 | PR 10: Auth and SCIM — atomic last-Admin guard, SCIM role safety, audit... | good | Enterprise-only. Siblings: raw role UPDATE in provision_user_checking_seats has no last-Admin guard (race only); install-wide /admin/audit/events is an owner decision. |
| #15 | PR 11: Desktop trust — async session IPC, install-id check, server-URL... | live but not fixed (DEV-ONLY) | Desktop shell only: the 'saved login could not be removed' notice is never shown (LoginPage replaces Layout); Rust ureq token/metadata calls have no timeout. Rust PRs were read-verified only; no cargo test ran. |
| #16 | PR 12: Web — no previous-station data after a station switch | good |  |
| #17 | PR 13: Web — what the Run, Setup and Ligands pages show is what is save... | good |  |
| #18 | PR 14: Web — sign-in and API key changes cannot leak one user's state t... | fixed (`claude/audit-18-remember-key-doc`; PR #TBD) | Leak fixes good. Docs said the key is remembered 'once per browser' but the browser default is session-only; two docs corrected + test. Residual: browser default for 'Remember this device' is an OWNER-DECISION; SettingsPage/StationsPage switchApiKey drops 'remember'. |
| #19 | Follow-ups: Windows cancel, custom_pdb_path containment, SSO token-exch... | good |  |
| #20 | Run lifecycle: cancel lands, live runs are spared, RMSD runs, uploads d... | live but not fixed (DEV-ONLY) | PR good. Sibling confirmed (Pro): chimerax_export.py KeyError 'pdb_id' for an uploaded receptor turns publication figures into a 400. Cosmetic: _run_owner docstring. |
| #21 | Validation and interactions: correct checks, directional contacts (PR 18) | good |  |
| #22 | PR 16: Streamlit — gate destructive result actions, save station access... | good |  |
| #23 | PR 17: scope PLIP analysis and pharmacophore filters to the run that pr... | live but not fixed (WRONG-RESULT Pro; OWNER-DECISION for part b) | (a) plip_backfill._default_receptor_pdb prefix match: T1 picks T10_A_protonated (pipeline file, would need Opus 5). Academic cannot reach (PLIP is Pro). (b) latest_run_id takes the newest run folder whatever its status: UX, owner decision. |
| #24 | PR 19: bound the API's memory, disk and threads | fixed (`claude/audit-24-sdf-cap-note`; PR #TBD) | SDF export 'Capped' note never fired when poses_per_ligand >= 2. Near-unreachable on Academic (batch limit 100). Residual: exports/pymol.pml silently clamps top_n to 200 (not examined). |
| #25 | Geometry and prep: keep modified residues, read real scores, centre the... | good | OWNER-DECISION flag only: the box-centre change sits between the 78.9% and 52.6% figures; whether to isolate its effect is the owner's call. |
| #26 | Cloud, licensing and batch: build-marker bypass, result overwrite, plai... | live but not fixed (DEV-ONLY) | Pro LOCAL_BATCH: batch_start sets worker.launched before thread.start(), outside the lock; a status/cancel poll in that window can de-register a live batch. Confirmed by 2nd. |
| #27 | 05#3: load the example into a station of its own instead of over the us... | good | For the Academic first hour. Gap: station_has_user_content ignores the 'workflow' section (cosmetic). |
| #28 | Release tooling: stop running .env as code, check the real SPA, honour... | fixed (`claude/audit-28-startsh-comments`; PR #TBD) | start.sh read_env_key kept inline '# comment' in values. Academic pack .env is bare, so unaffected (per overseer: does not stop the first hour). Residual: start-desktop.sh, switch-tier.sh, sync-desktop.sh, set-env-image.sh readers of the same class. |
| #29 | Tests: run the bash we found, not the WSL launcher | good | DEV-ONLY sibling: shutil.which('bash') can return the WSL launcher from PowerShell; two tests escape the bare-bash guard. |
| #30 | tests: stop the process-wide cancel flag leaking between tests | good |  |
| #31 | Web UI: stale Hits filters, a re-run wizard completion, a stale ligand set | fixed (`claude/audit-31-wizard-revisit`; PR #TBD) | Wizard re-fired its completion on every revisit (snapped back to step 5; Pro+ re-POSTed figures). Fixed: revisit lands on step 4, hit table empty until Refresh. The coverage record still marks it closed while it was live. |
| #32 | Desktop: a cancelled quit no longer strands the app, and sign-in surviv... | live but not fixed (DEV-ONLY) | Desktop SSO only: a stray GET /callback?code=x (no state) ends sign-in. Not Academic. Rust PR, read-verified only. |
| #33 | API and identity: truncated screening export, replayable id_token, SCIM... | good |  |
| #34 | Workflow and export: lost config edits, wrong-run ELN push, misplaced a... | good | Mistake (self-deadlock in save_library_config) already fixed on main by #69. Residual, low: _merge_with_disk is last-writer-wins on other top-level keys; no dedicated regression test. |
| #35 | GNINA: read each pose-table row on its own line (07#6) | good | Merged unauthorised, reverted by #37, re-landed as #38. |
| #36 | AWS Batch: a job with no uploaded results is not completed on stale dat... | good | Net zero: reverted by #37; identical diff re-landed as #40. |
| #37 | Revert #35 and #36 (07#6, 10#4 stale-import) | good | Tree after #37 equals the tree before #35. |
| #38 | GNINA: read each pose-table row on its own line (07#6) | good |  |
| #39 | Redocking validation: private temp files and a guarded sidecar (09#5) | good |  |
| #40 | AWS Batch: a job whose results were never uploaded is not completed on... | good | Side note: aws_batch fall-through without an S3 prefix marks a job completed with whatever results exist (Cloud/Pro; intent unknown). |
| #41 | 09#1: reject a native-ligand residue name that is not a residue name | good |  |
| #42 | 08#8, 08#9: private PLIP scratch dir, and report a scoreless ligand | good |  |
| #43 | 09#10: read ligand_2d's atom ids back off the atoms | good |  |
| #44 | 06#12: report an unparseable receptor PDB instead of raising out of dry... | good |  |
| #45 | 09#2: build publication figures off pyplot's global current figure | live but not fixed (DEV-ONLY) | Pro: publication_plots uses Figure() but analysis.py plots still use pyplot globals, so a figures request overlapping a finishing job can cross figures. Not reproduced. Fix touches pipeline/viz, so an Opus 5 chat. |
| #46 | 07#8: pass Open Babel the pH option it actually has | good | Real Open Babel 3.1.1 behaviour checked in WSL by a 2nd checker. |
| #47 | Tests: give the job fixtures relative completion dates (unblocks #24) | good |  |
| #48 | API: keep the worker alive, and server paths out of responses (02#7, 02... | good |  |
| #49 | Audit trail: verify every line and bind each record to its run (10#9) | good | DEV-ONLY: replay allowance for a deleted station is deliberate. |
| #50 | ELN push audit: name the API caller and store the shortened error (04#10) | good |  |
| #51 | Audit trail: chain log lines and sign the head so tail truncation is ca... | good |  |
| #52 | Audit events: record whether the actor's name was verified (finding 4) | live but not fixed (DEV-ONLY) | Enterprise: the audit CSV export drops user_source (JSONL keeps it). Queued unit U13 not started. Confirmed by 2nd. |
| #54 | Audit trail: anchor each run's log outside the run folder (follow-up to... | live but not fixed (DEV-ONLY) | Enterprise: audit_runs_missing_their_log has no product caller, so a deleted run folder is never surfaced. Queued with #52 (U13), not started. |
| #56 | Settle 13#2 / 13#6: the server does check job ownership, and pin the th... | good |  |
| #57 | Repro 04#3 / 06#6 / 11#9: the reachability traces, and 11#9's condition... | good | Documented gap 06#4 (POST /jobs run_validation:false queues an unvalidated run) is pinned by a test; DEV-ONLY. |
| #58 | Trace 04#9 / 11#11: a planted ensemble member reaches no output file | good |  |
| #59 | Trace the last two §3c repros, and close the ':' PATH thread | good |  |
| #60 | Make the cleaned subprocess PATH usable off POSIX | good | DEV-ONLY. |
| #61 | Trace group (a), and stop a skip line blaming the wrong dependency | good |  |
| #62 | Fix the test helper that kept .EXE off POSIX, and settle group (b)'s th... | good | Windows-host only. |
| #64 | Settle the two known flakes: one real tiebreak bug, one test hardening | live but not fixed (DEV-ONLY) | Test flake: the webhook test patches the global time.sleep and can report 'never started' (logic hole real, frequency unknown). Backup tiebreak half stands. The deterministic run requests were not run. |
| #69 | Fix self-deadlock when the station config lock nests | good |  |
| #70 | Desktop: track the bundled shell pages so a clean clone builds | good | DEV-ONLY frontendDist note. |
| #71 | Feed the post-dock H-bond test a profile that belongs to its own run | good |  |
| #72 | Docs: route B plan re-read against the shipping goals, spike results, a... | live but not fixed (DEV-ONLY) | Original flaw fixed by #227, but #227's own '[now]' command still fails: release.sh demands --maintenance-end before the --pull/--promote branches. Vendor runbook / release tooling (queued U17, not started). |
| #73 | Error catalogue: one code and one reference for every failure (route B... | good |  |
| #74 | Report a problem (plan step 14) | live but not fixed (COSMETIC; OWNER-DECISION for F2) | F1 live: local_names() reads only files on disk, never config, so a ligand with no artefact keeps its name in the report. F2 (names under 3 chars) was left open by the owner: do not fix. No report address ships. |
| #75 | Report endpoint (plan step 15) | live but not fixed (DEV-ONLY) | Report Lambda (infra/reports, not deployed, not in the Academic pack): gzip decompressed before the size check; docstring and privacy-page wording; 'attach inputs' checkbox attaches nothing. ReservedConcurrentExecutions unsettled (needs AWS). |
| #76 | release.sh: one command to a signed, published release (plan step 12) | live but not fixed (DEV-ONLY) | release.sh --promote re-signs the beta manifest changing only channel, so stable installs would follow the beta manifest_url. No release exists yet (dormant). Queued U17, not started. |
| #77 | Fix the job-pruning test that starts failing today | good |  |
| #78 | Show the customer the ticket their report was given | fixed (`claude/audit-78-incompleteread` + `claude/audit-78b-update-check`; PR #TBD) | Truncated chunked report reply raised IncompleteRead -> HTTP 500 for a delivered report; needs a configured report address (none ships). 78b is stacked: merge unit 78 first. Residual: a 302 with a cut body, BadStatusLine/LineTooLong still 500. |
| #79 | Updates: honour the signed manifest_url redirect (route B step 10, the... | fixed (`claude/audit-79-update-env`; PR #TBD) | Documented DOCKING_PRO_UPDATE_CHECK=0 and 8 other names never reached the container; now forwarded. Residual: AUDIT_STRICT/API_REDACT_JOBS/ZIP_MAX and ~17 other names unforwarded (own unit, after #164); promote manifest_url half is #76. |
| #80 | Report which update host an install actually uses | good | Mistake (telemetry) already fixed on main by #79's merge. |
| #81 | Show a coded failure as a code, a ref and a Report button | fixed (`claude/audit-81-errornotice` + `claude/audit-81b-upload-errors`; PR #TBD) | Report form stayed open after Dismiss. 81b: seven upload methods in api.ts bypassed parseError (raw JSON, no Report button; receptor/structure upload is on the first-hour path). Residual: FirstRunPage/Export/Ligands/Stations still show plain red boxes; a 401 during upload now ends the session. |
| #83 | Answer a failed job with a code, a ref and a Report button | couldn't tell (ledger contradicts itself) | First round and pair-1 2nd check: foreign-job 404 body differs from missing-job body (cosmetic, Pro/Ent multi-user, confirmed by reading). Redo batch 1 says plain GOOD with no reason; not re-checked after. At worst cosmetic. |
| #84 | Put the report form's labels above their boxes, not beside them | good | Test pins the DOM, not the CSS. |
| #85 | Give the web app a test runner, so UI stops shipping unseen | live but not fixed (DEV-ONLY) | Mistake already fixed on main by #104 (Node 24 in ci.yml). The build-image action still pins node 20; CI off until 2027-01-01; failure unproven (probably an engines warning). |
| #86 | Code the structure path: RCSB fetch, uploads, the tier gate | good | Siblings still uncoded (cosmetic): admin_routes, batch_routes, compound_registry_routes 403s; receptor-upload and pocket-detect errors. |
| #87 | The update client: download what a verified manifest names, check it, a... | live but not fixed (DEV-ONLY, latent) | updates/client.py has no runtime caller (no apply route). apply(): restart()/health_check() exceptions leave the new layer pointed at with no rollback; IncompleteRead escapes the download; GitHub CDN redirect refused (needs a security design choice). Confirmed by probe. |
| #88 | A saved project that has gone no longer blocks the app | live but not fixed (COSMETIC) | Narrow regression: if the project vanishes mid-session after bootstrap, FirstRunPage shows 'Preparing your docking project...' with no link. Other ways out exist (Projects tab, remount). |
| #89 | UI: lab-notebook theme for the web app, desktop shell and PDF report | good | Cosmetic; tsc/build unproven by the checker. A hand-off doc still says Pro/Academic get a Benchling teaser (doc mismatch). |
| #90 | Release smoke: neutralise the baked build marker in license/tier tests | good | The smoke gate only discriminates inside a real customer image; not run. |
| #91 | Design: one tokens file drives the web app, desktop pages, PDF and icons | good | DEV-ONLY: scripts/apply-ui-everywhere.ps1 runs docker build + compose up on the live container with no suite lock or name check. |
| #92 | Design: new app icon in the lab-notebook palette; fix the WSL step | good | Gap: nothing tests icon.png against the tokens. |
| #93 | Desktop builds: always re-embed the icon and shell pages; update every... | good | DEV-ONLY caveats: the WSL cp has no exit-code check; the hunks are unpinned by tests. |
| #94 | UI everywhere: Start menu shortcuts, and a final check that every copy... | live but not fixed (DEV-ONLY) | Owner-box script: check-ui-everywhere.ps1 uses 2>$null under ErrorActionPreference=Stop, which throws in PowerShell 5.1 when the native command writes stderr; exits non-zero (never a false green). Confirmed by probe. |
| #95 | Shortcuts: a new icon file name per icon version (Windows icon cache) | good | Caveats: repoints every Desktop Arene*.lnk at this checkout's icons; Windows icon-cache refresh unverified. |
| #96 | Desktop: no Docker stop prompt when the install has no Docker setup | good |  |
| #104 | Pin CI to Node 24, which the dependency tree actually requires | live but not fixed (DEV-ONLY) | .github/actions/build-image/action.yml still pins node 20 (ci.yml uses 24). CI off until 2027-01-01; probably a warning, not a failure. |
| #105 | Check in the standing rules, a git guard, and the handover record | live but not fixed (DEV-ONLY) | Matcher bug already fixed on main (#252). git_guard.py violations() still returns not-blocked for 'git -C x stash', 'git push origin +main', 'gh pr merge -s' and similar; the hook is only a backstop. Confirmed by running it. |
| #109 | Fix D6: prove PoseBusters in the GPU edition too, not just the CPU one | couldn't tell (needs a real GPU image build) | Dockerfile.gpu's PoseBusters verify step matches the CPU Dockerfile on reading; redo batch 8 said GOOD but unproven. Only docker build -f Dockerfile.gpu settles it (heavy). |
| #112 | Record the tautomer outcome, and claim collapse only from the caller | good |  |
| #113 | Methods paragraph: describe covalent docking; drop dead clause keys | fixed (`claude/audit-113-methods-flex`; PR #TBD) | PR good. Sibling gap: the methods paragraph never said flexible-receptor docking was on (Run-tab default is on; Academic can run it). Residual: medchem methods block silent; used_features.docking_modes says FLEX for covalent runs; pre-fix runs stay silent. |
| #114 | Gate stereoisomer enumeration and the enable_plip flag on the tier | good | Mistake already fixed on main by #125. |
| #115 | Refuse to run the test suite as a customer production deployment | good | The guard has no test of its own. |
| #116 | Ship the update signing key and a default update address before the fir... | live but not fixed (OWNER-ONLY) | Mistake already fixed on main by #127. The releases repo has 0 releases and the shipped latest.json URL answers 404, so 'Check for updates' shows 'HTTP 404' until the owner publishes a release. |
| #117 | Ship a default support address so a beta report has somewhere to go | good | Whether the mailbox exists is owner-only (parked). |
| #123 | Methods paragraph: do not read a pre-#112 tautomer request as the outcome | good |  |
| #125 | Disclose both tier downgrades on the paths real callers use | live but not fixed (COSMETIC sibling) | PR good for its 3 tested callers. Sibling: a tier-refused tautomer request is not added to Run Caveats (API/hand-edited config only); the Streamlit rollback UI pre-resolves effective_enable_plip so a refusal there is undisclosed. Queued U14, not started. |
| #126 | Record in the manifest how a run was executed, and write up the through... | live but not fixed (COSMETIC) | Manifest labels cpu_source 'docking_params.n_cpu' even when n_cpu is -1/'nonsense' and the run fell back to all cores. API/config only (UI maps 0 to None). |
| #127 | Fix two #116 defects: fixed-in lookup contacts GitHub by default; tier... | good | Trade-off: with no configured URL the 'Fixed in X' lookup never runs on default installs. |
| #131 | Build web/dist in the release build instead of trusting the disk | good | Cosmetic: a comment inserted mid another comment. |
| #132 | Q8: a measured screening wall-clock baseline, and a floor set from it | good | Untimed-run hole already fixed by #136. Gap: no CI/merge-gate step passes --fail-on-incomparable. |
| #135 | Mark a failing pose in the medchem pack, as limitations.py promises | good | Cosmetic: a docstring cites a test file that does not exist. |
| #136 | An untimed run must not clear a wall-clock ceiling | fixed (`claude/audit-78-incompleteread`; PR #TBD) | Test-only fix: test_redocking_run_with_no_timing_is_not_a_pass could not fail without the fix (payload skipped earlier); strengthened in the #78 branch's second commit. The gate code itself was fine. |
| #137 | Start the API in a WSL distro with no Docker, held in step with compose | good | Cosmetic: --image-tar as the last argument exits silently under set -e. |
| #138 | Announce Docker-pack releases; ask for update manifests over HTTPS only | good | Cosmetic. |
| #139 | Pin config to LF, fix the quickstart station id, require the Windows ex... | good | Only a --browser-only pack would be affected (a design choice); the A5 Academic pack was built without it and contained the exe. |
| #140 | Stop a lapsed licence destroying results, loosening RBAC and self-grant... | live but not fixed (paid-tier integrity; not Academic) | After a downgrade/lapse these still loosen: /stations/import-zip, /stations/{id}/archive/start-fresh, /ui/diagnostics, job redaction (all gated on api_rbac_active()); /stations/{id}/results/screening still serves GNINA/CNN columns. Queued U15, not started. |
| #142 | Compute descriptors on the parent compound, and key every methods claus... | live but not fixed (WRONG-RESULT Pro/Ent; OWNER-DECISION) | Docked stereoisomer export loses R/S labels (parent SMILES feeds _stereo_export_fields): pair-2 2nd check CONFIRMED; the redo batch 4 is silent on it. The plip_profiled mistake was fixed by #156 whose own fix is incomplete (see #156). Descriptors-on-parent is an owner decision. |
| #143 | Make six shipped claims match the code | fixed (`claude/audit-143-docs-gnina-cpu`; PR #TBD) | Docs said Pro on the CPU pack uses GNINA; GNINA runs only in the GPU edition. 3 doc edits + text test. Residual: docs/UPDATES.md and others; image-size claims (~5 / 1.9 / 1.2 / 3.35 GB) unsettled; its '78.9% floor' caveat is superseded by #294 (not judged). |
| #144 | Ship real aspirin in the demo; guard every demo ligand with RDKit; remo... | good | Earlier rounds flagged a stale Streamlit 'Demo project loaded' string (cosmetic); redo and blind re-check say good. Upgraded installs keep the old sample pack (no field installs). |
| #145 | Stop three paths that lose a lab's data and report success | fixed (`claude/audit-145-backup-hidden`; PR #TBD) | backup-projects.bat counted hidden files that PowerShell 5.1 Compress-Archive skips, so it failed 'holds 2 of 3' (failed closed, no data loss). Residual (DEV-ONLY): archive top-level CSV copied without an incomplete note; queue_runner returns 0 when rows failed. |
| #147 | Tests for the trust surfaces the suite was not covering | good | DEV-ONLY nit: stale 'KNOWN RED' docstrings. |
| #150 | Pin shipped ligands to the full InChIKey, not a formula an isomer also... | good |  |
| #151 | Quickstart: stop pinning docking-pro:1.0.0; say the launchers set the tag | good | Docs pin 1.0.4, which equals VERSION; not wrong yet. |
| #154 | The guided-first-hour row is a quick start, not a teaser | good |  |
| #155 | Pose-accuracy levers: expanded set, frozen split, harness, and the firs... | live but not fixed (CHANGES-PUBLISHED-FIGURES; OWNER-DECISION) | Mistake (GetBestRMS superimposing) already fixed on main by #281; README banners exist. The JSON data files (baseline_arm.json, summary.json) still carry old-metric figures with no in-file label. Published-figure territory: list only. |
| #156 | Record whether PLIP profiled, not whether the tier gate allowed it | live but not fixed (OPUS-5-PAIR-IN-PROGRESS) | Pro/Ent WRONG-RESULT: plip_profiled counts a failed PLIP result as profiled, so methods say 'Interaction profiling used PLIP.' Same file as #162 (pipeline/orchestrator.py), one unit. Per ledger the pair started ~22:16 UTC; no plan or commit recorded when this was drafted. |
| #157 | Stop the validity checker paying ~60 s a pose for a column it discards | couldn't tell (needs the 1.0.4-dev image) | Perf only: whether prune_unread_energy_modules engages on the real posebusters 0.6.5 config is unproven (tests use a hand-built config; PoseBusters is not installed on host/WSL). Pipeline file. Run request in the ledger, not run. |
| #158 | Type the licence state the server actually sends | good | Good at merge, superseded by #172. |
| #159 | Publish the validation figures with an interval that belongs to an esti... | live but not fixed (OWNER-DECISION; CHANGES-PUBLISHED-FIGURES) | PR code good. docs/VALIDATION_FOR_LABS.md section 7 still overclaims ('strongest claim', 'on every code change the build fails' while CI is off, floors the product deliberately misses). Redo checker called it fine; 2nd check 10 overturned. Do not fix; owner to decide. |
| #160 | Keep identity enforced when Enterprise is downgraded, not only when it... | live but not fixed (DEV-ONLY) | Shares #140's gap: gates keyed on tier loosen after a downgrade. The 403 text for a downgraded install says 'licence has lapsed' though the licence is current (cosmetic). Queued U15, not started. |
| #161 | Say which absence a blank PLIP cell is, instead of asserting "None" | good | Cosmetic: the React drawer shows an em-dash, not PLIP_Status. |
| #162 | Say whether ligand protonation ran, not whether it was asked for | live but not fixed (OPUS-5-PAIR-IN-PROGRESS) | Pro+ only, WRONG-RESULT in the methods text: n_inputs counts parents but protonation_skipped counts stereo-expanded structures, so 'N of M compounds' and 'requested but did not run' can be false. Pipeline file. Per ledger the pair started ~22:16 UTC; no plan or commit recorded when this was drafted. |
| #163 | Record what each benchmark complex was docked against: structure hash a... | good | Minor: a complex that raises after prep records an empty prep tool, so the tally under-counts. |
| #164 | Honour DOCKING_PRO_AUDIT_STRICT at every audit call site, not two of tw... | live but not fixed (DEV-ONLY) | Enterprise with AUDIT_STRICT: an audit failure after a successful ELN push skips the manifest stamp and later connectors; the Benchling route returns 500 after a push that worked. Queued U12, not started. AUDIT_STRICT is not forwarded into shipped packs (see #79). |
| #165 | IQ: a missing RDKit is a failure, not a skip | live but not fixed (COSMETIC; DEV-ONLY) | IQOQ_RUNBOOK.md still says a missing RDKit is a skip; a test asserting skip <= 1 counts 2 on hosts without fastapi (Docker-free venv). Container unaffected. |
| #166 | A pack check that cannot run must not name a cause it did not find | good | DEV-ONLY. |
| #167 | Release tooling: derive a signed maintenance exemption for fixes-only p... | good | Inert today. |
| #168 | Tier refusals name the signed licence key, not the development override | good | DEV-ONLY test gap: no test pins the dry_run wording. |
| #169 | A licence quota that could not be read is unknown, not unlimited | live but not fixed (DEV-ONLY; Enterprise SCIM) | provision_user_checking_seats treats an unreadable quota as unlimited, so a billable SCIM user can be created; docs say it is refused. Academic unaffected. |
| #170 | An archive the probe cannot read is not an archive without the thing | good | DEV-ONLY: EOFError/zlib/lzma/MemoryError still exit 1 with the 'missing' message. |
| #171 | IQ names the PoseBusters gap instead of leaving it to be noticed | good | Cosmetic: a cited line number is stale. |
| #172 | Licence hardening: the tier comes from a verified signature alone; perp... | live but not fixed (COSMETIC) | Diff good; its shipped-image gate defect was already fixed on main. New siblings: the Streamlit first-run licence notice warns 'No verified license' on every Academic session (the shipped pack uses React); stale 'DOCKING_PRO_TIER grants' wording in docs/scripts (DEV-ONLY). |
| #173 | Assert that a licensed PLIP run profiled, not only that it was invoked | good | Regression guard only. |
| #175 | A customer pack the gate cannot place by name must not pass | good |  |
| #176 | Stop the medchem pack describing a docking run that never happened | fixed (`claude/audit-176-medchem-engine`; PR #TBD) | Medchem pack cover 'Engine:' read the configured engine, not the one that ran (Pro+ only). Fixed; covalent runs now read 'AutoDock Vina (covalent)'. 'Docking mode:' half was disproved by the 2nd check. |
| #178 | Honour workflow.run_enable_plip on the single-job route | live but not fixed (WRONG-RESULT for API callers; OWNER-DECISION flag) | PLIP half good. Sibling: single-job enable_flexible/force_reprotonation/report_current_only come from body defaults and ignore workflow.run_* keys (UI path sends them explicitly). Flexible docking is scientific, hence the flag. Also an Enterprise multi-station scoping question left open. |
| #183 | Say what the prep-tier sentinel can actually know | good |  |
| #184 | Refuse to count a caller the suite could not import | good | DEV-ONLY. |
| #185 | Methods paragraph: name the toolchain that typed the receptors, or say... | good |  |
| #187 | Say which date refused the update, and stop claiming a record that is n... | good |  |
| #188 | Certify the tier the licence grants, not the one .env asks for | good | DEV-ONLY. |
| #189 | Make the maintenance window a choice, since no pack could express one | good |  |
| #191 | Collapse the two inverted receptor-prep rank scales into one | good |  |
| #198 | Tests: stop skips crediting a CI that does not run | good |  |
| #199 | The wsl stage, in a file of its own so it cannot become the Docker rout... | good |  |
| #200 | Name the predicted pK a pK, in the schema the customer receives | fixed (`claude/audit-200-gnina-sort` + `claude/audit-200c-results-sort-reset`; PR #TBD) | GNINA rows: Docking_Score_kcal_mol holds pK, and the first header click sorted the worst pK first (Pro+). 200 fixes the sort direction; 200c resets the sort when scope/run changes. Residual: column rename (schema change) is an OWNER-DECISION; header label still says kcal/mol. |
| #201 | Fail the coverage guard when the test it vouches for was skipped | good |  |
| #207 | Production startup checks follow the signature, not DOCKING_PRO_TIER | good |  |
| #212 | Lock helper: recover a Windows pid, refuse an untranslatable one, fix D... | good | DEV-ONLY. |
| #219 | Twelve months is the maintenance window, and +12m computes it | live but not fixed (DEV-ONLY) | release.sh, update-customer.sh and generate-customer-license.sh cd to the repo root and then look for the +12m helper by a path relative to the old cwd, so '+12m' is refused unless run from the repo root; a literal date works. |
| #220 | The untracked rule was never true, and nobody broke it | good |  |
| #227 | The runbook's mint command is the one the script accepts | good | See #72: its '[now]' command still fails on release.sh's --maintenance-end check. |
| #228 | The flag check must follow the wrapper to what it execs | good |  |
| #229 | A control drawn from what the instrument can see reports on the instrument | live but not fixed (COSMETIC) | Test docstring says release.sh 'parses thirty-one flags': 31 is a count of distinct --x strings, the parser handles 11. ('Twenty-four apart' was disproved as wrong.) |
| #230 | E5001's hint describes the licence route that exists | good |  |
| #232 | Name the quantity, and count occurrences rather than files | good |  |
| #243 | The F2 test file clears an ambient licence key, so its licensed half pa... | good | DEV-ONLY. |
| #252 | The git guard never ran for the PowerShell tool | live but not fixed (DEV-ONLY) | The test pins only the tool name, not the settings matcher; reverting the matcher to 'Bash' keeps the test green and switches the PowerShell guard off. Confirmed by 2nd. |
| #254 | A5: the professor's first hour, walked end to end on a real Academic pack | live but not fixed (sibling F12; open PR #304 of another chat touches it) | PR (tests/docs) good. Sibling A5 finding F12 unfixed: start.sh reclaim_arene_ports can remove a foreign container on :8000/:8501 (Linux/Mac only). Open PR #304 (another chat) changes this. |
| #255 | A5 follow-ups: don't print the licence key, and why the gate needs a guard | good |  |
| #259 | A check that fails when the rulebook grows back | good | Cosmetic: docstring says bytes where it means chars. |
| #268 | One command in front of every merge, and the owner's page | fixed (`claude/audit-268-firsthour-null` + `claude/audit-268b-header-substring`; PR #TBD) | The first-hour gate (step 7) read a null Pose_Valid as the string 'None' and passed (dev/gate only). 268b stacked on 268 (merge 268 first): exact-name header match. Residual: step 8 may go red on the real image (derived column not in screening.csv); follow-up unit not started. |
| #269 | The guided wizard could not pass step 2 on the demo it ships (F10) | good | Mistake (wizard could not pass step 2 on the demo) already fixed on main by #302; it blocked the first hour between the two merges. |
| #271 | Print a failed pose check as a failure, not as a statement about the pose | good |  |
| #272 | Main was red: a test held the bare bash its own guard forbids | good |  |
| #273 | A verify-change skill around merge-check (stacked on #268) | live but not fixed (COSMETIC) | The verify-change skill text still says --session has no fallback and short ids give 'mc--'; merge-check.sh now falls back (#283). |
| #274 | A chat can no longer start on standing rules that disagree with main | live but not fixed (DEV-ONLY) | Minor: the guard misresolves 'main' when run from a subdirectory of the main checkout (false loud warning); it never fetches, so the title overclaims; an uncommitted edit counts as edited-on-branch. |
| #275 | Say which entries in Pose_Validity_Failures are failures | good |  |
| #277 | The demo's first screen promised a structure that is not on disk | good |  |
| #280 | Main was red: #277 retyped refresh() and a literal test pinned its old... | good |  |
| #292 | Probe cross-station containment inside a route's helpers, and record F3 | live but not fixed (DEV-ONLY for Academic; Enterprise leak) | F3 incomplete: report_routes._station_names() lists every workspaces/ dir and both /preview and /report/file return it as name_map; nothing leaks on Academic/Pro. Fixing it is a product fix beyond the PR's scope. |
| #298 | Measure both selection levers: neither raises top-1 pose accuracy | live but not fixed (CHANGES-PUBLISHED-FIGURES; OWNER-DECISION) | Docs-only: selection-levers README says 'neither lever gains a complex on any arm' but its own paired list shows gains (true only as net), and 'three arms' though the repeat is bit-identical. Statistics recomputed and match. Wording of a published write-up: do not edit. |
| #304 | Put eight first-hour findings into the product, and list where every on... | live but not fixed (other chat's PR; COSMETIC) | OPEN at 408283e (other chat); listed, never edited. Wrong mechanism in its body: the real defect is shipped CLI_QUICKSTART telling Windows users to run an unshipped script; stale 'Port 8000 still in use' wording; 'from tests._bash' import outlier. |
| #305 | Derive a published figure's framing from the set it describes, not from... | live but not fixed (other chat's PR; OWNER-DECISION) | OPEN, head c62bff3 when checked (other chat); listed, never edited. Unmeasured held-out entry coupled with open #308; latent evaluated-count issue; new 50.0% (10/20) headline beside 52.6%; publishes tuning-subset rates the split file says must not be published; new links will fail #306's gate. |
| #306 | Make every page a customer pack ships resolve inside the pack | live but not fixed (other chat's PR; DEV-ONLY) | OPEN, head 68a79f7 when checked (other chat); listed, never edited. Removing doc pages breaks six string-pinned tests (merge-check red); OWNER-DECISION: it newly ships VALIDATION.md (published accuracy figures) in every tier's pack. |

Count check (computed by script over the table above): good 112 + fixed 14 + live but not fixed 49 + couldn't tell 3 = 178 (must be 178).

Verdicts that carry a flag: OPUS-5-PAIR-IN-PROGRESS = #156, #162; couldn't tell = #83, #109, #157;
fixed = #18, #24, #28, #31, #78, #79, #81, #113, #136, #143, #145, #176, #200, #268 (14 PRs, 17 branches).

## Fix branches (all local, all unpushed, parent `408283e`)

| unit | branch | head | covers |
|---|---|---|---|
| 81 | `claude/audit-81-errornotice` | `993f419` | #81 |
| 81b | `claude/audit-81b-upload-errors` | `49ce46b` | #81 (upload errors) |
| 268 | `claude/audit-268-firsthour-null` | `5cb4503` | #268 |
| 268b | `claude/audit-268b-header-substring` | `fb59851` | #268 (stacked on 268: merge 268 first) |
| 145 | `claude/audit-145-backup-hidden` | `b302dd1` | #145 |
| 31 | `claude/audit-31-wizard-revisit` | `4b93daa` | #31 |
| 200 | `claude/audit-200-gnina-sort` | `31ef9d4` | #200 |
| 200c | `claude/audit-200c-results-sort-reset` | `272be11` | #200 (sort reset) |
| 79 | `claude/audit-79-update-env` | `4702ca7` | #79 |
| 18 | `claude/audit-18-remember-key-doc` | `e15cfa1` | #18 |
| 113 | `claude/audit-113-methods-flex` | `664e45c` | #113 |
| 176 | `claude/audit-176-medchem-engine` | `b572b40` | #176 |
| 143 | `claude/audit-143-docs-gnina-cpu` | `d4eb287` | #143 |
| 24 | `claude/audit-24-sdf-cap-note` | `cb32560` | #24 |
| 28 | `claude/audit-28-startsh-comments` | `792166a` | #28 |
| 78 | `claude/audit-78-incompleteread` | `adbd20c` | #78 and #136 (test) |
| 78b | `claude/audit-78b-update-check` | `62c0759` | #78 (stacked on 78: merge 78 first) |

Per the ledger, every branch was reported satisfactory by its reviewing chat ("overseer") on the
head shown. An integration tree (all 17 merged, detached HEAD 08f7989, 45 files +3799/-115 vs
408283e) was built so the tests can be run once on all of them. Per the ledger's last entries for each unit, the fixers and
overseers all said the main session must run the real tests; nobody had.

## Excluded, so nobody re-checks them

Totals: 178 checked + 10 merge-check PASS + 16 reviewed by a doc that ran something
+ 103 docs-only = 307 = every PR from #1 to #307 (confirmed by script: no PR is in two sets).

- **10 merge-check PASS (the gate ran the tests on them):** #281, #282, #283, #289, #290, #291, #293, #294, #302, #307.
- **16 reviewed by a document that RAN something:** #55, #97, #98, #99, #100, #101, #102, #103, #106, #108, #110, #111, #225, #237, #266, #284.
- **103 docs-only PRs** (every changed path is a .md or .txt file or lies under docs/; derived by script from
  the PR file lists; hooks, settings and tests count as code, so they are not here): #53, #63, #65, #66, #67, #68, #82, #107, #118, #119, #120, #121, #122, #124, #128, #129, #130, #133, #134, #141, #146, #148, #149, #152, #153, #174, #177, #179, #180, #181, #182, #186, #190, #192, #193, #194, #195, #196, #197, #202, #203, #204, #205, #206, #208, #209, #210, #211, #213, #214, #215, #216, #217, #218, #221, #222, #223, #224, #226, #231, #233, #234, #235, #236, #238, #239, #240, #241, #242, #244, #245, #246, #247, #248, #249, #250, #251, #253, #256, #257, #258, #260, #261, #262, #263, #264, #265, #267, #270, #276, #278, #279, #285, #286, #287, #288, #295, #296, #297, #299, #300, #301, #303.
- **After #307:** out of scope (for example #308 was only mentioned where it couples to #305).

## Disclosures

- **Second checkers.** Rounds 1 to 9 each re-checked two batches: 1 = batches 1+2, 2 = 3+4, 3 = 5+6, 4 = 7+8,
  5 = 9+10, 6 = 11+12, 7 = 13+14, 8 = 15+16, 9 = 17+18 (part A: the claimed mistakes re-read fresh; part B:
  blind re-checks of some GOODs). Their overturns forced redo batches: a GOOD overturned
  in batches 1 (#79), 4 (#140), 5 (#159), 7 (#78) and 8 (#94) led to a redo of those batches by a fresh
  checker. Round 10 re-checked the redo claims from batches 1, 4, 5 and 7 plus blind GOODs
  (#127, #144, #125, #275, #163, #131); round 11 re-checked redo batch 8 (#94, #81 siblings, #88, #85,
  #92, #109 and blind #84, #93, #95). Rounds 5 to 11 overturned no GOOD.
- **Pair 6 judgment call.** Round 6 found new live siblings on #172 (a Streamlit licence warning, stale
  wording) and #200 (the GNINA sort). They were recorded as siblings and the two verdicts were not
  redone.
- **Ledger contradictions found while writing this page:** #83 (redo says GOOD; first round and the
  pair-1 second check say a confirmed cosmetic difference); #142 (pair-2 second check confirmed a
  stereo-label loss; the redo is silent on it); #159 (first-round GOOD, overturned by round 3, redo said
  GOOD again, round 10 said live: this page follows round 10); #109 (redo says GOOD but unproven, earlier
  rounds could not tell: recorded as couldn't tell).
- **Second checker 11 touched Docker by accident.** A stub-docker harness had its PATH mangled, so the
  real docker ran: `docker image inspect docking-pro:1.0.4` and `docker run --rm --entrypoint ls
  docking-pro:1.0.4 /app/web/dist/assets` (the second listed x5 in the ledger), with no suite lock taken. Read-only, `--rm`,
  nothing written, no state left. It also listed WSL distros and processes.
- **Owner-decision items (not decided here):** wording or figures in published validation material
  (#159, #155, #298, and the open #305/#306; #25's box-centre attribution; #143's superseded 78.9% caveat);
  the browser default for "Remember this device" (#18) and the pK-in-Docking_Score column (schema, #200);
  whether the exported SMILES column keeps meaning "parent" and the descriptors-on-parent change (#142);
  names under 3 characters in the report preview, left open by the owner (#74); H-bond label threshold
  (#3); UX of the latest-run default (#23b); flexible-docking keys on the single-job API (#178); the
  update client's refused GitHub CDN redirect (#87); install-wide admin audit events (#14);
  defaults on updated installs (#9); the unforwarded env names and UPDATE_CHANNEL (#79). Owner-only:
  publishing a first release (#116) and the parked support mailbox (#117).
- **How every verdict was reached:** by reading `origin/main` and merge diffs plus light probes (small
  Python/node scripts, stand-in runners, raw-socket servers, PowerShell 5.1 probes). No pytest, vitest or
  docker run of the checked PRs or of the fixes had happened when this was drafted; the run requests
  in the ledger (container legs, the GPU build, cargo test, real browsers) were not run. Rust PRs
  (#15, #32) were read-verified only.
- **Fixer and overseer limits.** Each unit's fixer and overseer said the real tests still have to run on
  main (with/without legs for the fix, the neighbouring tests, `tsc` and a web build, and
  the merge gate). Several units ship tests that must fail without the fix; none of that has been seen red or green yet.
- **#162/#156.** The first attempt (Opus 5.6 subagents) was stopped by the bio safety flag; a second
  pair was started by the user's approval at about 22:16 UTC. Right after the start both read as Sonnet 5.5; a
  switch to Opus 5 was requested and applies from their next turn. The ledger records no plan or commit
  from that pair when this page was drafted.
- **Stacking:** merge unit 268 before 268b and unit 78 before 78b (78b alone is a NameError on the first truncated read).

> **THIS IS A SNAPSHOT OF 2026-12-21, NOT A CURRENT TRACKER. DO NOT QUOTE ITS COUNTS AS CURRENT.**
>
> It was produced on 2026-12-21 against `origin/main` at `85cd075`, over **PRs #1–#34 only**.
> Main has moved by roughly 200 merged PRs since. Its "45 covered / 99 open-PR / 15 no-PR"
> split therefore describes 2026-12-21 and nothing after it, which is agenda §4.11's standing
> warning about this exact file. Until it is rebuilt, the honest answer to "is this area
> finding still open?" is **unknown**.
>
> **Why it is here.** Until 2026-12-29 this file lived only in the user-level projects folder
> (`C:/Users/Admin/.claude/projects/C--Users-Admin-AppData-Local-DockingProBuild-repo/tools/`)
> and had **never been committed on any ref** — verified with
> `git log --all --diff-filter=AD -- '*FINDINGS_COVERAGE*'` returning empty, against the control
> that grepping main's tree for "findings" does return `docs/reviews/HANDOVER-B-open-findings.txt`,
> so the empty result is absence and not a broken probe. CLAUDE.md records that three chats have
> already concluded the tooling in that folder was lost. It is committed here, unchanged below
> this header, so there is no fourth. The original file is left in place and untouched.
> Committed by MASTER 5 at main `3e1a1d1`.
>
> **A rebuild must check ancestry, which this snapshot does not.** The repository was re-rooted:
> `old-main` shares no merge base with `main`, so a PR number says nothing about whether its
> commit is in the tree you are running — and **#1–#34 is exactly the range this file covers**.
> Verified at main `a431471`, with `git rev-parse --verify` run on each ref first (a missing ref
> fails in the direction of an answer) and main's own tip as a positive control: #1's merge
> `681c91a` is **not** an ancestor of main, while #4's `2689eff` **is**. A row reading "covered
> by a merged PR" whose merge is not in main is worse than one reading open, because it stops
> anyone looking. Rebuilding this file is agenda item **A6**.

# Findings coverage: review findings vs pull requests

Produced 2026-12-21 by a read-only pass over `docs/reviews/00-summary.md`, the 16 area files and `gh pr list --state all` (34 PRs: #1-#34). No file in the repo was changed, no test was run, no PR was commented on. `origin/main` was at `85cd075` when read.

**Method.** A PR "claims" a finding only where its body says it fixes or closes it. A bare mention (e.g. "11#7 is not in scope", "08#4 is left alone") is *not* a claim. Plan-PR numbers ("PR 12", "PR 17") are the roll-up §4 numbering, not GitHub numbers; they are mapped to GitHub numbers below. Where two readings of a PR body were possible I read the body, and for three findings I also opened the PR's branch (read-only `git grep` / `git show`).

## 0. Counts

| | Critical (7) | High (70) | Medium (82) | Total (159) |
|---|---|---|---|---|
| Covered by a merged PR | 4 | 26 | 15 | 45 |
| Covered only by an open PR | 3 | 42 | 54 | 99 |
| No PR at all | 0 | 2 | 13 | 15 |

No PR is in state `closed` with a claim: #2 and #3 (closed, unmerged) cite no finding.

Note: the brief said nine merged PRs. GitHub shows **11 merged**: seven review PRs (#5, #8, #10, #13, #16, #17, #28) and four that cite no finding (#1, #4, #29, #30). 21 are open, 2 are closed unmerged (#2, #3).

## 0b. GitHub PR number vs roll-up plan number

| GitHub | State | Plan PR / group | Title |
|---|---|---|---|
| #1 | merged | - | chore: add Cursor reliability setup |
| #2 | closed | - | fix: port PC science and professor-handoff checks |
| #3 | closed | - | fix: type PLIP figures as H-bond ≤3.5 Å vs aromatic packing |
| #4 | merged | - | Build Linux desktop bundles from WSL; packs find them |
| #5 | merged | PR 1 (D1) | Station isolation: resolve the station from the ContextVar, not the env var (D1) |
| #6 | open | PR 2 (D2) | Fix GNINA score direction: CNN affinity is higher-is-better (cluster D2) |
| #7 | open | PR 3 | Compliance retention: never lose audit events, e-signatures or held runs (10#1, 10#2, 10#3) |
| #8 | merged | PR 4 | PR 4: docking hangs and stale conjugates (07#1, 07#11, 07#3, 07#4, 07#7, 07#12) |
| #9 | open | PR 5 | PR 5: Upgrade safety (review 16#1-16#4) |
| #10 | merged | PR 6 (D3+D7) | PR 6: Path containment — central name validator + rel() containment (D3, D7) |
| #11 | open | PR 8 | PR 8: SSRF and credential forwarding (11#1-#4) |
| #12 | open | PR 9 | PR 9: Export correctness (03#2, 03#3, 03#4, D8) |
| #13 | merged | PR 7 (D5+D4) | PR 7: Run lock and cancel — per-run lock owner and per-run cancel state (D5, D4) |
| #14 | open | PR 10 | PR 10: Auth and SCIM — atomic last-Admin guard, SCIM role safety, audit station checks, API-key |
| #15 | open | PR 11 | PR 11: Desktop trust — async session IPC, install-id check, server-URL validation, keyring-firs |
| #16 | merged | PR 12 | PR 12: Web — no previous-station data after a station switch |
| #17 | merged | PR 13 | PR 13: Web — what the Run, Setup and Ligands pages show is what is saved and run |
| #18 | open | PR 14 | PR 14: Web — sign-in and API key changes cannot leak one user's state to another |
| #19 | open | - (follow-ups, no finding) | Follow-ups: Windows cancel, custom_pdb_path containment, SSO token-exchange redirect |
| #20 | open | PR 15 | Run lifecycle: cancel lands, live runs are spared, RMSD runs, uploads dock (06#1-06#5, 11#12) |
| #21 | open | PR 18 | Validation and interactions: correct checks, directional contacts (PR 18) |
| #22 | open | PR 16 | PR 16: Streamlit — gate destructive result actions, save station access explicitly |
| #23 | open | PR 17 | PR 17: scope PLIP analysis and pharmacophore filters to the run that produced them |
| #24 | open | PR 19 | PR 19: bound the API's memory, disk and threads |
| #25 | open | PR 21 | Geometry and prep: keep modified residues, read real scores, centre the box (PR 21) |
| #26 | open | PR 22 | Cloud, licensing and batch: build-marker bypass, result overwrite, plaintext license key, unver |
| #27 | open | PR 24 (05#3 split out) | 05#3: load the example into a station of its own instead of over the user's targets, compounds  |
| #28 | merged | PR 23 | Release tooling: stop running .env as code, check the real SPA, honour the pin (PR 23) |
| #29 | merged | - | Tests: run the bash we found, not the WSL launcher |
| #30 | merged | - | tests: stop the process-wide cancel flag leaking between tests |
| #31 | open | PR 24 part (web) | Web UI: stale Hits filters, a re-run wizard completion, a stale ligand set |
| #32 | open | PR 24 part (desktop) | Desktop: a cancelled quit no longer strands the app, and sign-in survives a stray connection |
| #33 | open | PR 24 part (API/identity) | API and identity: truncated screening export, replayable id_token, SCIM seat race |
| #34 | open | PR 24 part (workflow/export) | Workflow and export: lost config edits, wrong-run ELN push, misplaced archive |

Plan PR 20 (error handling and disclosure) has **no GitHub PR at all**; see list 1.

## 1. Findings with no PR at all (the deliverable)

**15 findings.** Ordered critical, high, medium; within severity by id. "Conf" is the area file's own confidence. Location is the roll-up's `Where` column (paths relative to `src/docking_pro/` unless shown).

### Critical (0)

None. Every critical finding has a PR.

### High (2)

| ID | Finding | Where | Conf | Remark |
|---|---|---|---|---|
| 07#6 | GNINA pose-table regex matches across line breaks; fewer than 5 numeric columns misparses and the CSV sorts worst-first | `pipeline/gnina_engine.py:54-57, 210-213, 635-636` | plausible | PR #6 deliberately excludes it (needs a real GNINA table) |
| 10#4 | AWS Batch results are never uploaded, so a successful job reports failed or imports stale local results | `cloud/aws_batch.py:196-224`, `batch/queue_runner.py:497-513` | plausible | PR #9 says plan-PR 22 will settle it; PR #26 does not list it |

### Medium (13)

| ID | Finding | Where | Conf | Remark |
|---|---|---|---|---|
| 02#7 | One job-store write error in the worker's error path kills the worker thread; all queued jobs stall | `api/server.py:679-687, 799-808` | plausible |  |
| 02#9 | `GET /jobs/{id}/results` returns the raw job error in `warning`, bypassing the N-009 redaction | `api/server.py:1483-1484` | confirmed |  |
| 02#10 | Job-store exception handlers return absolute server paths and OS error text to callers | `api/server.py:1143-1149`, `job_store.py:41-44` | confirmed |  |
| 04#10 | ELN push audit event records the server identity instead of the API caller, and stores the raw vendor error | `api/eln_station_routes.py:321`, `integrations/eln/dispatch.py:198-207` | confirmed |  |
| 06#12 | A malformed PDB makes dry-run raise instead of reporting an error — HTTP 500 on validate/submit | `pipeline/dry_run.py:95-96, 150-151, 315, 443` | plausible |  |
| 07#8 | `--pH` is not an Open Babel option: the protonation fallback ignores the requested pH while the manifest claims it applied | `pipeline/protein_prep.py:688, 707` | plausible |  |
| 08#8 | PLIP temp files shared between ligands with a common prefix; the cleanup glob deletes another analysis's pose files | `pipeline/analysis.py:429-433, 525-532` | plausible |  |
| 08#9 | `generate_summary_report` raises `TypeError` instead of reporting a failed ligand | `pipeline/analysis.py:1056-1065` | plausible |  |
| 09#1 | Native-ligand residue name written unescaped into the portable ChimeraX script (script injection) | `viz/chimerax_export.py:290-300` | confirmed |  |
| 09#2 | Publication figures use pyplot's process-global current figure from concurrent request threads | `viz/publication_plots.py:221-249 et al.` | plausible | PR #5 says D1 fix removes the "cause behind" it, but 09#2 is a separate pyplot-global-figure bug |
| 09#5 | Native-ligand extraction and pose conversion write fixed-name temp files in the shared station dir; `save_redocking_result` is an unlocked read-modify-write | `validation/receptor_validation.py:442-462, 376-388` | plausible |  |
| 09#10 | `ligand_2d` assumes `RemoveHs` strips every hydrogen; the unguarded bond loop mislabels atom ids or raises `IndexError` | `viz/pose_interactions.py:751-785` | plausible |  |
| 10#9 | Audit-trail verification checks only the last line and doesn't bind the record to the run requested | `compliance/audit_trail.py:221-252` | confirmed |  |

### Near-misses in list 1

- **07#6** (high, plausible): PR #6 states it is excluded on purpose; the fix needs a real GNINA `--cnn_scoring none` table nobody could capture. PR #6 says "should be its own PR once one is captured". Nothing has been opened.
- **10#4** (high, plausible): PR #9 says it "stays plausible for PR 22", but PR #26 (plan-PR 22) does not list it. It falls between the two. Roll-up §3d calls it one of the two worth settling first.
- **09#2** (medium): PR #5 says the D1 fix "also removes the cause behind the station-bleed symptoms referenced in 09#2". The roll-up lists 09#2 as its own bug (publication figures use pyplot's process-global current figure), which a ContextVar fix cannot touch. Treat as uncovered.
- Plan PR 20 "Error handling and disclosure" (02#9, 02#10, 06#12, 08#9, 09#1, 09#10, 04#10, 10#9) was never started: all eight are in the table above.

## 2. Findings claimed by a PR that is still open, grouped by PR

**#6** (PR 2 (D2)) - Fix GNINA score direction: CNN affinity is higher-is-better (cluster D2): 03#6 (H), 03#8 (M), 08#1 (C), 08#2 (C)

**#7** (PR 3) - Compliance retention: never lose audit events, e-signatures or held runs (10#1, : 10#1 (C), 10#2 (H), 10#3 (H)

**#9** (PR 5) - PR 5: Upgrade safety (review 16#1-16#4): 16#1 (H), 16#2 (H), 16#3 (H), 16#4 (H)

**#11** (PR 8) - PR 8: SSRF and credential forwarding (11#1-#4): 11#1 (H), 11#2 (H), 11#3 (M), 11#4 (M)

**#12** (PR 9) - PR 9: Export correctness (03#2, 03#3, 03#4, D8): 03#2 (H), 03#3 (H), 03#4 (H), 03#5 (H), 11#14 (M), 14#6 (H)
  - 11#14: not cited in PR #12; its own code carries the fix (`_is_cleared_pose`, results_policy.py) and PR #23 says "PR #9 already fixes it" (plan-PR 9 = GitHub #12)
  - 14#6: partial: the "different run's file" fallback (14#6a) is left as a follow-up in the PR

**#14** (PR 10) - PR 10: Auth and SCIM — atomic last-Admin guard, SCIM role safety, audit station : 01#2 (H), 01#3 (M), 01#4 (M), 01#6 (M), 05#5 (M), 15#6 (M)

**#15** (PR 11) - PR 11: Desktop trust — async session IPC, install-id check, server-URL validatio: 12#1 (H), 12#2 (H), 12#5 (M), 12#6 (M)

**#18** (PR 14) - PR 14: Web — sign-in and API key changes cannot leak one user's state to another: 13#2 (H), 13#5 (M), 13#6 (M), 13#7 (M), 13#10 (M)

**#20** (PR 15) - Run lifecycle: cancel lands, live runs are spared, RMSD runs, uploads dock (06#1: 06#1 (H), 06#2 (H), 06#3 (H), 06#4 (H), 06#5 (M), 11#12 (H)

**#21** (PR 18) - Validation and interactions: correct checks, directional contacts (PR 18): 09#3 (H), 09#4 (M), 09#6 (M), 09#7 (M), 09#8 (M), 09#9 (M)

**#22** (PR 16) - PR 16: Streamlit — gate destructive result actions, save station access explicit: 15#1 (H), 15#3 (H), 15#5 (M)

**#23** (PR 17) - PR 17: scope PLIP analysis and pharmacophore filters to the run that produced th: 08#3 (H), 08#4 (H), 08#5 (H), 08#6 (M), 08#7 (M), 11#8 (H), 11#9 (M), 11#13 (M), 11#16 (M)

**#24** (PR 19) - PR 19: bound the API's memory, disk and threads: 02#2 (H), 02#3 (H), 02#5 (M), 02#6 (M), 02#8 (M), 03#9 (M), 03#10 (M), 11#15 (M)

**#25** (PR 21) - Geometry and prep: keep modified residues, read real scores, centre the box (PR : 07#2 (H), 07#5 (H), 07#9 (M), 07#10 (M), 07#13 (M), 07#14 (M), 07#15 (M), 08#10 (M)

**#26** (PR 22) - Cloud, licensing and batch: build-marker bypass, result overwrite, plaintext lic: 04#6 (H), 04#7 (M), 10#5 (H), 10#6 (H), 10#7 (H), 10#8 (M), 10#10 (M)

**#27** (PR 24 (05#3 split out)) - 05#3: load the example into a station of its own instead of over the user's targ: 05#3 (H)

**#31** (PR 24 part (web)) - Web UI: stale Hits filters, a re-run wizard completion, a stale ligand set: 13#9 (M), 14#7 (H), 14#8 (M)

**#32** (PR 24 part (desktop)) - Desktop: a cancelled quit no longer strands the app, and sign-in survives a stra: 12#3 (M), 12#4 (M)

**#33** (PR 24 part (API/identity)) - API and identity: truncated screening export, replayable id_token, SCIM seat rac: 01#5 (M), 01#7 (M), 05#4 (M)

**#34** (PR 24 part (workflow/export)) - Workflow and export: lost config edits, wrong-run ELN push, misplaced archive: 03#7 (M), 04#5 (H), 06#13 (M), 11#5 (M), 11#7 (H), 11#10 (M), 15#7 (M)
  - 04#5: not cited by id; PR #34 fixes workflow/ensemble_io.py, the one function D6 names (04#5 + 11#10), by extracting to staging and swapping in only after validation

(C = critical, H = high, M = medium.) Findings with a claim in *both* an open and a merged PR are not repeated here; none exist except the notes below.

Findings that appear in this list only (open PR, nothing merged): 99. Open critical: 08#1, 08#2, 10#1.

### Merged-PR coverage, for completeness

- **#5** (PR 1 (D1)): 01#1, 02#1, 03#1, 04#1, 05#2
- **#8** (PR 4): 07#1, 07#3, 07#4, 07#7, 07#11, 07#12
- **#10** (PR 6 (D3+D7)): 04#2, 04#3, 04#9, 05#1, 06#6, 11#6, 11#11, 15#4
- **#13** (PR 7 (D5+D4)): 02#4, 04#4, 04#8, 06#7, 06#8, 06#9, 06#10, 06#11, 15#2
- **#16** (PR 12): 13#1, 13#3, 13#4, 13#8, 14#1, 14#2, 14#9
- **#17** (PR 13): 14#3, 14#4, 14#5, 14#10
- **#28** (PR 23): 16#5, 16#6, 16#7, 16#8, 16#9, 16#10

## 3. PRs that cite no finding, or cite one that does not exist

- Ids cited in any PR title or body that are **not in the review**: **none** - every `NN#N` token in every PR resolves to a real finding.

- PRs citing **no finding id**:
  - #1: Cursor reliability setup (merged, tooling)
  - #2: closed, unmerged; "port PC science and professor-handoff checks"
  - #3: closed, unmerged; PLIP figure typing
  - #4: Linux desktop bundles from WSL (merged, tooling)
  - #19: open; three follow-ups left by merged PRs #8, #10, #11 (Windows cancel/timeout, `custom_pdb_path` containment, SSO token-exchange `client_secret` replay on redirect). Real extra work, in none of the 159, written up as "unassigned" in HANDOVER-2026-12-15.md
  - #29: merged, test harness (`bash` resolves to the WSL launcher)
  - #30: merged, test harness (process-wide cancel flag leaking between tests)

- **Extra work inside PRs that do cite ids** (not in the review, called out by the PR itself): #7 also fixes `set_legal_hold`/`clear_legal_hold` overwriting an unreadable store and `is_on_hold` ignoring station-wide holds for oddly named runs; #6 also fixes four callers the review did not list (`report_export.sort_export_dataframe`, `matrix_results`, `ui/app._load_affinity_ranking`, `ui/components/run_comparison`); #10 hardens other name globs in passing; #12 validates `selected_run_id` on extra routes; #16 wraps the Ligands page too; #24 changes 03#10 from "cap" to "stop writing the copy" (the user decided, see memory).
- **Naming trap worth catching.** Bodies mix GitHub numbers and plan numbers. PR #23's body says 11#14 is fixed by "PR #9 ... and #9 merges ahead of this branch"; GitHub #9 is *Upgrade safety*. The fix is in GitHub **#12** (plan-PR 9). Also #20 cites `docs/reviews/11-integrations.md`; the file is `11-integrations-workflow.md`. Neither is a finding-id error, but a reader following either by number lands on the wrong PR/file.
- 11#7 and 08#4 are each *named* by a merged PR as someone else's job (#5, #8) and are only claimed by an open PR (#34, #23). If those two open PRs stall, the merged PRs' "scheduled for a later PR" is the only record.

## 4. Dropped, needs-a-repro and critical-in-repro cross-checks

- **Dropped during verification (41).** The roll-up gives no ids for them and the area files describe them in prose. No PR cites any of them by id, and I found no PR that obviously fixes one. Nearest thematic neighbours, none the same defect: PR #19 item 1 (Windows cancel via `taskkill`) vs the area-06 dropped "`is_process_alive` on Windows" (different function); PR #6 explicitly leaves the dropped `vs_metrics` alias ordering alone. **No dropped finding has a PR.**
- **Critical findings in the needs-a-repro list (§3): none.** All seven criticals are `confirmed` and none appears in §3; all seven have a PR (03#1/04#1 via #5 merged; 07#1/07#11 via #8 merged; 08#1/08#2 via #6 **open**; 10#1 via #7 **open**).
- Findings the roll-up table marks `plausible`: **27** (the text of §3 says 29, and §3 names 38 distinct ids because its group d also lists several items the table marks confirmed). The counts disagree inside the roll-up itself; nothing here depends on which is right.
  - Plausible **with** a PR (17): 01#5 (#33, open), 01#7 (#33, open), 02#4 (#13, merged), 03#7 (#34, open), 04#3 (#10, merged), 04#9 (#10, merged), 05#5 (#14, open), 06#4 (#20, open), 06#6 (#10, merged), 08#4 (#23, open), 08#5 (#23, open), 10#8 (#26, open), 11#5 (#34, open), 11#9 (#23, open), 13#3 (#16, merged), 15#6 (#14, open), 15#7 (#34, open)
  - Plausible **without** a PR (10): 02#7, 06#12, 07#6, 07#8, 08#8, 08#9, 09#2, 09#5, 09#10, 10#4
  - The two the roll-up says to settle first: **10#4** has no PR (see list 1); **16#2** has one (#9, open) and the PR records that GPU customers exist today, so 16#2 is confirmed in practice.
- §3d also names confirmed-but-deployment-dependent items (e.g. 16#1, 16#8, 12#4, 11#5, 09#4); all have PRs.

## 5. Below-cap items (no ids; outside the 159)

The roll-up notes below-cap items in areas 03, 07, 09, 11, 14, 16. They have no ids, so they cannot be matched mechanically. By reading, and without verifying the code:

- **Probably covered:** 07 below-cap "conjugate files named from raw `ligand_name`" by merged PR #10 (it says it covers "the 07 below-cap covalent-prep item" under D3); 14 below-cap "dashboard per-ligand score keeps the first row" is 03#8, in open PR #6.
- **No PR found for any of:** 07 - no timeout on `run_external_command`/`run_system_command`; last receptor-prep tier returns success without checking a PDBQT was written; P2Rank CSV without centre columns gives a pocket at the origin; covalent CSV written only after the whole batch; `mk_prepare_ligand.py` has no timeout; conjugate SDF never invalidated. 03 - methods/med-chem pack label with the latest run; pack embeds every publication figure; ADMET dedupe by `Name`; arbitrary `proteins/raw/*.pdb` fallback; SDF/PyMOL export for an older run falls back to the latest pose file.  11 - `import_station_zip` caps only the compressed size. 14 - histogram `Math.min/max` spread; EULA gate skipped on any load error; beginner "Selected pose" substring match; Export-page PyMOL target from the previous scope. 16 - `open.bat` `:fail` paren bug, 32-bit disk-guard compare, `start.bat` `%CD%` in a block, `backup-projects.bat` apostrophe, `assert-customer-pack.sh` Ed25519 needle, dev-host compose LAN bind.
- Worth a human look from this appendix: the two with data-loss or false-success shape - 07 "last receptor-prep tier returns success without checking a PDBQT was written" and 14 "EULA/privacy gate skipped on any load error".

## 6. Coverage table (all 159)

`state` = best state across claiming PRs. Merged beats open.

| ID | Sev | Conf | PR | State | Note |
|---|---|---|---|---|---|
| 01#1 | H | confi | #5 | merged |  |
| 01#2 | H | confi | #14 | open |  |
| 01#3 | M | confi | #14 | open |  |
| 01#4 | M | confi | #14 | open |  |
| 01#5 | M | plaus | #33 | open |  |
| 01#6 | M | confi | #14 | open |  |
| 01#7 | M | plaus | #33 | open |  |
| 02#1 | H | confi | #5 | merged |  |
| 02#2 | H | confi | #24 | open |  |
| 02#3 | H | confi | #24 | open |  |
| 02#4 | H | plaus | #13 | merged |  |
| 02#5 | M | confi | #24 | open |  |
| 02#6 | M | confi | #24 | open |  |
| 02#7 | M | plaus | - | none |  |
| 02#8 | M | confi | #24 | open |  |
| 02#9 | M | confi | - | none |  |
| 02#10 | M | confi | - | none |  |
| 03#1 | C | confi | #5 | merged |  |
| 03#2 | H | confi | #12 | open |  |
| 03#3 | H | confi | #12 | open |  |
| 03#4 | H | confi | #12 | open |  |
| 03#5 | H | confi | #12 | open |  |
| 03#6 | H | confi | #6 | open |  |
| 03#7 | M | plaus | #34 | open |  |
| 03#8 | M | confi | #6 | open |  |
| 03#9 | M | confi | #24 | open |  |
| 03#10 | M | confi | #24 | open |  |
| 04#1 | C | confi | #5 | merged |  |
| 04#2 | H | confi | #10 | merged |  |
| 04#3 | H | plaus | #10 | merged |  |
| 04#4 | H | confi | #13 | merged |  |
| 04#5 | H | confi | #34 | open | not cited by id; PR #34 fixes workflow/ensemble_io.py, the one function D6 names (04#5 + 11#10), by extracting to staging and swapping in only after validation |
| 04#6 | H | confi | #26 | open |  |
| 04#7 | M | confi | #26 | open |  |
| 04#8 | M | confi | #13 | merged |  |
| 04#9 | M | plaus | #10 | merged |  |
| 04#10 | M | confi | - | none |  |
| 05#1 | H | confi | #10 | merged |  |
| 05#2 | H | confi | #5 | merged |  |
| 05#3 | H | confi | #27 | open |  |
| 05#4 | M | confi | #33 | open |  |
| 05#5 | M | plaus | #14 | open |  |
| 06#1 | H | confi | #20 | open |  |
| 06#2 | H | confi | #20 | open |  |
| 06#3 | H | confi | #20 | open |  |
| 06#4 | H | plaus | #20 | open |  |
| 06#5 | M | confi | #20 | open |  |
| 06#6 | H | plaus | #10 | merged |  |
| 06#7 | H | confi | #13 | merged |  |
| 06#8 | H | confi | #13 | merged |  |
| 06#9 | M | confi | #13 | merged |  |
| 06#10 | M | confi | #13 | merged |  |
| 06#11 | H | confi | #13 | merged |  |
| 06#12 | M | plaus | - | none |  |
| 06#13 | M | confi | #34 | open |  |
| 07#1 | C | confi | #8 | merged |  |
| 07#2 | H | confi | #25 | open |  |
| 07#3 | H | confi | #8 | merged |  |
| 07#4 | H | confi | #8 | merged |  |
| 07#5 | H | confi | #25 | open |  |
| 07#6 | H | plaus | - | none |  |
| 07#7 | H | confi | #8 | merged |  |
| 07#8 | M | plaus | - | none |  |
| 07#9 | M | confi | #25 | open |  |
| 07#10 | M | confi | #25 | open |  |
| 07#11 | C | confi | #8 | merged |  |
| 07#12 | H | confi | #8 | merged |  |
| 07#13 | M | confi | #25 | open |  |
| 07#14 | M | confi | #25 | open |  |
| 07#15 | M | confi | #25 | open |  |
| 08#1 | C | confi | #6 | open |  |
| 08#2 | C | confi | #6 | open |  |
| 08#3 | H | confi | #23 | open |  |
| 08#4 | H | plaus | #23 | open | merged PR #8 deliberately left it; fixed by #23 |
| 08#5 | H | plaus | #23 | open |  |
| 08#6 | M | confi | #23 | open |  |
| 08#7 | M | confi | #23 | open |  |
| 08#8 | M | plaus | - | none |  |
| 08#9 | M | plaus | - | none |  |
| 08#10 | M | confi | #25 | open |  |
| 09#1 | M | confi | - | none |  |
| 09#2 | M | plaus | - | none |  |
| 09#3 | H | confi | #21 | open |  |
| 09#4 | M | confi | #21 | open |  |
| 09#5 | M | plaus | - | none |  |
| 09#6 | M | confi | #21 | open |  |
| 09#7 | M | confi | #21 | open |  |
| 09#8 | M | confi | #21 | open |  |
| 09#9 | M | confi | #21 | open |  |
| 09#10 | M | plaus | - | none |  |
| 10#1 | C | confi | #7 | open |  |
| 10#2 | H | confi | #7 | open |  |
| 10#3 | H | confi | #7 | open |  |
| 10#4 | H | plaus | - | none |  |
| 10#5 | H | confi | #26 | open |  |
| 10#6 | H | confi | #26 | open |  |
| 10#7 | H | confi | #26 | open |  |
| 10#8 | M | plaus | #26 | open |  |
| 10#9 | M | confi | - | none |  |
| 10#10 | M | confi | #26 | open |  |
| 11#1 | H | confi | #11 | open |  |
| 11#2 | H | confi | #11 | open |  |
| 11#3 | M | confi | #11 | open |  |
| 11#4 | M | confi | #11 | open |  |
| 11#5 | M | plaus | #34 | open |  |
| 11#6 | H | confi | #10 | merged |  |
| 11#7 | H | confi | #34 | open | PR #5 says "not in scope"; fixed by #34 |
| 11#8 | H | confi | #23 | open |  |
| 11#9 | M | plaus | #23 | open |  |
| 11#10 | M | confi | #34 | open |  |
| 11#11 | M | confi | #10 | merged |  |
| 11#12 | H | confi | #20 | open |  |
| 11#13 | M | confi | #23 | open |  |
| 11#14 | M | confi | #12 | open | not cited in PR #12; its own code carries the fix (`_is_cleared_pose`, results_policy.py) and PR #23 says "PR #9 already fixes it" (plan-PR 9 = GitHub #12) |
| 11#15 | M | confi | #24 | open |  |
| 11#16 | M | confi | #23 | open |  |
| 12#1 | H | confi | #15 | open |  |
| 12#2 | H | confi | #15 | open |  |
| 12#3 | M | confi | #32 | open |  |
| 12#4 | M | confi | #32 | open |  |
| 12#5 | M | confi | #15 | open |  |
| 12#6 | M | confi | #15 | open |  |
| 13#1 | H | confi | #16 | merged |  |
| 13#2 | H | confi | #18 | open |  |
| 13#3 | H | plaus | #16 | merged |  |
| 13#4 | M | confi | #16 | merged |  |
| 13#5 | M | confi | #18 | open |  |
| 13#6 | M | confi | #18 | open |  |
| 13#7 | M | confi | #18 | open |  |
| 13#8 | M | confi | #16 | merged |  |
| 13#9 | M | confi | #31 | open |  |
| 13#10 | M | confi | #18 | open |  |
| 14#1 | H | confi | #16 | merged |  |
| 14#2 | H | confi | #16 | merged |  |
| 14#3 | H | confi | #17 | merged |  |
| 14#4 | H | confi | #17 | merged |  |
| 14#5 | H | confi | #17 | merged |  |
| 14#6 | H | confi | #12 | open | partial: the "different run's file" fallback (14#6a) is left as a follow-up in the PR |
| 14#7 | H | confi | #31 | open |  |
| 14#8 | M | confi | #31 | open |  |
| 14#9 | M | confi | #16 | merged |  |
| 14#10 | M | confi | #17 | merged |  |
| 15#1 | H | confi | #22 | open |  |
| 15#2 | H | confi | #13 | merged |  |
| 15#3 | H | confi | #22 | open |  |
| 15#4 | H | confi | #10 | merged |  |
| 15#5 | M | confi | #22 | open |  |
| 15#6 | M | plaus | #14 | open |  |
| 15#7 | M | plaus | #34 | open |  |
| 16#1 | H | confi | #9 | open |  |
| 16#2 | H | confi | #9 | open |  |
| 16#3 | H | confi | #9 | open |  |
| 16#4 | H | confi | #9 | open |  |
| 16#5 | M | confi | #28 | merged | PR #9 leaves for plan-PR 23 (= #28) |
| 16#6 | M | confi | #28 | merged |  |
| 16#7 | M | confi | #28 | merged |  |
| 16#8 | M | confi | #28 | merged |  |
| 16#9 | M | confi | #28 | merged | same |
| 16#10 | M | confi | #28 | merged |  |

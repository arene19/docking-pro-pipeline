> **This is a rebuild, produced 2026-12-29 against `origin/main` @ `8e6a866` (213 merged PRs).**
> It replaces the 2026-12-21 snapshot, which is kept verbatim in §7 so the two are comparable
> without digging in git history. Agenda item **A6**.
>
> **Nothing here was run.** No suite leg, no container, no `docker build`, no lock taken — the
> brief for this item is reading only. So the strongest thing this document can say about any
> finding is *the fix is present in the tree and a named test claims it*, never *the fix works*.
> Where a disposition rests on reading rather than running, the row says so.

# Findings coverage: the 159 review findings against today's main

Derived from `docs/reviews/00-summary.md` (the roll-up's own §2 tables, which is where the 159
and the 7/70/82 split come from), the 16 area files, and every PR body in the repository
(`gh pr list --state all --limit 400`). Re-derived unchanged at three tips — `ae0ae61`,
`8b2fd41` and `8e6a866`, spanning 12 merges while this was being written: **every count and
every column below is identical at all three**, except the merged-PR total itself, which rises
with every merge and is quoted with its tip wherever it appears. Quote the structure; re-run the
totals (agenda §8d).

**Merged onto `da58f08`, one merge past the derivation tip.** That merge (#216) touches only
`CLAUDE.md` and `docs/reviews/AGENDA-2026-12-29.md` — verified by name, not assumed — so it moves
the merged-PR total to 214 and changes no row here. The totals move with every merge; the
structure does not.

**Method, unchanged from the snapshot because it is sound.** A PR "claims" a finding only where
its body says it fixes or closes it. A bare mention is not a claim — this matters more now than
it did in December, because the bodies in this repository argue with each other: #5 names 09#2,
11#7 and 15#2 only to say they are **not** its job, #6 excludes 07#6 on purpose, #9 says 10#4
"stays plausible for PR 22", and #65–#68 are docs-only PRs that cite twenty ids between them
while changing no code. A mechanical `NN#N` grep over the bodies finds
**253 PR-to-finding mentions over 158 findings**; reading each body for what it actually asserts
gives the map in §3 — **163 claims over all 159 findings, across 43 PRs** (41 once the pair that
#37 reverted is set aside). The gap between 253 and 163 is the non-claims: out-of-scope notes,
deferrals, and the docs-only PRs. 04#5 is cited by **no** PR body at all, then and
now — see its row.

## 0. The answer, in one paragraph

**All 159 findings are now claimed by a merged PR, and every one of those merges is in main's
history.** The snapshot's three-way split — 45 covered by a merged PR, 99 by an open PR only,
15 by no PR — has collapsed: the 21 PRs that were open on 2026-12-21 have all merged, and the
15 findings that had no PR each got one (#38–#55). **Zero "covered" rows fail the ancestry
check.** That is a statement about *presence*, not about correctness: see §1's four reservations
and the eight rows in §6 that are not simply closed.

## 1. Counts at main `8b2fd41`

| | Critical (7) | High (70) | Medium (82) | Total (159) |
|---|---|---|---|---|
| Claimed by a merged PR whose merge is an ancestor of main | 7 | 70 | 82 | **159** |
| Claimed only by an open PR | 0 | 0 | 0 | **0** |
| No PR at all | 0 | 0 | 0 | **0** |
| — of those, with at least one test naming the id at main | 5 | 65 | 82 | **152** |
| — with no id-citing test anywhere in the tree | 2 | 5 | 0 | **7** |

**Four reservations, none of which the table can carry.**

1. **No test was run.** "A test names the id" is a documentary fact about the tree, not evidence
   that the case passes. The project's own rule is *run it, do not reason it*; this item was
   scoped as reading only, so every row stops one step short of that, deliberately.
2. **A test naming an id can still be a source-text assertion rather than a behavioural one.**
   13#3 and 15#7 are pinned by substring assertions over `FirstRunPage.tsx` and `ui/app.py`,
   which the roll-up records as the strongest form available for those surfaces (no JS test
   runner exists in `web/package.json`; the Streamlit handler is inline in a large render
   function). Counting them beside a mutation-checked guard flatters them.
3. **"Claimed by a merged PR" is not "the defect is gone".** 07#6 is merged, present and
   explicitly **not closed** by its own PR body.
4. **The 7 rows with no id-citing test are not 7 uncovered findings, and the first count of them
   was wrong.** Six are the five D1 ids plus 04#5, whose fixes are guarded by tests that never
   name an id; the seventh is 12#1. **Both halves of this row were miscounted on the first pass**,
   in opposite directions: a `tests/` pathspec cannot see a Rust `#[cfg(test)]` module, which
   undercounted the desktop area by five, and two Python files appeared to cite 12#2 and 12#3 when
   they were using a different numbering scheme entirely (§8), which overcounted it by two. The
   pathspec is part of the instrument, and so is the assumption that an `NN#N` token means what
   you think. Corrected by reading the citing lines and the `#[cfg(test)]` offsets.

## 2. The ancestry check the snapshot lacked

The repository was re-rooted: `old-main` shares no merge base with `main`, so a PR number says
nothing about whether its commit is in the tree you are running — and #1–#34 is exactly the
range the snapshot covered.

```
At 8e6a866: 213 merged PRs → 212 merge commits are ancestors of origin/main, 1 is not.
The one that is not is #1 (681c91a), which claims no finding.
(At 8b2fd41 it was 210 → 209 + the same #1; at ae0ae61, 201 → 200 + the same #1.)
```

Run with `git rev-parse --verify` on each ref first (a missing ref makes `--is-ancestor` fail in
the direction of an answer), main's own tip as a positive control (passes) and `old-main` as a
negative control (fails). **So: 0 of the 159 "covered" rows fail the ancestry check.**

**Ancestry is necessary and not sufficient, and this repository holds the proof.** #35 (07#6)
and #36 (10#4) are MERGED, and `d43d224` and `e574356` are both ancestors of main — yet #37
reverted both. Had nothing else happened, those two rows would read "covered by a merged PR,
merge is in main" while the code was absent. What makes them genuinely covered is #38 and #40,
which re-landed the work as new commits. A second probe is therefore needed, and it is the one
below.

### 2a. The second probe: do the fix's own lines still stand?

For each of the 41 crediting PRs, every product line it added (excluding `docs/`, `tests/`,
`*.md`, lockfiles) was looked for in the same path at main, and every line it *removed* was
checked for having come back.

```
41 PRs, 5,292 added product lines: 5,248 still present (99.2%).
Per-PR survival: 39 of 41 at ≥95%; the two below are #49 (33/35, 94%) and #50 (3/6, 50%).
```

#49's two missing lines are its own, superseded by #51 on the same finding: #49 wrote the
docstring sentence "Lines removed from the end of the log are not detected" and the flat
`read_text().splitlines()` read, and #51 replaced both when it chained the lines and signed the
head. Two PRs, one finding, the later one winning — not a regression.

Control, which matters because an all-green probe proves nothing until it is shown able to go
red: the same probe aimed at the tree immediately after #37's revert (`0986934`) reports **#35
11/11 lines gone and 6/6 removed lines back** — it detects a revert when there is one.

Two signals it raised, both run down by hand:

- **#50 (04#10) at 3/6.** Not a revert: `_maybe_audit_eln_push` was reworked by the later
  `user_source` work. The fix is present in evolved form — the `user_id` parameter, `caller_user
  or resolve_run_user()`, `public_eln_error(result.error)`. Read at main.
- **#14 (01#2) reports one removed line back:** `(role, display_name, now, normalized_email)`,
  an **unguarded** role `UPDATE`. It is not #14's line returning; it is a *new* unguarded UPDATE
  that #33 added inside `provision_user_checking_seats`. See 01#2's row — it is not reachable as
  a demotion, and it is recorded because it reads exactly like the defect.
- **#40 reports two removed lines back.** False positive, and the reason is worth keeping: the
  probe matches line text, not location. `batch_csv = results_dir / "batch_results.csv"` and
  `if not batch_csv.is_file():` are at main inside `upload_results_to_s3`, a function #55 added
  later — the same two lines in a different function.

## 3. GitHub PR number ↔ roll-up plan number

Preserved from the snapshot, because the area files cross-reference the plan numbering. Every
PR below is merged and an ancestor of main.

| GitHub | plan | findings it claims | merged |
|---|---|---|---|
| #5 | PR 1 (D1) | 01#1 02#1 03#1 04#1 05#2 | 2026-12-14 |
| #6 | PR 2 (D2) | 03#6 03#8 08#1 08#2 | 2026-12-22 |
| #7 | PR 3 | 10#1 10#2 10#3 | 2026-12-22 |
| #8 | PR 4 | 07#1 07#3 07#4 07#7 07#11 07#12 | 2026-12-14 |
| #9 | PR 5 | 16#1 16#2 16#3 16#4 | 2026-12-22 |
| #10 | PR 6 (D3+D7) | 04#2 04#3 04#9 05#1 06#6 11#6 11#11 15#4 | 2026-12-14 |
| #11 | PR 8 | 11#1 11#2 11#3 11#4 | 2026-12-22 |
| #12 | PR 9 (D8) | 03#2 03#3 03#4 03#5 14#6 11#14 | 2026-12-22 |
| #13 | PR 7 (D5+D4) | 02#4 04#4 04#8 06#7 06#8 06#9 06#10 06#11 15#2 | 2026-12-14 |
| #14 | PR 10 (D9) | 01#2 01#3 01#4 01#6 05#5 15#6 | 2026-12-21 |
| #15 | PR 11 | 12#1 12#2 12#5 12#6 | 2026-12-21 |
| #16 | PR 12 | 13#1 13#3 13#4 13#8 14#1 14#2 14#9 | 2026-12-21 |
| #17 | PR 13 | 14#3 14#4 14#5 14#10 | 2026-12-21 |
| #18 | PR 14 | 13#2 13#5 13#6 13#7 13#10 | 2026-12-22 |
| #20 | PR 15 | 06#1 06#2 06#3 06#4 06#5 11#12 | 2026-12-21 |
| #21 | PR 18 | 09#3 09#4 09#6 09#7 09#8 09#9 | 2026-12-21 |
| #22 | PR 16 | 15#1 15#3 15#5 | 2026-12-21 |
| #23 | PR 17 | 08#3 08#4 08#5 08#6 08#7 11#8 11#9 11#13 11#16 | 2026-12-22 |
| #24 | PR 19 | 02#2 02#3 02#5 02#6 02#8 03#9 03#10 11#15 | 2026-12-22 |
| #25 | PR 21 | 07#2 07#5 07#9 07#10 07#13 07#14 07#15 08#10 | 2026-12-22 |
| #26 | PR 22 | 04#6 04#7 10#5 10#6 10#7 10#8 10#10 | 2026-12-21 |
| #27 | PR 24 (split) | 05#3 | 2026-12-21 |
| #28 | PR 23 | 16#5 16#6 16#7 16#8 16#9 16#10 | 2026-12-21 |
| #31 | PR 24 (web) | 13#9 14#7 14#8 | 2026-12-22 |
| #32 | PR 24 (desktop) | 12#3 12#4 | 2026-12-22 |
| #33 | PR 24 (API/identity) | 01#5 01#7 05#4 | 2026-12-22 |
| #34 | PR 24 (workflow/export) | 03#7 04#5 06#13 11#5 11#7 11#10 15#7 | 2026-12-22 |
| #35 → reverted by #37 | — | 07#6 | 2026-12-21 |
| #36 → reverted by #37 | — | 10#4 (import half) | 2026-12-21 |
| #38 | — | 07#6 (re-landed; narrows only) | 2026-12-22 |
| #39 | — | 09#5 | 2026-12-22 |
| #40 | — | 10#4 (import half, re-landed) | 2026-12-22 |
| #41 | — | 09#1 | 2026-12-22 |
| #42 | — | 08#8 08#9 | 2026-12-22 |
| #43 | — | 09#10 | 2026-12-22 |
| #44 | — | 06#12 | 2026-12-22 |
| #45 | — | 09#2 | 2026-12-22 |
| #46 | — | 07#8 | 2026-12-22 |
| #48 | PR 20 (part) | 02#7 02#9 02#10 | 2026-12-22 |
| #49, #51 | PR 20 (part) | 10#9 | 2026-12-22/23 |
| #50 | PR 20 (part) | 04#10 | 2026-12-22 |
| #55 | — | 10#4 (worker-upload half, fail-safe) | 2026-12-23 |

**Plan PR 20 ("Error handling and disclosure") was never opened as a PR and is not outstanding.**
Its eight findings — the snapshot's whole "no PR at all" medium list — landed as the one-finding
PRs #41–#51 instead. A reader looking for plan-PR 20 finds nothing and should not conclude the
work is missing.

**No PR numbered above #187 cites any of the 159.** The 26 merges since (including MASTER 4's
#188 and #189, both now merged) are licensing, compliance and tooling work that names no area
finding.

**`gh pr list` cannot see a branch with no PR, so neither can any claim map built from PR
bodies.** `git ls-remote --heads origin` was enumerated for this reason: one real branch has no
PR — `claude/bold-greider-915b1b`, one commit ahead of main, which agenda A11 records as
abandoned. Its commit message cites **no** finding id, so it changes nothing here. (CLAUDE.md
separately records that the same message's past-tense claim about `MAX_SCREENING_WORKERS`
describes a symbol that does not exist in `src/` on main at all — a reason not to mine it for
dispositions.)

## 4. Per-area disposition, and each area's own limit

**Fifteen of the sixteen area files declare no base commit**, so their findings are not locatable
by `path:line` — only by phrase. Area 01 declares `8de9b88`. That is a limit on *re-reading the
original finding*, not on the dispositions below, which were derived from PR bodies and from
main's own code; but it is why no row here cites a line number from an area file.

| area | findings | all claimed by a merged ancestor | id-citing test at main | limit on this area's row |
|---|---|---|---|---|
| 01 auth/RBAC | 7 | yes | 6 of 7 | 01#1 is D1; see that cluster. Area 01 is the only area whose base (`8de9b88`) is declared, so it is the only one whose findings could be re-read mechanically. |
| 02 API core | 10 | yes | 9 of 10 (02#1 is D1) | 02#9/02#10 are closed *as bypasses*; the redaction they now use is env-gated (`DOCKING_PRO_API_REDACT_JOBS`, defaulting to `api_rbac_active()`), so with RBAC off nothing is redacted — by design. |
| 03 results/export | 10 | yes | 9 of 10 (03#1 is D1) | 03#6/03#8 fixed the *direction* in #6; the `*_kcal_mol` **labels** were deliberately left and renamed much later by #200 (agenda §8a, which warns its "eleven sites" was never counted). |
| 04 setup/ligands/batch | 10 | yes | 8 of 10 (04#1 is D1; 04#5) | 04#5 is cited by no PR body at all; its row records what was read at main instead. |
| 05 workspace/DB | 5 | yes | 4 of 5 (05#2 is D1) | 05#2 is D1. |
| 06 pipeline orchestration | 13 | yes | 13 | 06#4's own closure is sound, but #59 records that `POST /jobs` still validates only `if payload.run_validation` — a caller that opts out validates nothing. That is a separate, filed fact, not part of 06#4. |
| 07 engines/prep | 15 | yes | 15 | **07#6 is narrowed, not closed** (§6). The roll-up's fpocket note stays unverified for want of the tool. |
| 08 analysis/chemistry | 10 | yes | 10 | 08#8's recorded confidence was deliberately left "plausible" by #53 even though #42 fixed it. |
| 09 validation/viz | 10 | yes | 10 | 09#2's closure rests partly on reading (`plt.*` absent from `viz/`), recorded as such by #61. |
| 10 licensing/compliance | 10 | yes | 10 | 10#4 took two PRs and five chats; the `s3:PutObject` question is retired, not answered — the repo ships no IAM. |
| 11 integrations/workflow | 16 | yes | 16 | 11#13's fix was reworked again by #145; 11#9's by #57 and #71. |
| 12 desktop | 6 | yes | 5 of 6, all in Rust `#[cfg(test)]` modules | **12#1 alone has no id-citing test in either language**, and no `cargo test` was run here. #32 also records three `server_config::tests` that race under parallel `cargo test` — unfixed, and CI never runs them. |
| 13 web core | 10 | yes | 10 | Every 13-area test is a source-text assertion over `.tsx`: `web/package.json` declares no test runner. |
| 14 web workflow | 10 | yes | 10 | **14#6a** — the "different run's file" fallback — was left as a follow-up by #12 and has not been tracked since (§6). |
| 15 Streamlit UI | 7 | yes | 7 | 15#7's two ordering tests assert source order, not behaviour; the roll-up calls that the strongest available for inline Streamlit code. |
| 16 release/upgrade | 10 | yes | 10 | 16#3's subject is CI, which is off until 2027-01-01 and was not read. Whether the shipped image now matches the tested image cannot be observed on this machine. |

## 5. The full 159

`PRs` = merged PRs whose bodies claim the finding; all are ancestors of main. `code` / `test` =
files at main citing the id, outside `docs/` (a `.rs` test module counts as code — §1's
reservation 4). Disposition words: **closed** = claimed, merge in main, fix lines present, an
id-citing test exists; **closed, no id-citing test** = the first three, with §1's reservation 4;
**narrowed** = the PR's own body says it does not close the finding.

| ID | Sev | PRs | code | test | disposition | note |
|---|---|---|---|---|---|---|
| 01#1 | H | #5 | 0 | 0 | closed, no id-citing test | D1. No id in code or tests; the fix is `paths.py::get_active_station` reading the ContextVar before the env var, guarded by `tests/test_paths_station_isolation.py` (5 cases, no xfail/skipif). Read here. |
| 01#2 | H | #14 | 2 | 1 | closed | #14 guards the raw role write in `upsert_user`; #33 later added `provision_user_checking_seats`, whose role UPDATE carries **no** last-Admin condition. Reachable only after `_set_role_or_http_error` has already passed, and only when the role is unchanged, so it cannot demote the last Admin on the SCIM path. Stated because the unguarded UPDATE is there and reads like the defect. |
| 01#3 | M | #14 | 1 | 1 | closed |  |
| 01#4 | M | #14 | 1 | 1 | closed |  |
| 01#5 | M | #33 | 2 | 1 | closed | Two halves (`_spend_id_token_once`, `claim_desktop_id_token`); #63 records both mutation-checked. |
| 01#6 | M | #14 | 2 | 1 | closed |  |
| 01#7 | M | #33 | 2 | 1 | closed | #33 serialises with BEGIN IMMEDIATE. **#33's body declares a known remaining hole** — the seat check inside `set_user_role` not being serialised. That hole does not hold at main: `set_user_role` opens `BEGIN IMMEDIATE` before its read (the D9 fix put it there). Whether the seat count is exact was not re-measured. |
| 02#1 | H | #5 | 0 | 0 | closed, no id-citing test | D1, as 01#1. |
| 02#2 | H | #24 | 2 | 1 | closed |  |
| 02#3 | H | #24 | 1 | 1 | closed |  |
| 02#4 | H | #13 | 1 | 2 | closed |  |
| 02#5 | M | #24 | 1 | 1 | closed |  |
| 02#6 | M | #24 | 1 | 1 | closed |  |
| 02#7 | M | #48 | 1 | 1 | closed |  |
| 02#8 | M | #24 | 2 | 1 | closed |  |
| 02#9 | M | #48 | 0 | 1 | closed | Closed as a bypass: the `warning` field now takes the same `_redact_error_text` path as the rest. That path is gated on `_api_redact_enabled()`, which defaults to `api_rbac_active()` — so with RBAC off nothing is redacted, by design, and 02#9 is no longer a *bypass* of N-009 rather than N-009 being always on. |
| 02#10 | M | #48 | 0 | 1 | closed | As 02#9: `corrupt_store_message` and the 503 helpers return a named, fixed sentence; raw text reaches the caller only while redaction is off. |
| 03#1 | C | #5 | 0 | 0 | closed, no id-citing test | D1, as 01#1. |
| 03#2 | H | #12 | 0 | 1 | closed |  |
| 03#3 | H | #12 | 0 | 1 | closed |  |
| 03#4 | H | #12 | 0 | 1 | closed |  |
| 03#5 | H | #12 | 0 | 1 | closed |  |
| 03#6 | H | #6 | 0 | 1 | closed | Direction fixed by #6; the `*_kcal_mol` **labels** were deliberately left (customer-facing schema). The rename landed later as #200 — agenda §8a, which also warns its 'eleven sites' count was never checked. |
| 03#7 | M | #34 | 1 | 1 | closed |  |
| 03#8 | M | #6 | 0 | 1 | closed | As 03#6. |
| 03#9 | M | #24 | 1 | 1 | closed |  |
| 03#10 | M | #24 | 1 | 1 | closed |  |
| 04#1 | C | #5 | 0 | 0 | closed, no id-citing test | D1, as 01#1. |
| 04#2 | H | #10 | 0 | 1 | closed |  |
| 04#3 | H | #10 | 0 | 1 | closed |  |
| 04#4 | H | #13 | 3 | 1 | closed |  |
| 04#5 | H | #34 | 0 | 0 | closed, no id-citing test | D6. Not cited by id in any PR body (the snapshot said the same) and cited in no test by id; #34 is the crediting PR by file. `extract_ensemble_zip` at main stages into `.<name>.incoming-<uuid>` and `os.replace`s, retiring the old frames rather than deleting first; `tests/test_workflow_export_group_d.py` asserts no staging dir is left. Read here. |
| 04#6 | H | #26 | 1 | 1 | closed |  |
| 04#7 | M | #26 | 1 | 1 | closed |  |
| 04#8 | M | #13 | 2 | 2 | closed |  |
| 04#9 | M | #10 | 0 | 1 | closed |  |
| 04#10 | M | #50 | 0 | 2 | closed | #50's own lines are 3/6 present: `_maybe_audit_eln_push` was reworked by the later `user_source` work. The fix is present in evolved form — `user_id` parameter, `caller_user or resolve_run_user()`, `public_eln_error(result.error)`. Read here; it is the one PR whose line-survival probe drops below 94%. |
| 05#1 | H | #10 | 1 | 1 | closed |  |
| 05#2 | H | #5 | 0 | 0 | closed, no id-citing test | D1, as 01#1. |
| 05#3 | H | #27 | 6 | 1 | closed |  |
| 05#4 | M | #33 | 1 | 1 | closed |  |
| 05#5 | M | #14 | 1 | 1 | closed |  |
| 06#1 | H | #20 | 1 | 1 | closed |  |
| 06#2 | H | #20 | 1 | 1 | closed |  |
| 06#3 | H | #20 | 1 | 1 | closed |  |
| 06#4 | H | #20 | 2 | 2 | closed |  |
| 06#5 | M | #20 | 1 | 1 | closed |  |
| 06#6 | H | #10 | 0 | 1 | closed |  |
| 06#7 | H | #13 | 3 | 2 | closed |  |
| 06#8 | H | #13 | 1 | 1 | closed |  |
| 06#9 | M | #13 | 1 | 1 | closed |  |
| 06#10 | M | #13 | 1 | 1 | closed |  |
| 06#11 | H | #13 | 2 | 2 | closed |  |
| 06#12 | M | #44 | 1 | 1 | closed |  |
| 06#13 | M | #34 | 1 | 1 | closed | #34 fixed it; #69 fixed a self-deadlock the nested lock introduced. |
| 07#1 | C | #8 | 2 | 1 | closed |  |
| 07#2 | H | #25 | 2 | 1 | closed |  |
| 07#3 | H | #8 | 1 | 1 | closed |  |
| 07#4 | H | #8 | 1 | 1 | closed |  |
| 07#5 | H | #25 | 1 | 1 | closed |  |
| 07#6 | H | #35 #38 | 1 | 1 | **narrowed** | **Narrowed, not closed, and #38's body says so.** The cross-row bleed is fixed (`POSE_ROW_RE` is line-bound). A zero-filled `--cnn_scoring none` table still has five numbers and `float(columns[2]) >= 0` reads the zeros as CNN values. Needs a machine with GNINA (CUDA binary, no pip wheel). Merged as #35, reverted by #37, re-landed as #38. |
| 07#7 | H | #8 | 1 | 1 | closed |  |
| 07#8 | M | #46 | 1 | 3 | closed |  |
| 07#9 | M | #25 | 2 | 2 | closed |  |
| 07#10 | M | #25 | 1 | 2 | closed |  |
| 07#11 | C | #8 | 1 | 1 | closed |  |
| 07#12 | H | #8 | 1 | 1 | closed |  |
| 07#13 | M | #25 | 2 | 1 | closed |  |
| 07#14 | M | #25 | 1 | 1 | closed |  |
| 07#15 | M | #25 | 1 | 1 | closed |  |
| 08#1 | C | #6 | 0 | 1 | closed |  |
| 08#2 | C | #6 | 0 | 1 | closed |  |
| 08#3 | H | #23 | 1 | 1 | closed |  |
| 08#4 | H | #23 | 2 | 1 | closed | Named as someone else's job by #8; closed by #23. |
| 08#5 | H | #23 | 1 | 1 | closed |  |
| 08#6 | M | #23 | 1 | 1 | closed |  |
| 08#7 | M | #23 | 1 | 1 | closed |  |
| 08#8 | M | #42 | 1 | 1 | closed | #42 fixed it; #53 is a docs-only record that deliberately left its recorded confidence 'plausible'. |
| 08#9 | M | #42 | 1 | 1 | closed |  |
| 08#10 | M | #25 | 1 | 1 | closed |  |
| 09#1 | M | #41 | 3 | 1 | closed |  |
| 09#2 | M | #45 | 1 | 2 | closed | #5 said its D1 fix removed 'the cause behind' it; that was never a claim on 09#2 itself. Closed by #45. #61 records the pyplot-global claim re-checked by reading: 0 `plt.*` calls in `viz/` against 6 explicit `Figure()`. |
| 09#3 | H | #21 | 1 | 2 | closed |  |
| 09#4 | M | #21 | 1 | 1 | closed |  |
| 09#5 | M | #39 | 1 | 1 | closed |  |
| 09#6 | M | #21 | 1 | 1 | closed |  |
| 09#7 | M | #21 | 1 | 1 | closed |  |
| 09#8 | M | #21 | 1 | 1 | closed |  |
| 09#9 | M | #21 | 1 | 1 | closed |  |
| 09#10 | M | #43 | 1 | 1 | closed |  |
| 10#1 | C | #7 | 0 | 1 | closed |  |
| 10#2 | H | #7 | 0 | 1 | closed |  |
| 10#3 | H | #7 | 1 | 1 | closed |  |
| 10#4 | H | #36 #40 #55 | 2 | 1 | closed | Import half: #36 (reverted by #37), re-landed as #40. Worker-upload half: #55, fail-safe. The five-chat `s3:PutObject` hold is retired — the repo ships no IAM at all (00-summary §3). |
| 10#5 | H | #26 | 4 | 5 | closed | #26 fixed it; #90, #147 and #187 touch the same licensing surface later. |
| 10#6 | H | #26 | 1 | 1 | closed |  |
| 10#7 | H | #26 | 1 | 2 | closed |  |
| 10#8 | M | #26 | 2 | 1 | closed |  |
| 10#9 | M | #49 #51 | 1 | 2 | closed | Two PRs: #49 (verify every line, bind to run) then #51 (chain lines, sign the head). |
| 10#10 | M | #26 | 1 | 1 | closed |  |
| 11#1 | H | #11 | 0 | 1 | closed |  |
| 11#2 | H | #11 | 4 | 1 | closed |  |
| 11#3 | M | #11 | 1 | 1 | closed |  |
| 11#4 | M | #11 | 2 | 1 | closed |  |
| 11#5 | M | #34 | 1 | 1 | closed |  |
| 11#6 | H | #10 | 0 | 1 | closed |  |
| 11#7 | H | #34 | 1 | 1 | closed | Named as out of scope by #5; closed by #34. |
| 11#8 | H | #23 | 1 | 1 | closed |  |
| 11#9 | M | #23 | 3 | 3 | closed | #23 fixed it conditionally on a column one writer never wrote; #57 closed that no-op. #71 later fixed the test's own fixture. |
| 11#10 | M | #34 | 1 | 1 | closed |  |
| 11#11 | M | #10 | 0 | 1 | closed |  |
| 11#12 | H | #20 | 2 | 1 | closed |  |
| 11#13 | M | #23 | 1 | 2 | closed | #23 fixed it; #145 reworked `_archive_target_poses` again (poses that cannot be shown to be this run's are now withheld and named in ARCHIVE_INCOMPLETE.txt). |
| 11#14 | M | #12 | 0 | 1 | closed | Not cited in #12's body; #23's body says #12 fixes it. `_is_cleared_pose` is at main and names the prefix hazard. |
| 11#15 | M | #24 | 2 | 2 | closed |  |
| 11#16 | M | #23 | 1 | 1 | closed |  |
| 12#1 | H | #15 | 1 | 0 | closed, no id-citing test | Desktop. Cited at `lib.rs:42, 195, 432, 694, 937`, every one of them production code (the file's first `#[cfg(test)]` is at :2256). **The only finding of the 159 with no id-citing test in either language**, and no `cargo test` ran here. #15's body carries a "Not done here" section. Thinnest evidence behind any "closed" row. |
| 12#2 | H | #15 | 2 | 0+rs | closed | Guarded in `server_config.rs`'s test module (cited at :794, inside the `#[cfg(test)]` that opens at :557). **The two `tests/*.py` hits this row first showed were a different numbering scheme** — see the collision note in §8. |
| 12#3 | M | #32 | 1 | 0+rs | closed | Guarded in `lib.rs`'s test module (:2270, inside the `#[cfg(test)]` at :2256). **Its `run_manager.py` and `test_run_archive_only_this_run.py` hits belong to PR #145's own numbering, not to this finding** — §8. |
| 12#4 | M | #32 | 1 | 0+rs | closed | Guarded in `oauth_callback.rs`'s test module (:905, `#[cfg(test)]` at :576). #32's body records the Windows half reproducing. |
| 12#5 | M | #15 | 2 | 0+rs | closed | Guarded in `server_config.rs`'s test module (:1124, :1142). NB #32 records three `server_config::tests` racing under parallel `cargo test` — unfixed, and CI never runs them. |
| 12#6 | M | #15 | 2 | 0+rs | closed | Guarded in `session_store.rs`'s test module (:178, `#[cfg(test)]` at :169). |
| 13#1 | H | #16 | 1 | 1 | closed |  |
| 13#2 | H | #18 | 1 | 2 | closed |  |
| 13#3 | H | #16 | 1 | 1 | closed | Pinned as source-text assertions over `FirstRunPage.tsx` only; `web/package.json` declares no test runner, so no behavioural test can exist (00-summary §3a). |
| 13#4 | M | #16 | 1 | 1 | closed |  |
| 13#5 | M | #18 | 1 | 1 | closed |  |
| 13#6 | M | #18 | 5 | 2 | closed |  |
| 13#7 | M | #18 | 1 | 1 | closed |  |
| 13#8 | M | #16 | 2 | 1 | closed |  |
| 13#9 | M | #31 | 1 | 1 | closed |  |
| 13#10 | M | #18 | 3 | 1 | closed |  |
| 14#1 | H | #16 | 1 | 1 | closed |  |
| 14#2 | H | #16 | 1 | 1 | closed |  |
| 14#3 | H | #17 | 2 | 1 | closed |  |
| 14#4 | H | #17 | 1 | 1 | closed |  |
| 14#5 | H | #17 | 2 | 1 | closed |  |
| 14#6 | H | #12 | 0 | 1 | closed (14#6a open) | D8, partial at #12: the 'different run's file' fallback (14#6a) was left as a follow-up in that PR body. Not separately tracked since; **treat 14#6a as unverified**. |
| 14#7 | H | #31 | 2 | 1 | closed |  |
| 14#8 | M | #31 | 1 | 1 | closed |  |
| 14#9 | M | #16 | 1 | 1 | closed |  |
| 14#10 | M | #17 | 3 | 1 | closed |  |
| 15#1 | H | #22 | 1 | 2 | closed |  |
| 15#2 | H | #13 | 2 | 1 | closed | D5. Named but **not** claimed by #5; closed with D5 in #13. |
| 15#3 | H | #22 | 1 | 2 | closed |  |
| 15#4 | H | #10 | 0 | 1 | closed |  |
| 15#5 | M | #22 | 2 | 1 | closed |  |
| 15#6 | M | #14 | 1 | 1 | closed |  |
| 15#7 | M | #34 | 1 | 1 | closed |  |
| 16#1 | H | #9 | 0 | 1 | closed |  |
| 16#2 | H | #9 | 0 | 1 | closed | #9 records that GPU customers exist today, so this broke shipped installs; the fix refuses rather than warns. |
| 16#3 | H | #9 | 0 | 1 | closed |  |
| 16#4 | H | #9 | 0 | 1 | closed |  |
| 16#5 | M | #28 | 1 | 1 | closed |  |
| 16#6 | M | #28 | 1 | 1 | closed |  |
| 16#7 | M | #28 | 1 | 1 | closed |  |
| 16#8 | M | #28 | 2 | 2 | closed |  |
| 16#9 | M | #28 | 1 | 1 | closed |  |
| 16#10 | M | #28 | 1 | 1 | closed |  |

## 6. The rows that are not simply "closed" — read this before claiming anything closed

**Report a finding with its negative result.** Each item below is where a later chat is most
likely to overclaim.

1. **07#6 is narrowed, not closed, and nobody should record otherwise.** `parse_gnina_log`'s
   row regex is now line-bound, so the cross-row bleed is gone. But a zero-filled
   `--cnn_scoring none` table still carries five numbers per row, and the parser's
   `len(columns) >= 4 and float(columns[2]) >= 0` then reads the zeros as real CNN values.
   #38's own body says this. Under #6's `primary_score_column` a constant key makes the CSV
   **unranked rather than inverted**, which is milder than pre-#6 and is not nothing.
   Blocked on a machine with GNINA (CUDA binary, no pip wheel; `vina==1.2.7` also unbuildable
   here for want of Boost). **It reads open because it is open, not because nobody re-checked.**
2. **14#6a was left as a follow-up by #12 and has been tracked by nobody since.** The D8 pose
   download is fixed for the prefix match; the "different run's file" fallback was deliberately
   deferred in that PR body. No later PR cites 14#6. **Disposition: unknown.** Whoever picks it
   up should read `LigandDetailDrawer.tsx` and the `names = [...]` exact-name list in
   `results_export_routes.py` before assuming either way.
3. **12#1 is closed by presence only.** Its id appears at five production sites in `lib.rs` and
   in no test module in either language, and no `cargo test` ran here. #15's body carries a "Not
   done here" section. Of the 159 it has the thinnest evidence behind a "closed". Its five
   area-mates are each guarded by a Rust `#[cfg(test)]` case that names them — which this
   document got wrong on its first pass in both directions (§1, reservation 4).
4. **01#2: there is an unguarded role `UPDATE` at main**, in `provision_user_checking_seats`
   (added by #33, after #14 closed 01#2). `upsert_user`'s equivalent write carries
   `_KEEPS_AN_ADMIN_SQL`; this one does not. On the SCIM path it is reached only after
   `_set_role_or_http_error` has already applied the guarded change, and only writes a role equal
   to the current one, so **it cannot demote the last Admin today**. It is recorded because it is
   one caller away from being able to, and because it reads exactly like the defect 01#2 names.
5. **01#7: #33's body declares a known remaining hole, and that hole no longer holds.** It says
   the seat check inside `set_user_role` is still check-then-write with no `BEGIN IMMEDIATE`. At
   main `set_user_role` opens `BEGIN IMMEDIATE` before its first read — the D9 fix put it there,
   so the two writers serialise. **Whether the seat count is exact was not re-measured**, and
   `assert_can_add_seat` reads entitlements on its own connection. Stated so that nobody files
   #33's warning as a live defect, and nobody records it as *verified* closed either.
6. **02#9 and 02#10 are closed as bypasses, not as guarantees.** The `warning` field and the
   job-store handlers now take the same redaction path as everything else; that path is gated on
   `_api_redact_enabled()`, which defaults to `api_rbac_active()`. With RBAC off, nothing is
   redacted. That is N-009's own design, not a regression — but "02#9 is fixed" and "the API
   never returns raw error text" are different sentences.
7. **08#8's recorded confidence is still `plausible` in the roll-up, deliberately** (#53 says
   so), while #42 fixed it. A reader who treats the confidence column as a disposition will get
   this one backwards. *"Plausible" has consistently meant nobody re-checked, not not fixed.*
8. **04#5 is claimed by no PR body.** #34 is its crediting PR by file and by the D6 cluster, which
   is how the snapshot recorded it too. At main `extract_ensemble_zip` stages into
   `.<name>.incoming-<uuid>`, `os.replace`s, and retires the old frames rather than deleting them
   first; `tests/test_workflow_export_group_d.py` asserts no staging directory is left behind.
   That was **read, not run**.

### What this rebuild does not cover

- **It is not a review.** Nothing was reproduced; no finding was re-derived from the code to ask
  whether it was correctly described in the first place.
- **It does not read CI** (off until 2027-01-01, owner's standing decision), so 16#3 — "the
  image shipped is never the image tested" — is closed on its script changes alone.
- **It says nothing about the 41 findings dropped during verification**, which have no ids. The
  snapshot found no PR for any of them; that was not re-checked here.
- **It says nothing about the below-cap items** in areas 03, 07, 09, 11, 14 and 16. The
  snapshot's §5 listed them by prose; they still have no ids, so they cannot be matched
  mechanically, and two of them had a data-loss or false-success shape worth a human look.
- **The 159 is the roll-up's own count**, taken from its §2 tables. The roll-up's §3 text
  disagrees with its own table about how many findings are `plausible`; nothing here depends on
  which is right.

## 7. What the 2026-12-21 snapshot said, so the two are comparable

Produced 2026-12-21 against main `85cd075` over PRs #1–#34, by the same method. Its counts, which
**described 2026-12-21 and must not be quoted as current**:

| | Critical (7) | High (70) | Medium (82) | Total (159) |
|---|---|---|---|---|
| Covered by a merged PR | 4 | 26 | 15 | 45 |
| Covered only by an open PR | 3 | 42 | 54 | 99 |
| No PR at all | 0 | 2 | 13 | 15 |

It recorded 11 merged PRs, 21 open and 2 closed-unmerged (#2, #3, neither citing a finding). Its
three open criticals were 08#1, 08#2 (#6) and 10#1 (#7); all three merged on 2026-12-22. Its 15
no-PR findings were 07#6, 10#4 (high) and 02#7, 02#9, 02#10, 04#10, 06#12, 07#8, 08#8, 08#9,
09#1, 09#2, 09#5, 09#10, 10#9 (medium) — every one of which now has its own merged PR, with 07#6
the single row whose disposition did not become "closed".

**What it got right and what it could not have known.** Its claim map needed almost no
correction: of its 159 rows, the crediting-PR set here differs only by the PRs that did not exist
yet. Its two warnings — that a bare mention is not a claim, and that "plausible" means nobody
re-checked — are the two things that kept this rebuild honest. What it could not check was
ancestry, and the re-root makes that check mandatory for exactly its range (§2).

The snapshot lived only at
`C:/Users/Admin/.claude/projects/C--Users-Admin-AppData-Local-DockingProBuild-repo/tools/FINDINGS_COVERAGE.md`
and had never been committed on any ref until MASTER 5 committed it at `3e1a1d1`. That original
file is untouched. Three chats have concluded the tooling in that folder was lost; this is the
record so there is no fourth.

## 8. Instruments, so this file can be re-derived rather than trusted

```sh
git fetch origin && git rev-parse origin/main
gh pr list --state all --limit 400 --json number,title,state,mergeCommit,mergedAt,body,files,additions

# claims: every NN#N token in every PR body, ranges expanded, then READ each body
#         (a mechanical grep gives 253 mentions over 158 findings; §3 is the read version: 163)

# ancestry — verify the ref first, and run both controls
git rev-parse --verify "<mergeCommit>^{commit}"
git merge-base --is-ancestor "<mergeCommit>" origin/main
git merge-base --is-ancestor origin/main origin/main        # positive control: passes
git merge-base --is-ancestor origin/old-main origin/main     # negative control: fails

# did the fix's own lines survive? (ancestry cannot see a revert)
git diff --no-renames -U0 "<mergeCommit>^1" "<mergeCommit>" -- . ':!docs' ':!tests' ':!*.md'
#   ...then look for each added line in `origin/main:<same path>`
#   control: aim the same probe at 0986934 (just after #37's revert) — #35 must read 11/11 gone

# where a finding is named in the tree today
git grep -nE '[0-9]{2}#[0-9]+' origin/main -- . ':!docs'
#   two traps, both of which fired here:
#   1. a .rs `#[cfg(test)]` module is not under tests/, so a `tests/` pathspec misses Rust
#      coverage entirely. Compare each hit's line against the file's `#[cfg(test)]` offsets:
#        git show origin/main:<file.rs> | grep -n 'cfg(test)'
#   2. `NN#N` IS NOT A UNIQUE SCHEME. PR #145 numbers its own findings the same way, so
#      `12#2` and `12#3` appear in `batch/queue_runner.py`, `workflow/run_manager.py`,
#      `tests/test_batch_partial_has_no_score.py`, `tests/test_cloud_licensing_pr22.py` and
#      `tests/test_run_archive_only_this_run.py` meaning something else entirely — batch
#      partial-score rows and run-archive scoping, nothing to do with the desktop findings
#      area 12 holds. Read the citing line; a token of the right shape is not an id.
#      Cheap sweep for more: area 12's ids may only be cited under desktop/, 13/14's under
#      web/ plus their API halves. Those were the only two collisions in the tree.

# the roll-up's own tables, which are where 159 and 7/70/82 come from
git show origin/main:docs/reviews/00-summary.md
```

Run from a worktree of `origin/main`, never the main checkout, which sits on a feature branch and
will tell you a test does not exist.

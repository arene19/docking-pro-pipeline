# A2 — verification of the fixes for the Q7 audit's own defects (#108, #110, #111)

**Scope.** Agenda item A2 (`docs/reviews/AGENDA-2026-12-29.md`): PRs **#108, #110 and
#111** are the PRs that fixed defects D1–D8 found by
`docs/reviews/VERIFICATION-2026-12-27.md`, which explicitly refused to fix seven of them
in that PR. Sweep B verified the #112–#117 fixes; nothing verified these three. A fix for
a claim-versus-code defect is itself a claim.

**Tree.** Every static claim below was read with `git show origin/main:<path>` and every
runtime claim ran in a container from a detached worktree of `origin/main`, resolved at
run time (`MAIN=$(git rev-parse origin/main)`), never from a literal in the script.

- **Base commit: `ae0ae61a1a87026615f50575f7a6d0e18a83f597`**, which was `origin/main` at
  the start and at the end of this review.
- The reviewing worktree's own `CLAUDE.md` was proved content-identical to
  `origin/main`'s before any rule here was relied on: `git hash-object CLAUDE.md` equals
  the committed blob `a290f8ee`, and the control (appending one line) yields a different
  hash, so the check can detect a change. A plain `diff` reported all 563 lines differing
  — that is CRLF-on-disk against the raw LF blob (44235 − 43672 = 563 bytes = the 563
  CRs), not a stale copy.

## 0. The caveat this review inherits, and cannot discharge

Q7 states that **every GNINA claim in it was constructed, not run** — the CPU image ships
no `gnina` binary — so D1, D4 and D5 were demonstrated by building rows and calling
functions. **The fixes inherit that limit, and so does this review.** Section 5 states,
per check, which reached real behaviour and which re-call the same construction.

## 1. The three merge commits are in main's history

A PR number is not a commit, and a merge is not evidence that the merge is in the tree you
are running (§0b). Checked with `--is-ancestor` after `rev-parse --verify`, because a
missing ref fails in the direction of an answer:

| PR | merge commit | ancestor of `ae0ae61` | files | +/− |
|----|--------------|----------------------|-------|-----|
| #108 | `4af1317e` | yes | 7 | +598 / −24 |
| #110 | `953c61ee` | yes | 10 | +1360 / −43 |
| #111 | `7545a9fb` | yes | 4 | +403 / −16 |

**Control:** `origin/old-main`'s tip `18783318` reports **not** an ancestor, so the test
can say no. (CLAUDE.md records that main was re-rooted and `old-main` shares no merge base
with it.)

Totals: **21 files, +2361 / −83.** A2's "879 changed `src` lines" counts `src/` only, added
and removed together; the figures here are whole-PR and are not the same unit.
Re-derived here: `src`-only, added and removed together, the three come to
**191 + 583 + 105 = 879**, matching A2 exactly. This is a second measurement, not an echo —
it was computed from the merge commits with `git diff --numstat <merge>^1 <merge> -- src`.

> A merge commit's diff is suppressed by default, so `git show <merge> -- <path>` prints
> **nothing** and reads exactly like "this PR did not touch that file". Every per-PR diff
> here is `git diff <merge>^1 <merge>`, and the stat was printed first as the control
> proving the probe can find something.

## 2. #111 (D7) — the `None` arm is reachable today, by a failed run

#111 adds `manifest.workflow.post_dock_hbond_enforced` and a three-way clause in
`methods_export._ligand_prep_clause`. A2 asks the right question: the `None` arm is
written for runs predating the key, so **how does a current run reach it?**

**It does, and not only as a legacy case.** The mechanism, read on `origin/main`:

1. `_ligand_prep_clause` gates the whole claim on `pharm`, which is read from
   `ctx["workflow"]` = `(snapshot or {}).get("workflow") or manifest.get("workflow") or {}`
   — so the *config snapshot* can make it truthy — while `hbond_enforced` is read only from
   `(manifest.get("workflow") or {}).get("post_dock_hbond_enforced")`. That split is the
   fix's whole point: gate on the request, claim from the record.
2. `orchestrator._run_pipeline_locked` passes `workflow_meta=` (which carries
   `post_dock_hbond_enforced`, always a `bool`) on the **success path only**.
3. The three other `finalize_run_manifest` calls — `PipelineCancelledError`,
   `BaseException`/`failed`, and the `finally` "interrupted before completion" branch —
   pass **no `workflow_meta` at all**.
4. `run_manager.finalize_run_manifest` sets `manifest["workflow"]` only
   `if workflow_meta:`, and `build_run_manifest` writes no `workflow` key of its own
   (verified by reading the keys it assigns).

So a **cancelled, failed or interrupted run** writes a manifest with **no `workflow` block
whatsoever**, while `has_run` is True because a manifest exists and `pharm` stays truthy
from the snapshot. `hbond_enforced` is therefore `None` and the paragraph says *"required
hydrogen-bond residues were configured; whether the pharmacophore filter ran was not
recorded for this run"*.

**That text is truthful for such a run**, so this is a reachability finding, not a false
claim: the arm is load-bearing today rather than only for legacy manifests. Section 5
reaches it from a real failing orchestrator run.

**What the project's own test covers.** `test_methods_paragraph_reports_an_unrecorded_filter_as_unrecorded`
writes a `manifest.json` by hand carrying `"workflow": {"post_dock_hbond_skips": []}` and
comments that it was "written before the record existed". So the shipped test covers the
**legacy** route only, and by a construction. The failure route above has a different
shape — no `workflow` key at all — and reaches the same arm.

### Does any surface print the `False` text to a user?

Yes. `git grep build_methods_paragraph -- src` gives three call sites (control: a bogus
name returns nothing, so the grep discriminates):

- `src/docking_pro/ui/app.py:2057` — the Streamlit UI.
- `src/docking_pro/api/results_export_routes.py:2318` — the methods export endpoint.
- `src/docking_pro/export/methods_export.py:972` — `export_methods_bytes`, the downloaded
  methods file, which is the artefact a lab keeps and pastes from.

The `False` arm fires for a run the tier downgraded: `_run_pipeline_locked` sets
`post_dock_enforce_hbond = False` on an unlicensed tier and then records
`bool(post_dock_enforce_hbond and required_hbond_residues)` — i.e. `false` — so an Academic
run that asked for the filter gets *"required hydrogen-bond residues were configured but no
pharmacophore filter was applied to the poses"*. Section 5 drives that through
`export_methods_bytes`.

## 3. #110 (D2, D3, D8) — the retraction is complete on main today

#110 resolves D2 by declaring the consensus columns `DECLARED_ONLY_COLUMNS` in
`export/derived_columns.py` with a stated reason, instead of splicing them into the export.
A2 asks whether the retraction is complete — whether any shipped document still asserts the
spliced behaviour.

**The tuple carries five columns, not two.** `Consensus_Rank`, `Consensus_Engines`,
`Rank_Disagreement`, `Consensus_Score` and `Consensus_Method`, each with its own rationale.
A2's parenthetical names `Consensus_Rank` and `Consensus_Method`; it did not claim to be
exhaustive, but a reader should not take two for the whole set.

**Code side — true.** Inside the `DERIVED_COLUMNS` tuple (the exported registry) there are
**0** references to any consensus column; inside `DECLARED_ONLY_COLUMNS` there are **5**.
The second figure is the control proving the scan can find them. `derived_column_names()`,
the function that feeds `EXPORT_COLUMNS`, returns names from `DERIVED_COLUMNS` alone.

**Document side — complete, and mechanically enforced.** #110 also shipped
`limitations.WITHHELD_COLUMN_SCOPE_MARKER` (`"Where the consensus columns live:"`) and
`test_a_withheld_column_is_never_promised_without_its_scope`, which walks every file
matching `_CLAIM_GLOBS` = `("docs/*.md", "README.md", "src/docking_pro/**/*.py",
"web/src/**/*.tsx")`, minus `_CLAIM_EXEMPT` and anything under `/reviews/`, and fails
unless a file naming a withheld column also carries the marker. The glob list is part of
the instrument and is narrower than the test's docstring ("needs no list of claim sites")
implies — `docs/decisions/*.md` and `web/src/**/*.ts` are outside it, though
`DERIVED_COLUMN_SURFACES.md` is separately exempt by name.

The React mirror `web/src/derivedColumns.ts` holds **0** consensus entries, with 11 known
real columns and 14 `name:` entries found by the same probe as the control.

### A window where that guard was red on main, now closed

Not a defect in #110, and **not** a retraction #110 missed — I first read it that way and
it is wrong. `docs/VALIDATION_FOR_LABS.md` **did not exist** at #110's merge
(`git show 953c61ee:docs/VALIDATION_FOR_LABS.md` reports the path absent).

What actually happened:

- `ea83c10` **added** the labs guide naming `Rank_Disagreement` with **no** scope marker,
  landing on main in **PR #118** (`f289318`, 2026-12-28 00:05:40 +0300).
- `62f5dee` added the marker, landing in **PR #129** (`5a7b4e0`, 2026-12-28 00:59:46 +0300).

So main carried a tree in which #110's own guard should have been **red for ~54 minutes**.
Nothing ran it: CI has been off since 2026-12-28 by the owner's decision. Section 5 runs
that guard at both endpoints rather than inferring the colour from the file contents.

**Negative result: this is closed.** PR #129 fixed it on 2026-12-28 and the guard is green
on `ae0ae61`. Whoever cites this must not claim it closed a live defect. What it is
evidence *for* is that the guard is load-bearing — it would have caught a real omission the
moment one arrived.

## 4. #108 (D1, D4, D5) — the drift test is the exact-set form

#108 replaces engine-label tests with per-row content tests
(`report_export._row_is_on_the_vina_band_scale`, `derived_columns.row_has_kcal_score`, both
real and used by `derived_columns` and `report_export`, not test-only helpers) and adds
`methods_export.CNN_RESCORING_MODES`, kept in step with `gnina_engine.CNN_SCORING_MODES`
**by a test**. A2 says: check that test can fail.

The assertion is
`CNN_RESCORING_MODES | {"none"} == CNN_SCORING_MODES` — an **exact set equality**, which is
the strong form this project's rules ask for ("assert the EXACT SET a probe should flag,
not membership"). Membership would have passed while a new mode went undescribed. Section 5
mutates **values** on both sides and shows it goes red for each.

Note `gnina_engine.py` lives under `pipeline/`, not `engines/`.

## 6. Incidental: how the owner-file helper's argument 5 composes badly with the advice

Not part of A2; recorded because this is a reproducible way to produce a wrong owner file
**while following the written guidance**.

> **Correction, 2026-12-29.** This section first said `write-lock-owner.sh` was "being
> repaired by another line". It is **MASTER 5's** — the review line, this review's own
> master — handed to it by MASTER 4, which has not touched it. A reader following the
> original sentence would have taken a question about it to the wrong master, which is
> the duplicate-build hazard `CLAUDE.md` records. Fixed in PRs #211 (the advice, which
> was the root cause) and #212 (the helper: an already-Windows argument 5 is now
> recovered with a note, and only a genuinely untranslatable pid refuses, with exit 4).
> Per MASTER 5, `ps -p` cannot distinguish those two cases — same empty result — so the
> discriminator is a reverse lookup on the WINPID column; attributed, not re-derived here.

The standing advice is to resolve the Windows pid as `ps -p $$ | awk 'NR==2{print $4}'` in
anything you write. The helper's own code is

```sh
MSYSPID="${5:-$PPID}"
WINPID=$(ps -p "$MSYSPID" 2>/dev/null | awk 'NR==2{print $4}')
[ -n "${WINPID:-}" ] || WINPID="UNRESOLVED"
```

— so **argument 5 must be the MSYS pid, and the helper does that resolution itself**. A
caller who applies the advice before the call and passes an already-resolved *Windows* pid
gets `ps -p <windows-pid>`, which matches no MSYS process, and the file is written as
`pid: MSYS <windows-pid> / WINDOWS UNRESOLVED`: the number is mislabelled, and the line
telling a reader what to test says `Get-Process -Id UNRESOLVED`. A reader following that
file tests nothing and learns nothing, while the number sitting in front of them was the
right one all along.

Observed on this session's own hold and then repaired in place (`FORCE=1`, after reading
the file and confirming the session id was mine, with arg 5 = the holder's MSYS pid `1388`,
which the helper resolved to Windows `24660`). The helper is not wrong and this review did
not edit it; the two instructions simply do not compose, and the failure is silent in the
direction of a useless owner file.

**The translation was never the broken part.** Line 53 is
`ps -p "$MSYSPID" | awk 'NR==2{print $4}'`, and field 4 is the WINPID column — exactly what
the file's own header tells a reader to test. It is correct for every MSYS pid it is given.
What is ambiguous is what argument 5 *accepts*: `MSYSPID="${5:-$PPID}"` takes either kind of
number without complaint, so a caller who resolves the Windows pid first — as the standing
advice said to — is silently wrong. Anyone shortening this finding to "the helper resolved
the pid wrongly" would go on to fix the one line that works.

**A second defect in the same helper, found by MASTER 5 while fixing this one and recorded
here because this review tripped it too:** under `DRY_RUN=1` with stdout redirected, the
trailing status line overwrote the dry run's own job, session and pid lines and printed
`wrote …/owner` for a write that never happened. This review's first `DRY_RUN=1` call shows
exactly that — `expect ~12 min, about 00:03:12 UTC. An ovewrite-lock-owner: wrote …` is the
status line landing mid-sentence in `An overrun looks exactly like a death`. **The oddity
was visible and was not chased**, because the one field being read (`WINDOWS UNRESOLVED`)
was legible. Nothing here rests on it: the same string was independently written by the
real owner file during the leg, which is what the diagnosis was built on. Status now goes
to stderr (*per MASTER 5*).

## 5. What ran, where, and which checks are constructions

**Two base commits, both registered.** Static reads were taken at `origin/main` =
**`ae0ae61`**. The container leg resolved its own base at run time and got
**`724dec84`** — main moved during a 380-second queue deferral. The leg announced it, which
is the only reason this is a footnote rather than a silent substitution.

**They are the same code for everything examined.** All nine subject files
(`pipeline/orchestrator.py`, `pipeline/gnina_engine.py`, `export/methods_export.py`,
`export/derived_columns.py`, `export/limitations.py`, `workflow/run_manager.py` and the
three test files) have **identical blob hashes** at `ae0ae61`, `724dec84` and `c162f67`
(main at the time of writing). What landed in between was PRs #188, #189, #206, #207 and
#208 — the licence/compliance line plus two `CLAUDE.md` rule edits. Container, image
`docking-pro:1.0.4-dev`, tree mounted at `/app`, private `TMPDIR`, run while this session
held the machine lock; `docking-pro-api` was the only other container up and it is the
long-running API, not a competing leg.

**Collection proved per file, not as an aggregate** (a file that imports but collects
nothing contributes zero in silence):

| file | collected |
|------|-----------|
| `tests/test_label_vs_contents.py` | 31 |
| `tests/test_column_surface_conformance.py` | 143 |
| `tests/test_orchestrator_post_dock_hbond.py` | 8 |
| `tests/test_set_env_image.py` | 53 |

Baseline over the three PRs' own test files: **182 passed, 0 failed, rc=0** in 45.9 s.

### Constructions vs real behaviour

Q7's limit is inherited and cannot be discharged here. **`command -v gnina` in the image
returns nothing** — confirmed in this leg, so the caveat still holds on `724dec84`.

- **Construction (same as Q7).** Every GNINA claim: `CNN_RESCORING_MODES`, the drift test,
  and the per-row band/efficiency gates are exercised by building rows and calling
  functions. No GNINA process ran, and none can on this image.
- **Construction.** The `False`-arm probe writes the manifest shape the orchestrator's
  success path produces for a tier-downgraded run, then calls the real export. The manifest
  is constructed; the paragraph and the exported bytes are real.
- **Real orchestrator control flow.** The three `test_orchestrator_post_dock_hbond.py`
  pipeline tests and the `None`-arm probe run `run_pipeline` itself with only
  `virtual_screening`, `resolve_docking_box`, `run_plip_analysis`, `compute_admet_profile`
  and two plot calls patched. Tier gating, the H-bond filter, manifest assembly and
  `finalize_run_manifest` all execute. Docking is mocked; the manifest is not.
- **Real, end to end.** `test_sh_unreadable_env_is_an_error` under `--user 1000:1000`.

### #108 — the drift test can fail, in both directions

Mutations change **values**, not ordering, and the marker count was checked first so that a
green could not be mistaken for a passing assertion:

| mutation | marker present | result |
|---|---|---|
| none (baseline) | — | **rc=0** pass |
| `+ "quantumrescore"` to `gnina_engine.CNN_SCORING_MODES` | yes (1) | **rc=1 FAILED**, diff names `quantumrescore` |
| restored | 0 | **rc=0** pass |
| `− "all"` from `methods_export.CNN_RESCORING_MODES` | yes (1) | **rc=1 FAILED**, diff names `all` |
| restored | 1 | pass |

So the exact-set assertion is load-bearing in both directions: a mode added to the engine
and a mode dropped from the export set each turn it red. **A2's question is answered: the
test can fail.**

### #111 — the `False` arm reaches a lab-facing artefact

Driven through `export_methods_bytes`, the downloaded methods file (16,370 bytes). The
paragraph produced was:

> Run run_false: Molecular docking was performed with AutoDock Vina using the Arene Docking
> pipeline. **Required hydrogen-bond residues were configured but no pharmacophore filter
> was applied to the poses.** …

So the retraction is not merely constructible in a unit test — it is in the bytes a lab
downloads and pastes from. The same file also carries #110's
`Where the consensus columns live:` paragraph in full, which independently confirms that
retraction reaches the shipped artefact and not only the docs.

### Agenda §8c — the test that ran nowhere now runs, and passes

`docker run --user 1000:1000 … pytest tests/test_set_env_image.py`:
**`test_sh_unreadable_env_is_an_error` PASSED** (not skipped), in a file reporting
**28 passed, 25 skipped**, rc=0. Previously it never ran, because container legs run as
root and an unreadable file is readable to root. **The command in §8c works and the test is
sound.** This item was recorded as untried (*per `local_a33abf89`*); it is now tried.

### #110 — the conformance test flags the exact set, and a wrong declaration turns it red

Second leg, base resolved at run time as **`c162f67`** (main had moved again; the subject
files are byte-identical to `ae0ae61`, checked by blob hash).

Mutation: in `_no_customer_surface`, `csv=False` → `csv=True` — a declared **value**, so the
five declared-only columns now claim the customer CSV while still not reaching it.

| state | result |
|---|---|
| before | **119 passed, rc=0** |
| `csv=True` applied | **5 failed, 114 passed, rc=1** |
| restored | **119 passed, rc=0** |

The five failures are **exactly** the five declared-only columns and nothing else —
`Consensus_Rank-csv`, `Consensus_Engines-csv`, `Rank_Disagreement-csv`, `Consensus_Score-csv`,
`Consensus_Method-csv` — each reporting *"declares csv and does not reach it (checked: CSV
header)"*. That is the exact-set property rather than mere membership: the mutation could
not have been absorbed silently, and nothing unrelated moved.

> **The first attempt at this mutation did nothing, and the test stayed green.** It used
> `sed -i` with a `$`-anchored pattern against a worktree checked out on Windows; the
> container's GNU sed will not match `,$` before a `\r`, and host Git Bash grep — which
> strips CR — reported the pattern matching, so the host check *disagreed with the tool that
> did the work*. The mutation was redone in Python, which aborts (exit 3) unless it replaces
> exactly one occurrence. **The only reason the first green was not written up as a weak
> assertion is that the marker count was asserted before the result was read.** A mutation
> test is only as good as its mutation.

### #111 — the `None` arm, reached from a real failing orchestrator run

`probe_111_none_arm.py` — **PASSED, rc=0**. It runs the real `run_pipeline` and raises
inside `archive_run_outputs`, which `orchestrator.py` calls at line 1737 immediately before
the success-path `finalize_run_manifest`, so control reaches the `except BaseException`
handler. Its assertions, all of which held:

- the run wrote a run folder and a `manifest.json`;
- `manifest["status"]` ∈ {`failed`, `cancelled`} (a `RuntimeError` takes the
  `BaseException` branch, so `failed`);
- **`post_dock_hbond_enforced` is absent from the manifest's workflow**;
- the paragraph does **not** contain *"poses were filtered for required hydrogen-bond
  residues"*;
- the paragraph **does** contain *"whether the pharmacophore filter ran was not recorded"*.

**The first version of this probe raised inside `virtual_screening` and did not reach the
arm** — `orchestrator.py:1628` catches a per-target `Exception`, records it as a warning and
`continue`s, so `run_pipeline` returns normally and the success path still writes
`workflow_meta`. That is worth recording in its own right: **a docking failure on every
target is not a failed run** as far as the manifest's workflow block is concerned.

**So the answer to A2's question.** The `None` arm is not reachable only by legacy
manifests. Any run that dies after the per-target loop and before the success-path
`finalize_run_manifest` — cancelled, failed, or interrupted — writes a manifest with no
`workflow` block at all, and the paragraph then correctly reports the filter as unrecorded.
The text is truthful on that path, so **this is a reachability result, not a defect**: the
arm earns its place today rather than only for runs predating the key.

### #110 — the guard was red in the window, run rather than inferred

The same guard, run at the two endpoints of the window in §3 and at main:

| ref | what it is | guard |
|---|---|---|
| `f289318` | PR #118 merge — labs guide arrives, no scope marker | **rc=1 RED** |
| `5a7b4e0` | PR #129 merge — scope marker added | **rc=0 GREEN** |
| `c162f67` | main at review time | **rc=0 GREEN** |

This is the stronger form of the §3 claim: the colour was observed by running the test at
each commit, not deduced from the file's contents. **It also doubles as the can-fail control
for that guard** — a test that has actually gone red on a real tree, for the real reason,
is shown able to fail without needing a planted mutation.

## 7. Findings, each with its negative result

1. **The `None` arm of #111's clause is reachable by a current run**, not only by manifests
   predating the key: every failed/cancelled/interrupted run writes a manifest with no
   `workflow` block, because only the success path passes `workflow_meta` and
   `finalize_run_manifest` sets `manifest["workflow"]` only `if workflow_meta:`.
   **Negative result: not a defect.** The text it prints — "whether the pharmacophore filter
   ran was not recorded for this run" — is true of such a run. Nothing to fix; the shipped
   test simply documents a narrower cause than the code has. Whoever cites this must not
   claim it closed a live defect.
2. **A per-target docking failure on every target is not a "failed run"** for manifest
   purposes: `orchestrator.py:1628` catches and continues, and the success path still
   records `post_dock_hbond_enforced`. **Negative result: observed, not shown harmful.** It
   is the reason the first probe missed, and it is worth knowing before anyone writes
   another test against "a failed run". No defect is claimed here.
3. **#110's withheld-scope guard went red on main for ~54 minutes** (PR #118's merge to PR
   #129's) and nothing ran it, CI being off. **Negative result: closed on 2026-12-28 by PR
   #129, green at `c162f67`.** Not a defect in #110 — the guard did its job; there was no
   runner. **It is explicitly NOT the case that #110 "missed" a document**: the labs guide
   did not exist at #110's merge. This review first read it that way and was wrong.
4. **`_CLAIM_GLOBS` is narrower than its docstring.** The guard's docstring says the rule
   "needs no list of claim sites", but discovery is four globs — `docs/*.md`, `README.md`,
   `src/docking_pro/**/*.py`, `web/src/**/*.tsx`. `docs/**/` below the top level and
   `web/src/**/*.ts` are outside it. **Negative result: no live gap found.** The only
   `.ts` surface that matters, `web/src/derivedColumns.ts`, is covered by a different test
   and holds no consensus entry (0, against 11 real columns as the control). Recorded so the
   next person does not read "any file" literally.
5. **The owner-file helper's argument 5 composes badly with the standing advice** (§6).
   **Negative result: not a helper bug, and repaired in place on this session's own hold.**

## 8. What this review does not cover

- **GNINA was not run and cannot be on this image.** D1, D4 and D5 remain verified by
  construction. A GPU leg is the only thing that would change this, and nothing on this
  machine can build `Dockerfile.gpu`.
- **No full-suite leg.** The baseline here is the three PRs' own test files (182 tests) plus
  one conformance file; it is not a statement about the suite. Container main is clean at 0
  failed per CLAUDE.md, which was not re-measured here.
- **The `True` arm was not driven from a real run.** Only the `None` arm was. The `True`
  arm is covered by the project's own
  `test_run_pipeline_enforces_hbond_and_records_manifest_skips`, which does run the real
  orchestrator, and was not re-derived here beyond its passing in the baseline.
- **The Streamlit and API surfaces were not driven.** Of the three call sites that render
  the paragraph, only `export_methods_bytes` was exercised. The other two were located by
  grep, not executed.
- **No claim about `web/`**, the PDF beyond what the conformance fixture renders, or any
  tier other than those the probes set.

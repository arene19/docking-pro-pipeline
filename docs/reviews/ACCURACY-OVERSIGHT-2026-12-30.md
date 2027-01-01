# Pose accuracy: what is verified, and what is not (2026-12-30)

Independent check of the pose-accuracy workstream, written for the owner. Every
figure below was recomputed by this session from **committed files**, never from
another chat's message. Where something could not be checked, it says so under
its own heading rather than being left out — "could not look" is not a pass.

Oversight session `local_1372727b`. Checked against `origin/main` at `78506e8`. The
session that commissioned this work archived itself on 2026-12-30; verification
questions now come here, while product choices, money and any run of the 58
held-out complexes go to the owner directly, from whichever session raises them.

---

## The short version

1. **The published 52.6 % reproduces exactly** from the committed per-complex
   rows, as do the median, the interval and the four-way metric decomposition.
2. **All four merges in this workstream (#293, #294, #295, #298) carried a full
   `merge-check` PASS on the exact tree that merged**, with the base verified
   unmoved immediately before each merge. I re-derived the trees and the bases
   mechanically from git, not from the PR bodies. The verdicts themselves are
   each merger's own transcript of its own run, and #298's was reflowed by hand
   before posting — see section 5.
3. **No withdrawn figure survives anywhere as a live claim.** Every remaining
   occurrence of 78.9 % / 15/19 / 1.07 Å is a dated archive, a historical
   framing, an estimator worked example, or a test enforcing the correction.
4. **The 19 complexes behind 52.6 % are a subset of the 36-complex tuning
   set.** Any lever measured on the tuning set and then shown lifting 52.6 % is
   partly scoring itself. This is measured below, not asserted.
5. **Both lever measurements (#298, #299) reproduce in full** from their
   committed per-pose artefacts, recomputed here with independent scorers,
   classifiers, intervals and significance tests — rates, medians, confidence
   intervals, paired deltas and the gained and lost complexes as exact sets.
   #298 merged at 15:58:34Z and its merge is audited in section 5; #299 and
   #300 are open. #300's corrections reproduce too, except one count, which is
   the same miscount a second time — section 8.
6. **Nothing either chat published is wrong, and two of their checks are weaker
   than they read.** One of #299's passes green on a swapped classification,
   demonstrated by mutation. And no run yet distinguishes "the bond-order
   template changes nothing" from "the template never ran", because a silent
   fallback lands on the column it is being compared against. **No figure moves
   either way**; only the narrow claim about the template is unfounded.
7. **The one lever result is negative.** Neither consensus rescoring nor
   validity filtering raises top-1 accuracy on the tuning subset. Nothing is
   adopted, so nothing here needs the owner's say-so.
8. **A published count is wrong in the same way twice.** #300 corrects "seven
   unscored poses" above a list of six, and leaves "rejects **20**" above a
   table of 19. Enumerated from the committed arm: 19, with zero undecided.
   Reported to `selection-levers` with the enumeration before it reached me in
   a document; no rate depends on it.
9. **The template question is closed, and the artefact that closes it is
   committed.** #300 now carries `template_check.py` and `template_check.json`.
   I joined that JSON against the arm myself: 296 poses, the with-template
   column equal to the committed arm's on all 36 complexes, the template moving
   **nothing**. Section 3a's bound is lifted for all 36, with two precisions
   below.
10. Two release floors remain unmet and unchanged, **by the owner's decision of
   2026-12-30**. Nothing here reopens that.

---

## 1. What is measured

Recomputed from `docs/validation/2026-12-30/`:

| Published | Source file | My recomputation | Verdict |
|---|---|---|---|
| 52.6 % (10/19) | `default_results.csv` | 10/19 = **52.6316 %** | reproduces |
| median 1.65 Å | same | **1.654** | reproduces |
| mean 2.82 / worst 7.82 Å | same | **2.8191 / 7.815** | reproduces |
| CP 95 % 28.9–75.6 % | — | **28.8643–75.5525 %** | reproduces |
| Wilson 31.7–72.7 % | — | **31.7078–72.6702 %** | reproduces |
| B 89.5 % (old metric, new poses) | `metric_separation.json` | 17/19 = **89.4737 %** | reproduces |
| C and D both 52.6 % | same | 10/19 each | reproduces |

I also re-derived the `success` column independently (`rmsd < 2.0` from the raw
value) and it agrees on all 19 rows, so the flag and the number are not two
copies of one assertion.

**The determinism claim is real, and stronger than stated.** The two runs are
identical in every RMSD while per-complex `seconds` differ on all 19 rows and
the completion stamps are 13 minutes apart — so the repeat is a genuine second
run, not a copied file. Its cause is visible in `latest.json`: the protocol pins
`random_seed: 42`.

**What that does _not_ buy, and is worth the owner knowing.** Two runs of a
seed-pinned set demonstrate harness reproducibility. They do not sample the
engine's stochasticity, do not narrow the confidence interval, and say nothing
about seed sensitivity or about other machines. The lab-facing page already says
the cross-machine case has not been established; this adds that the same-machine
agreement is a weaker statement than it looks.

## 2. What is tuning-only

`casf2013_pose_v1_split.json` freezes 36 tuning complexes over 13 protein
systems and 58 held-out over 58. Checking the published 20 against it:

- **19 of the 20 are inside the tuning half.** The only one outside is `1A30`,
  which has no drug-like co-crystal ligand and is excluded from the figure
  anyway.

So the set behind the published accuracy and the set the levers are being tuned
on are the same complexes. A lever shown to lift 52.6 % on those 19 is not
independent evidence that the product got better; it is a tuning-set result.
Both worker chats have been told this in these words. **Any figure either of
them publishes is a tuning number until the held-out 58 are run.**

## 3. What contradicts an earlier claim

**78.9 % (15/19), median 1.07 Å, published 2026-12-06, is withdrawn.** Its
RMSDs came from `AllChem.GetBestRMS`, which superimposes the pose on the crystal
ligand before measuring, scoring shape agreement with position discarded.

The fall is decomposed rather than asserted, and I reproduced the decomposition:

| | Poses | Metric | Rate |
|---|---|---|---|
| A | 2026-12-06 | GetBestRMS | 78.9 % |
| B | 2026-12-30 | GetBestRMS | **89.5 %** |
| C | 2026-12-30 | CalcRMS, perceived bond orders | **52.6 %** |
| D | 2026-12-30 | CalcRMS, template bond orders | **52.6 %** |

Metric: **−36.9 points**, the whole drop and more. Everything that changed about
the poses: **+10.6 points** — and this step is a residual, not the value of the
preparation change, because it is the only one that does not hold the pose
fixed. Bond-order template: **exactly 0** on all 19 rows.

**So the drop is a measurement correction, not a regression in the docking.**
Two further corrections already recorded by the work and confirmed here: the new
metric catches mis-*orientation* (1F8D, 1H23 and 1Q8T sit within ~1 Å of the
crystal centroid and are wrong by rotation), and `4TMN`, the old set's worst
pose, genuinely improved.

## 3a. What the decomposition does *not* establish

Two limits, both measured:

**The metric premise is sound, and wider than it was checked.** By AST over all
**215** `.py` files under `src/` on `origin/main` — not just `analysis.py` —
there are **zero** executable `GetBestRMS` references and exactly **two** live
`rdMolAlign.CalcRMS` calls (`analysis.py:1182` and `:1195`). Every other
occurrence in the tree is a comment, a docstring or prose. Zero files failed to
parse, counted as its own outcome rather than folded into the clean result. All
**four** real `calculate_docking_rmsd` call sites now pass `ref_smiles`:
`orchestrator.py:1724` (fixed by #293), `receptor_validation.py:1043` and
`:1336`, and `pose_levers.py:285`. #293's PR body contrasts two of those four;
the other two were already correct, so the simplification changed no conclusion.

**"The bond-order template moves nothing" now covers the whole tuning subset,
and still rests on one unexamined premise.** The 17-complex bound I set here has
been closed by measurement, not by argument: in #299, C equals D on all **287**
poses that carry a value across all 35 scored complexes, which I recomputed from
its per-pose file rather than from its summary. What no run has established is
that the template branch *ran*. `calculate_docking_rmsd` enters it whenever
`ref_smiles` is truthy — it is, for all 36 — but on any exception from
`AssignBondOrdersFromTemplate` it logs a warning and falls back to the perceived
path, **which is column C by construction**. So C == D is equally consistent
with "the template changes nothing" and "the template was never applied", and
the warning that separates them goes to the logger, which neither run captured.
**No published figure moves either way:** column D calls the code the product
calls, so it reports what the product reports whichever branch wins. Only the
narrow claim about the template is at risk. The control that would settle it is
one line in the probe — show the assigned pair differs in bond orders from the
perceived pair on at least one complex, or count the warnings — and
`headroom-recount` has been told so.

**A latent hazard in the levers harness, reported to its owner.** On
`origin/main`, `pose_levers.py:513` discards the chemistry resolver's 5-valued
source (`ccd`, `library`, `pdb_guess`, `ccd_mismatch`, `none`) into `_source`;
lines 517-518 collapse a raised resolver into the same `None` as "resolved to
nothing" via a bare `except`; and line 489 records a source taken from a
*different* resolution than the one feeding `per_mode_rmsds`. So a row can
report `ccd` while its per-mode RMSDs were computed with no template, and the
output cannot distinguish the two. **I have not shown this fires** — the claim
is only that the current output could not tell us if it did. It lands on
per-mode RMSDs, which is exactly the quantity both levers are measured on.
`selection-levers` holds that file and has the detail.

## 4. Checks, and which direction each was shown able to go

A green check is evidence only once it has been shown able to go red.

| Check | Shown able to FAIL | Shown able to PASS | By |
|---|---|---|---|
| `merge-check` names a failing step | yes — I injected `MERGE_CHECK_FAKE_FAIL=suite` and it printed `FAIL suite` | yes — three real PASS runs | me |
| `merge-check` refuses a stub as a pass | yes — all-green fake run printed "THIS WAS A FAKE RUN", exit 3, never "Safe to merge" | — | me |
| gate's own test suite | 47 tests pass, and they assert both directions incl. "a blank verdict is not a pass" and "a dead API is cannot-run and never a pass" | yes | me, re-run |
| `B ≤ C` nesting control | a violation would be a harness bug; 0 on 19 rows | yes | #294, re-derived by me |
| `D` reproduces the published run | would disagree row-wise; agrees on all 19 | yes | #294, re-derived by me |
| live `GetBestRMS` anywhere in `src/` | control: the walk sees 26 849 Call and 19 069 Attribute nodes over 215 files, and finds the sibling symbol `CalcRMS` twice | yes — **0** executable `GetBestRMS`, 0 files unreadable | me |
| withdrawn-figure sweep | control phrase `52.6 %` returns 32 hits across 10 files, so the sweep can find something | yes | me |
| `mappings_perceived` probe | **disagreed with the primary measurement on 1SLN** | — | #294 — correctly demoted to "used for nothing" |
| #299's authenticity control (stored RMSD == recomputed `GetBestRMS`) | yes — the same comparator flags every one of the 287 pairs when run as B against C or D | yes — 0 mismatches on 287 pairs | #299, re-derived by me |
| #299's rate and interval checks in `check_page_figures.py` | yes — I mutated the rate, mutated a CI bound, and hand-edited the page; each went red | yes | me |
| #299's four classification checks in the same script | **no — swapping two complexes between `selection_miss` and `search_failure` passes green**; only an id absent from the whole section goes red | yes | me |
| the bond-order template branch actually running | partly closed since — 510 RDKit "picking one" messages in #299's captured probe output, traced by me to `AssignBondOrdersFromTemplate` and to a path with no `raise` before its return | yes, for those 510 ambiguous assignments; silent on the rest, and a second route needs no exception at all | #299's snapshot, inference checked by me |
| #299's partition check, after `b22434c` | yes — my four mutations: the swap, a dropped complex, a swap inside the B partition, a wrong rate | yes — true tree, 0 mismatches | me |
| #299's new partition *control* | **no — it printed `control OK` on a tree whose partition check had just reported two mismatches**; a set of seven cannot equal a set of eight | — | me |
| #299's partition control, after `e5c388e` | yes — stubbing `parse_table_classes` to return the JSON's own partition leaves the main checks green and fires `CONTROL FAILED`, exit 1 | yes — true tree 0 mismatches, and a page-side edit of 2BRB's class cell turns the main check red while the control stays green | me |
| #300's unscored-pose, chemistry and clash counts | yes — nulling 10GS mode 1's Vinardo takes 6 → 7, its `native_smiles` 36 → 35, its `receptor_clash` undecided 0 → 1 | yes — each count reproduces as an exact set | me |
| #300's "rejects **20**" | **there is no instrument** — the count lives only in prose, `summary.json` records none, and the table printed beneath it is its only check: it lists **19** | — | me |
| #300's template measurement (0 of 296 RMSDs change) | yes — its own controls: a 0.001 perturbation flips the equality test, a shifted column makes the change-counter report 9 of 9, and 1BCU's column compares unequal to 10GS's | yes — and **I joined its JSON to the arm independently**: 296 poses, with-template column equal to the arm's on 36 of 36 | #300, re-derived by me |
| that the comparison could have seen a small change | **partly — `per_mode_rmsds` rounds to 3 dp**, so an effect below 0.0005 Å is invisible | the bound is closed another way: the pose nearest the 2.0 Å threshold on this arm is 2XDL mode 9 at 0.002 Å, four times the resolution | me |
| the claim that RDKit's warning bypasses Python logging | yes — control: `logging.getLogger("x")` *is* a `logging.Logger` | yes — `AllChem.logger` is an `rdkit.RDLogger.logger`; and the product's own fallback warning *does* go through `logging.getLogger` | me |
| #298's posted verdict is the gate's own output | **no — the block is column-aligned and drops the header; the script pads nothing**, so it was reflowed by hand | the strings, step set and order are the script's own | me |
| the gate stub cannot impersonate a pass | yes — exit 3 and "THIS WAS A FAKE RUN", never "Safe to merge" | — | me, re-run today (control: the live lock's owner file was untouched) |

That last row is the one I would point at as evidence the work is being done
honestly: the probe that disagreed with its own primary measurement was
recorded and explicitly not relied on, rather than quietly dropped.

**Could not look:** whether the template *assignment* completed on the poses
that emitted no RDKit message, and whether `Chem.MolFromSmiles` ever returned
`None` on this set — the second route logs nothing at all, so for it the log is
a probe that cannot fail. No `docking_pro` logger output reached #299's capture,
which is why the warning-count control I proposed is not the instrument for
either question. I could not reach the pose workspace myself; `headroom-recount`
holds the only snapshot. Listed as its own outcome rather than folded into
either column. The container's RDKit 2025.09.6 is also unverified: the message
was traced in host 2026.09.1. Added since: **#300's twice-measured 296 RMSDs**,
which would close that question for all 36 complexes, are committed nowhere —
prose only, controls in a scratchpad. **#298's gate steps and its 394-passed
host re-check** likewise have no artefact behind them; `merge-check.sh` writes no
log, and re-running a host leg needs a lock another gate has held all afternoon.
**The mid-write mechanism** behind #300's retracted 107 is unreachable from this
worktree (control: a `find` for a known file succeeds), so it is recorded as
`selection-levers`' account; the committed half, which is what the retraction
rests on, I did confirm. CI is excluded by standing rule
(Actions billing off until 2027-01-01), so red checks on these PRs never ran any
code and are not evidence either way.

## 5. The merges

| PR | Merged | Gate verdict | Tree gated | Base at merge |
|---|---|---|---|---|
| #294 | 11:15:05Z | PASS, all 5 steps | `99a39e3` = the head that merged | `f83e400`, re-checked 23 s before merging |
| #293 | 11:54:57Z | PASS, all 5 steps | `c52a2dd` = the head that merged | `563bf5e`, confirmed unmoved |
| #295 | 12:24:33Z | PASS, all 5 steps | `79cc2e0` = the head that merged | `c5cc7a6`, confirmed unmoved |
| #298 | 15:58:34Z | PASS, all 5 steps (PR comment, not the merge commit) | `91faa7f` — merge tree `e6bb776` is **identical** to the head's | `78506e8` = the merge's first parent |

For #293, #294 and #295 each merge commit records its own verdict with the SHA
and base it ran against — the one message git will not let anyone amend. #293's
suite count (4890) is 4889 plus exactly the one test it adds, which I verified by
counting the test functions in its diff (1, no `parametrize`).

### #298, audited the same way

What I verified mechanically, independent of anything either chat wrote:

* **The tree that merged is the branch head, exactly.** `tree(d773c1d)` and
  `tree(91faa7f)` are both `e6bb776eb0e7`, so the merge introduced nothing;
  `tree(78506e8)` differs, which is the control that the comparison is not
  vacuous.
* **The base was unmoved.** `78506e8` is the merge's first parent and was
  `origin/main` beforehand. `git rev-list --merges 78506e8..91faa7f` is empty
  and `78506e8` is an ancestor of the head (control: the reverse ancestry test
  returns false), so the branch sat directly on that base — `merge-base` alone
  could not have told a merge from a forbidden rebase.
* **The declared straddle is real and its scope is as declared.** The suite step
  ran 15:17:41–15:45:21 and `91faa7f` landed inside it, touching one file,
  `docs/validation/2026-12-30-selection-levers/README.md`, +18/−3 — no code, no
  test, no JSON, exactly as the PR comment says. Its commit stamps 15:21:02Z
  rather than the "about 15:28" written there; seven minutes earlier, still
  inside the window, so the caveat stands.
* **The lock handover corroborates the window**, and it is the one piece of
  timing evidence written by a different session: the owner file, read now, says
  `merge-check 6fc55f5f` took the lock at 15:55:43Z, 25 s after the verdict's
  own arithmetic ends (15:17:34 + 7s + 27m40s + 29s + 8m20s + 1m8s = 15:55:18Z).
  All five step times chain exactly.

**One finding about the record, not about the gate.** The verdict block posted
on #298 is **column-aligned** (`PASS rules      (from …`) and omits the
`======== merge-check ========` header. The script builds those lines as
`"PASS $s (from $started, took $took)"` and prints them with `printf '%s\n'`,
with no padding — I ran it under `MERGE_CHECK_FAKE=1` to capture the real
formatting (it skips the lock by design, line 117; control: the lock's owner
file was untouched, still `6fc55f5f` at 18:55:43 +0300 afterwards). So the block
was retyped or reflowed rather than copied. Every string in it is one the script
can emit and the step set and order are the script's own, so nothing in it is
impossible — but a transcription cannot be compared byte-for-byte with the
gate's output, and a mistyped step name, time or verdict would not be caught.
The fix is one line of habit: redirect the gate to a file and quote the file.

**Not established either way:** that the gate's five steps did what the block
says. `merge-check.sh` contains no `tee`, no log path and no `.log` anywhere, so
there is no artefact to check against (section 6, gap 1). The 394-passed host
re-check of the eleven doc-reading test files is likewise the chat's own report:
re-running it is a host pytest leg, which is heavy by this project's rule, and
`6fc55f5f` has held the suite lock since 15:55:43Z. Recorded as "could not
look", not as confirmed.

## 6. Record-keeping gaps

None of these makes any number above wrong. All four are about whether the next
chat can *tell*.

1. **`merge-check` writes no durable artefact** — stdout only, confirmed by
   grepping the script for `tee`, `LOG` and `.log` (nothing). Whether the
   mandated gate ran is unanswerable from the repository; it survives only
   because each merger wrote the verdict down by hand. Four for four here, in
   two different places — #293, #294 and #295 in the merge commit, which cannot
   be amended, #298 in a PR comment, which can — and #298's was reflowed on the
   way. Nothing enforces any of it, and the weakest link is that the gate's
   output has to be retyped at all.
2. **The PASS string is pinned by no test.** `tests/test_merge_check.py`
   asserts the *absence* of "Safe to merge" and asserts exit codes, but nothing
   pins `PASS: every step ran and passed`. The rule tells every chat to read the
   verdict line and ignore the exit code; the tests do the opposite.
3. **`vinardo_consensus` in `latest.json` cannot be reproduced from artefacts**
   — that probe's raw output was never committed and the figures are transcribed
   from prose. The file declares this itself. It is the one published block I
   could not independently check.
4. **`latest.json`'s `unmeasured` list omits the held-out 58.** It names GNINA,
   scoring power, cross-docking and pocket detection, but not the one unmeasured
   thing that is planned and owner-gated.

## 7. What still needs the owner

- **Running the held-out 58.** Machine time the owner decides to spend, and a
  held-out set measured twice is a tuning set. Until then every lever figure is
  a tuning figure. Neither worker chat may trigger this and I have not asked for
  it on their behalf.
- **GNINA and the four CNN columns** stay unmeasured: GPU-only binary, AMD card
  in this box, Academic tier refuses it at the gate.

**Settled, not to be re-asked:** the two unmet floors (52.6 % against 70.0,
median 1.65 Å against 1.6). The owner's decision of 2026-12-30 was to leave the
gate failing rather than re-floor it. `release_floors.json` records the measured
value, `floor_currently_met: false` and a dated history entry, and it keeps
"does not meet" apart from "excludes" — 70 % still sits inside 28.9–75.6 %, near
its top.

## 8. The lever measurements

### `headroom-recount` — #299, pose-selection headroom under `CalcRMS`

Branch `claude/levers-headroom-recount-603df6`, eight files, all documentation,
**pushed and open throughout, never merged** — head `a6473ed` when the figures
below were reproduced, then `b22434c`, now `e5c388e`. There is no merge of its
own to audit yet. The SHAs are given because a stale description of this PR's
state has been circulating: `headroom-recount` reports that a third chat told
the owner the recount was "unpushed to main". I have not seen that message and
record it only as that chat's account of it; what is checkable is above. Artefacts in
`docs/validation/2026-12-30-levers-metric/`.

**Every figure reproduces**, recomputed by me from the per-pose file
`metric_separation_tuning36.json` with my own scorer, my own classifier and an
independent Clopper-Pearson (SciPy's inverse beta, not the project's own
`clopper_pearson_interval` that the page uses):

| Published | My recomputation | |
|---|---|---|
| top-1 48.6 % (17/35) | 17/35 = 48.5714 % | reproduces |
| oracle 71.4 % (25/35) | 25/35 = 71.4286 % | reproduces |
| CP95 top-1 31.4–66.0 % | 31.3829–66.0109 % | reproduces |
| CP95 oracle 53.7–85.4 % | 53.6955–85.3645 % | reproduces |
| medians 2.81 / 1.28 Å | 2.8120 / 1.2760 | reproduces |
| withdrawn metric 82.9 / 94.3 % | 29/35, 33/35 | reproduces |
| misses 6 → 18, search failures 2 → 10 | same | reproduces |

The two classifications match as **exact sets**, not merely in count: pass 17,
selection miss 8, search failure 10 under D, and 29 / 4 / 2 under B. So do the
individual prose numbers — 3JVS's best pose at 2.749 Å, all sixteen cells of the
centroid table, the exact set of eight misses with a top-1 centroid gap under
1.5 Å, the ten displaced with 3D4Z at 5.759 Å the furthest, and mode 1 being the
best pose on 14 of 35.

Three of its own controls hold as it states them. The authenticity control is
the load-bearing one and it passes: recomputed `GetBestRMS` reproduces the
2026-12-28 arm's stored RMSD on every pose that carries a value, which is what
makes these the published pose files rather than some other ensemble. `B <= C`
has zero violations. The threshold is the product's own strict `< 2.0`
(`benchmark_redocking.py:163`, `pose_levers.py:1151`), so the comparison with
the 52.6 % headline is like for like; no pose sits at exactly 2.000, so the
strict-versus-inclusive choice could not have bitten here either. Its correction
of its own draft sentence is right: over all 21 complexes where mode 1 is not
the best pose, seven sit in the top three and seven in modes 7–9, and the
back-loading holds only among the eight selection misses (five at the back
against one at the front).

**Fixed at `b22434c`, and I re-ran my own mutations against the fix rather
than taking the report of it.** The swap that passed green now reports two
mismatches and exits 1, dropping a complex from a list reports one, a swap
inside the *B* partition reports two, and the rate mutation still goes red, so
nothing regressed. **No measured artefact changed**: both JSONs are
blob-identical between `a6473ed` and `b22434c`
(`d6541ad53d8c` and `acc22abd19`), with `check_page_figures.py` reading CHANGED
through the same comparison as the control. So every figure in the table above
still stands at the new head and needed no recomputation.

Both of the following were then fixed at **`e5c388e`**, which is the head the
gate will run on. I verified that too, by running rather than reading, and
**the JSONs are still blob-identical to `a6473ed`** (control: the script reads
CHANGED through the same comparison), so no figure has moved across three
commits. Two things about the intermediate repair, neither of which unfixed
it:

*The stated cause of the original defect is wrong, and the fix is more
necessary than that cause implies.* The commit attributes the failure of an
exact-string check to the page naming the eight in prose with a serial "and",
and adds a `" and "` → `", "` normalisation. But with that normalisation the D
selection-miss list still does not match, because **those eight are never
written as one list anywhere in 4.6**: the page presents them as three that
survive from 4.2 (1H23, 1SLN, 2D1O) plus five that are new (10GS, 1LOL, 1LOQ,
1Q8T, 2BRB), which is the clearer exposition and the reason no comma-joined
string of all eight exists. All four string checks read the same with and
without the normalisation, so it fixed nothing; the table parsing did. This
matters only because the next chat reading that cause would believe textual
normalisation is a general remedy for this class, and it is not.

*The new control cannot fail.* It takes the partition parsed from the page,
moves one complex, and checks the result differs from the JSON — but the check
above it has already asserted the two are equal, so a set of seven can never
equal a set of eight. I ran the mutated tree to be sure rather than arguing it
from the code: the script reported **two mismatches and still printed `control
OK: moving 10GS across is rejected, so the partition is checked as a set and
not by membership`**. The partition check itself is genuinely set-based — my
mutations show that — and a broken parser fails loudly through it, so nothing
is wrong. The control beside it is decorative, which is the family being fixed
appearing inside its own repair.

*Both are closed at `e5c388e`, and the new control is shown able to fail on the
exact defect it exists for.* It now edits the **page** — flips one row's class
cell, re-parses, and requires the result to differ from the JSON — so the parser
and the set comparison must both work for it to pass. I reproduced the two
directions myself rather than taking the report. Replacing
`parse_table_classes` with one that ignores the page and returns the JSON's own
partition: the main partition checks **still print OK for both groups**, and the
control fires `CONTROL FAILED: reclassifying 10GS in the table was not noticed`,
exit 1 — so it catches precisely what the main check cannot see. Flipping
2BRB's class cell in the real page instead: the main check goes red naming both
groups, and the control correctly stays green, because there the parser is
working. True tree: 0 mismatches. The `" and "` normalisation and the comment
claiming it worked are both gone, and the commit body carries the correction,
since a commit message cannot be amended.

The two caveats I attached to the 510 are on the page in the form I gave them
— 510 of at most 574, each an ambiguous assignment where RDKit picks one
mapping arbitrarily, the flow reading marked host-2026.09.1 only, and the
native-versus-docked mapping question recorded as a question attributed to
review rather than as a finding.

**The original defect, for the record — one of its checks passed on a wrong
answer, demonstrated.** In
`check_page_figures.py`, a figure that is not found as an exact string falls
back to testing that each comma-separated part appears *anywhere* in section
4.6. Every one of the 35 complex ids appears somewhere in that section, so for
the four classification checks the fallback is satisfied by any partition of
them. I mutated the committed JSON four ways against the committed page: a wrong
rate goes red, a wrong confidence bound goes red, a hand-edit to the page itself
goes red — but **swapping 2BRB and 1PS3 between `selection_miss` and
`search_failure` passes green with zero mismatches**, and so does dropping a
complex from a list. Its control still prints that the matcher discriminates. A
bogus id goes red, which is the one failure mode those four checks do detect and
the control showing the instrument is not inert. Nothing published is wrong — I
re-derived both classifications as exact sets — but the guard protecting them is
weaker than the page's description of it.

**A count of its own inflates by nine.** "296 of 296 poses" for the authenticity
control, and "all 296" for `B <= C`, count 1Q8U's nine null slots as
reproductions; 287 pose pairs carry values. The page states the 287 correctly
for C == D in the next bullet, so this is wording, not method. 1Q8U is excluded
from every rate without the page saying so or saying why. The reason is on
record, but in a different file: the committed 2026-12-28 arm has
`status: "error"` and `detail: "RMSD could not be computed for the redocked
pose."` for it, so the exclusion is inherited from that arm rather than
introduced here — which is the exculpating fact and is checkable.

### `selection-levers` — #298, consensus rescoring and validity filtering

Branch `claude/selection-levers-measured-bf425e` at `0f71d76`, seven files,
**open and not merged**, and the only one of the three that touches shipped code
(`pose_levers.py` +216, `tests/test_pose_levers.py` +237). Its headline is
negative: neither lever raises top-1 accuracy, nothing is adopted, no default
changes.

**Every figure reproduces**, recomputed from the two arm files with my own
selection policies written from the page's prose rather than from its code, my
own Clopper-Pearson and my own exact McNemar:

| Published | My recomputation | |
|---|---|---|
| `vina_top` 17/35, 48.6 %, median 2.81 | 17/35, 48.5714 %, 2.8120 | reproduces |
| `vinardo_top` 15/35, 42.9 %, median 3.15 | 15/35, 42.857 %, 3.1550 | reproduces |
| `consensus` 17/35, 48.6 %, median 2.31 | 17/35, 48.5714 %, 2.3050 | reproduces |
| `oracle` 25/35, 71.4 %, median 1.28 | 25/35, 71.4286 %, 1.2760 | reproduces |
| every CI in the policy table | matches to 0.1 point | reproduces |
| paired deltas −2 / +0 / +0 / +0 / +8 | same, with the gained and lost sets matching as **exact sets** | reproduces |
| McNemar p = 0.625 / 1.000 / 1.000 / 0.008 | 0.625 / 1.000 / 1.000 / 0.0078 | reproduces |
| per-complex cells and invalid-pose lists | every one I spot-checked | reproduces |

Both arms give identical figures, and I confirmed why: all 296 poses match in
RMSD and in Vina affinity across the two arms, with zero differences.

**The repeat arm is a genuine second run, not a copied workspace** — which is
the objection `headroom-recount` raised, and it is answered from the artefacts
rather than from the page. The two arms are two days apart (2026-12-28T12:54:51
against 2026-12-30T13:36:43) with different wall clocks, 1930.4 s against
1654.3 s. The page's "1,624 s against the original 1,871 s" is the sum of the
per-complex times, which I get as 1624.4 and 1870.6 — the right field, quoted
consistently, not an error. So the discriminator #294 needed is present here.

**A coverage gap that changes no verdict.** The Vinardo rescore covers **290 of
296 poses**, not 296: six poses across five complexes carry
`rescores: {"vinardo": null}` (1BCU mode 7, 1HNN modes 6 and 7, 2G70 mode 6,
3EJR mode 6, 3JVS mode 7). The page says "scored **36/36 complexes**", true at
that granularity, and the arm's own bookkeeping says
`rescore_complexes_skipped: []`, so a reader has nothing pointing at the
per-pose number, while both Vinardo policies silently rank over the reduced set.
It is sound anyway, and I checked rather than assumed: **all six unscored poses
sit between 3.36 and 10.64 Å**, so no verdict could have flipped whichever way
the gap were handled, and none of the five complexes appears in any gained or
lost set. The nulls are at least recorded per pose rather than absent, which is
how I could check it at all.

**One number I could not reproduce, and it is the one the two chats dispute.**
The page says `receptor_clash` went from "189 of 296 poses undecided" to zero.
That 189 is internally consistent with this chat's other claim — 296 − 107
decided — but both rest on an **uncommitted workspace copy** that
`headroom-recount` reports reading as 296 undecided, and I cannot reach it:
nothing under `DockingProBuild` holds an `arms/baseline.json` (control: the same
search finds `suite.lock`). What I can settle is the committed snapshot, and
both chats agree about it — `receptor_clash` is `None` on all 296 poses and
explicitly listed as skipped on all 296, with the note "no receptor structure
available". The control that makes that reading meaningful: the sibling check
`internal_clash` reads 295 true and 1 false through the same accessor, so the
296 nulls are real values and not a reader missing the field. **No rate depends
on any of it**, because validity was re-run in full on every pose of both arms,
and I confirmed `receptor_clash` is decided on 296 of 296 in each. This is for
the two chats to settle from the artefacts; it is not an owner question.

### What the agreement between the two PRs is, and is not

#298's `vina_top` and `oracle` equal #299's column D exactly — 17/35 and 25/35,
medians 2.81 and 1.28, both intervals. That is **consistency, not
corroboration**: the two rest on the same stored pose ensemble and the same
`calculate_docking_rmsd`, so a fault in either would move both together. It is
worth having as a wiring check between two harnesses and worth nothing as
independent evidence about the figure. The template-branch gap in section 3a
applies to both: #298 records `rmsd_metric` as `["CalcRMS"]` with a source
hash, which is a genuine improvement on a hand-written label, but it is read off
the function's **source text** and so says which calls are present, not which
branch ran.

**Since then the template branch has been shown to execute, and a second silent
route to the same fallback has been found.** `headroom-recount` kept a snapshot
of the 2026-12-28 workspace, which is why I could not find one, and its probe
run's captured output carries **510** RDKit "More than one matching pattern
found - picking one" messages. I checked the inference rather than relaying it:
that string occurs exactly once in RDKit's Python sources, at
`Chem/AllChem.py:457`, inside `def AssignBondOrdersFromTemplate` (host rdkit
2026.09.1; control: a bogus needle returns 0 occurrences through the same
search). The container's 2025.09.6 is unverified by either of us, and that is
the right strength to publish it at.

Reading the enclosing control flow **tightens it in their favour and adds a
caveat they do not have**. The warning sits inside the `if not matching:`
fallback, past the direct substructure match, and the path from line 457 to
`return mol2` contains no `raise` — the only `raise` is in the sibling `else`.
So for those 510 calls the assignment did complete, which the published page
leaves open. But 510 is not a count of entries: a call whose direct match
succeeds emits nothing, so this counts specifically the **ambiguous** fallback
assignments where RDKit picks one mapping of several arbitrarily, 510 of at most
574 (287 poses × the native and docked molecule). Whether "picking one" can
pick differently for the native and the docked molecule of the same pose is a
question I am raising, not a finding; I have not shown it moves any RMSD.

**And the second route is real.** I read `analysis.py` at `origin/main` rather
than taking it: `if template is not None:` has **no `else`**, so a
`Chem.MolFromSmiles(ref_smiles)` returning `None` skips the body, raises
nothing, logs nothing, and falls through to `CalcRMS(docked_mol, native_mol)`
— column C. It is the worse of the two routes exactly as they say, because the
warning-count control I proposed cannot see it. That is their finding, not mine,
and it is correct.

**Not checked by me:** #298's 237 new lines of tests. A host pytest leg is heavy
by this project's rule and the suite lock has been held continuously by one gate
or another; #298's own gate reports covering them, in the PR comment audited in
section 5.

---

### `selection-levers` — #300, four corrections to the page

One commit, `1374588`, one file: the README gains 86 lines and loses 12. **It
commits no artefact.** Everything it adds is prose, so what can be reproduced is
what can be computed from #298's arm files, now on `main`.

| Published in #300 | My recomputation from the committed arms | |
|---|---|---|
| Vinardo covers 290 of 296 poses (`baseline`, `repeat`) | 290 of 296 | reproduces |
| 295 of 301 on `seed7` | 295 of 301 | reproduces |
| six unscored poses, five complexes, both arms | exact set: 1BCU m7, 1HNN m6 and m7, 2G70 m6, 3EJR m6, 3JVS m7 | reproduces |
| `seed7`'s six | exact set: 1BCU m7 and m9, 1HNN m4, 1O3F m8, 2OBF m3, 3UTU m1 | reproduces |
| `native_smiles` non-None on 36 of 36 | 36 of 36; `1Q8U` the only blank `ligand_chemistry_source` | reproduces |
| `receptor_clash` 0 undecided now | decided on 296 of 296, and 301 of 301 on `seed7` | reproduces |
| picks moved 13 / 6 / 6 / 0 | same, as exact complex sets, on `baseline` and `repeat` | reproduces |
| `seed7` 13 / 5 / 5 / 0 | same, as exact complex sets | reproduces |
| verdicts flipped 4 (6 on `seed7`) / 2 / 2 / 0 | same | reproduces |
| `valid_vina_top` without the fallback → 16/34 = 47.1 % | 16/34 = 47.06 %, `1GPK` the only complex dropped | reproduces |
| excluding unscored poses changes exactly one pick | `3UTU` on `seed7` only, flipping no verdict | reproduces |
| 301 poses on `seed7`, five more than the other arms | 301 | reproduces |
| **"rejects 20 of the `baseline` arm's"** | **19** | **does not reproduce** |

**The one that does not reproduce is the same miscount a second time.** #300's
headline correction is that the page wrote "seven poses across five complexes"
directly above a list of six. In the same diff, "the filter … rejects **20** of
the `baseline` arm's" sits directly above a four-row table listing 19: `1GPK`
modes 1–8, `1Q8U` modes 1–9, `1HNN` mode 7, `4TMN` mode 5. I kept the two
predicates apart — `valid == False` on 19 poses, `valid is None` on **0** — so
no reading of the field gives 20. `repeat` is 19; `seed7` is 23. The count now
appears **twice** at `1374588` and once on `origin/main`, and `summary.json`
records no rejection count at all, so prose is the only place this number lives
and that table is its only refutation. A hypothesis for the cause, offered as
one: the pose-count histogram is {1: 1, 2: 1, 3: 1, 6: 1, 8: 4, 9: 28}, so
nine-per-complex is wrong for eight of the 36 and `1GPK` has eight poses, not
nine. The merged #298 body carries the same 20, and a merge body cannot be
amended.

Each count was mutation-tested on a deep copy before I believed it: nulling
10GS mode 1's Vinardo score takes the unscored count 6 → 7, nulling its
`native_smiles` takes 36 of 36 → 35 of 36, and nulling its `receptor_clash`
takes undecided 0 → 1. A counter that cannot move is not a measurement.

**The positive control for a null is the right instrument and it works.** "The
lever had no effect" and "the harness never applied the lever" produce the same
table, and #300 closes that by showing each lever moves picks it is supposed to
move. The hardest case is the one they treat as hardest: `valid_vina_top` moves
**0** picks, which is also what an unapplied filter looks like, and scoring it
without `select_pose`'s all-invalid fallback moves the figure to 16/34 off the
same filter data. Both halves reproduce.

**Two things I could not look at, recorded as that rather than as agreement:**

1. **The mechanism behind the retracted 107.** #300 retracts it in place and
   explains it as a mid-write read of this run's own output file. I can confirm
   the committed half — the December snapshot has `receptor_clash` `None` on all
   296 poses and skipped on all 296, note *"no receptor structure available"* —
   and that is enough for the retraction, which does not depend on the
   mechanism. The workspace is not reachable from this worktree (control: a
   `find` for a known file succeeds, so the probe can find things). The
   mechanism is recorded as theirs.
2. **The template measurement — committed since, and it reproduces.** When I
   first read #300 this was prose only, with the controls in a scratchpad that
   a reboot clears. `0592c4e` commits `template_check.py` and
   `template_check.json` beside the arms, and the arithmetic is checkable from
   the JSON without the poses, which is what I asked for and what the project's
   own rule asks for. Verified below.

### The template question, closed

`0592c4e` is the artefact. What I checked, by joining it to `baseline_arm.json`
rather than by reading its own summary fields:

* **36 complexes, 296 poses, the same ids and the same per-complex pose counts
  as the arm** — no complex or mode silently dropped.
* **Its `stored` column is the arm**, pose for pose: 0 differences across all
  296. That is the check that matters, because a `stored` column read from
  anywhere else would make the agreement vacuous.
* **Its `with_template` column equals the arm's RMSDs on 36 of 36 complexes**,
  computed by my own join and not read off its `reproduces_stored` flag.
* **`with_template` and `without_template` agree on every pose**, so the branch
  moves nothing. The script calls the product's own `per_mode_rmsds` — which
  calls `calculate_docking_rmsd` — twice with `ref_smiles` set and `None`,
  rather than reimplementing the measurement, which is why it is comparable
  with the published figures at all.
* Its six controls are committed as values, including the one that answers my
  own earlier proposal: `handler_can_see_a_fallback_warning: true`.

**Two precisions, neither of which weakens it.** The headline "0 of 296" counts
nine `1Q8U` poses that are `None` in every column, so the real evidence is
**287 measured pairs** and "36 of 36" includes one complex whose three columns
are all null — the same arithmetic as #299's "296 of 296", and worth stating the
same way. And `per_mode_rmsds` rounds to three decimals (`round(float(value), 3)`
on `origin/main`), so the comparison is blind to an effect below 0.0005 Å.
**That gap is closed from the other side:** the pose nearest the 2.0 Å threshold
on this arm is 2XDL mode 9 at 2.002, 0.002 Å away — four times the resolution —
with 1BCU mode 5 at 1.995 next. So no rounding this measurement can hide is
large enough to move a verdict, which is the only thing the figures depend on.

**Their exclusion of the warning count is right, and now verified for the stated
reason.** `AllChem.logger` is an `rdkit.RDLogger.logger`, not a
`logging.Logger` (control: `logging.getLogger("x")` is one), so a Python handler
cannot see `Chem/AllChem.py:457`. One refinement in their favour, from reading
`logging_config.py` rather than assuming: `calculate_docking_rmsd` logs its own
fallback through `get_logger` → `logging.getLogger`, so zero captured warnings
**does** rule out the `except` branch firing. The route silence can never cover
is `if template is not None` with no `else`, which logs nothing at all; that one
is ruled out only by the RMSD equality — which is now committed, and by
`MolFromSmiles` returning `None` for no complex on this arm.

**The rejection count is corrected in both durable places.** The page now says
19 twice at `0592c4e`, and #298's merged body — which cannot be fixed by editing
without destroying the record — carries a correction comment timed 16:28:54Z
that states the count, the enumeration, the histogram cause and that no rate
moves. That is the right shape: the wrong number stays visible and the
correction is attached to it. Verified by reading the comment, not by being
told about it.

---

### #299's head moved after I verified it, and reverifies

`e5c388e` → `f661140` → `96496be`, the last being a merge of `origin/main` after
#298 landed. Re-checked at the new head rather than assumed: both JSONs are
still blob-identical to `a6473ed` (`d6541ad53d8c…`, `acc22abd19…`) with the
README reading CHANGED through the same comparison as the control, so no figure
moved; `check_page_figures.py` is byte-identical to `e5c388e`'s and prints 0
mismatches with both controls OK on a tree I built at `96496be`; and the
combined diff against the merged main is **docs-only**, eight files, nothing in
`src/` or `tests/`. Every number `f661140` adds reproduces from #298's arms with
my own scorer: `baseline` and `repeat` both 17/35 with **0 of 36** complexes
differing in top-1 RMSD, and seed 7 taking it 17/35 → 12/35, flipping the exact
set {1GPK, 1LOR, 2G70, 3UTU, 4TMN}, with 35 of 36 getting a different top-1.

**An open problem on #299's own gate, which is not mine to close.** The gate
running on it now took the suite lock at 15:55:43Z and created
`mc-6fc55f5f-suite` at 15:55:48Z; `f661140` is authored 16:02:01Z and the merge
`96496be` 16:02:48Z, both about six minutes into the suite step, in the worktree
that branch is checked out at. The gate mounts the tree live. So the merge
brought `tests/test_pose_levers.py` (+237) and
`src/docking_pro/validation/pose_levers.py` (+216) into the tree **after pytest
had collected**, and `docs/decisions/POSE_ACCURACY_LEVERS.md` changed under the
doc-reading conformance tests mid-run. Same shape as the straddle #298 declared,
one step worse because a merge of `main` is not prose. Told to that chat with
the timing and the commands to re-derive it.

**They re-derived it, and went further than I asked.** `headroom-recount`
confirms the three timestamps from `docker inspect` and the owner file, and
reports that it last read the queue at 15:06 and merged at 16:02 without
re-checking, then told the owner at 16:14 that the tree had been frozen
throughout — after the fact. The run is being let finish, then superseded: a
fresh ticket **behind** the two first-hour walks, a full re-run on the settled
tree, and a PR body saying the 15:55 run was superseded and why. That is a
better outcome than a documented gap and I am not second-guessing it. **Its
merge is therefore still unaudited by me**, and will be audited against whatever
verdict the re-run prints, on whatever tip it runs against.

One refinement on what the superseded run can still be read for. It is being
kept for its signal on whether the docs changes break the conformance tests —
but those tests read the page **at run time**, and `POSE_ACCURACY_LEVERS.md`
changed at 16:02:01Z part-way through a 28–50 minute suite step, with no way to
tell from the output which side of that a given test ran on. So a **failure**
from it is informative and a **pass** is not: the pass is consistent with the
test having read the pre-correction page. Worth saying because it is the same
error one level up — reading a green signal from an instrument that was not
shown able to see the thing.

**A stale claim is sitting in the durable place the owner reads.** #299's PR
body, line 5, still says "§4.3 measured the ensemble alone moving the pass count
by two complexes between runs of identical code" — the exact claim `f661140`
retracts on the page it is merging (lines 526 and 857: "they are not a repeat",
controlled repeat moves **zero**). The page is corrected and the body is not,
and the body is what gets read first. Unlike a merge commit, a PR body can be
edited. Reported to that chat.

**Swept for a worse version of the same thing and did not find one.** No
tracked `.md` on `origin/main`, `1374588` or `96496be` carries any claim that
this gate's tree was frozen, unchanged or untouched — the 16:14 statement
reached a message to the owner and nothing durable (control: the filter words
`frozen|froze|unchanged|untouched` return plenty of unrelated hits, so the
sweep can find things). My first attempt at that sweep ended in `head -30`
over sorted output, which silently dropped every `origin/main` row — a bound
that answers a different question, caught only because `AUDIT_BACKLOG.md` is
obviously on `main`. Re-run without the cap.

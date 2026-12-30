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
2. **All three merges in this workstream (#293, #294, #295) carried a full
   `merge-check` PASS on the exact tree that merged**, with the base verified
   unmoved immediately before each merge. I re-derived this from the gate logs
   and the merge commits, not from the PR bodies.
3. **No withdrawn figure survives anywhere as a live claim.** Every remaining
   occurrence of 78.9 % / 15/19 / 1.07 Å is a dated archive, a historical
   framing, an estimator worked example, or a test enforcing the correction.
4. **The 19 complexes behind 52.6 % are a subset of the 36-complex tuning
   set.** Any lever measured on the tuning set and then shown lifting 52.6 % is
   partly scoring itself. This is measured below, not asserted.
5. Two release floors remain unmet and unchanged, **by the owner's decision of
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

**"The bond-order template moves nothing" is a fact about 19 complexes, not
about the metric.** C == D was demonstrated on the 19 published rows. The tuning
set has 36. **17 of them carry no equivalence evidence at all** — 1F8B 1F8C
1LOQ 1LOR 1OS0 1Q8U 2D1O 2G70 2OBF 2XDL 2YKI 3AG9 3D4Z 3EJR 3FCQ 3JVS 3UTU. On
those, a silently absent template could move an RMSD. Quoting C == D for the
full 36 would overreach, and both worker chats have been told so.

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

That last row is the one I would point at as evidence the work is being done
honestly: the probe that disagreed with its own primary measurement was
recorded and explicitly not relied on, rather than quietly dropped.

**Could not look:** nothing in this section. CI is excluded by standing rule
(Actions billing off until 2027-01-01), so red checks on these PRs never ran any
code and are not evidence either way.

## 5. The merges

| PR | Merged | Gate verdict | Tree gated | Base at merge |
|---|---|---|---|---|
| #294 | 11:15:05Z | PASS, all 5 steps | `99a39e3` = the head that merged | `f83e400`, re-checked 23 s before merging |
| #293 | 11:54:57Z | PASS, all 5 steps | `c52a2dd` = the head that merged | `563bf5e`, confirmed unmoved |
| #295 | 12:24:33Z | PASS, all 5 steps | `79cc2e0` = the head that merged | `c5cc7a6`, confirmed unmoved |

Each merge commit records its own verdict with the SHA and base it ran against —
the one message git will not let anyone amend. #293's suite count (4890) is
4889 plus exactly the one test it adds, which I verified by counting the test
functions in its diff (1, no `parametrize`).

## 6. Record-keeping gaps

None of these makes any number above wrong. All four are about whether the next
chat can *tell*.

1. **`merge-check` writes no durable artefact** — stdout only. Whether the
   mandated gate ran is unanswerable from the repository; it survives only
   because all three mergers wrote the verdict into the merge commit by hand.
   Three for three here, but nothing enforces it.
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

## 8. Pending

The two lever measurements were still running when this was written:

- `headroom-recount` — pose-selection headroom under `CalcRMS`.
- `selection-levers` — consensus rescoring and validity filtering on the
  36-complex tuning subset.

Neither had pushed a branch at the time of writing. **No figure from either is
verified yet.** Both have been sent the reproduced base above and the tuning-set
bound in section 2. This section is updated when they publish.

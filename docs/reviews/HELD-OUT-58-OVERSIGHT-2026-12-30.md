# Oversight of the held-out 58: protocol review before the run, figures re-derived after it

2026-12-30. Oversight session for the one-shot held-out benchmark; the run itself was
`heldout-run`, in a separate worktree, on the owner's authorisation.

**What this session did not do: it did not run the benchmark, or any part of it.** The
held-out subset's own rule is that it is run once — *"a held-out set measured twice is a
tuning set"* — so an oversight session that docked even one of the 58 to check a number
would have destroyed the thing it was checking. Every statement below is derived from
committed artefacts and from code read at a named ref. Where a claim rests on a run, the
run is `heldout-run`'s and is named as such.

Two scripts sit beside this note in `docs/reviews/heldout-58-oversight/`, because a
demonstrated finding's reproduction belongs next to the finding:

| script | what it re-derives | proven able to fail |
|---|---|---|
| `verify_split_claims.py` | every structural claim in `casf2013_pose_v1_split.json` | yes — three mutations, below |
| `independent_scorer.py` | success rate, both denominators, Clopper-Pearson and Wilson intervals, from per-complex rows | yes — value mutation and boundary tests, below |
| `score_arm_policies.py` | all six selection policies of a lever arm, against a committed summary | yes — three mutations, below |
| `paired_arm_comparison.py` | two arms as paired data: discordant pairs, direction, exact McNemar | yes — two identical arms return no difference |

Neither imports `docking_pro`. That is the point: a figure that reproduces through them
reproduces against different code, not against the same code run twice. Two readings of one
artefact are one measurement.

---

## Verdict

**The protocol was reviewed before the first dock and conditionally signed off, with six
conditions. The held-out 58 were then measured once, on 2026-12-30: 34/58 = 58.6 %, exact
Clopper-Pearson 44.9–71.4 %. Every published aggregate reproduces here from the committed rows
through independent code — see Part 2d for the table, the command, and the mutation that makes
the check able to fail.** Two of this review's own conditions came out badly: C5 was first
retracted as unmeetable under `.gitignore:17` and then, once met, found to preserve nothing
(F11).

- The split is sound. Every structural claim it makes re-derives exactly, so the per-complex
  binomial interval the held-out
  figure carries is justified — subject to F1, which costs
  at most one unit of n and should be disclosed rather than fixed.
- Every pose-accuracy aggregate this project publishes today reproduces from the committed
  rows through independent code: the 52.6 % figure with its 28.9–75.6 % interval, and all
  eighteen lever-arm policy rates with theirs. Part 2 gives the commands.
- **The one thing that would most easily make the held-out number unpublishable is not the
  pipeline but the sentence around it.** Changing nothing but the random seed moved the same
  measurement 14.3 points on the tuning half, and a Clopper-Pearson interval contains none of
  that. Condition C1 is that the seed sentence sit beside the figure. If the CI is presented
  as the uncertainty, the figure is not publishable, however the run goes.
- Treated as the paired data it is (2b′), that swing is **5 complexes changing verdict and all
  5 going the same way**, with 19 of 35 RMSDs moving — at an exact McNemar p of 0.0625, which
  is the floor for five discordant pairs. So it is not a significant difference and must not be
  called one, and it is also not noise at the threshold. Both clauses, or the caveat misleads.
  The asymmetry's awkward question — is seed 42 lucky? — is settled by provenance: the value
  has been 42 since the first commit of this history and no commit has ever changed it.
- Six findings follow, two of them about code that will attach the wrong framing to a
  held-out figure by default (F2) and about a disclosure that a lab-facing page does not make
  (F3). F6 is the one to act on before the run rather than after: `root_fingerprint` records
  the workspace path, so the held-out arm's will differ from the tuning arms' for a benign
  reason, on a set where nothing can later be re-measured to settle it.
- One defect in my own instruments was found and fixed mid-review; it is written up in Part 2
  rather than quietly corrected, because it is the project's signature failure and I walked
  into it.
- **A correction to this review's own sign-off**, added after `heldout-run`'s second reviewer
  found what mine did not: the seal could refuse the authorised arm its own figure at exit 0,
  unrecoverably. Every question I had asked of that gate was whether something wrong could
  get *through*; the defect was the right token failing to open it. On a one-shot set that is
  the direction with no remedy, and I tested one side of a two-sided guard.

**Done since, on 2026-12-30:** Part 2d — every published held-out aggregate re-derived
from `heldout-run`'s committed rows, and the discovered-versus-`expected_native_ligand`
check for all 58, which was reported to me as vacuous and is not (2d′). Four further
findings, F9 to F12.

---

## Part 1 — the protocol review, before the run

Sent to `heldout-run` before its first dock, as a conditional sign-off with six conditions.
The conditions are reproduced here with the evidence each rests on, because the review is
the half of this job that could not be redone afterwards.

### Signed off as correct

Derived from `origin/main` at `d773c1d`.

- **Shipped defaults are genuinely shipped.** `benchmark_redocking` and the `baseline`
  lever arm both take `docking_params` from `DEFAULT_DOCKING_PARAMS` in
  `src/docking_pro/pipeline/run_defaults.py`, which is the same dict
  `src/docking_pro/ui/app.py` imports for a user's run. `baseline_arm.json`'s settings block
  is byte-identical to it, `num_modes: 9` included. The figure is of the product.
- **`--fresh` is required and the wrapper forces it.** Leftover workspace state has been
  observed to change a complex's RMSD at identical settings.
- **Vina only.** GNINA ships in the GPU edition alone and is a licensed feature; the
  Academic pack the professor beta ships does not include it.
- **`DOCKING_PRO_TIER=enterprise` in `scripts/run-validation-benchmark.sh` does not
  contaminate a Vina run.** Checked rather than assumed: the tier gates PLIP
  (`run_enable_plip: false` by default), tautomer enumeration and stereoisomer enumeration
  (`tautomer_enum: false`, `stereo_enum: false`), GNINA, consensus scoring and the benchmark
  pack. Nothing tier-gated is reachable on the Vina path under shipped defaults, so an
  enterprise-tier run and an Academic run produce the same pose. This belongs *in the
  report* rather than left for a reader to re-derive.
- **The RMSD metric is the corrected one.** `calculate_docking_rmsd`
  (`src/docking_pro/pipeline/analysis.py`) calls `rdMolAlign.CalcRMS`, not
  `AllChem.GetBestRMS`, and the `receptor_validation.validate_target_redocking` path the
  benchmark drives passes `ref_smiles=native_smiles`, so the SMILES bond-order template
  reaches the call.

### Correction to this sign-off: the seal had an unrecoverable failure at exit 0, and I checked it in one direction only

Added 2026-12-30 after `heldout-run`'s second reviewer found it. I had assessed the
authorisation gate and reported the phrase match sound. It was sound against the thing I
tested it against, and the defect was on the axis I did not test.

Verified here at `389add9`, the state my assessment covered, rather than taken from the
report. `scripts/seal_held_out.py:82` built the status with `held_out_status_text(args.token,
…)` — the token **unstripped**; the sealer's only `.strip()` (line 60) is on the *existing*
status, not on the token. `pose_levers._authorise_held_out:170` did `token =
str(authorisation).strip()` — **stripped**. So one trailing space on
`--held-out-authorisation`, which `cmd_dock` passes through unstripped, writes `…by arm
<token>␣␣at commit <sha>`, and the gate then searches for the single-spaced phrase, does not
find it, and **refuses the authorised arm its own figure** while the docking gate stays
correctly shut. Figure unre-derivable, set unmeasurable, exit 0. The sealer's own docstring
names that failure while the code committed it.

**What I missed, and it generalises.** Every check I ran on that gate asked whether something
*wrong* could get through: the bare-substring hole, the proper prefixes and suffixes of the
real token, the delimiter-bearing token. All false-positive questions. The defect is a
false *negative* — the right token failing to open the gate — and on a one-shot set that is
the direction that cannot be repaired, because the thing you would need in order to retry is
the measurement you have already spent. A two-sided guard needs both questions asked, and I
asked one. The same shape appears twice more in this note (`#F2`, and the checker defect in
Part 2) and I did not carry it across.

Fixed at `69f2d85` by rejecting rather than repairing, at dock time rather than seal time:
`validate_held_out_token` refuses leading, trailing and inner whitespace, and any token
containing `by arm` or `at commit` — the last of which closes a re-entry into the prefix
attack I *had* analysed, since a token `run at commit zz` yields a status in which the bare
token `run` matches. Their own exit 6 was separately found to be a check that could only
pass, comparing the gate's phrase against the template it was built from, which is a
substring of it by construction.

### The six conditions

**C1 — the seed moves the headline 14 points, and the run gets one draw.** The decisive
evidence, from `docs/validation/2026-12-30-selection-levers/summary.json` (merged in #298):

| arm | `vina_top` | oracle |
|---|---|---|
| `baseline` (seed 42) | 48.6 % (17/35) | 71.4 % (25/35) |
| `repeat` (seed 42) | 48.6 % (17/35) | 71.4 % (25/35) |
| `seed7` (seed 7) | **34.3 % (12/35)** | 68.6 % (24/35) |

`ARM_DESCRIPTIONS["seed7"]` is *"shipped defaults with random_seed 7 — a different search
trajectory, nothing else"*. `repeat_arm.json` and `seed7_arm.json` both record
`effective_n_cpu.effective: 8`, so the comparison is at equal thread count and the swing is
the seed's. Baseline and repeat agree to the complex, so the pipeline **is** deterministic
at a fixed seed and thread count; it moves **14.3 points across seeds** while the oracle
moves 2.8. The search finds the pose; the seed moves the ranking.

Held at seed 42 — the shipped default, and therefore the only seed a user gets, which is
what makes a one-shot number a statement about the product. But a Clopper-Pearson interval
on n = 58 is about **sampling of complexes** and contains none of this. The condition was
that the seed sentence sit beside the figure, not in a methods tail, and that presenting the
CI as *the* uncertainty would on its own make the number unpublishable.

**C2 — the denominator.** `benchmark_redocking.summarize_outcomes` computes
`success_rate_pct = 100 * n_pass / n_evaluated`, and `pose_levers.summarize_arm` passes
`(n_pass, n_evaluated)` to both interval functions. Both exclude errored and no-ligand
complexes from the denominator. That is honest internally — the excluded ids are listed —
but *"X % on the held-out 58"* over a denominator below 58 is a false sentence. Required:
headline over 58; the `n_evaluated` rate beside it, labelled; every excluded id with its
status; interval on n = 58 with the estimator named. An `error` row is a pipeline failure
and, for the claim *a professor installs this and docks*, a miss rather than an exclusion. A
`no_native_ligand` row on **this** set is an anomaly, not an exclusion, because all 94
entries carry `expected_native_ligand` at or above `MIN_LIGAND_HEAVY_ATOMS`, verified at
build time — unlike the 20-complex subset, which pins nothing and where 1A30's
`no_native_ligand` is legitimate.

**C3 — which harness, and pre-registering the headline policy.** `heldout-run` chose
`pose_levers.run_arm` with a new authorisation gate rather than
`scripts/run_validation_benchmark.py`. One thing argues strongly for it: `_arm_payload`
records `effective_n_cpu`, `run_location`, `prep_path_versions` and `prep_tool_tally`, and
`benchmark_redocking`'s payload records **none** of them — its `environment` comes from
`snapshot_environment_versions()`, which has no CPU count at all. Since
`DEFAULT_DOCKING_PARAMS` ships `n_cpu: null` → `resolve_cpu_count(None)` →
`multiprocessing.cpu_count()`, and `pose_levers`' own comment says *"Vina seeds its random
stream per thread, so this is the one unrecorded input that can move a pose while every
version string stays equal"*, the levers payload is the better artefact for a run that can
never be repeated. Conditions: the arm is `baseline` and nothing else (raising `num_modes`
to feed the oracle would change the top-1 distribution too), and the headline policy —
`vina_top`, the shipped Vina ranking — is written into the committed protocol **before any
number is seen**. The levers harness scores six policies in one pass; publishing *"consensus
does better on held-out"* after the fact is choosing a lever on the held-out set, which is
the one thing the split exists to prevent.

**C4 — verify the provenance fields populate before spending the set.** `baseline_arm.json`
on `main` has no `effective_n_cpu`, no `run_location`, no `prep_path_versions` and no
`prep_tool_tally` key at all — the 48.6 % headline arm predates them, while the two arms it
is compared against carry them. A field that is absent, or present and null, reads as
recorded. The condition was a one-complex dry pass on a **tuning** id first, with those
fields read by eye.

**C5 — commit the run log.** `calculate_docking_rmsd` has three paths of materially
different reliability — template-assigned `CalcRMS`, perceived-bond-order `CalcRMS`,
coordinate fallback — and which one produced a given number survives only in a
`logger.warning`. `ligand_chemistry_source` is a proxy and not the answer: a SMILES that
exists and still fails `AssignBondOrdersFromTemplate` falls back silently while the row
still reads `ccd`, and `receptor_validation.py` documents that exact failure occurring. A
one-shot run loses whatever is not written down.

**C6 — flip the seal, and fix the test that pins it.**
`tests/test_pose_levers.py` asserts `split["held_out_status"] == "UNMEASURED"`. Flipping the
status is the only mechanical bar against a second measurement, and it breaks that test;
both belong in the run's own PR, or merge-check goes red and the cheap way out is to leave
the seal reading UNMEASURED on a set that has been spent.

---

### Correction to C5: `.gitignore` would have discarded the one artefact C5 exists for

**C5 of my sign-off asks for the run log to be committed, and the repository made that
impossible under the obvious filename. I did not check it.** Raised by `heldout-run`
2026-12-30, after invocation 1 aborted; verified here rather than relayed.

`.gitignore` line 17 is `*.log`. From the main checkout, which is the only tree that can
answer an ignore question about an untracked file:

    git check-ignore -v docs/validation/2026-12-30-heldout-58/invocation-1.log \
                        docs/validation/2026-12-30-heldout-58/invocation-1-aborted.txt

returns `.gitignore:17:*.log` for the first path and nothing at all for the second. One
command that both passes and fails, which is why it is quoted here as the whole instrument.
`git add -A` stages nothing for an ignored path and exits 0, so the omission is silent.

**Why this is worse than a missing reviewer's convenience, which is how it was first put to
me.** C5's stated reason is that `calculate_docking_rmsd` has three paths of materially
different reliability — template-assigned `CalcRMS`, perceived-bond-order `CalcRMS`,
coordinate fallback — and which one produced a given number survives only in a
`logger.warning`, because `ligand_chemistry_source` still reads `ccd` when
`AssignBondOrdersFromTemplate` fails and the fallback runs. So on the happy path the figure
publishes, the rows publish, and the per-row reliability provenance is destroyed, with no
error anywhere and nothing in the artefact to indicate a loss. A condition whose whole
purpose is that *a one-shot run loses whatever is not written down* was defeated by a rule
that makes the writing down a no-op.

**What this says about the sign-off generally.** C1–C6 were written as conditions on the
*runner*. Not one of them was checked against the repository for whether it could be met.
This is the project's recurring shape in a new place: not a check that could only pass, but a
condition that could only fail, signed off because stating it felt like discharging it. The
other five have not been audited that way either, and this note does not claim they have.

### Invocation 1 aborted at complex 1 of 58, and the amendment I signed off

**Nothing was measured.** Invocation 1 started 2026-12-30T19:14:49Z at head `6cc6f1a` and
exited 1 seven seconds later at `[1/58] 1IGJ`. The committed checkpoint holds one row:
`status` error, `ligand_chemistry_source` `ccd_mismatch`, `top_rmsd_angstrom` null, `n_poses`
0, `poses` `[]`, `evaluated` false, `complete` false, `n_done` 1. The other 57 have no row.
`held_out_status` reads `UNMEASURED` at `ea4322b` and on `origin/main`. The failure is at the
prep stage, in 2.0 s, before any docking: the CCD chemistry for DGX does not match the
crystal residue. Nothing about where any pose lands has been seen, for 1IGJ or for the rest.

The stop was `run_arm`'s own `if fail_fast and index == 1 and not run.poses`, and 1IGJ is
`held_out[0]` in the registered order. The protocol pre-registers, at `ec73f7d`, that "an
`error` row is a pipeline failure: ... a miss, not an exclusion" over a denominator of 58 —
which requires the arm to carry on past an error. So a stopping rule silently overrode a
denominator rule, and the ordering is the only reason it was visible: had 1IGJ sorted
thirtieth, the run would have recorded it as a miss and continued.

**The amendment put to me: add `--no-fail-fast`, change nothing else. I said yes.** The
reasoning, in the order that matters:

* **Invocation 1 is not a measurement, so there is no first figure for a second to be
  selected against.** A 58-trial binomial needs 58 Bernoulli trials; zero were observed. This
  is the load-bearing argument, not the innocuousness of the flag, which is weaker and would
  not survive a completed run.
* **What was observed is input chemistry, not pipeline accuracy.** A CCD-vs-crystal mismatch
  for one ligand constrains nothing about pose placement.
* **The rule that pins 1IGJ at *miss* predates the run.** `git merge-base --is-ancestor
  ec73f7d 6cc6f1a` confirms the denominator commit is an ancestor of the head the run used;
  the control, `ea4322b`, is correctly not an ancestor. And `no-fail-fast` appears **0** times
  in the protocol at `ec73f7d`, so the rule was not written to cover the amendment.
* **The flag is inert with respect to science.** `fail_fast` occurs four times in
  `pose_levers.py` at `ea4322b`: the parameter, the docstring, the single `index == 1` test,
  and that raise's message. No second use. It is already on `origin/main`, so no code is being
  added for this run, and `cmd_dock`'s held-out branch does refuse only `--limit` and `--only`.
* **No resume path exists, which is the part the amendment's case needed and did not state.**
  `checkpoint_path` is only ever written in `run_arm` and is never read anywhere in the module
  or the script; `run_arm` starts from the full `pdb_ids` list. So invocation 2 re-attempts all
  58, 1IGJ included, and the checkpoint cannot drop a complex. **Had a resume path existed,
  `--no-fail-fast` would have been exactly the lever that silently removed a failing complex
  from a denominator of 58 while presenting as a stopping-rule change.**

**Where the set would be spent, stated so the line is not left implicit:** fixing the DGX
chemistry and re-running. That is a prep change chosen because a held-out complex failed, and
it converts an observed miss into something else. It is being refused, correctly. The line is
*selection on a held-out outcome*, not the invocation count.

**Conditions attached to the amendment, all checkable from the artefacts afterwards:** amend
the registered command block before starting rather than after, since at `ea4322b` the flag is
in appended prose three times and in neither command block; restate as the amendment's terms
the sentence "Invocation 2 added `--no-fail-fast` and changed nothing else", written in the
past tense about a run that has not happened; touch no code in the amendment commit, so
invocation 2's pipeline is byte-identical to invocation 1's — `ea4322b` touched none, 297
insertions and 0 deletions across `PROTOCOL.md` and the two artefacts; put the exact argv at
the top of the invocation-2 log, because neither artefact records `fail_fast` otherwise
(`_arm_payload` carries dock/prep/workflow overrides and not this, and the log header prints
Workspace/Arm/Complexes/Overrides/Checkpoint but not the command — in *this* failure shape it
is self-evidencing, since rows 2–58 after an errored row 1 require the flag, but that argument
does not survive the next shape); and keep `Overrides : dock={} prep={} workflow={}` identical
with the payload's `docking_params` the 12-key block the protocol registers, which invocation
1's matched on all twelve, `random_seed` 42 included.

**One prediction of this note held:** `run_location.root_fingerprint` reads `e7de74356211`,
the value pre-recorded for `workspaces/_heldout58` at `389add9`, before the run. See F6.

---

## Part 2 — the figures, re-derived

Every aggregate this project publishes on pose accuracy as of `d773c1d`, re-derived from the
committed per-complex and per-pose rows. Commands are given exactly as run, from this
worktree, against blobs extracted from `origin/main` rather than from a working tree.

### 2a — The published docking-power figure: reproduces in full

```
git show origin/main:docs/validation/2026-12-30/default_results.json > /tmp/pub.json
python -I docs/reviews/heldout-58-oversight/independent_scorer.py /tmp/pub.json
```

| published | value | re-derived | verdict |
|---|---|---|---|
| success rate | 52.6 % | 52.6 % | reproduces |
| numerator / denominator | 10 / 19 | 10 / 19 | reproduces |
| Clopper-Pearson 95 % CI | 28.9 – 75.6 % | 28.9 – 75.6 % | reproduces |
| median RMSD | 1.65 Å | 1.65 Å | reproduces |
| excluded | 1A30, `no_native_ligand` | 1A30, `no_native_ligand` | reproduces |

The rate over the **set** rather than the evaluated part is 50.0 % (10/20), CI 27.2 – 72.8 %.
Both are correct answers to different questions; the published pages ask the first and say so
("10 of 19"), which is why this one is not a finding.

The scorer recomputes `success` from each row's RMSD against the 2.0 Å criterion and ignores
the row's own `success` flag. Shown, not asserted: flipping `1BCU`'s flag to `false` leaves
the rate at 52.6 %, while changing its RMSD from 0.50 to 9.99 Å moves it to 47.4 %. The
boundary is strict — 1.999 Å passes, exactly 2.000 Å does not.

### 2b — The three lever arms: all 18 policy rates reproduce

```
git show origin/main:docs/validation/2026-12-30-selection-levers/summary.json > /tmp/sum.json
for a in baseline repeat seed7; do
  git show "origin/main:docs/validation/2026-12-30-selection-levers/${a}_arm.json" > "/tmp/${a}.json"
done
python -I docs/reviews/heldout-58-oversight/score_arm_policies.py \
    --expect-summary /tmp/sum.json /tmp/baseline.json /tmp/repeat.json /tmp/seed7.json
```

```
COMPARISONS MADE: 18
MISMATCHES: 0
```

Six policies × three arms: `n_pass`, `n_evaluated`, the percentage and the Clopper-Pearson
interval all agree, re-derived from the per-pose `vina_affinity`, `rescores.vinardo`,
`validity.valid` and `rmsd_angstrom` rows by a second implementation of `select_pose` and
`score_policy` written from their docstrings.

This is also the independent confirmation of condition C1, which until now rested on reading
the producer's own `summary.json`:

| arm | seed | `effective_n_cpu` | `vina_top` | oracle |
|---|---|---|---|---|
| baseline | 42 | **not recorded** | 48.6 % (17/35) | 71.4 % (25/35) |
| repeat | 42 | 8 | 48.6 % (17/35) | 71.4 % (25/35) |
| seed7 | 7 | 8 | **34.3 % (12/35)** | 68.6 % (24/35) |

Baseline and repeat agree complex by complex. Seed 7 against seed 42, at equal thread count
and otherwise identical settings, is **−14.3 points on the headline and −2.8 on the oracle**.
All three arms record `rmsd_metric.rdkit_rmsd_calls: ["CalcRMS"]`, so none of this is the old
`GetBestRMS` artefact. `baseline_arm.json`'s missing `effective_n_cpu` is F4's evidence,
read by the same tool rather than asserted.

### 2b′ — The seed effect as paired data, which is what it is

Added after `heldout-run` accepted C1 and raised a qualifier worth testing: that two arms over
the same 35 complexes are paired, so 14.3 points is "five complexes flipping" with an
uncertainty of its own. Half right, and the other half runs the opposite way.

```
python -I docs/reviews/heldout-58-oversight/paired_arm_comparison.py /tmp/baseline.json /tmp/seed7.json
```

| `vina_top`, baseline vs seed7 | |
|---|---|
| paired complexes | 35 |
| pass → fail | **5** — 1GPK, 1LOR, 2G70, 3UTU, 4TMN |
| fail → pass | **0** |
| concordant | 30 |
| exact McNemar p | **0.0625**, which is the floor for 5 discordant pairs (2 × 0.5⁵) |
| RMSD moved > 0.05 Å | **19 of 35** |

Same pair, `oracle`: 3 pass→fail, 2 fail→pass, p = 1.0000 against the same 0.0625 floor, 24 of
35 RMSDs moved. Control that the instrument can report *no* difference: baseline against
repeat is 0 discordant and 0 RMSDs moved, on both policies.

So the qualifier is right that this is not a statistically significant difference — with five
discordant pairs it *cannot* reach 0.05 however one-sided it is, and it must not be reported
as significant. But "five complexes flipping" reads as noise around the 2.0 Å threshold, and
a 5–0 split with more than half the set's RMSDs moving is not that. The caveat needs both
clauses or it misleads in one direction or the other. The oracle's 3–2 at p = 1.0 is the
other half of the same picture: search quality is statistically unmoved while the ranking is
not.

**And the question the 5–0 asymmetry raises, with the fact that disposes of it.** The shipped
seed beat the only alternative ever tested, 5–0. The first thing asked of a good held-out
figure at seed 42 will be whether 42 flatters the pipeline. Motive arguments do not answer
that; provenance does:

```
git log -S'"random_seed": 42' -- src/docking_pro/pipeline/run_defaults.py
6ecc16e 2026-12-06 01:51:19 +0300 Initial commit: Arene Docking source
```

`git log -L '/"random_seed"/,+1:src/docking_pro/pipeline/run_defaults.py'` returns the same
single commit, so the value has been 42 since the first commit of this history and no commit
has ever changed it. It predates every lever measurement and cannot have been selected on any
result. Stated with its own limit: this repository was re-rooted, so *the first commit of this
history* means 2026-12-06 and not necessarily the project's start — which is still earlier
than the 2026-12-28 and 2026-12-30 arms, and so still settles the question.

**Shown able to return more than one commit, which the claim above needs and the first
writing of it did not establish.** `heldout-run` proposed on 2026-12-30 that the probe cannot
distinguish *never changed* from *never touched*, its control being that `-S'exhaustiveness'`
over the same path also returns only `6ecc16e`. That control does not weaken it, and the
premise is false for this file:

```
commits touching run_defaults.py                                 : 6
of those, commits where the seed string's count changed          : 1   (6ecc16e)
positive control - 'random_seed' count changed across src/**/*.py: 5
positive control - 'num_conformers' across src/**/*.py           : 4
```

The file was touched five times after the initial commit and the seed string never moved
through any of them, so this is *never changed*, not *never touched*; and the same pickaxe
returns 5 and 4 commits for two other values, so it is not an instrument that can only
answer one. `-S'exhaustiveness'` returning a single commit says that a second value in the
same file also never changed, which is a true fact and not a blind probe.

**The real limit is the pathspec, and it is the one neither of us stated.** `-S` scoped to
`run_defaults.py` cannot see a seed set anywhere else that overrides the shipped default, and
`random_seed` does appear in five commits across `src/`. So the established claim is "the
shipped default in this file has been 42 throughout this history", not "42 is what every
caller passes". For the arms themselves the direct evidence is better anyway: each records
its own `settings.docking_params.random_seed`.

**That limit has teeth, counted rather than assumed** (`heldout-run` went and checked it
after accepting the correction, and the counts are larger than their report):

Counted over `src/**/*.py` at `d773c1d` by matching **content** with the `ref:path:lineno:`
prefix stripped, which is the whole of why the first two attempts at this were wrong:

```
occurrences of random_seed                    : 52 in 13 files
sites passing a seed of 1                     : 4   compliance/pack/evidence.py:69
                                                    compliance/pack/iqoq.py:310, :532, :585
lines mentioning random_seed and containing 42: 11
  of which the DEFINING site                  : 1   run_defaults.py:20  "random_seed": 42,
  of which default to 42 INDEPENDENTLY of it  : 10  covalent_prep.py:158, :270, ligand_prep.py:125,
                                                    orchestrator.py:1011, prep_policy.py:481 and :583,
                                                    ui/app.py:3412, receptor_validation.py:902, :932, :996
```

So a non-default seed is not hypothetical in this codebase, and ten sites across the
pipeline, UI and validation layers would keep using 42 even if the shipped default were
changed tomorrow.

**Two corrections to the first writing of this count, both of them instrument defects rather
than arithmetic.** It said nine, and the missing site is `prep_policy.py:583`,
`random_seed=_int(dock.get("random_seed"), 42)` — the fallback sits *outside* the `.get()`,
in that file's own `_int(value, fallback)` idiom, which `num_conformers` and
`max_stereoisomers` use on the adjacent lines. And it reported *"of those 9, how many are in
`run_defaults.py`: 0"* as though that were a finding, when it is an artefact: a pattern built
from `= 42` and `.get("…", 42)` cannot match `"random_seed": 42,` either, so the instrument
was blind to the **defining** site as well as to the duplicate, and its zero was a fact about
the regex. `heldout-run` found the first; the second follows from the same cause and is mine.

**The control for both, run rather than asserted**, since `heldout-run`'s own recount failed
in the `tee` category in the same exchange — it matched the string `42` against `git grep -n`
output, where a *line number* can supply it:

```
matching '42' against raw git grep output (prefix included) : 12 lines
matching '42' against content only                          : 11 lines
lines that match only because of their line number          : 1
   ui/app.py:2429:        "random_seed": int(random_seed),
```

That is their reported instance exactly. Three instruments in one exchange — their pattern,
mine, and their recount — gave three wrong answers, and **not one of them came back empty**:
9, 12 and a zero that was a property of a regex. The failure mode this review is named for
does not announce itself by returning nothing. "The shipped default has been 42" and "this run used 42" are therefore
different claims with different evidence, which is the whole content of the pathspec caveat.
For the three arms the binding evidence is their own recorded value — 42, 42 and 7 — a fact
about each arm rather than an inference from any default.

*(A `wc -l` in the course of this returned 0 for the seed string through nested shell
quoting, which would have supported the false statement that it never appears. Re-run
without the nesting it returns 1. Recorded because an artefact that agrees with a
convenient conclusion is the failure mode this review is about.)*

### 2c — The split's structural claims: reproduce to the digit

```
git show origin/main:src/docking_pro/validation/benchmark_sets/casf2013_pose_v1.json > /tmp/set.json
git show origin/main:src/docking_pro/validation/benchmark_sets/casf2013_pose_v1_split.json > /tmp/split.json
python -I docs/reviews/heldout-58-oversight/verify_split_claims.py /tmp/set.json /tmp/split.json
```

`FAILURES: 0`. 58 held-out complexes over 58 distinct `protein_system` values with no system
carrying two; 36 tuning complexes over 13 systems; no id and no system in both halves; both
of the split's own system lists agreeing with the set file; all 19 `in_published_19` entries
in tuning; and all six `stratification_check` counts recomputing exactly (9, 8, 25, 21, 1.9,
1.85). So the per-complex binomial the held-out figure carries is
justified by the
set as built, subject to F1.

### 2d — The held-out 58: every published aggregate reproduces

**Measured once, on 2026-12-30. Results at `6152a03`, sealed at `dd11ee1` on
`claude/heldout-58-benchmark-f0a94c`. Every figure below was re-derived here from the
committed per-complex rows through this review's own code and its own interval
implementation, importing nothing from `docking_pro`.**

    python -I docs/reviews/heldout-58-oversight/score_arm_policies.py \
      --expect-summary summary.json heldout58-arm.json      # rc 0

| Published figure | Where | Re-derived here | |
|---|---|---|---|
| **34/58 = 58.6 %, Clopper-Pearson 44.9–71.4 %** | README headline | 34/58 = 58.6 %, [44.9, 71.4] | reproduces |
| Wilson 45.8–70.4 %, quoted for contrast | README | (45.8, 70.4) | reproduces |
| 34/53 = 64.2 %, CP 49.8–76.9 % | `summary.json` `success_rate_ci95_pct` | 34/53 = 64.2 %, [49.8, 76.9] | reproduces |
| Median RMSD 1.39 Å | README, summary | 1.39 Å | reproduces |
| All six policy rates and their CIs | `summary.json` `policies` | `COMPARISONS MADE: 6, MISMATCHES: 0` | reproduces |
| Miss decomposition 19 / 4 / 1 | README | 19 docked-and-wrong, 4 unscorable, 1 unpreparable | reproduces |
| Status tally 34 pass / 14 fail / 5 marginal / 5 error | rows | identical | reproduces |
| Tuning row 17/35 = 48.6 % (31.4–66.0) | README comparison | [31.4, 66.0] | reproduces |

**Nothing in the set sits near the threshold.** The closest any evaluated RMSD comes to 2.0 Å
is **0.117 Å** (3PWW); the five marginals are 2.118–2.836 Å. So no rounding convention moves
the pass count, and the `< 2.0` strict comparison this review uses matches the house
`SUCCESS_RMSD_ANGSTROM` test at `pose_levers.py:1551`.

**The instrument can fail.** Pushing one passing top pose's `rmsd_angstrom` from 1.388 to 9.99
— a mutated **value**, not a reordering — makes the same command print five MISMATCH lines and
exit **1**. `oracle` correctly does not move, because it reselects. Without that, "reproduces"
would be a statement about the script rather than about the rows.

**Verified rather than taken from the runner's report:** the amendment's five conditions.
`git diff --stat 6cc6f1a 01de73a -- src scripts` is empty with a live all-paths control (4
files, 437 insertions), so invocation 2's pipeline is the one that ran invocation 1. The argv
is at the top of `invocation-2.txt`, the `subset='tuning'` provenance line is annotated there
(F8), `release_floors.json` is untouched across the whole branch with a live control, and the
seal commit changed **only** `held_out_status` — compared as parsed JSON, not as a 189/189-line
textual diff, with `held_out`, `tuning` and `stratification_check` identical. The test that
pinned `UNMEASURED` was strengthened rather than deleted, and now asserts the status wording and
that the docking gate refuses even the authorising token.

### 2d′ — The discovered-vs-expected ligand check runs, and passes 58/58

**Reported to me as vacuous. It is not.** `heldout-run` looked for `expected_native_ligand` on
the arm rows and in `casf2013_pose_v1_split.json`, found nothing, and correctly declined to
report a zero as a pass. The field is in the **set** file, `casf2013_pose_v1.json`, where
`git grep -c` counts 95 occurrences — 94 complexes plus the key's own description — and all
**94 of 94** are populated.

Run against the right file, every one of the 58 held-out rows discovered exactly the ligand the
set expects: **58 compared, 0 mismatches, 0 without an expectation.** The control corrupts one
expectation to `ZZZ` and the check reports exactly that one, so a zero here is evidence.

This matters beyond bookkeeping: had the harness's discovery rule picked a different residue
from the one the set was built around, every RMSD for that complex would be measured against a
different reference, and nothing else in the artefacts would have said so. It did not, for any
of the 58.


### Can these checks fail? Shown, including one that could not

A check is evidence only once it has been seen to go the other way.

| instrument | mutation | result |
|---|---|---|
| `verify_split_claims.py` | two held-out complexes given one system | 3 checks FAIL, rc 1 |
| `verify_split_claims.py` | 10GS moved from tuning into held_out | 7 checks FAIL, rc 1 |
| `verify_split_claims.py` | a `stratification_check` count edited | 1 check FAIL, rc 1 |
| `score_arm_policies.py` | one top pose's RMSD 0.502 → 9.99 Å | 5 of 6 policies MISMATCH, rc 1 |
| `score_arm_policies.py` | pose order reversed | `vina_top` 48.6 → 11.4 % MISMATCH; **oracle unchanged**, as it must be |
| `score_arm_policies.py` | the summary's `policies` key renamed | refuses to report agreement, rc 1 |
| `independent_scorer.py` | RMSD value changed vs `success` flag changed | value moves the rate, flag does not |
| `paired_arm_comparison.py` | two arms known identical (baseline vs repeat) | 0 discordant, 0 RMSDs moved, p = 1.0 — it can report *no* difference |

**And the one that could not fail, found by running these mutations rather than by reading
the code.** The first version of `score_arm_policies.py` read the committed summary with
`entry.get("results")`. The key is `policies`. So `expected[arm]` was always empty, no
comparison was ever made, and the script printed `MISMATCHES: 0` on *mutated* arm files whose
rates it had itself just computed as 45.7 % and 11.4 % against a committed 48.6 %. It would
have supported eighteen "reproduces" claims on a comparison that never ran — a probe built on
a guessed key name, returning a reassuring answer for the wrong reason, inside the review
whose brief named that exact failure. Two things fixed it, and the second matters more than
the first: the key, and a hard refusal when the expected block is absent, so the tool can no
longer report agreement from an empty comparison. `COMPARISONS MADE` is now printed beside
`MISMATCHES` for the same reason — a zero in the first makes a zero in the second meaningless,
and the old output showed only the second.

The tell was available before the mutations and I did not read it: the clean run printed no
`[reproduces]` marker on any of its eighteen lines. Absence of the positive label looked like
tidy output.

---

## Findings

### F1 — Two of the 58 "independent systems" are asserted by a missing field, not derived

The held-out figure's per-complex binomial interval is defensible because the 58 complexes
are 58 protein systems, one each. That property re-derives exactly
(`verify_split_claims.py`, all checks green): 58 distinct `protein_system` values, no system
with two complexes, no system in both halves, and both of the split's own system lists
agreeing with what the set file implies. All six `stratification_check` counts reproduce to
the digit.

The grouping rule is *"connected components over shared UniProt accessions"*. An entry with
no accession cannot be joined to anything by that rule, so it is given a synthetic
per-entry id and counted as independent by construction. Two of the 58 are such entries:

| PDB | system id | `protein` in the set file |
|---|---|---|
| 1IGJ | `noUniProt:1IGJ` | IGG2A-KAPPA 26-10 FAB (LIGHT CHAIN) |
| 2PCP | `noUniProt:2PCP` | IMMUNOGLOBULIN |

So 56 of the 58 systems are established by a shared-accession check and 2 are asserted by
the absence of one — and both happen to be immunoglobulin Fab fragments, which is the single
case where the rule could not see a relationship if one existed.

**Negative result, stated so nobody spends a day on it.** This is almost certainly harmless
in substance: different Fabs raised against different haptens are not "substantially the
same test" the way three thrombin complexes are, and the worst case costs the independent-n
one unit out of 58. It is **not** a defect in the split and the split should not be
redrawn — redrawing it after seeing a result is worse than saying this. The finding is that
the sentence *"58 complexes across 58 proteins — one per system"*, as published in
`docs/decisions/POSE_ACCURACY_LEVERS.md` §4.1, describes 56 derived systems and 2 asserted
ones without saying so.

**Disclosure gap, checked rather than assumed.** `noUniProt` appears in exactly three
tracked files — `scripts/build_pose_benchmark_set.py` and the two benchmark-set JSONs — and
in no prose document. A flattened, wrap-aware sweep of `POSE_ACCURACY_LEVERS.md`,
`VALIDATION.md` and `VALIDATION_FOR_LABS.md` for *no UniProt*, *without a UniProt*, *missing
accession*, *no accession*, *immunoglobulin*, *antibody* and *Fab* returns nothing in any of
the three, with `UniProt accessions` as the presence control (found in
`POSE_ACCURACY_LEVERS.md`, absent from the other two, which never state the rule at all).

### F2 — The publication surface will attach the wrong framing to a held-out figure

`scripts/publish_validation_results.py` generates `docs/validation/latest.json`, which is
the machine-readable record `docs/VALIDATION_FOR_LABS.md` and the citation rules point a lab
at. Three things in it are wrong for a held-out figure, all in code, all of which therefore
happen by default rather than by anyone deciding them.

**F2a — the interval is hardcoded to `n_evaluated`.** `_rate_interval` opens with
`passed, total = row.get("n_pass"), row.get("n_evaluated")`. There is no path by which the
published interval is computed over the set size. So if any of the 58 errors, `latest.json`
publishes an interval on n < 58 while every sentence around it says *the held-out 58*. This
is condition C2 again, in the one place where it reaches a reader automatically.

**Strengthened 2026-12-30: it is two places, not one, and the second is upstream of the
first.** `heldout-run` reported the same hardcoding inside the measuring harness, and it
checks out on `origin/main` — every call site of either *house* estimator, enumerated rather
than sampled (the publication script calls neither; see the scope correction below):

```
src/docking_pro/validation/pose_levers.py:1390  def wilson_interval(passed, total, ...)
src/docking_pro/validation/pose_levers.py:1425  def clopper_pearson_interval(...)
src/docking_pro/validation/pose_levers.py:1483    wilson_interval(scored["n_pass"], scored["n_evaluated"])
src/docking_pro/validation/pose_levers.py:1486    clopper_pearson_interval(scored["n_pass"], scored["n_evaluated"])
```

So `summary.json`'s stored `success_rate_ci95_pct` is already the `n_evaluated` interval
before the publication script is reached, and a reader quoting that field beside a
denominator of 58 is quoting two different n's in one sentence.

**Correction to the scope of that enumeration, which is narrower than the sentence it was
supporting.** `heldout-run` pointed out that `publish_validation_results.py` calls neither
house function: it imports neither and defines `clopper_pearson_pct` (line 198) and
`wilson_pct` (218) of its own. Confirmed. So "every call site of either estimator" is true
and covers the measuring harness only, while the sentence it sat under was about the
publication surface — the exact "sound, and narrower than the sentence it supports" failure
this note cites against others twice. There are **three** implementations of Clopper-Pearson
in play, counting this review's own, and nothing in the tree tests that any two agree.

Tested here, since a disagreement would mean a published number is wrong rather than merely
fragile — 173 `(k, n)` pairs across all three, every k for n = 58, 57, 35 and 19:

```
(k,n) pairs compared across three implementations : 173
disagreements                                     : 0
  ( 0,58): house=(0.0, 6.2)     publish=(0.0, 6.2)     mine=(0.0, 6.2)
  (58,58): house=(93.8, 100.0)  publish=(93.8, 100.0)  mine=(93.8, 100.0)
  (28,58): house=(35.0, 61.8)   publish=(35.0, 61.8)   mine=(35.0, 61.8)
negative control - the comparison can see a difference (15/19):
  CP = (54.4, 93.9)  vs  Wilson = (56.7, 91.5)
```

So no published interval is wrong from this today, including at both edges, where a naive
implementation usually breaks. The finding is drift: three implementations of one definition
are one measurement until something asserts they agree, and this check lives in a review note
rather than in the suite, so it expires the moment any of the three is touched.

**Wilson swept too, after `heldout-run` noted that the sweep above covered it at one point
and not across the range.** Correct, and it was a gap rather than an overstatement — nothing
here claimed Wilson agreement — but there are three copies of Wilson as well, so the gap was
worth closing: 173 pairs, same grid, three implementations, **0 disagreements**, with
`(0,58)`, `(1,58)`, `(57,58)` and `(58,58)` among them. Control: the same sweep separates
Wilson from Clopper-Pearson at `(28,58)`, 35.9–60.8 against 35.0–61.8.

**And a near-miss in my own control selection, which is the part worth keeping.** The
negative control for the Clopper-Pearson sweep was *"CP must differ from Wilson"*, evaluated
at 15/19. Asked where in `n = 58` that control would have held:

```
k values in 0..58 where CP and Wilson agree to one decimal: [0, 58]
   k=0  : both (0.0, 6.2)
   k=58 : both (93.8, 100.0)
```

At exactly the two edges the estimators coincide to the printed precision. So a control put
at a boundary — which is where one is taught to put it, and where this very note praises
checking — would have reported *no difference* and been unable to fail, and I would have read
that as the comparison being broken or, worse, as agreement. The control worked because of
the point it happened to be evaluated at, not because it was well chosen. A control is an
instrument and needs its own control: *at which inputs can this control fail?*

**Answered properly, because `heldout-run` sharpened it and the sharpened version is still
not quite the rule.** They reported the trap as *specific to the denominators this figure
uses* — coinciding at the edges of n = 58 and n = 57, never at any k for n = 35 or n = 19.
Every part of that reproduces here. But sweeping n rather than k shows it is not specific to
this figure at all:

```
k=0 upper bound     CP      Wilson    gap (points)   round alike at 1 dp
  n = 10          30.800    27.800        3.000             no
  n = 19          17.600    16.800        0.800             no
  n = 35          10.000     9.900        0.100             no
  n = 38           9.300     9.200        0.100             no
  n = 39           9.000     9.000        0.000             YES
  n = 58           6.200     6.200        0.000             YES
  n = 100          3.600     3.700        0.100             no

n in 1..200 where the edges coincide : 68 values, the smallest being 39
n below 39 where they coincide       : none
```

The two edge bounds converge as n grows, so a fixed one-decimal grid merges them from n = 39
onward and intermittently thereafter — 57 and 58 are two of sixty-eight such values, not a
peculiarity of this set. **The operational half of their claim survives and is better
supported by this than by their version:** n = 35 and n = 19 are both *below* the threshold
where the phenomenon begins, so a control validated on the tuning half or on the published 19
would have been perfectly well-behaved, and the held-out denominators sit on the other side
of the line. **Intermittent above the threshold, not monotone**, which is why the rule has to be phrased
as a loss of reliability rather than as a second threshold. Of the 162 values in 39…200,
**68 coincide (42.0 %)** and the rest do not — `n` = 47, 52 and 53 among them, with the
longest unbroken run of coincidence being 10. Controls: `n` = 20 does not coincide, `n` = 39
does, and the lower and upper edges coincide at the *identical* set of 68. So "it always
coincides above 39" would be a fresh false claim in the same place, and no `n` above the line
can be trusted without checking that particular one.

The rule is therefore sharper than either of us first wrote it — **this control
can only fail for n < 39, and cannot be relied on to fail at or above it** — and the reason
it matters here is that the set whose figure the control was guarding is on the wrong side,
while the set anyone would naturally test it against is on the right one.

**What this finding must not be read as, because the wording above invites it.** "A control
at the boundary could not fail" reads as *move controls away from boundaries*, and
`heldout-run` checked whether their suite had the defect this predicts, found it absent, and
reported the negative result for exactly that reason. Verified here from the estimators
rather than from their report:

```
agreement assertion at 46/58, bound 1.5 : gaps 0.60 (lower) and 1.10 (upper)  -> margin, can fail
divergence assertion at 15/19, bound 2.0: gap 2.30 (lower), 2.40 (upper)      -> margin, can fail
the same two assertions moved to an edge (0/58 or 58/58):
   agreement : gaps 0.00, 0.00 -> passes with no signal, unfailable
   divergence: max gap 0.00 vs bound 2.0 -> fails outright
```

So the edge points are load-bearing in their test and stripping them on the strength of this
finding would break the thing that makes it work. The accurate rule is not about position at
all: **at `0/58` and `58/58` the two estimators are indistinguishable, so no assertion
evaluated only there can distinguish them, in either direction.** The quantity that matters
is whether the expected answer at the chosen point differs from the broken answer — margin,
not location. My near-miss and their working test are the same two points in opposite roles,
and only the margin tells them apart.

### The same vacuous-pass defect in this review's own Part 2d instrument, found before the run

`heldout-run` reported on 2026-12-30 that `seal_held_out.py` guarded both of its gate checks
with `if probe_ids:`, so an arm file carrying no `pdb_ids` sealed the subset at rc 0 in
silence. Confirmed structurally at the pre-fix commit: `probe_ids` comes from
`arm.get("pdb_ids")`, both checks sit behind that guard, and the status is written
unconditionally between them. Rather than agree, the same question was asked of this review's
own four scripts, by feeding each a degenerate payload. One of them had it, and it was the
one Part 2d depends on.

```
independent_scorer.py   on a payload with no rows : rc 0, printed {"_settings": null,
                                                    "_environment": null, "_stated_summary": null}
paired_arm_comparison.py                          : rc 1, ZeroDivisionError
verify_split_claims.py                            : rc 1, after printing one check "ok" vacuously
```

**It was not a hypothetical, which is the part worth stating plainly.** `independent_scorer.py`
reads rows from `payload["outcomes"]`, the shape `benchmark_redocking` writes. A `pose_levers`
arm file keys its rows **`runs`**. The held-out arm lands as `heldout58_arm.json`, a levers
payload — so pointing this scorer at the **correct** file, on the day the one-shot run
completed, would have printed three nulls and exited 0. "It ran, rc 0" is what Part 2d would
have looked like. The defect needed no mistake to fire; it needed the task to proceed as
planned.

Fixed in all three, by refusing rather than reporting: the scorer names both the key it looked
for and the keys the file actually has, and points at `score_arm_policies.py` for arm
payloads; `verify_split_claims.py` takes a floor naming every key its checks read, before any
check runs, because *"no held-out system carries two complexes: {}"* is true of a set with no
complexes in it; `paired_arm_comparison.py` refuses on zero shared complexes rather than
dividing by zero, since no data and perfect agreement both present as nought discordant pairs.

Each shown able to fail **and** able to pass, the second half being the one a repair usually
skips — on the real inputs all three still reproduce what Part 2 reports: 52.6 % at 10 of 19,
`FAILURES: 0`, and 35 paired complexes at p = 0.0625 for `vina_top` with 1.0000 for oracle.

### A sweep of this note for its own stale claims, including the run of it that was dead

Run because `heldout-run` corrected a message on 2026-12-30 and left the false sentence
standing in the docstring directly above it, finding that only by sweeping the tracked tree
rather than trusting its own fix. The same question applies here: this note has been amended
eight times in a day, and a correction that reaches one paragraph and not another has not
landed. Flattened, since several of these phrases wrap.

**The first run of the sweep returned 0 for every phrase, controls included**, because the
flattened file was never written — a `>` into one path with a `||` fallback into another,
where the first redirect succeeded and the fallback therefore never fired, leaving the later
`grep` pointed at a file that did not exist. Without the controls, `nine sites: 0` and
`every call site: 0` would have read as a clean pass. That is this note's own subject
arriving in the instrument built to check for it, so it is recorded rather than quietly
re-run.

Second run, controls first:

```
controls (known present)  ten sites 1 | 173 3 | margin, not location 1
corrected claims          nine sites 0 | nine 1 | of those 9 1 | every call site 2
```

Each non-zero accounted for rather than counted: `nine` and `of those 9` are inside the
correction, quoting the wording they retract, which is the legitimate case; one
`every call site` is that correction; the other was the original claim, standing unqualified
three paragraphs ahead of its own narrowing, and is now qualified where it is made. `nine
sites` at zero is the real pass — the superseded count survives nowhere as a live claim. The size of the discrepancy,
computed with this review's own Clopper-Pearson rather than theirs, at 28 passes with one
complex errored:

```
cp(28, 58) = (35.0, 61.8)      <- what "the interval on n = 58" means
cp(28, 57) = (35.6, 62.7)      <- what the stored field would contain
control cp(29, 58) = (36.6, 63.4)   (differs, so the instrument can disagree)
```

Both reproduce their figures exactly. Six tenths of a point at each end is not large, and
that is the hazard: it is small enough to be quoted without anyone noticing which n produced
it, in a figure whose whole claim is that the denominator is 58 independent systems. For
Part 2d I will compute the headline from `clopper_pearson_interval(n_pass, 58)` directly and
report the stored field separately, named as a different quantity.

**F2b — `set_breadth` would be omitted entirely.** `_set_breadth` begins
`receptors = RECEPTOR_UNIPROT.get(set_name or ""); if receptors is None: return None`, and
`RECEPTOR_UNIPROT` has exactly one key. Read by AST parse rather than by grep, because a
regex over source is a guessed instrument:

```
RECEPTOR_UNIPROT keys: ['casf2013_core_subset20']
  casf2013_core_subset20: 20 complexes, 14 distinct accessions
control - assignment located in AST: True
```

14 distinct accessions matches `latest.json`'s `n_distinct_receptor_proteins: 14`, which is
the control that the parse found the live object. For `casf2013_pose_v1` — or any name a
held-out set is given — the function returns `None` and the block is dropped, so the
published record would carry no breadth figures and no caveat at all, while
`CITATION_RULES` still tells a reader that *"a redocking success rate describes the proteins
in its set (see set_breadth)"* and points at a block that is not there. The map is also a
hand-maintained second copy of facts the set file already holds as `protein_system`, which
is the kind of duplicate that drifts; for `casf2013_pose_v1` the breadth can be derived
rather than re-typed.

**F2c — the caveat is unconditional, and false for this set.** `_set_breadth` returns a
fixed string: *"The evaluated complexes are not independent trials: several are the same
protein. The success-rate interval assumes independence, so it understates the
uncertainty."* Adding `casf2013_pose_v1` to the map to make the block appear would attach
that sentence to the one set where it is untrue — 58 complexes, 58 systems, no repeats — and
the correction runs in the reader's *favour*, so it would understate a clean figure. There is
also no slot for the uncertainty that is real here, which is C1's 14.3-point seed effect.

### F3 — What the lab-facing surfaces do and do not disclose

Stated precisely, because an earlier draft of this finding overstated it and the overstated
version was wrong. `docs/VALIDATION_FOR_LABS.md` is careful, and discloses more than most
such pages: 10 of 19 and 52.6 %; that the 19 come from only 13 proteins; the Clopper-Pearson
interval 28.9–75.6 % with the estimator named; that *"even that range assumes 19 independent
tests, which they are not quite"*; that two runs on 2026-12-30 agreed to three decimals
while cross-machine behaviour is unestablished; and the whole 78.9 % → 52.6 % correction with
its mechanism.

What it does not say is the other half of the same point: **that those 19 complexes are the
ones the code was tuned against**, and that a 58-complex set which influenced nothing exists
and was, as of this morning, deliberately unmeasured. The clustering caveat is published;
the selection caveat is not.

In `docs/validation/latest.json` neither *tuning* nor *held-out* occurs at all (control:
*success rate* occurs twice in the same flattened text, so the sweep can find things there).
That file carries a purpose-built `unmeasured` list — GNINA accuracy, scoring/ranking power,
cross-docking, pocket detection, each with a `why` and a `how_to_measure` — and the one
unmeasured thing that bears on how the headline figure should be read is not among them.
That is the gap: not a false statement anywhere, but an omission in the field built to hold
exactly this kind of omission.

### F4 — `baseline_arm.json`'s provenance keys are absent, not null, and the difference decides what a check is for

`heldout-run`, reviewing the same file, reported those keys as *"present and null"*. They are
absent. Tested with `k not in d` rather than `.get()`:

```
baseline  effective_n_cpu  KEY ABSENT        repeat / seed7  present, value set
baseline  run_location     KEY ABSENT        repeat / seed7  present, value set
baseline  prep_path_versions KEY ABSENT      repeat / seed7  present, value set
baseline  prep_tool_tally  KEY ABSENT        repeat / seed7  present, value set
```

Control: no top-level key in any of the three arm files is present-with-null, so
"present and null" describes nothing in them. And the mechanism, shown rather than asserted —
on that file `d.get("effective_n_cpu")` and `d.get("a_key_that_never_existed")` both return
`None`. Identical answers, different facts. My own first reading of the lever summary made
the same mistake and only the mutation testing caught it.

The difference is not pedantry. *Present and null* would mean `_arm_payload` ran and
`effective_n_cpu()` produced nothing — a live defect, and the dry-pass check from condition C4
would be verifying a fix. *Absent* means the arm predates the recording code, so the function
has no history of returning nothing and the dry pass is confirming that new code populates.
Same check, different thing being established, and only one of the two readings is true.

### F5 — `benchmark_redocking` records no thread count, and the thread count moves poses

Not a finding about the held-out run, which took the other path, but about the harness that
produced every *other* published figure on this project. `DEFAULT_DOCKING_PARAMS` ships
`n_cpu: null`; `resolve_cpu_count(None)` returns `multiprocessing.cpu_count()`; the
benchmark payload records `"n_cpu": null` in `settings.docking_params` and nothing in
`environment`, which is `snapshot_environment_versions()` — python, platform, rdkit, meeko,
vina, obabel, pdbfixer, openmm, and no CPU count. `pose_levers` fixed this for itself with
`effective_n_cpu`, and its own comment explains why it matters: *"Vina seeds its random
stream per thread"*. So `docs/validation/2026-12-30/default_results.json` — the 52.6 %
figure — is not reproducible even in principle, because one of its inputs was never written
down. Cheap to close for future runs; nothing to do about the runs already published beyond
saying it.

### F6 — `run_location.root_fingerprint` fingerprints the workspace path, so it is not a same-machine signal and will differ for the held-out arm

Raised because `heldout-run` named it, on 2026-12-30, as one of the three fields that do
establish a same-machine run (against `host_fingerprint`, which it correctly retracted as
per-run because container hostnames are). It does not establish that, and the error has a
consequence for the one-shot set rather than only for a sentence.

`run_location.root_fingerprint` is a sha256 prefix of `rel()`, the resolved project root,
and `scripts/run_pose_levers.py:39-43` sets `DOCKING_PRO_ROOT` to the **workspace**:

```python
workspace = Path(args.workspace) if args.workspace else REPO_ROOT / "workspaces" / "_pose_levers"
workspace.mkdir(parents=True, exist_ok=True)
os.environ["DOCKING_PRO_ROOT"] = str(workspace)
```

The recorded value is reproduced exactly from that path alone:

```
sha256("/app/workspaces/_pose_levers")[:12] = c73b0cc1a559   <- recorded by repeat and seed7
controls (must not match):
sha256("/app")[:12]                         = f53b52ad6d21
sha256("/app/workspaces")[:12]              = 6c27e02101f0
sha256("/app/workspaces/_levers")[:12]      = 4cc2a4533544
```

Two consequences, in increasing order of cost. It is a constant string *inside* the
container under the mount-at-`/app` launch pattern, so it is identical for any host tree
mounted there and says nothing about which machine or which checkout ran — it is a
same-mount-point signal. And the held-out protocol runs at
`--workspace workspaces/_heldout58`, which fingerprints to `e7de74356211`, so the held-out
arm's `run_location` **will not match the tuning arms' by construction**. On a set that
cannot be re-run, a provenance field that differs for a benign reason reads later like
evidence the run happened somewhere else, and there is then no way to settle it by
repeating the measurement. One sentence in the protocol closes it.

What does establish the same environment, and was verified in the live
`docking-pro-api` container (`docking-pro:1.0.4-dev`) on 2026-12-30:
`prep_path_versions()` returns exactly `{"openmm": "8.6.1", "pdbfixer": "1.12.0",
"prepare_receptor": "/usr/local/bin/prepare_receptor"}`, matching what `repeat` and `seed7`
recorded; `visible_cpu_count()` returns 8, matching their `effective_n_cpu.effective`; and
all three arms carry metric sha `57aaeae3016f`. Probed through
`snapshot_environment_versions()`, which `prep_path_versions()` is a documented view over,
rather than through a second derivation of the same three facts.

**That verification is point-in-time, and two of the three values are not pinned.** Raised by
`heldout-run` and confirmed against the tracked requirements:

```
requirements-docker.txt:23  posebusters==0.6.5
requirements-docker.txt:26  pdbfixer          <- no specifier
requirements-docker.txt:27  openmm            <- no specifier
requirements.txt:19         pdbfixer          <- no specifier
requirements.txt:20         openmm            <- no specifier
```

So `1.12.0` and `8.6.1` are whatever pip resolved at image build time, sitting directly under
a pinned `posebusters` line that shows the file knows how to pin. `prepare_receptor` is the
one of the three the image guarantees, by symlink with a build-time check. Two consequences:
the match I verified above is a fact about *this* image and not about the recipe, and a
rebuild can trip the toolchain assert's exit 9 on a cosmetic version bump that changes no
pose. The right response to that exit is to re-derive the constant from the arms, never to
edit it to match whatever the new image reports — editing it would turn a tripwire into a
rubber stamp, which is this project's signature failure in one keystroke.

**Incidental, and a trap worth recording.** The image's own
`/app/src/docking_pro/validation/pose_levers.py` is 1453 lines against `origin/main`'s 1669
and defines no `rmsd_metric_identity`. The protocol's step-0 toolchain assert imports that
name, so it exits 0 or 9 only under the `-v <tree>:/app -w /app` mount that shadows the
image's copy; run in a bare `docker exec docking-pro-api` it dies with `ImportError`, rc 1,
which is neither of its documented exits. Found by making that mistake: my first probe read
the image's source believing it was reading the tree's. The image resembles the mount.

### F7 — the silent-empty shape is four more times in `benchmark_redocking`, and it reaches a rendered report

Raised by `heldout-run` on 2026-12-30 against this review's area, after the same shape was
found and fixed in this review's own scorer. Enumerated rather than sampled:

```
benchmark_redocking.py:502  outcomes_to_csv          for row in payload.get("outcomes") or []:
benchmark_redocking.py:581  render_markdown_report   count_receptor_prep_tools(payload.get("outcomes") or [])
benchmark_redocking.py:594  render_markdown_report   count_protonation_engines(payload.get("outcomes") or [])
benchmark_redocking.py:639  render_markdown_report   for row in payload.get("outcomes") or []:
```

So a payload missing that key yields an empty CSV and a markdown report whose receptor-prep
and protonation tallies are zeros — not blank, *zero*, in a document whose other lines are
findings about a run. The direction matters: a reader seeing "meeko 0, adfr 0" concludes
something about the prep path rather than about the reader of the file.

**Exposure of this review's own Part 2a figures: none, and checked rather than assumed.**
`independent_scorer.py:134-137` computes `prep_tools`, `protonation` and `chemistry_source`
with its own `_tally` over rows it read itself, so the published counts in Part 2a never
passed through `render_markdown_report`. Recounted directly from the committed rows as a
second derivation:

```
rows 20, evaluated 19
receptor_prep_tool      {'meeko': 15, 'adfr': 4, '': 1}
ligand_chemistry_source {'ccd': 19, '': 1}
protonation_engine      {'pdbfixer': 19, '': 1}
```

Which is what Part 2a reports, the single blank in each being the unevaluated 1A30 row. Note
that this scorer carried the same `or []` shape until it was fixed above — the counts are
sound because they were taken over real rows, not because the instrument was ever careful
about their absence.

**Flagged, not fixed, and deliberately so.** This is shipped validation source rather than
anything this review owns; patching it here would also make an oversight PR a code change,
and this PR being docs-only is what establishes that its red CI cannot be its own. It belongs
to whoever next touches that harness, and the fix is the same one applied to the scorer:
refuse and name the keys present, rather than tally nothing.

---

### F8 — the committed run log's own header states the tuning subset

**Not raised by the runner; found in their artefact.** `invocation-1-aborted.txt` is the
unedited record of the held-out run, and its provenance header ends `subset='tuning'`. The
checkpoint beside it records `subset: 'held_out'`.

The header line is the one-complex provenance pass, asserted before the run and necessarily
on tuning — you cannot assert the toolchain on the held-out set without spending it — and
`prep_tool_tally={'meeko': 1}` in the same line supports that reading: one complex, not 58.
So the file is not wrong about what it reports; it is wrong about what a reader will take it
to report. A reviewer handed this file alone, as the provenance of a published held-out
figure, has every reason to read `subset='tuning'` as the run's own subset, and the file gives
them nothing to correct it with.

**Annotate it in `PROTOCOL.md`, beside the file, rather than editing the record** — the
record's value is that it is unedited. Flagged, not fixed: it is the runner's artefact and
their branch.

### F9 — the README states a false mechanism for the four unscorable complexes

**The conclusion is right and the stated reason is wrong, which is the harder shape to
catch.** `docs/validation/2026-12-30-heldout-58/README.md` says of 2IWX, 2XYS, 3GNW and 3SU3
that their `ligand_chemistry_source` "field discriminates the three groups exactly, and these
four never resolved a reference chemistry to measure against."

They did resolve one. Every one of the four carries a populated `native_smiles` in its row —
2IWX `O=C1CCCCCC=CCCOC(=O)c2c(O)cc(O)c(Cl)c2C1`, 2XYS a bridged alkaloid cage, 3GNW 44 heavy
atoms, 3SU3 a 53-atom macrocycle — and each discovered the ligand the set expects (2d′). The
blank field is an artefact of the return path: at `receptor_validation.py`, the
`rmsd is None` branch calls `_error("RMSD could not be computed for the redocked pose.", ...)`
passing **only** `native_ligand_resname` and `native_ligand_chain`, and `_error` itself
`setdefault`s `receptor_prep_tool` and `protonation_engine` but **not**
`ligand_chemistry_source`, so the dataclass default `""` survives. That is also why 2IWX's row
still reads `receptor_prep_tool: 'meeko'` while its chemistry source is blank — two fields on
one error row, one defaulted in and one not.

So the field does separate the three groups on this arm, and it separates them for a reason
that has nothing to do with chemistry resolution: it is blank for **any** failure reaching
that branch. It cannot be used to diagnose why, and a reader told that it can will reach for
it on the next arm and be misled. The sentence to keep is the one beside it — *the metric, not
the docking, is what failed* — which the null `rmsd_angstrom` on every pose establishes on its
own.

### F10 — the one RMSD path that returns no number also writes no log line, and it is the path that fired

`calculate_docking_rmsd` (`src/docking_pro/pipeline/analysis.py`) has four places that give up,
and three of them log:

* template-assigned `CalcRMS` fails → `"RMSD %s: template-assigned path failed ..."`
* symmetry-aware `CalcRMS` fails → `"RMSD %s: symmetry-aware path failed ..."`
* the coordinate fallback returns nothing → `"RMSD %s: no path could measure this pose ..."`
* the outer handler → `"RMSD calculation failed: %s"`

and one does not: `if native_mol is None or docked_mol is None: return None`, immediately after
the two `Chem.MolFromPDBFile` calls. No logger call, no detail, nothing.

**That silent branch is the one that fired, four times.** Over the committed
`invocation-2.txt`, each of those four wordings returns **0**, against a file carrying **2729**
`WARNING` lines and **110** lines containing `RMSD` — so the grep is demonstrably able to find
things in this file, and the zero is about the log's content, not the instrument. The only
route to a null RMSD that leaves no trace is the unlogged one.

**What this does not establish:** which of `native_mol` and `docked_mol` was `None`. The branch
tests both and reports neither. Separating them needs a re-run of those four complexes, which
is out of scope here and is not a held-out question — it can be done on tuning, or on these four
after the figure is published, since the figure is already pinned.

The fix is a log line on that branch, not a change to the measurement. All four molecules are
the kind RDKit's PDB perception struggles with (two macrocycles and a bridged cage), and 2IWX's
own PoseBusters note independently reports "the pose is not the same constitution as the input
SMILES" — consistent with the branch, but that is corroboration, not the derivation.

### F11 — C5 was met, and bought nothing: a postscript to its retraction

Part 1 retracts C5 ("commit the run log") as unmeetable under `.gitignore:17`. The runner met it
anyway, under a name `*.log` cannot swallow. **The log is committed and the thing C5 existed to
preserve is still unrecoverable**: which of `calculate_docking_rmsd`'s three paths produced each
of the 53 numbers is not in it, because the paths that log did not fire and the path that fired
does not log (F10).

So the retraction and the condition were both aimed at the wrong place. C5 was written as a
requirement on the *runner*; what it needed was a line of code in `analysis.py`. **A condition
that asks someone to preserve a diagnostic the program never emits is not a weak condition, it
is a condition about nothing** — and it passed review here, and was then satisfied, without
anyone checking that the diagnostic exists. Filed against this review's own instrument design,
not against the run.

### F12 — the tuning interval in the comparison table is too narrow, in the conservative direction

The README's comparison quotes the tuning half as 17/35 = 48.6 % **(31.4 – 66.0)**. That
reproduces exactly as a Clopper-Pearson interval on 35 trials, which is how it was computed, and
35 complexes over **13** protein systems are not 35 independent trials. The true interval is
wider than printed.

The README names the composition difference, but as a *difficulty* caveat — "different
composition can make one half easier" — not as a statement about the interval beside the number.
Both belong: the first of its three stated limits is that the intervals overlap heavily, and the
correction makes the overlap **wider still**, so it runs against the comparison's own
conclusion rather than for it. That is the direction a caveat should run, and it is why this is
a one-sentence fix rather than a reason to cut the comparison, which is otherwise stated more
carefully than it needed to be.

## What this review did not check

- **The run itself.** Not watched, not reproduced, not re-docked. Whether the 58 docked
  under the settings their artefact records is `heldout-run`'s claim, supported by its
  committed payload; I re-derive the *aggregates* from the per-complex rows, which is a
  different and weaker thing than confirming the rows.
- **Whether `AssignBondOrdersFromTemplate` succeeded per complex.** Recoverable only from
  the run log (C5), not from the rows.
- **The release floors.** `release_floors.json` is settled by the owner — two are failing and
  stay failing — and was not examined here.
- **CI.** Off until 2027-01-01 by the owner's decision; not run, not read.

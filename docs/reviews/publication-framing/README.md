# The framing a published figure carries by default

Three defects in `scripts/publish_validation_results.py`, all of which would have
attached the wrong framing to the held-out 58 the first time it was published —
by default, rather than by anyone deciding it. Reported as F2a/F2b/F2c and F3 in
`docs/reviews/HELD-OUT-58-OVERSIGHT-2026-12-30.md` (PR #301); fixed here.

1. **The interval was computed over `n_evaluated` only.** A sentence naming the
   set ("X % on the held-out 58") is a claim about 58; `n_pass / n_evaluated` is
   a figure about however many could be evaluated. Only the second was
   published, so the first had nothing to quote but the wrong number. Both now
   go out, each naming its denominator, with every excluded id and its status
   and a published count of any exclusion the results file does not name.
2. **`RECEPTOR_UNIPROT` held one set, so `_set_breadth` returned `None` for every
   other one** and the breadth block vanished — while `citation_rules` still
   sent a reader to it for the caveat on every redocking rate. A missing block
   reads as *not applicable*; it meant *unknown*. Breadth is now derived from
   the set file's own `protein_system` where it has one, falls back to the
   hand-kept map, and otherwise publishes an explicit unknown block.
3. **The independence caveat was a fixed string, and false for a held-out set.**
   The held-out 58 is one complex per protein system, so "several are the same
   protein" is untrue of it — and that correction runs in the figure's *favour*,
   which is the kind nobody catches, because it makes a clean number look
   cautious. The caveat is now derived from the set, and the one-per-system
   branch carries the uncertainty that is real there: the seed effect.

## The two scripts here

```powershell
python -I docs/reviews/publication-framing/rederive_seed_effect.py
```

Re-derives every figure in `SEED_SENSITIVITY` from the committed arms under
`docs/validation/2026-12-30-selection-levers/`, rather than relaying PR #301.
Pass is `top_rmsd_angstrom < 2.0`; the control that this is the right rule is
that reconstructing it reproduces `summary.json`'s own `n_pass` for all three
arms (17 / 17 / 12). The control that the paired comparison can report *no*
difference is the baseline/repeat pair, which ran at the same seed: 0 discordant,
0 distances moved. Output: `rederive_seed_effect-output.txt`.

```powershell
python -I docs/reviews/publication-framing/show_tests_can_fail.py .
```

Mutates each thing the new tests guard and checks that the test guarding it goes
**red**, then restores and checks the tree is green again. This repository has a
conformance suite that passes with nine live findings in the pages it covers, so
a test that merely parses the published file is not evidence about it. Twelve
mutations, twelve reds, including two that restore the original defects exactly
and two that model the held-out result landing from another branch.
Output: `show_tests_can_fail-output.txt`.

**What is not established here.** Nothing in this change was run against a real
held-out figure. The held-out 58 *was* measured on 2026-12-30, on a branch that
has not merged, and no figure from it reaches this surface until that lands and
the publisher is re-run; this change was not run against that result, and the
benchmark was not re-run to produce one, because a held-out set measured twice is
a tuning set. The held-out branches here are exercised by modelling a run over
that subset of `casf2013_pose_v1`, which tests the derivation and the caveat
selection — not the measurement.

**The staleness this change cannot fix, and reports instead.** `unmeasured` is a
constant in the publisher, so nothing in it notices the held-out result landing:
the published file would go on calling a figure unmeasured while the measurement
sat in the tree beside it.
`test_a_held_out_result_in_the_tree_cannot_sit_beside_an_unmeasured_entry` reads
every `docs/validation/*/summary.json`, in both of the two shapes the record uses,
and fails the moment a complete `held_out` run is committed — naming the fix,
which is to re-run the publisher and *not* the benchmark. It passes today because
no such run is on `main`, and its controls assert that it can see the four arm
records that are there.

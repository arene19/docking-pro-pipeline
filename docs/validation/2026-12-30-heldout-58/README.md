# The held-out 58: how often this product puts a ligand within 2 Å of the crystal pose

Measured once, on 2026-12-30, over the 58 complexes of `casf2013_pose_v1` that were
sealed as held-out on 2026-12-28 — **before any result on them was seen and before any
of the tuning work that follows in this directory's siblings**.

## The figure

> **34 of 58 held-out complexes placed the top-ranked pose within 2 Å of the crystal
> pose: 58.6 %, exact Clopper-Pearson 95 % interval 44.9 – 71.4 %.**
>
> Estimator: `docking_pro.validation.pose_levers.clopper_pearson_interval`, the house
> exact (Clopper-Pearson) estimator. Not Wilson, not a normal approximation. Wilson on
> the same counts gives 45.8 – 70.4 % and is quoted here only for contrast; mixing the
> two estimators' bounds produces an interval belonging to neither.

Selection policy: **`vina_top`** — the first mode of the Vina ensemble, which is what the
shipped product ranks first and shows the user. It was pre-registered as the headline
policy in `PROTOCOL.md` before any number existed.

| | |
|---|---|
| Complexes in the held-out half | 58 |
| Distinct protein systems | **58** — one complex each |
| Top-1 within 2 Å | 34 |
| **Headline** | **34/58 = 58.6 % (CI95 44.9 – 71.4 %)** |
| Median RMSD, over complexes that could be scored | 1.39 Å |
| Best / worst RMSD | 0.27 Å / 11.32 Å |
| Wall clock | 35.6 min for the 58, in `docking-pro:1.0.4-dev` |

58 protein systems for 58 complexes is what makes a binomial interval defensible here:
one independent trial per complex, no protein counted twice. That property does **not**
hold on the tuning half, where 36 complexes cover 13 systems.

## Two denominators, and which one this publishes

The arm file's own `success_rate_ci95_pct` field reads **49.8 – 76.9 %**, which is a
different quantity and is not the headline. `score_policy` sets its denominator to the
complexes that produced an RMSD at all — here 53, not 58 — so the stored figure is
**34/53 = 64.2 %**.

The headline above divides by **58**, every complex in the sealed half. That was
pre-registered, and the reason is in `PROTOCOL.md`: for the claim *a professor installs
this and docks a protein*, a complex the product could not deliver a measured pose for
is a miss, not an exclusion. Quoting "X % on the held-out 58" over a denominator below
58 would be a false sentence.

Both numbers appear here, labelled, because a reader who finds 49.8 – 76.9 % in
`summary.json` is entitled to know why it differs from 44.9 – 71.4 % in this README.
**58.6 % is the conservative one, and it is the one to quote.**

## What the 24 misses actually are

Pre-registered in `PROTOCOL.md` before any result was seen, because deciding how to
report a decomposition after seeing it is how a reporting choice becomes a flattering
one. The 24 are not one thing:

| Kind | n | Complexes |
|---|---|---|
| Docked, pose landed ≥ 2 Å from the crystal pose | **19** | see `per-complex.md` |
| Docked, but the **RMSD could not be computed** | **4** | 2IWX, 2XYS, 3GNW, 3SU3 |
| **Could not prepare the ligand at all** — no pose produced | **1** | 1IGJ (DGX) |

The middle row is the one that needs saying plainly. Those four complexes **did dock**:
they carry 4 to 9 poses each with real Vina affinities (2XYS's best is −9.567). Every
pose has `rmsd_angstrom: null`, so the metric, not the docking, is what failed. Their
`ligand_chemistry_source` field is the empty string, where all 53 scorable complexes read
`ccd` and 1IGJ reads `ccd_mismatch` — so that field discriminates the three groups
exactly, and these four never resolved a reference chemistry to measure against.

**So 58.6 % is a lower bound on pose accuracy, and deliberately so.** Four of 58 (6.9 %)
are counted against the product for a measurement failure that is the harness's. The
honest reading is: *of the 54 complexes where this product either docked measurably or
could not prepare the ligand, 34 landed within 2 Å; for 4 more it produced poses nobody
here can score.* The figure is not re-cut on that basis, because choosing a denominator
after seeing which complexes fell out is exactly the move the held-out seal exists to
prevent. It is recorded as a limitation instead.

1IGJ is a genuine product limitation: CCD chemistry for digoxin does not match the
crystal residue, and the pipeline refuses PDB bond-guessing because that saturates
aromatic rings. It counts as a miss, and **its chemistry was deliberately not fixed** —
repairing a preparation failure after watching it fail on a held-out complex converts an
observed miss into something else, and that is where this set would have been spent.

## How this compares to the tuning numbers

**Like for like, the held-out half scored better than the tuning half.**

| | Set | `vina_top` top-1 | Median RMSD |
|---|---|---|---|
| **Held-out 58** | `casf2013_pose_v1` held-out | 34/53 = **64.2 %** (49.8 – 76.9) | 1.39 Å |
| Tuning half | `casf2013_pose_v1` tuning | 17/35 = **48.6 %** (31.4 – 66.0) | 2.81 Å |

Both rows use the evaluated denominator, which is the only basis on which the two are
comparable; the held-out headline over 58 is 58.6 % as above.

This is the answer to *"which complexes, and were they tuned on?"*. Overfitting to the
tuning half predicts the held-out figure coming in **lower**. It came in about 15 points
higher, with a median RMSD less than half as large. So there is no sign that the project's
accuracy numbers were inflated by having been measured on complexes the work was tuned
against.

Three honest limits on that comparison, none of which it survives being read without:

* **The intervals overlap heavily** (49.8 – 76.9 vs 31.4 – 66.0). This is not a
  statistically established difference in either direction, and it is not being claimed
  as one.
* **The halves are not matched for difficulty.** The tuning half packs 36 complexes into
  13 protein systems; the held-out half is 58 systems, one complex each. Different
  composition can make one half easier for reasons that have nothing to do with tuning.
* **The tuning-half figure is not re-measured here.** It is quoted from
  `docs/validation/2026-12-30-selection-levers/README.md`.

A third number circulates in this repo and is **a different set again**: the published
**52.6 % (10/19)** is `casf2013_core_subset20`, the release-floor set, not either half of
`casf2013_pose_v1`. It is not comparable to the rows above and is not compared to them.

## This figure does not govern the release floors

`src/docking_pro/validation/release_floors.json` carries two redocking floors —
`min_success_rate_pct` 70.0 and `max_median_rmsd_angstrom` 1.6 — and **both are currently
unmet on purpose**, against a measured 52.6 % and 1.65 Å. The owner decided on
2026-12-30 to let that gate fail rather than re-floor it.

**Nothing in this directory changes that, and this figure must not be used to move
either floor.** Those floors are measured on `casf2013_core_subset20` under
`scripts/run-validation-benchmark.sh --engines vina`, a different set and a different
command from the one here. That file's own policy is that a floor is only meaningful
against the protocol it was measured under. No floor was read, raised or lowered by this
run, and `release_floors.json` is untouched by the commit that adds this README.

## What was run, exactly

```
python scripts/run_pose_levers.py dock --arm heldout58 --subset held-out \
  --held-out-authorisation heldout58-2026-12-30 --no-fail-fast \
  --workspace workspaces/_heldout58 --out-dir workspaces/_heldout58/arms
```

in `docking-pro:1.0.4-dev` with the tree mounted at `/app`, then three passes that
**re-dock nothing** (`remeasure`, `rescore --engines vinardo`, `validity`). The exact
argv is also printed at the top of `invocation-2.txt`, from the same string the runner
executed, so the recorded command cannot drift from the run one.

Shipped defaults, not tuned settings: `exhaustiveness` 16, `num_modes` 9, `energy_range`
3.0, `min_rmsd` 1.0, `num_conformers` 20, `random_seed` 42, `n_cpu` null,
`dock_timeout_s` 900, `scoring_engine` vina, `cnn_scoring` rescore, `cnn_model` default,
`docking_mode` standard — the 12-key block `PROTOCOL.md` registered, with
`receptor_prep_overrides` and `workflow_overrides` both empty.

Toolchain, asserted inside the image before any complex was spent: `pdbfixer` 1.12.0,
`openmm` 8.6.1, `prepare_receptor` at `/usr/local/bin/prepare_receptor`, RMSD metric
`docking_pro.pipeline.analysis.calculate_docking_rmsd` at source sha256 `57aaeae3016f`
(4 comparisons, 0 mismatches). Python 3.11.18, RDKit 2025.09.6, Vina 1.2.7, Linux WSL2.

**One seed, not a spread.** `random_seed` is 42, the shipped default, and this is a
single run: the interval above is binomial sampling error over complexes, not run-to-run
variance, and it does not cover seed sensitivity. The tuning work found the shipped
policy's own score moving 48.6 % → 34.3 % across seeds on the tuning half, so seed
sensitivity on this product is real and this figure does not bound it. Re-running the 58
at another seed would spend the set and is not permitted.

## The run history, in full

This is recorded because the one-shot property is the whole value of the figure, and a
reviewer asking "was it run more than once?" deserves the actual answer rather than a
reassurance.

**The harness was invoked three times. Two measured nothing at all.**

1. **19:14:49Z — aborted after 7 s at complex 1 of 58.** `run_arm`'s `fail_fast` stops an
   arm when complex 1 produces no pose, and 1IGJ sorts first. One row, `status: error`,
   **no RMSD for any complex**. Log and checkpoint: `invocation-1-aborted.txt`,
   `invocation-1-checkpoint.json`, committed unedited.
2. **19:30:20Z — died at `docker` exit 125 before any complex.** Git Bash rewrote `-w
   /app` into `C:/Program Files/Git/app`. Zero complexes attempted.
3. **19:33:12Z — the measured run.** Exit 0, all 58 rows, three post-passes clean.

Only the third produced a Bernoulli trial, and a 58-trial binomial needs 58 of them, so
there was never a first figure for a second to be selected against. The amendment
between (1) and (3) was **`--no-fail-fast` and nothing else**: no docking, prep or
workflow setting changed, and `git diff --stat 6cc6f1a <amendment> -- src scripts` is
empty, so the pipeline that produced these rows is byte-identical to the one invocation 1
started. The amendment was put to an independent review before it ran, not after, and
what makes it safe rather than merely harmless is that **no resume path exists**:
`checkpoint_path` is written after every complex and never read anywhere, so all 58 were
re-attempted and no complex could be dropped from the denominator.

Where this set *would* have been spent is stated above and bears repeating: fixing the
DGX chemistry and re-running.

## Files here

| File | What it is |
|---|---|
| `README.md` | this |
| `PROTOCOL.md` | registered before the run; the amendment and both reviews at the end |
| `heldout58-arm.json` | every complex, every pose: affinity, RMSD, validity, provenance |
| `summary.json` | all six selection policies scored, as `summarize_arm` writes them |
| `per-complex.md` | one row per complex, what each policy picked and what it cost |
| `invocation-2.txt` | the measured run's log, argv at the top |
| `invocation-1-aborted.txt` | invocation 1's log, unedited |
| `invocation-1-checkpoint.json` | invocation 1's one-row arm file |

Logs are `.txt` rather than `.log` deliberately: `.gitignore` carries `*.log`, which
silently excluded the run log this protocol had promised to commit. That log is where a
per-row RMSD reliability warning is the only record of which of
`calculate_docking_rmsd`'s three paths produced a given number, so losing it would have
destroyed the figure's provenance with no error anywhere.

## What has not been checked

* **Not replicated.** One run, one seed, by design. Nothing here establishes run-to-run
  or machine-to-machine reproducibility of these 58 numbers.
* **The 4 unscorable complexes are not diagnosed.** They dock and cannot be measured;
  why `ligand_chemistry_source` is empty for exactly those four is not established here.
* **Not compared across machines.** Single workstation, WSL2, `root_fingerprint`
  `e7de74356211`.
* **The selection policies other than `vina_top`** in `summary.json` are reported for
  completeness only. The headline policy was fixed in advance, and picking a better-
  scoring policy from this table afterwards would be tuning on the held-out half.

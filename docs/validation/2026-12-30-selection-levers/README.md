# Selection levers measured, 2026-12-30 — TUNING SUBSET, NOT A PUBLISHED FIGURE

**Neither consensus rescoring nor pose-validity filtering raises top-1 pose
accuracy. Neither is adopted and no shipped default changes.**

On the 36-complex *tuning* subset of `casf2013_pose_v1`, measured under
`rdMolAlign.CalcRMS`, consensus rescoring trades one complex for another for a
net of **zero**, pose-validity filtering moves **no complex at all**, and
Vinardo rescoring on its own is **two complexes worse**. The selection headroom
those levers were meant to capture is real and is larger than it was thought to
be — the oracle ceiling sits **eight complexes** above the shipped policy — but
neither of these two selectors reaches any of it.

This closes the gap section 4.1 of
[POSE_ACCURACY_LEVERS.md](../../decisions/POSE_ACCURACY_LEVERS.md) recorded:
those two columns said *"not measured"*, and the reason they said it was a bug,
not a result. They are measured now. The answer is negative.

**Nothing in this directory is a product accuracy figure and none of it belongs
in [VALIDATION.md](../../VALIDATION.md).** Every number here was measured on the
subset the pipeline has been shaped around. The 19 complexes behind the
published release floors all sit inside it, by the split's own rule, so tuning a
setting until those 19 improve and then re-running them would measure how well
the setting was fitted to the test set. The held-out 58 remain **UNMEASURED**.

## What was measured, on what, and with which metric

Two ensembles of the same 36 complexes under the shipped defaults (6.0 Å
padding, exhaustiveness 16, 9 modes, 20 conformers, `random_seed` 42):

| Arm | Poses from | Why |
|---|---|---|
| `baseline` | the 2026-12-28 docking run, still on disk, **RMSD re-measured** | the poses are the expensive part and they are still the poses the search produced; the RMSD is a measurement *over* them |
| `repeat` | docked fresh on 2026-12-30, **identical settings and seed** | section 4.3 measured run-to-run variance between two runs of the same code on the same inputs, so a repeat — not a different seed — is the arm that says whether a lever's effect is bigger than that |

The metric is recorded as a fact, not a label: `rmsd_metric` in each arm file
carries the SHA-256 prefix of `calculate_docking_rmsd`'s source and the RDKit
RMSD calls reachable in it (`["CalcRMS"]`, source `57aaeae3016f`). A re-measured
arm also keeps what it replaced — every pose carries
`rmsd_angstrom_before_remeasure` — so nothing was overwritten in place.

**Controls run before any of these numbers were believed:**

* **The stored ensemble is the one the 2026-12-28 run measured, and it is the
  one that run published.** Two comparisons, not one. (a) Every mode's
  `REMARK VINA RESULT` was re-read from the PDBQT files on disk and compared with
  the affinity that run recorded: **296 of 296 poses across 36 of 36 complexes
  reproduce exactly**; the comparison is shown able to fail, since a planted
  0.001 kcal/mol perturbation compares unequal. (b) The workspace this arm was
  copied from was then compared with the committed snapshot in
  [2026-12-28-levers-tuning](../2026-12-28-levers-tuning/baseline_arm.json):
  **every pose's affinity and every pose's pre-re-measure RMSD agree, across all
  36 complexes, with zero differences**, while the newly measured RMSD of the
  same pose does not (10GS mode 1: 1.884 Å published, 1.884 Å kept, 2.924 Å
  now) — so the comparison is not vacuous. Scoring the committed snapshot with
  the shipped `score_policy` re-derives **82.9 % (29/35)** top-1 and **94.3 %
  (33/35)** oracle, the figures section 4.1 reports.
* **One column was inherited in a different state, and it did not survive.** The
  committed December snapshot has `receptor_clash` undecided on **all 296**
  poses; the workspace copy had it decided on **107**, so somebody re-ran part of
  that pass after the snapshot was committed. Validity was re-run here in full,
  on every pose of every complex, so neither state is carried into any number
  below. It is recorded because the two files differ and a reader comparing them
  would otherwise have to guess why.
* **The re-measurement path agrees with the production path.** Re-measuring the
  freshly-docked `repeat` arm — whose RMSDs the production path had just
  computed — must change nothing, and the count is reported in `repeat_arm.json`.
* **The two legs that never ran in December ran now.** The Vinardo rescore
  scored **36/36 complexes** (it scored zero in December). `receptor_clash` —
  the one validity check that needs a receptor, and the one that was silently
  disabled — went from **189 of 296 poses undecided** to **0 undecided**.
* **The reference ligand is the one the run measured against.** `run_arm` passed
  `discover_native_ligand`'s residue number to the RMSD call and never stored
  it, so a re-measurement could have silently scored against a different copy of
  the ligand. It is re-derived from the raw PDB and the re-derived resname and
  chain are checked against what the run recorded; a disagreement refuses the
  complex rather than measuring it. `run_arm` now records the residue number, so
  no later arm needs recovering.

## Why the comparison is paired, and what that does and does not bound

A selection lever generates nothing. It re-selects among poses a run has already
produced, so `vina_top` and every lever see **the same poses**. The difference
between them therefore contains **no docking noise at all** — it is the
selector's own behaviour and nothing else. That is why the tables below quote a
*paired* delta, per complex, in complexes rather than percentage points.

Three different quantities get called "noise" here and they are not
interchangeable:

1. **Noise in the comparison itself: none.** Same ensemble, same complexes. The
   net figure for an arm is exact for that arm.
2. **Sampling noise over the complex set.** Bounded by McNemar's exact test on
   the discordant pairs, reported beside every delta. With one complex gained
   and one lost, p = 1.000: there is no evidence of a difference in either
   direction.
3. **Run-to-run docking noise.** *Not* bounded by either of the above. Section
   4.3 measured something of this kind directly: on the 19 published complexes
   two runs differed by **two complexes** of 19, which is why that section says
   no lever smaller than that can be told from noise. The `repeat` arm was
   docked to bound it here, and what it found is the next section: on this
   machine and in this image there is none to bound.

A net of zero is the one answer for which a single ensemble would almost have
been enough, because nothing inside the noise can be adopted anyway. It is
reported on a second arm regardless, so that the next chat does not have to
re-open the question to find out whether one draw was unlucky.

## The repeat arm reproduced the December run byte for byte

This was not the expected result, and it is reported before the lever tables
because it changes how they should be read.

`repeat` re-docked all 36 complexes on 2026-12-30 under settings identical to
the 2026-12-28 run - same `docking_params` field for field, `random_seed` 42,
`n_cpu` at the app default - into a different output directory, taking 1,624 s
against the original 1,871 s. It produced **the same poses**:

| Comparison | Result |
|---|---|
| Docked PDBQT files compared with `cmp` | **36 of 36 byte-identical** |
| Per-pose RMSD | **296 of 296 equal** |
| Per-pose Vina affinity | **296 of 296 equal** |
| Complexes whose top-1 RMSD differs | **0** |
| Control: two *unrelated* complexes' files under the same `cmp` | **compare unequal** |

The control is not decoration. Without it, "every file compares equal" is as
consistent with a comparison that cannot report inequality as with a reproduced
run.

**What this establishes:** one docking pass of `pose_levers.run_arm` under the
shipped defaults, on this machine, in `docking-pro:1.0.4-dev`, with seed 42, is
bit-reproducible two days apart.

**What it does not establish, and must not be read as:** it is not a claim that
docking is deterministic in general. `n_cpu` was the app default on both runs
and the image, kernel and library versions were the same; a lab with a different
core count, or a different Vina build, is a case this says nothing about. Nor
does it contradict section 4.3, which compared the 2026-12-06 *published* run
with the 2026-12-28 arm - three weeks and a different harness apart, not a
repeat. **It relocates that variance rather than denying it:** whatever moved
those three complexes by more than 1 A was something that differed between those
two runs, not noise that a repeat reproduces. Which thing differed is not
established here and is left as a question, not an answer.

**The consequence for every lever number below** is that 4.3's constraint - a
lever smaller than two complexes of 19 cannot be told from noise - does not
apply to a repeat of this harness under these conditions. On a fixed,
reproducible ensemble the net figures below are exact rather than estimated.
That makes the negative result sharper rather than weaker: `consensus` does not
score zero *on average*, it scores zero, twice, on poses that are the same
poses. The question a repeat cannot answer - whether a *differently generated*
ensemble would behave differently - is addressed by the `seed7` arm where this
page records one, and is open where it does not.

## Results

### Success rate per policy

| Policy | `baseline` pass/eval | `baseline` rate | `baseline` median | `repeat` pass/eval | `repeat` rate | `repeat` median |
|---|---|---|---|---|---|---|
| `vina_top` (shipped) | 17/35 | **48.6 %** (31.4-66.0) | 2.81 A | 17/35 | **48.6 %** (31.4-66.0) | 2.81 A |
| `vinardo_top` | 15/35 | **42.9 %** (26.3-60.6) | 3.15 A | 15/35 | **42.9 %** (26.3-60.6) | 3.15 A |
| `consensus` | 17/35 | **48.6 %** (31.4-66.0) | 2.31 A | 17/35 | **48.6 %** (31.4-66.0) | 2.31 A |
| `valid_vina_top` | 17/35 | **48.6 %** (31.4-66.0) | 2.81 A | 17/35 | **48.6 %** (31.4-66.0) | 2.81 A |
| `valid_consensus` | 17/35 | **48.6 %** (31.4-66.0) | 2.31 A | 17/35 | **48.6 %** (31.4-66.0) | 2.31 A |
| `oracle` (not a policy) | 25/35 | **71.4 %** (53.7-85.4) | 1.28 A | 25/35 | **71.4 %** (53.7-85.4) | 1.28 A |

### Paired delta against the shipped policy, in complexes

| Lever | `baseline` net | `baseline` gained | `baseline` lost | `baseline` McNemar p | `repeat` net | `repeat` gained | `repeat` lost | `repeat` McNemar p |
|---|---|---|---|---|---|---|---|---|
| `vinardo_top` | **-2** | 1H23 | 1GPK, 2XDL, 3FCQ | 0.625 | **-2** | 1H23 | 1GPK, 2XDL, 3FCQ | 0.625 |
| `consensus` | **+0** | 1H23 | 2XDL | 1.000 | **+0** | 1H23 | 2XDL | 1.000 |
| `valid_vina_top` | **+0** | - | - | 1.000 | **+0** | - | - | 1.000 |
| `valid_consensus` | **+0** | 1H23 | 2XDL | 1.000 | **+0** | 1H23 | 2XDL | 1.000 |
| `oracle` (not a policy) | **+8** | 10GS, 1H23, 1LOL, 1LOQ, 1Q8T, 1SLN, 2BRB, 2D1O | - | 0.008 | **+8** | 10GS, 1H23, 1LOL, 1LOQ, 1Q8T, 1SLN, 2BRB, 2D1O | - | 0.008 |

### Per complex


### `baseline`

| PDB | Poses | vina_top RMSD (mode) | vinardo_top | consensus | valid_vina_top | valid_consensus | oracle (mode) | oracle gap | invalid poses |
|---|---|---|---|---|---|---|---|---|---|
| `10GS` | 9 | 2.92 (1) | 6.30 (3) | 2.92 (1) | 2.92 (1) | 2.92 (1) | 1.29 (9) | 1.64 | - |
| `1BCU` | 9 | 0.50 (1) | 0.50 (1) | 0.50 (1) | 0.50 (1) | 0.50 (1) | 0.49 (2) | 0.02 | - |
| `1E66` | 1 | 0.56 (1) | 0.56 (1) | 0.56 (1) | 0.56 (1) | 0.56 (1) | 0.56 (1) | 0.00 | - |
| `1F8B` | 9 | 4.77 (1) | 4.92 (5) | 4.69 (2) | 4.77 (1) | 4.69 (2) | 4.09 (3) | 0.68 | - |
| `1F8C` | 9 | 4.75 (1) | 5.33 (6) | 4.75 (1) | 4.75 (1) | 4.75 (1) | 2.66 (5) | 2.08 | - |
| `1F8D` | 9 | 4.76 (1) | 4.71 (2) | 4.71 (2) | 4.76 (1) | 4.71 (2) | 4.10 (3) | 0.66 | - |
| `1GPK` | 8 | 0.35 (1) | 3.60 (2) | 0.35 (1) | 0.35 (1) | 0.35 (1) | 0.35 (1) | 0.00 | 1,2,3,4,5,6,7,8 |
| `1H23` | 9 | 4.52 (1) | 1.36 (6) | 1.36 (6) | 4.52 (1) | 1.36 (6) | 1.28 (9) | 3.25 | - |
| `1HFS` | 9 | 1.29 (1) | 1.29 (1) | 1.29 (1) | 1.29 (1) | 1.29 (1) | 0.83 (4) | 0.46 | - |
| `1HNN` | 8 | 1.24 (1) | 1.24 (1) | 1.24 (1) | 1.24 (1) | 1.24 (1) | 1.24 (1) | 0.00 | 7 |
| `1LOL` | 9 | 2.81 (1) | 2.81 (1) | 2.81 (1) | 2.81 (1) | 2.81 (1) | 1.57 (4) | 1.24 | - |
| `1LOQ` | 9 | 5.34 (1) | 3.19 (2) | 5.34 (1) | 5.34 (1) | 5.34 (1) | 1.99 (7) | 3.35 | - |
| `1LOR` | 9 | 1.33 (1) | 1.33 (1) | 1.33 (1) | 1.33 (1) | 1.33 (1) | 1.33 (1) | 0.00 | - |
| `1NVQ` | 3 | 0.23 (1) | 0.23 (1) | 0.23 (1) | 0.23 (1) | 0.23 (1) | 0.23 (1) | 0.00 | - |
| `1O3F` | 9 | 1.34 (1) | 1.34 (1) | 1.34 (1) | 1.34 (1) | 1.34 (1) | 0.51 (2) | 0.83 | - |
| `1OS0` | 9 | 6.46 (1) | 6.46 (1) | 6.46 (1) | 6.46 (1) | 6.46 (1) | 6.06 (5) | 0.40 | - |
| `1OYT` | 9 | 1.65 (1) | 1.65 (1) | 1.65 (1) | 1.65 (1) | 1.65 (1) | 1.65 (1) | 0.00 | - |
| `1PS3` | 9 | 5.82 (1) | 5.82 (1) | 5.82 (1) | 5.82 (1) | 5.82 (1) | 5.22 (7) | 0.60 | - |
| `1Q8T` | 9 | 7.64 (1) | 7.64 (1) | 7.64 (1) | 7.64 (1) | 7.64 (1) | 1.10 (6) | 6.54 | - |
| `1Q8U` | 9 | (error) | (error) | (error) | (error) | (error) | (error) | n/a | 1,2,3,4,5,6,7,8,9 |
| `1SLN` | 9 | 7.82 (1) | 7.82 (1) | 7.82 (1) | 7.82 (1) | 7.82 (1) | 1.59 (7) | 6.22 | - |
| `1YC1` | 9 | 0.48 (1) | 0.48 (1) | 0.48 (1) | 0.48 (1) | 0.48 (1) | 0.48 (1) | 0.00 | - |
| `2BRB` | 8 | 5.66 (1) | 5.68 (3) | 5.66 (1) | 5.66 (1) | 5.66 (1) | 1.19 (2) | 4.47 | - |
| `2D1O` | 9 | 3.02 (1) | 5.31 (3) | 3.02 (1) | 3.02 (1) | 3.02 (1) | 1.19 (9) | 1.83 | - |
| `2G70` | 9 | 1.07 (1) | 1.07 (1) | 1.07 (1) | 1.07 (1) | 1.07 (1) | 1.07 (1) | 0.00 | - |
| `2GSS` | 9 | 3.15 (1) | 3.15 (1) | 3.15 (1) | 3.15 (1) | 3.15 (1) | 3.04 (5) | 0.11 | - |
| `2OBF` | 6 | 1.52 (1) | 1.52 (1) | 1.52 (1) | 1.52 (1) | 1.52 (1) | 1.52 (1) | 0.00 | - |
| `2XDL` | 9 | 0.94 (1) | 2.31 (3) | 2.31 (3) | 0.94 (1) | 2.31 (3) | 0.94 (1) | 0.00 | - |
| `2YKI` | 2 | 0.95 (1) | 0.95 (1) | 0.95 (1) | 0.95 (1) | 0.95 (1) | 0.95 (1) | 0.00 | - |
| `3AG9` | 9 | 9.26 (1) | 9.26 (1) | 9.26 (1) | 9.26 (1) | 9.26 (1) | 8.93 (7) | 0.33 | - |
| `3D4Z` | 9 | 7.14 (1) | 7.14 (1) | 7.14 (1) | 7.14 (1) | 7.14 (1) | 4.69 (2) | 2.45 | - |
| `3EJR` | 9 | 8.10 (1) | 5.55 (3) | 5.15 (2) | 8.10 (1) | 5.15 (2) | 5.15 (2) | 2.95 | - |
| `3FCQ` | 9 | 0.75 (1) | 6.03 (4) | 0.75 (1) | 0.75 (1) | 0.75 (1) | 0.75 (1) | 0.00 | - |
| `3JVS` | 9 | 3.96 (1) | 9.68 (2) | 9.68 (2) | 3.96 (1) | 9.68 (2) | 2.75 (4) | 1.21 | - |
| `3UTU` | 8 | 1.08 (1) | 1.08 (1) | 1.08 (1) | 1.08 (1) | 1.08 (1) | 1.08 (1) | 0.00 | - |
| `4TMN` | 9 | 0.81 (1) | 0.81 (1) | 0.81 (1) | 0.81 (1) | 0.81 (1) | 0.81 (1) | 0.00 | 5 |

`repeat` is pose-for-pose identical to `baseline` - every mode's RMSD and Vina affinity equal, and all 36 docked PDBQT files compare byte-equal under `cmp`. Its table would be a copy of the one above, so it is not repeated.


## Why each lever fails, with the mechanism rather than the null

### Consensus rescoring: Vinardo is not a better judge, and sometimes an inverted one

Consensus averages the Vina and Vinardo **ranks** within a complex. It moves the
pick on six complexes and changes the verdict on two, in opposite directions:

* **1H23 — the lever works.** Vinardo ranks mode 6 (1.36 Å) best where Vina
  ranks mode 1 (4.52 Å) best. Consensus picks mode 6. This is the case the lever
  was designed for.
* **2XDL — the lever breaks it.** Mode 1 at 0.94 Å is a pass; consensus moves to
  mode 3 at 2.31 Å, a fail.
* **3JVS — Vinardo is anti-correlated.** It ranks mode 2, at **9.68 Å**, first,
  and ranks mode 4 — the best pose in the ensemble at 2.75 Å — **last of the
  nine**. Consensus follows it to 9.68 Å. The verdict does not change only
  because neither pose is under 2 Å.
* **1SLN — close, and still wrong.** The 1.59 Å pose at mode 7 scores −6.600 by
  Vinardo against mode 1's −6.753. Vinardo prefers the wrong pose by
  0.153 kcal/mol, and rank-averaging cannot overturn mode 1's Vina rank of 1.

On its own, `vinardo_top` is worse than the shipped policy by two complexes:
it gains 1H23 and loses 1GPK (0.35 → 3.60 Å), 2XDL (0.94 → 2.31 Å) and 3FCQ
(0.75 → 6.03 Å). Averaging the ranks damps that down to a net of zero rather
than fixing it.

**Seven poses across five complexes have no Vinardo score at all** (1BCU mode 7,
1HNN modes 6 and 7, 2G70 mode 6, 3EJR mode 6, 3JVS mode 7): Vina refuses them
with *"The ligand is outside the grid box"*, because the rescore re-uses the
docking box and those poses sit partly outside it. A pose with only a Vina rank
is ranked on that rank alone, which is a bias in the policy — but **no policy's
pick landed on one of those seven poses in either arm**, so it does not account
for the result. It is a defect in the lever as implemented, not an explanation of
its failure.

### Pose-validity filtering: it rejects the second-best pose in the subset

The filter decides on **296 poses per arm and rejects 20** of the `baseline`
arm's:

| Complex | Modes rejected | Failing check | RMSD of the rejected top pose |
|---|---|---|---|
| `1GPK` | **1–8 (all of them)** | `stereochemistry` | **0.352 Å — a pass, and the second-best top-1 pose in the whole subset** |
| `1Q8U` | 1–9 (all of them) | `bond_angles` | no RMSD under either metric |
| `1HNN` | 7 | `receptor_clash` | 3.794 Å |
| `4TMN` | 5 | `internal_clash` | 4.443 Å |

Read that table as a policy test rather than a tally. The filter's only two
*correct* rejections, 1HNN mode 7 and 4TMN mode 5, are wrong poses at 3.79 and
4.44 Å that no policy was going to pick. Its only engagement with a top-ranked
pose is to reject the right answer. Every one of 1GPK's eight poses fails, which
is what a uniform property of the regenerated ligand looks like rather than a
property of any pose — **the cause is not established here** and is left as a
finding, not a diagnosis.

What stops that from costing a complex is the `kept or candidates` fallback in
`select_pose`: when every pose is invalid the policy keeps them all. Removing
that fallback is not hypothetical arithmetic — scored both ways, validity
filtering goes from **17/35 (48.6 %)** with the fallback to **16/34 (47.1 %)**
without it, because 1GPK stops producing an answer at all.

`receptor_clash`, now that it runs, rejects **one pose in 296**. The check whose
absence invalidated the December measurement turns out to change nothing.

Eighty poses across nine complexes (1BCU, 1O3F, 1Q8U, 1YC1, 2BRB, 2GSS, 2XDL,
3FCQ, 3JVS) have an **undecided** `stereochemistry` verdict. An undecided check
is not a pass; the policy treats "not checked" as not-invalid by design, which
is the right default and also means the filter is weaker than its name suggests.

## The headroom is real, larger than before, and out of these levers' reach

| | Under the withdrawn metric (2026-12-28) | Under `CalcRMS` (`baseline`) |
|---|---|---|
| Top-1 | 82.9 % (29/35) | **48.6 % (17/35)** |
| Oracle ceiling | 94.3 % (33/35) | **71.4 % (25/35)** |
| Gap | 4 complexes | **8 complexes** |

The eight complexes whose ensemble contains a sub-2 Å pose that the shipped
policy does not pick are **10GS, 1H23, 1LOL, 1LOQ, 1Q8T, 1SLN, 2BRB and 2D1O**.
Section 4.2 named four (1H23, 2D1O, 3JVS, 1SLN) under the withdrawn metric; under
`CalcRMS` three of those four are still selection misses and **3JVS is not one
any more** — its best pose is 2.75 Å, so no selector could have rescued it.

Of the three that remain, **consensus recovers 1H23 and leaves 2D1O and 1SLN
exactly where they were.** On 2D1O the good pose is mode 9 at 1.19 Å and Vinardo
scores it mid-pack; on 1SLN it is mode 7 at 1.59 Å and Vinardo prefers mode 1.

The caution section 4.2 attaches to the oracle applies with more force now that
the gap is bigger: **the oracle ceiling is not an achievable accuracy.** It is
what a perfect selector would reach on poses already generated. These two levers
are the first real test of whether a usable scoring function can tell those poses
apart, and on this subset the answer is that Vinardo cannot.

## Cost, which is the other half of any adoption decision

| Arm | Docking total | Docking median/complex | Vinardo rescore total | Rescore median/complex | Validity total | Validity max one complex |
|---|---|---|---|---|---|---|
| `baseline` | 1871 s | 23.9 s | 93.1 s | 2.0 s | 594 s | 496 s |
| `repeat` | 1624 s | 20.6 s | 90.3 s | 1.8 s | 570 s | 480 s |


**Consensus rescoring is cheap and it is the cheapness that is wasted.** 93.1 s
and 90.3 s for all 36 complexes across the two arms, a median of about **2 s per
complex**, because the Vinardo maps are computed once per complex and reused
across its poses. It would be an easy default to ship if it did anything.

**Pose-validity filtering costs about ten minutes to change nothing.** Three
measurements of these checks over byte-identical poses:

| Run | `receptor_clash` | Total | Median/complex | Worst complex |
|---|---|---|---|---|
| December (`2026-12-28-levers-tuning`) | disabled, no receptor | 1,199.7 s | 1.5 s | 1,102.7 s |
| `baseline`, here | enabled | 594.1 s | 1.9 s | 496.0 s |
| `repeat`, here | enabled | 570.0 s | 1.6 s | 480.3 s |

Read carefully, those rows say two different things and only one of them is
about stability. The two runs here agree to within 4 % while doing *more* work
than December's, so the pass is **not** unstable run to run; the outlier is the
December run, which took twice as long with one fewer check enabled, and this
page does not establish why. What every row does say is that **the cost is
dominated by one ligand** — 496 s of 594 s, 84 % of the pass — so a per-compound
time quoted to a lab has to be a distribution and not a mean.

Ten minutes of wall clock to move no complex, with the filter's only engagement
with a top-ranked pose being to reject the right answer, is the clearest
argument against this lever that the measurement produced.

## What this does not say

* **No release floor is changed and no re-flooring is proposed.** The owner
  decided on 2026-12-30 to leave both floors failing at the re-measured
  52.6 % / 1.65 Å. Nothing here touches them. If the question comes up: a floor
  met by tuning on the published 19 and then re-running those same 19 would be
  circular, because those 19 are all inside this tuning half.
* **No number here is the product's accuracy.** The subset is 36 complexes
  across 13 protein systems, twelve of which appear more than once, so even the
  intervals quoted are narrower than the evidence supports — see section 4.1.
* **The held-out 58 are untouched.** Running them is machine time the owner
  decides to spend, and a held-out set measured twice is a tuning set.
* **The second arm is a reproduction, not a second ensemble.** It establishes
  that the net of zero is exact and repeatable on these poses. It does not
  estimate how a lever behaves on a *differently generated* ensemble, and it is
  not a variance study.
* **The `oracle` figure here is the same quantity the headroom recount is
  re-deriving.** Where both rest on this same stored ensemble they are one
  measurement read twice, not two agreeing measurements.
* **1GPK's stereochemistry failure is reported, not explained**, and neither is
  the `Element 'Cg' not found` RDKit failure that leaves all nine of 1Q8U's
  poses without an RMSD under either metric.
* **CI did not run.** Actions billing is disabled until 2027-01-01, so any red
  check on the pull request carrying this never executed any of it; it was
  verified locally and in the container instead.

## Files

* `baseline_arm.json` — the 2026-12-28 ensemble, re-measured, rescored and
  validity-checked with the receptor present. Every complex, every pose: Vina
  affinity, Vinardo rescore, RMSD under both metrics, full validity verdict,
  timings.
* `repeat_arm.json` — the fresh ensemble, same settings and seed, same columns.
* `summary.json` — both arms scored per selection policy by the shipped
  `summarize_arm`, with Clopper-Pearson and Wilson intervals.

## Reproducing it

```bash
# the stored ensemble: no docking at all
python scripts/run_pose_levers.py remeasure --arm baseline
python scripts/run_pose_levers.py rescore   --arm baseline --engines vinardo
python scripts/run_pose_levers.py validity  --arm baseline

# the second ensemble: identical settings, identical seed
python scripts/run_pose_levers.py dock      --arm repeat --no-fail-fast
python scripts/run_pose_levers.py remeasure --arm repeat
python scripts/run_pose_levers.py rescore   --arm repeat --engines vinardo
python scripts/run_pose_levers.py validity  --arm repeat

python scripts/run_pose_levers.py report
```

Each leg runs in `docking-pro:1.0.4-dev` with the tree mounted at `/app`, under
the suite lock, with `docker ps` showing only this job's containers and
`docking-pro-api`.

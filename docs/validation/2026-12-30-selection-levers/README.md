# Selection levers measured, 2026-12-30 — TUNING SUBSET, NOT A PUBLISHED FIGURE

**Neither consensus rescoring nor pose-validity filtering raises top-1 pose
accuracy. Neither is adopted and no shipped default changes.**

On the 36-complex *tuning* subset of `casf2013_pose_v1`, measured under
`rdMolAlign.CalcRMS` on **three docking arms** (repeat is pose-for-pose identical to baseline, so two are independent), consensus rescoring nets
**0, 0 and −2** complexes against the shipped policy, pose-validity filtering
nets **0, 0 and 0** and never moves a single complex, and Vinardo rescoring on
its own is **−2, −2 and −2**. **Neither lever raises the top-1 count on any arm: what consensus recovers (1H23, on baseline and repeat) it gives back elsewhere.** The
selection headroom they were meant to capture is real and is larger than it was
thought to be — the oracle ceiling sits **eight to twelve complexes** above the
shipped policy — but neither of these selectors reaches any of it.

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
| `repeat` | docked fresh on 2026-12-30, **identical settings and seed 42** | section 4.3 measured run-to-run variance between two runs of the same code on the same inputs, so a repeat is the arm that says whether a lever's effect is bigger than that |
| `seed7` | docked fresh on 2026-12-30, **`random_seed` 7 and nothing else changed** | `repeat` turned out to be bit-identical, so it gave reproducibility rather than a second ensemble. A different seed is a genuinely different search trajectory, and it is the only way to ask whether a lever's net is a property of the lever or of one ensemble |

The metric is recorded as a fact, not a label: `rmsd_metric` in each arm file
carries the SHA-256 prefix of `calculate_docking_rmsd`'s source and the RDKit
RMSD calls reachable in it (`["CalcRMS"]`, source `57aaeae3016f`). A re-measured
arm also keeps what it replaced — every pose carries
`rmsd_angstrom_before_remeasure` — so nothing was overwritten in place.

**What `rmsd_metric` does not establish.** It is derived from the function's
source text, so it names the RMSD calls *present and reachable*, not the branch
that *ran*. `calculate_docking_rmsd` takes the SMILES-template branch whenever
`ref_smiles` is truthy and, if `AssignBondOrdersFromTemplate` raises, logs a
warning and falls back to the perceived-bond-order pair — so a template that
silently failed and a template that changed nothing look identical in the output.
That hazard sits on per-mode RMSDs, which is exactly the quantity both levers
re-rank, so it was measured rather than noted:

* **`ref_smiles` is truthy on 36 of 36**, so the outer branch was entered for
  every complex — but on its own that is not the assignment running. Inside it,
  `if template is not None:` has **no `else`**: a `Chem.MolFromSmiles` returning
  `None` skips the body, raises nothing, logs nothing, and falls through to the
  perceived pair in silence. Checked directly rather than assumed —
  `MolFromSmiles` returns non-None for **all 36** native SMILES, so that silent
  path is taken for none of them. Controls: an invalid SMILES returns `None`, a
  valid one does not. The one complex with a blank `ligand_chemistry_source` is
  `1Q8U`, which errors and contributes no RMSD to any policy.
* **The assignment executed, and it altered the molecules.**
  `AssignBondOrdersFromTemplate` emits *"More than one matching pattern found -
  picking one"* once per ambiguous call — control: one isolated call to it emits
  exactly one such line — and the with-template pass emitted **510** of a possible
  **574**, so at least 510 assignments ran and at most 64 were unambiguous. The
  ceiling is 574 rather than 592 because `1Q8U`'s nine poses make no assignment
  call at all: `calculate_docking_rmsd` returns at
  `if native_mol is None or docked_mol is None` — immediately *before* the
  template branch — and 1Q8U is the complex whose `Chem.MolFromPDBFile` fails with
  `Element 'Cg' not found`. It is the only complex with no RMSD under either
  metric, so 287 measured poses × 2 molecules = 574. On 10GS the native ligand's
  68 bonds go from **all `SINGLE`** before the call to **4 `DOUBLE`, 52 `SINGLE`,
  12 `AROMATIC`** after it, so the template is not a no-op on the molecule.
  (#299 reports the same 510 from a container run on a different RDKit build;
  that is its measurement, not this page's.)
* **And it still changes no RMSD.** Every pose was re-measured twice on the host,
  once with the template and once with `ref_smiles=None`: the template changes
  **0 of 296** values, while the with-template pass reproduces the stored column
  on **36 of 36** complexes. This is `template_check.py` in this directory and
  its output `template_check.json`, committed so the claim can be re-run rather
  than taken from the page.

  Two precisions on those two figures, both `accuracy-oversight`'s. **The 296 is
  pose slots, not measured pairs:** nine of them are `1Q8U`'s, null in all three
  columns, so the evidence is **287 measured pairs** — and the "36 of 36"
  likewise includes that one complex whose columns are all null. **And the
  comparison has a resolution floor:** `per_mode_rmsds` rounds to three decimals,
  so it is blind to any effect below 0.0005 Å. That one closes from the other
  side rather than by measuring further — the pose nearest the 2.0 Å threshold on
  this arm is **2XDL mode 9 at 2.002 Å**, 0.002 Å away and four times the
  resolution, with 1BCU mode 5 at 1.995 next and `seed7`'s nearest at 1.986. So
  no rounding this instrument could hide is large enough to move a verdict, which
  is all any figure here depends on. Controls, all three failing in the right direction:
  perturbing one stored value by 0.001 makes the equality test report False;
  comparing a pass against itself shifted by 0.001 makes the change-counter
  report 9 of 9; and 10GS against 1BCU's column compares unequal.
* **What that licenses, and what it does not.** It licenses *whichever path ran,
  no figure on this page moves*, and it extends #294's `C == D` from the 19
  published complexes to all 36 — covering the 17 that had no bond-order
  evidence — **in that sense only**. It does not license "the template changes
  nothing" as a general claim about the metric. And on its own it could not rule
  out a fallback at all: **a fallback returns `CalcRMS(docked_mol, native_mol)`,
  which is precisely what the `ref_smiles=None` pass computes, so identical RMSDs
  are what a fallback *predicts*.** What excludes a silent fallback here is the
  two bullets above — the no-`else` path is unreachable on all 36 and the
  assignment is observed running — not the RMSDs agreeing. An earlier version of
  this page had that backwards; the correction is #299's.
* **The captured warning count rules out one of the two routes, not both.**
  `calculate_docking_rmsd` logs its own fallback through `get_logger`, which
  returns a real `logging.Logger` that propagates to the root — and the handler is
  shown able to see such a record, because a synthetic warning emitted on that
  same logger is caught (without that control its silence would mean nothing).
  Zero captured records therefore does rule out the **`except`** route: the
  assignment did not raise. What silence can never cover is the **no-`else`**
  route, which logs nothing at all, and that one is excluded by `MolFromSmiles`
  returning non-None on all 36 instead. RDKit's own chatter is invisible to this
  handler for a reason worth recording: `AllChem.logger` is an `rdkit.RDLogger`,
  not a `logging.Logger` (control: `logging.getLogger("x")` is one), which is why
  510 lines reached stderr while the handler caught none. The distinction is
  #299's and `accuracy-oversight`'s; an earlier version of this page gave the
  weaker claim that the count was evidence of nothing.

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
* **`receptor_clash` was undecided everywhere it was inherited from.** The
  committed December snapshot has it `None` on **all 296** poses and lists it as
  skipped on all 296, note *"no receptor structure available"*; the December
  workspace this run copied its ensemble from reads the same way, **0 decided /
  296 undecided**, with `internal_clash` decided on 296 through the same accessor
  as the control. Validity was re-run here in full, so the inherited state enters
  no number below either way.

  **A retracted claim, kept because it was published and because the mechanism is
  worth knowing.** An earlier version of this page reported the workspace copy as
  having `receptor_clash` decided on **107** of 296, and inferred from the
  difference that another session had re-run part of that pass. Both halves were
  wrong. The 107 was read from this run's own output file *while this run's
  validity pass was still writing it* — a partially-written intermediate, not a
  state any session left behind. The file now reads 296 decided, the December
  original reads 0 decided, and no reading of 107 survives anywhere. Two other
  sessions independently failed to reproduce it, which is what prompted the
  re-check. **A mid-run read of a file being written is not an observation about
  the tree, and an agent inferred from one is not an agent.**
* **The re-measurement path agrees with the production path.** Re-measuring the
  freshly-docked `repeat` arm — whose RMSDs the production path had just
  computed — must change nothing, and the count is reported in `repeat_arm.json`.
* **The two legs that never ran in December ran now.** The Vinardo rescore
  scored **36/36 complexes** (it scored zero in December) — but **290 of 296
  poses**, not all of them, and **295 of 301** on `seed7`. The arm files record
  `rescore_complexes_skipped: []`, which is true per complex and points no reader
  at the per-pose gap; the six unscored poses per arm are listed and accounted
  for under *Consensus rescoring* below. `receptor_clash` —
  the one validity check that needs a receptor, and the one that was silently
  disabled — went from **all 296 poses undecided** to **0 undecided**.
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
poses.

### The variance is in the seed, not in the repeat

The question a repeat cannot answer is whether a *differently generated*
ensemble behaves differently. `seed7` changes `random_seed` from 42 to 7 and
nothing else, and it is a genuinely different ensemble: **285 of 295 comparable
poses differ**, and of the 36 complexes **35 have a different top-1 RMSD, none
has the same one**, and the 36th (1Q8U) has no RMSD under either arm.

The shipped policy's own score moves a long way with it — **17/35 (48.6 %) to
12/35 (34.3 %), five complexes** — while two runs at a fixed seed differ by
none. So on this subset:

| Varied | Change in the shipped top-1 pass count |
|---|---|
| Nothing (`baseline` vs `repeat`, seed 42 both) | **0 of 35** |
| `random_seed` only (`baseline` vs `seed7`) | **5 of 35** |

That is a finding about **this subset and this harness** and is reported as
one. It is not a statement about the published 19-complex figure, which has not
been re-run across seeds here, and it is not a reason to revisit any release
floor. What it does mean for this page is that a lever's net had to be read on
more than one seed before it meant anything — and read that way, neither lever
ever raises the top-1 count.

## Results

### Success rate per policy

| Policy | `baseline` | `repeat` | `seed7` |
|---|---|---|---|
| `vina_top` (shipped) | 17/35 = **48.6 %** (31.4-66.0), median 2.81 A | 17/35 = **48.6 %** (31.4-66.0), median 2.81 A | 12/35 = **34.3 %** (19.1-52.2), median 3.59 A |
| `vinardo_top` | 15/35 = **42.9 %** (26.3-60.6), median 3.15 A | 15/35 = **42.9 %** (26.3-60.6), median 3.15 A | 10/35 = **28.6 %** (14.6-46.3), median 3.59 A |
| `consensus` | 17/35 = **48.6 %** (31.4-66.0), median 2.31 A | 17/35 = **48.6 %** (31.4-66.0), median 2.31 A | 10/35 = **28.6 %** (14.6-46.3), median 3.59 A |
| `valid_vina_top` | 17/35 = **48.6 %** (31.4-66.0), median 2.81 A | 17/35 = **48.6 %** (31.4-66.0), median 2.81 A | 12/35 = **34.3 %** (19.1-52.2), median 3.59 A |
| `valid_consensus` | 17/35 = **48.6 %** (31.4-66.0), median 2.31 A | 17/35 = **48.6 %** (31.4-66.0), median 2.31 A | 10/35 = **28.6 %** (14.6-46.3), median 3.59 A |
| `oracle` (not a policy) | 25/35 = **71.4 %** (53.7-85.4), median 1.28 A | 25/35 = **71.4 %** (53.7-85.4), median 1.28 A | 24/35 = **68.6 %** (50.7-83.1), median 1.17 A |

Interval: 95 % Clopper-Pearson, the house estimator. Wilson is stored beside it in `summary.json` for either to be quoted without a re-run.

### Paired delta against the shipped policy, in complexes

| Lever | `baseline` net | `repeat` net | `seed7` net |
|---|---|---|---|
| `vinardo_top` | **-2** (p = 0.625) | **-2** (p = 0.625) | **-2** (p = 0.688) |
| `consensus` | **+0** (p = 1.000) | **+0** (p = 1.000) | **-2** (p = 0.500) |
| `valid_vina_top` | **+0** (p = 1.000) | **+0** (p = 1.000) | **+0** (p = 1.000) |
| `valid_consensus` | **+0** (p = 1.000) | **+0** (p = 1.000) | **-2** (p = 0.500) |
| `oracle` (not a policy) | **+8** (p = 0.008) | **+8** (p = 0.008) | **+12** (p = 0.000) |

`p` is McNemar's exact two-sided test on the discordant pairs. It bounds sampling noise over the complex set; it says nothing about run-to-run or between-seed variation, which the arms themselves address.

Which complexes changed verdict:

* `vinardo_top`: `baseline` gained 1H23, lost 1GPK, 2XDL, 3FCQ; `repeat` gained 1H23, lost 1GPK, 2XDL, 3FCQ; `seed7` gained 1SLN, 2G70, lost 1HFS, 1HNN, 2XDL, 3FCQ.
* `consensus`: `baseline` gained 1H23, lost 2XDL; `repeat` gained 1H23, lost 2XDL; `seed7` gained nothing, lost 1HFS, 2XDL.
* `valid_vina_top`: `baseline` gained nothing, lost nothing; `repeat` gained nothing, lost nothing; `seed7` gained nothing, lost nothing.
* `valid_consensus`: `baseline` gained 1H23, lost 2XDL; `repeat` gained 1H23, lost 2XDL; `seed7` gained nothing, lost 1HFS, 2XDL.
* `oracle` (not a policy): `baseline` gained 10GS, 1H23, 1LOL, 1LOQ, 1Q8T, 1SLN, 2BRB, 2D1O, lost nothing; `repeat` gained 10GS, 1H23, 1LOL, 1LOQ, 1Q8T, 1SLN, 2BRB, 2D1O, lost nothing; `seed7` gained 10GS, 1F8D, 1GPK, 1H23, 1LOQ, 1Q8T, 1SLN, 2BRB, 2D1O, 2G70, 3EJR, 3UTU, lost nothing.

### Per complex


#### `baseline`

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


#### `seed7`

| PDB | Poses | vina_top RMSD (mode) | vinardo_top | consensus | valid_vina_top | valid_consensus | oracle (mode) | oracle gap | invalid poses |
|---|---|---|---|---|---|---|---|---|---|
| `10GS` | 9 | 7.53 (1) | 7.53 (1) | 7.53 (1) | 7.53 (1) | 7.53 (1) | 1.14 (2) | 6.40 | - |
| `1BCU` | 9 | 0.45 (1) | 0.45 (1) | 0.45 (1) | 0.45 (1) | 0.45 (1) | 0.45 (1) | 0.00 | - |
| `1E66` | 1 | 0.59 (1) | 0.59 (1) | 0.59 (1) | 0.59 (1) | 0.59 (1) | 0.59 (1) | 0.00 | - |
| `1F8B` | 9 | 4.78 (1) | 4.70 (2) | 4.78 (1) | 4.78 (1) | 4.78 (1) | 2.57 (9) | 2.21 | - |
| `1F8C` | 9 | 4.74 (1) | 4.74 (1) | 4.74 (1) | 4.74 (1) | 4.74 (1) | 2.69 (4) | 2.05 | - |
| `1F8D` | 9 | 4.78 (1) | 5.00 (6) | 4.78 (1) | 4.78 (1) | 4.78 (1) | 1.35 (7) | 3.43 | - |
| `1GPK` | 8 | 3.59 (1) | 3.59 (1) | 3.59 (1) | 3.59 (1) | 3.59 (1) | 0.33 (2) | 3.26 | 1,2,3,4,5,6,7,8 |
| `1H23` | 9 | 6.67 (1) | 6.67 (1) | 6.67 (1) | 6.67 (1) | 6.67 (1) | 1.64 (6) | 5.03 | - |
| `1HFS` | 9 | 1.12 (1) | 2.95 (3) | 2.95 (3) | 1.12 (1) | 2.95 (3) | 1.12 (1) | 0.00 | - |
| `1HNN` | 7 | 1.06 (1) | 2.13 (2) | 1.06 (1) | 1.06 (1) | 1.06 (1) | 1.06 (1) | 0.00 | - |
| `1LOL` | 9 | 2.81 (1) | 2.81 (1) | 2.81 (1) | 2.81 (1) | 2.81 (1) | 2.81 (1) | 0.00 | - |
| `1LOQ` | 9 | 2.11 (1) | 2.11 (1) | 2.11 (1) | 2.11 (1) | 2.11 (1) | 0.67 (8) | 1.44 | - |
| `1LOR` | 9 | 2.25 (1) | 6.28 (2) | 2.25 (1) | 2.25 (1) | 2.25 (1) | 2.25 (1) | 0.00 | - |
| `1NVQ` | 5 | 0.21 (1) | 0.21 (1) | 0.21 (1) | 0.21 (1) | 0.21 (1) | 0.21 (1) | 0.00 | - |
| `1O3F` | 9 | 1.37 (1) | 1.37 (1) | 1.37 (1) | 1.37 (1) | 1.37 (1) | 0.46 (2) | 0.91 | - |
| `1OS0` | 9 | 6.48 (1) | 6.48 (1) | 6.48 (1) | 6.48 (1) | 6.48 (1) | 6.42 (2) | 0.05 | - |
| `1OYT` | 9 | 1.65 (1) | 1.65 (1) | 1.65 (1) | 1.65 (1) | 1.65 (1) | 1.65 (1) | 0.00 | - |
| `1PS3` | 9 | 5.78 (1) | 6.35 (8) | 5.78 (1) | 5.78 (1) | 5.78 (1) | 5.11 (6) | 0.67 | - |
| `1Q8T` | 9 | 7.65 (1) | 7.65 (1) | 7.65 (1) | 7.65 (1) | 7.65 (1) | 1.20 (5) | 6.45 | - |
| `1Q8U` | 9 | (error) | (error) | (error) | (error) | (error) | (error) | n/a | 1,2,3,4,5,6,7,8,9 |
| `1SLN` | 9 | 6.87 (1) | 1.82 (6) | 8.42 (2) | 6.87 (1) | 8.42 (2) | 1.82 (6) | 5.04 | - |
| `1YC1` | 9 | 0.48 (1) | 0.48 (1) | 0.48 (1) | 0.48 (1) | 0.48 (1) | 0.48 (1) | 0.00 | - |
| `2BRB` | 9 | 5.62 (1) | 5.62 (1) | 5.62 (1) | 5.62 (1) | 5.62 (1) | 1.17 (2) | 4.46 | - |
| `2D1O` | 9 | 3.03 (1) | 3.03 (1) | 3.03 (1) | 3.03 (1) | 3.03 (1) | 1.46 (7) | 1.57 | - |
| `2G70` | 9 | 8.92 (1) | 1.14 (2) | 8.92 (1) | 8.92 (1) | 8.92 (1) | 1.14 (2) | 7.78 | 7,8 |
| `2GSS` | 9 | 3.22 (1) | 3.22 (1) | 3.22 (1) | 3.22 (1) | 3.22 (1) | 2.72 (8) | 0.50 | - |
| `2OBF` | 8 | 1.09 (1) | 1.09 (1) | 1.09 (1) | 1.09 (1) | 1.09 (1) | 1.09 (1) | 0.00 | 6 |
| `2XDL` | 9 | 0.95 (1) | 2.31 (3) | 5.19 (2) | 0.95 (1) | 5.19 (2) | 0.95 (1) | 0.00 | - |
| `2YKI` | 2 | 0.89 (1) | 0.89 (1) | 0.89 (1) | 0.89 (1) | 0.89 (1) | 0.89 (1) | 0.00 | - |
| `3AG9` | 9 | 8.95 (1) | 8.95 (1) | 8.95 (1) | 8.95 (1) | 8.95 (1) | 5.72 (8) | 3.22 | - |
| `3D4Z` | 9 | 4.67 (1) | 7.13 (2) | 7.13 (2) | 4.67 (1) | 7.13 (2) | 4.67 (1) | 0.00 | - |
| `3EJR` | 9 | 3.59 (1) | 3.59 (1) | 3.59 (1) | 3.59 (1) | 3.59 (1) | 0.62 (3) | 2.97 | - |
| `3FCQ` | 9 | 0.73 (1) | 6.04 (4) | 0.73 (1) | 0.73 (1) | 0.73 (1) | 0.73 (1) | 0.00 | - |
| `3JVS` | 9 | 3.87 (1) | 9.66 (8) | 10.81 (2) | 3.87 (1) | 10.81 (2) | 2.67 (3) | 1.20 | - |
| `3UTU` | 9 | 5.28 (1) | 4.37 (2) | 5.28 (1) | 5.28 (1) | 5.28 (1) | 0.78 (3) | 4.50 | - |
| `4TMN` | 9 | 9.20 (1) | 9.20 (1) | 9.20 (1) | 9.20 (1) | 9.20 (1) | 4.11 (6) | 5.09 | 4,5,7 |

## Each lever is shown to move something, so the null is a null

A negative result has a failure mode a positive one does not: **"the lever had no
effect" and "the harness never applied the lever" produce the same table.** Every
figure above would look exactly as it does if `consensus` had silently returned
`vina_top`'s pick. So each lever is shown here to change something it is supposed
to change, independently of whether it changed a verdict.

| Lever | Picks moved vs `vina_top` | Verdicts flipped | Net |
|---|---|---|---|
| `vinardo_top` | **13 of 35** complexes (`baseline`, `repeat` and `seed7` alike) | 4 (6 on `seed7`) | **−2** |
| `consensus` | **6 of 35** on `baseline`/`repeat`, **5** on `seed7` | 2 | **+0** / **−2** |
| `valid_consensus` | same 6 / 5 | 2 | **+0** / **−2** |
| `valid_vina_top` | **0** | 0 | **+0** |

So `vinardo_top` and `consensus` are live: the Vinardo scores exist, they re-rank,
and `consensus` is demonstrably a different policy whose net of zero is a real
cancellation — 1H23 gained against 2XDL lost — rather than a lever that never ran.

**`valid_vina_top` moving nothing needs the extra step**, because zero picks moved
is also what an unapplied filter looks like. The filter is reaching the scorer:
it decides on every pose, **rejects 19** of `baseline`'s, and the reason none of
those rejections reaches a top-1 pick is `select_pose`'s all-invalid fallback.
Scored **without** that fallback the figure moves to **16/34 = 47.1 %**, because
1GPK then yields no pose at all — a different number from the same filter data,
which is what shows the data is live. The filter's only contact with a top-ranked
pose is to reject 1GPK mode 1 at 0.352 Å, and the fallback hands it straight back.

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

**Some poses have no Vinardo score at all, and that is a real defect in the
lever as implemented.** Vina refuses them with *"The ligand is outside the grid
box"*, because the rescore re-uses the docking box and those poses sit partly
outside it: six poses across five complexes on `baseline` and `repeat` (1BCU
mode 7, 1HNN modes 6 and 7, 2G70 mode 6, 3EJR mode 6, 3JVS mode 7) and six
across five on `seed7` (1BCU modes 7 and 9, 1HNN mode 4, 1O3F mode 8, 2OBF mode
3, **3UTU mode 1**).

`select_pose` averages whichever ranks a pose has, so a pose with only a Vina
rank is ranked on that rank alone. On `baseline` and `repeat` no policy's pick
landed on such a pose. **On `seed7` one did**: 3UTU's mode 1 is exactly the pose
Vina ranks first, so `consensus` ranked it 1 on its only available rank and
picked it — which means that for 3UTU, `consensus` silently degenerated into
`vina_top`.

Scored both ways rather than argued: excluding unscored poses from the consensus
instead of ranking them on one rank changes **exactly one pick across all three
arms** (3UTU, mode 1 at 5.279 Å to mode 2 at 4.371 Å) and **flips no complex's
verdict**. So the defect did not produce the result and fixing it would not
change it — but it should be fixed, because on `seed7` 3UTU's good pose is mode
3 at 0.775 Å and a lever that quietly stops being a lever on the one complex
where it might have mattered is not one you can measure.

### Pose-validity filtering: it rejects the second-best pose in the subset

The filter decides on **every pose of every arm** — 296 on `baseline` and
`repeat`, 301 on `seed7`, which samples five more poses because the seed changes
the search — and rejects **19** of the `baseline` arm's (**19** on `repeat` and
**23** on `seed7`, which adds 2G70 modes 7–8, 2OBF mode 6 and 4TMN modes 4 and 7,
and loses 1HNN mode 7):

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

On `seed7` the filter rejects a different set — 1GPK modes 1–8 and 1Q8U modes
1–9 again, plus 2G70 modes 7 and 8, 2OBF mode 6 and 4TMN modes 4, 5 and 7 — and
again **not one of them is a pose any policy would have picked**. `valid_vina_top`
nets zero on all three arms and moves no complex on any of them.

`receptor_clash`, now that it runs, rejects **one pose in 296** on `baseline`.
The check whose absence invalidated the December measurement turns out to change
nothing.

Eighty poses across nine complexes (1BCU, 1O3F, 1Q8U, 1YC1, 2BRB, 2GSS, 2XDL,
3FCQ, 3JVS) have an **undecided** `stereochemistry` verdict. An undecided check
is not a pass; the policy treats "not checked" as not-invalid by design, which
is the right default and also means the filter is weaker than its name suggests.

## The headroom is real, larger than before, and out of these levers' reach

| | Withdrawn metric, same poses | `CalcRMS`, `baseline`/`repeat` | `CalcRMS`, `seed7` |
|---|---|---|---|
| Top-1 | 82.9 % (29/35) | **48.6 % (17/35)** | **34.3 % (12/35)** |
| Oracle ceiling | 94.3 % (33/35) | **71.4 % (25/35)** | **68.6 % (24/35)** |
| Gap | 4 complexes | **8 complexes** | **12 complexes** |

The first column is the identical 296 poses scored by the metric PR #281
withdrew, re-derived here from the committed December snapshot — so the first two
columns differ in the metric and nothing else, and the third differs in the seed
and nothing else.

The eight complexes whose `baseline` ensemble contains a sub-2 Å pose the shipped
policy does not pick are **10GS, 1H23, 1LOL, 1LOQ, 1Q8T, 1SLN, 2BRB and 2D1O**;
on `seed7` there are twelve, adding 1F8D, 1GPK, 2G70, 3EJR and 3UTU and dropping
1LOL. **Which complexes are selection misses is itself seed-dependent**, so the
list is an example of the gap and not a defect list to work through.

Section 4.2 named four misses (1H23, 2D1O, 3JVS, 1SLN) under the withdrawn
metric. Under `CalcRMS` three of those four are still selection misses on
`baseline` and **3JVS is not one any more** — its best pose is 2.75 Å, so no
selector could have rescued it. Of the three that remain, **consensus recovers
1H23 on `baseline` and `repeat`, recovers none of them on `seed7`, and never
touches 2D1O or 1SLN on any arm.** On 2D1O the good pose is mode 9 at 1.19 Å and
Vinardo scores it mid-pack; on 1SLN it is mode 7 at 1.59 Å and Vinardo prefers
mode 1 by 0.153 kcal/mol.

So the one piece of the stated goal that was reachable — *the professor gets the
good pose Vina already found ranked first* — is reached for one complex of four,
on two of three arms, by a lever that elsewhere costs as many complexes as it
saves.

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
| `seed7` | 1804 s | 24.4 s | 101.6 s | 2.0 s | 598 s | 501 s |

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
* **Three arms are not a variance study.** `repeat` establishes that the net is
  exact and repeatable on fixed poses; `seed7` establishes that one genuinely
  different ensemble makes both levers no better and consensus worse. Two seeds
  do not estimate the distribution of a lever's effect, and nothing here says
  what a third seed would do.
* **The between-seed spread is reported for this subset only.** Five complexes
  of 35 is a large number and it is measured here, on this tuning subset with
  this harness. The published 19-complex figure has *not* been re-run across
  seeds, so nothing on this page says what its spread is.
* **The `oracle` figure here is the same quantity the headroom recount
  re-derived, and the two agree to the digit.** PR #299's section 4.6, written
  independently and run as a separate 50-second pass over the same stored poses,
  reports top-1 **48.6 % (17/35)**, oracle **71.4 % (25/35)**, the same two
  Clopper-Pearson intervals, the same medians (2.81 and 1.28 Å) and the same
  best/worst (0.23 / 9.26 Å). That agreement is worth what it is worth: two
  implementations over **one** pose ensemble rule out an arithmetic or
  symmetry-perception error in either, and they are still one measurement read
  twice rather than two measurements of the world.
* **One framing differs between the two pages, and this one is the newer
  measurement.** PR #299's 4.6 repeats 4.3's reading that the pose ensemble
  alone moves the pass count by two complexes between runs of the same code on
  the same inputs. The `repeat` arm here contradicts that for this harness: two
  runs at a fixed seed move it by **zero**, and it is the seed that moves it, by
  five. Both pages rest on real measurements; the difference is that 4.3 and
  4.6 compare runs that were weeks and a harness apart, and this page compares
  runs that were not. Treat the number as attributed to whichever comparison
  produced it, never as a property of "the pipeline".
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
* `repeat_arm.json` — the 2026-12-30 repeat at seed 42, same columns. Its poses
  are byte-identical to `baseline_arm.json`'s; it is kept because the equality is
  the finding.
* `seed7_arm.json` — the 2026-12-30 arm at `random_seed` 7, same columns. A
  genuinely different ensemble: 285 of 295 comparable poses differ.
* `summary.json` — both arms scored per selection policy by the shipped
  `summarize_arm`, with Clopper-Pearson and Wilson intervals.
* `template_check.py` and `template_check.json` — the bond-order-template
  measurement below, as a script anybody can re-run and the output it produced.
  Every pose measured twice (with the template and with `ref_smiles=None`), the
  per-complex columns, the bond-order census before and after assignment, and
  all six controls. It was a scratchpad script until `accuracy-oversight` pointed
  out that this page's strongest claim was the one a reader could not check, and
  that scratchpads are cleared on reboot.

## Reproducing it

```bash
# the stored ensemble: no docking at all
python scripts/run_pose_levers.py remeasure --arm baseline
python scripts/run_pose_levers.py rescore   --arm baseline --engines vinardo
python scripts/run_pose_levers.py validity  --arm baseline

# the second arm: identical settings, identical seed
python scripts/run_pose_levers.py dock      --arm repeat --no-fail-fast
python scripts/run_pose_levers.py remeasure --arm repeat
python scripts/run_pose_levers.py rescore   --arm repeat --engines vinardo
python scripts/run_pose_levers.py validity  --arm repeat

# the third arm: a different search trajectory, nothing else changed
python scripts/run_pose_levers.py dock      --arm seed7 --no-fail-fast \
    --dock-overrides '{"random_seed": 7}'
python scripts/run_pose_levers.py remeasure --arm seed7
python scripts/run_pose_levers.py rescore   --arm seed7 --engines vinardo
python scripts/run_pose_levers.py validity  --arm seed7

python scripts/run_pose_levers.py report
```

Each leg runs in `docking-pro:1.0.4-dev` with the tree mounted at `/app`, under
the suite lock, with `docker ps` showing only this job's containers and
`docking-pro-api`.

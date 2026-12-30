# The 2026-12-28 lever poses, re-measured under `CalcRMS` - TUNING SUBSET, NOT A PUBLISHED FIGURE

Raw evidence for section 4.6 of
[`docs/decisions/POSE_ACCURACY_LEVERS.md`](../../decisions/POSE_ACCURACY_LEVERS.md).
Every aggregate in that section is recomputable from the files here; nothing in
it was transcribed by hand.

**Nothing in this directory is a product accuracy figure and none of it belongs
in `docs/VALIDATION.md`.** It is the 36-complex *tuning* subset of
`casf2013_pose_v1`, and **19 of those 36 are the complexes the published
docking-power figure is measured on**, so these numbers are not independent
evidence about that figure - they are the same complexes seen a second way. The
held-out 58 remain unmeasured.

## What was measured

The 2026-12-28 `baseline` arm docked the 36 and kept all 296 poses. Those pose
files were still on disk, so this run **re-measured them and docked nothing**.
Holding the pose ensemble fixed is what separates the metric change from the
pose change: section 4.3 measured the ensemble alone moving the pass count by
two complexes between runs of identical code, so a fresh arm would have varied
both at once.

Run 2026-12-30 14:23:15-14:24:06 UTC in `docking-pro:1.0.4-dev`, tree mounted at
`/app`, suite lock held throughout with only this probe's container and
`docking-pro-api` running. The container reported `rdkit 2025.09.6` and Python
3.11.18, both exactly what the arm's own `environment` block records. About 50
seconds.

Three columns per pose, plus a metric-independent centroid gap:

| | Metric | Bond orders |
|---|---|---|
| **B** | `AllChem.GetBestRMS` | perceived from coordinates - the withdrawn quantity, and the one the arm stored |
| **C** | `rdMolAlign.CalcRMS` | perceived from coordinates |
| **D** | `rdMolAlign.CalcRMS` | assigned from the native SMILES - what the product reports today |

## Headline

| | Top-1 | Oracle ceiling | Gap |
|---|---|---|---|
| B, withdrawn metric | 82.9 % (29/35) | 94.3 % (33/35) | 4 complexes |
| D, shipped metric | **48.6 % (17/35)** | **71.4 % (25/35)** | **8 complexes** |

95 % Clopper-Pearson on D: 31.4-66.0 % top-1, 53.7-85.4 % oracle. Medians 2.81
and 1.28 A. The selection headroom is twice as large in complexes and a smaller
share of the problem: misses went 6 -> 18 and search failures 2 -> 10, so
selection reaches 44 % of the misses where it reached 67 %.

## Controls, with the direction each was shown to go

* Recomputed **B reproduces the arm's stored RMSD on 287 of 287 poses that carry
  a value** (1Q8U's 9 are null in the arm and in the recomputation alike, so they
  are excluded rather than counted as agreements) to three
  decimals, which is what authenticates these as the published pose files. The
  same comparator flags 287 of 296 when run as B against C or D, so it can fail.
* Scoring column B reproduces 4.1 and 4.2 as printed - 82.9 %, 94.3 %, medians
  1.08 / 0.78, best/worst 0.07/5.57 and 0.07/5.00, selection misses exactly
  {1H23, 1SLN, 2D1O, 3JVS}, search failures exactly {1OS0, 3AG9}.
* **`B <= C` on all 287 poses that carry a value**, zero violations; forced for a fixed molecule
  pair, so a violation would be a harness bug. It does not police B against D.
* **C equals D on every one of the 287 poses that carry a value.** This does
  **not** establish that the bond-order template changes nothing:
  `calculate_docking_rmsd` falls back to `CalcRMS(docked_mol, native_mol)` - column
  C by construction - both on any exception from `AssignBondOrdersFromTemplate`
  and, with nothing logged at all, when `Chem.MolFromSmiles(ref_smiles)` returns
  `None`, so a dead template branch produces the same agreement. The branch does
  execute: the run's captured output carries 510 RDKit "More than one matching
  pattern found" messages, which come from inside `AssignBondOrdersFromTemplate`
  (a lower bound, not a call count: a direct match emits nothing, and 510 is out of
  at most 574 = 287 poses x native and docked). For those 510 the assignment did
  complete - the message is emitted past the match and the path from it to
  `return mol2` holds no `raise`, the only one being the sibling `else` for no
  match at all (host rdkit 2026.09.1; the container's 2025.09.6 was not read).
  Whether it completed for the poses that logged nothing is **not** established -
  no `docking_pro` logger output reached the capture, so the log cannot report a
  template failure either way. Each of the 510 is also an *ambiguous* assignment
  where RDKit picks one mapping arbitrarily; whether it can pick differently for
  the native and the docked molecule of a pose is an open question, not a finding. No figure
  moves either way, since column D calls what the product calls. The other 9 of
  the 296 are 1Q8U's, null in all three
  columns, and are counted rather than folded into the agreement.
* The interval is `pose_levers.clopper_pearson_interval` itself, not a second
  implementation; cross-checked on nine counts including 15/19, 29/35 and 33/35.
* **Not demonstrated, so not claimed:** nothing here tests receptor-preparation
  determinism, and two readings of one stored ensemble are one measurement read
  twice however the second reading is coded.

## Files

* `metric_separation_tuning36.json` - per pose, per complex: columns B, C, D, the
  centroid gap, the Vina affinity, and the RMSD the arm stored.
* `scored_tuning36.json` - the aggregates, the controls, and the per-complex rows
  with each best pose's mode and the selection-miss / search-failure verdict.
* `remeasure_metrics.py` - the probe that produced the first file, in the
  container, against a read-only snapshot of the pose files.
* `score_headroom.py` - scoring and controls; arithmetic only, no machine needed.
* `gen_table.py` - emits 4.6's markdown rows from the two JSON files, so the
  document's table is generated rather than typed.
* `check_page_figures.py` - asserts that every aggregate printed in 4.6 is the
  one in `scored_tuning36.json`. D's partition is compared as an exact set
  against the per-complex table's own class cells, because an earlier version
  tested each id anywhere in the section - which every id satisfies - and so
  passed a partition with two complexes swapped. It ends with a control that a
  deliberately
  wrong figure is **not** matched. Run it from the repository root after any edit
  to that section; a document and its JSON drift the moment either is touched by
  hand, and a drifted number reads exactly like a measured one.

## Reproduce

The pose files are not vendored here (59 MB, and they are reproducible from the
arm). Point the probe at a copy of the 2026-12-28 workspace:

```
docker run --rm -v "<tree>:/app" -v "<poses>:/poses:ro" -v "<out>:/probe" -w /app \
  docking-pro:1.0.4-dev sh -c 'SRC_DIR=/app/src LEVER_WS=/probe/_croot LEVER_POSES=/poses \
  python /probe/remeasure_metrics.py /poses/arms/baseline.json /probe/metric_separation_tuning36.json'
python docs/validation/2026-12-30-levers-metric/score_headroom.py \
  <poses>/arms/baseline.json metric_separation_tuning36.json scored_tuning36.json src
```

`<poses>` is a directory holding the arm's `validation/`, `proteins/` and
`arms/` as the 2026-12-28 run left them. The committed
`docs/validation/2026-12-28-levers-tuning/baseline_arm.json` differs from the
workspace copy only in the prep-tool backfill fields (`prep_tool_tally`,
`prep_tool_backfilled`, and the per-run `receptor_prep_tool` /
`receptor_pdbqt_backfilled`); no RMSD, affinity or validity field differs, so
either copy drives the probe to the same answer.

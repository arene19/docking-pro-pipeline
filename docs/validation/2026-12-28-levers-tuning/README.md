# Lever measurements, 2026-12-28 - TUNING SUBSET, NOT A PUBLISHED FIGURE

These are raw results from the `baseline` arm of the pose-accuracy lever study,
kept so that every number in `docs/decisions/POSE_ACCURACY_LEVERS.md` can be
checked without re-running an hour of docking.

**Nothing in this directory is a product accuracy figure and none of it belongs
in `docs/VALIDATION.md`.** It was measured on the 36-complex *tuning* subset of
`casf2013_pose_v1`, which deliberately contains all 19 complexes the published
78.9 % was measured on, because those complexes have already influenced the
code. The held-out 58 remain unmeasured. A number measured on the tuning subset
says how well the pipeline does on complexes it has been shaped around; quoting
it as an accuracy figure would be exactly the self-flattery the split exists to
prevent.

Two of the arm's columns are also *unmeasured rather than null*: the Vinardo
rescore scored zero poses and PoseBusters ran without a receptor, both because
of the receptor-path bug fixed in `6a3c7b4`. See section 4.1 of the decision
document before reading `consensus` or `valid_*` anywhere in these files.

* `baseline_arm.json` - every complex, every pose: Vina affinity, symmetry-aware
  RMSD, validity verdict, timings.
* `summary.json` - the same scored per selection policy, with Clopper-Pearson
  and Wilson intervals.

Reproduce with:

```
sh workspaces/arms.sh baseline
python scripts/run_pose_levers.py report --workspace workspaces/_pose_levers
```

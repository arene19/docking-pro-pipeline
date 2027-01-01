# Lever measurements, 2026-12-28 - TUNING SUBSET, NOT A PUBLISHED FIGURE

These are raw results from the `baseline` arm of the pose-accuracy lever study,
kept so that every number in `docs/decisions/POSE_ACCURACY_LEVERS.md` can be
checked without re-running an hour of docking.

**Nothing in this directory is a product accuracy figure and none of it belongs
in `docs/VALIDATION.md`.** It was measured on the 36-complex *tuning* subset of
`casf2013_pose_v1`, which deliberately contains all 19 complexes the published
docking-power figure was measured on, because those complexes have already
influenced the code. (That figure was 78.9 % when this was written; it was
re-measured as 52.6 % on 2026-12-30 — see below.) The held-out 58 remain unmeasured. A number measured on the tuning subset
says how well the pipeline does on complexes it has been shaped around; quoting
it as an accuracy figure would be exactly the self-flattery the split exists to
prevent.

**Every RMSD in this directory was measured with a superimposing metric.**
These files predate PR #281. `calculate_docking_rmsd` then used
`AllChem.GetBestRMS`, which superimposes the pose onto the crystal ligand before
measuring and so scores conformational similarity with position discarded; it is
now the symmetry-aware `rdMolAlign.CalcRMS`, which moves neither molecule. On
the published 19-complex set that change took the success rate from 89.5 % to
52.6 % on identical poses. **Nothing here has been re-measured**, so every RMSD
and every pass/fail verdict in these files understates how far a pose sits from
the crystal pose, and a lever credited with a gain here may have gained in shape
agreement rather than in placement. They are kept as the record of what the
harness computed on 2026-12-28, not restated.

Two of the arm's columns are also *unmeasured rather than null*: the Vinardo
rescore scored zero poses and PoseBusters ran without a receptor, both because
of the receptor-path bug fixed in `6a3c7b4`. See section 4.1 of the decision
document before reading `consensus` or `valid_*` anywhere in these files.

* `baseline_arm.json` - every complex, every pose: Vina affinity, symmetry-aware
  RMSD, validity verdict, timings.
* `summary.json` - the same scored per selection policy, with Clopper-Pearson
  and Wilson intervals.

The RMSD values inside `baseline_arm.json` and `summary.json` are not labelled in
the files themselves; they are the superseded superimposing (`GetBestRMS`) values
described above and must not be quoted.

Reproduce with:

```
sh workspaces/arms.sh baseline
python scripts/run_pose_levers.py report --workspace workspaces/_pose_levers
```

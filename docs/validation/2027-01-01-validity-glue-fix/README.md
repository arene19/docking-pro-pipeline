# The pose-validity reader and Meeko ring-closure glue

Fix: `pose_mol_from_pdbqt` (`src/docking_pro/pipeline/pose_validity.py`) leaves Meeko's `G0`-`G9`
DUMMY atoms out of the copy it hands the converter. `CG0`-`CG9` are real ligand carbons and stay.
Before, every type RDKit does not know became a carbon, so each `G0` (0.001-0.039 A from its
`CG0`) became a phantom carbon no SMILES has. Diagnosis: `../2026-12-31-heldout-rmsd-blank-cause/`.

**Those dated folders (this one's neighbours, and the arm JSON) were not edited. Their recorded
validity columns describe the reader BEFORE this fix.** `calculate_docking_rmsd`, the RMSD metric
(source hash `57aaeae3016f`), pose selection and the published 34/58 did not move.

## Result on the four glue complexes (`decoded-validity.txt`, every mode)

| | before | after |
|---|---|---|
| 2XYS (4 modes) | `pose_parsed` False | parsed, no failure |
| 3GNW (9) | `pose_parsed` False | parsed, no failure |
| 2IWX (9) | parsed, `bond_angles` fails | parsed, no failure |
| 3SU3 (9) | `pose_parsed` False | **still False: open ring, a second cause, a true failure** |

## Every pose without glue is unchanged

`glue_free_unchanged.py` hashes the whole `PoseValidity.as_dict()` of every model. Run on
`aaa6152` (origin/main) and on this branch, read-only on the sealed workspace copy:

```
python -I docs/validation/2027-01-01-validity-glue-fix/glue_free_unchanged.py --workspace <..>/_heldout58 --out rows.txt
```

`rows-before.txt` / `rows-after.txt`: 478 rows, both runs twice, byte-identical within each.
The 447 rows of the **53 glue-free complexes** are identical before and after (`awk '$3=="-"'` on
each, then `cmp`); the only rows that differ are the 22 of 2IWX, 2XYS and 3GNW; 3SU3's 9 are identical.
The 58 poses exist only in the sealed workspace, so the poses are not committed.

## Not checked

* Host run only: RDKit 2026.09.1, Python 3.12.10, PoseBusters **not installed**, so the built-in
  geometry checker and `compute_strain=False`. The 2IWX `bond_angles` failure was PoseBusters' in
  the benchmark; its disappearance is shown under the built-in checker, not reproduced in PoseBusters.
* `pr338-reproduce-after-fix.txt`: PR #338's `reproduce.py` now exits 1 on exactly three lines, each
  asserting the old reader (2XYS/3GNW "as-is pose_parsed equals the stored one", 2IWX "bond_angles
  failure"). They are the behaviour this fix changes; the folder was left as measured.
* `viz/pose_interactions.py` maps `G0`-`G3` to carbon (`G4`-`G9` are not in its table). Not changed.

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

## Confirmed under PoseBusters, the checker the benchmark used (2027-01-01, after the merge)

`rows-*.txt` and `decoded-validity.txt` above were measured with PoseBusters **absent**, so on the
built-in geometry checker. `confirm_2iwx_posebusters.py` settles the one claim that needed the real
checker, and `posebusters-2iwx-run-1.txt` is its output (two runs byte-identical, exit 0):

| 2IWX, all 9 modes | `bond_angles` | mode-1 strain |
|---|---|---|
| before the fix | fails on 9/9 | 1.865 x 10^7 kcal/mol |
| after the fix | fails on 0/9 | 28.66 kcal/mol |

`checker: "posebusters"` on every one of those verdicts, which is the control that stops this being
the fallback checker under PoseBusters' name. 1KEL (no glue) identical before and after; 3SU3 still
unreadable; 2XYS and 3GNW read on every mode. The 1.865 x 10^7 agrees with the 1.86 x 10^7 the arm
file recorded, which is the only evidence here that this PoseBusters run is comparable to the
benchmark's. The probe was shown able to go red: with the fix disabled in both arms it exits 1 on
the two claim checks.

**PoseBusters is deliberately NOT in this machine's shared host python** — installing it there
un-skips ~50 host tests and moves the documented host baseline under every other chat. Isolated venv:

```
python -m venv pb-venv && pb-venv/Scripts/python.exe -m pip install \
    posebusters biopython cryptography requests matplotlib seaborn pypdf fpdf2 pytest
pb-venv/Scripts/python.exe -I docs/validation/2027-01-01-validity-glue-fix/confirm_2iwx_posebusters.py
```

Measured there: PoseBusters 0.7.1, RDKit 2026.09.3, pandas 3.1.2, Python 3.12.10.

## Not checked

* **Not the benchmark's container** (RDKit 2025.09.6, Python 3.11): the PoseBusters confirmation ran
  on the host at RDKit 2026.09.3, a third RDKit, and PoseBusters' own version there is not known to
  match the one the arm used. The strain figures agreeing to the quoted precision is the check that
  stands in for it.
* In that venv `tests/test_pose_validity.py` runs instead of skipping: 50 tests, and
  `test_a_clean_affinity_figure_is_not_marked` is flaky on the host, failing 3 of 5 runs with this
  fix and 2 of 5 without it (n=5 each). Pre-existing, not chased here.
* `pr338-reproduce-after-fix.txt`: PR #338's `reproduce.py` now exits 1 on exactly three lines, each
  asserting the old reader (2XYS/3GNW "as-is pose_parsed equals the stored one", 2IWX "bond_angles
  failure"). They are the behaviour this fix changes; the folder was left as measured.
* `viz/pose_interactions.py` maps `G0`-`G3` to carbon (`G4`-`G9` are not in its table). Not changed.

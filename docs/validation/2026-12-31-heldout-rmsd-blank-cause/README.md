# Why four held-out complexes have no RMSD: one cause for three, two for the fourth

Diagnosis only, 2026-12-31, on `c80eb3e` (PR #336's merge; `HEAD` == `origin/main` when run). Nothing in `src/`
changed, the held-out benchmark was not re-run, and no existing dated folder was edited.

## The answer

| Complex | Docked | Cause of the blank RMSD | Anything else behind it? |
|---|---|---|---|
| **2IWX** (M1S, 24 heavy atoms) | 9 modes | Meeko ring-closure atoms in the pose file: 2 × `CG0` + 2 × `G0` | No. Handle the glue and the shipped metric returns a number on all 9 modes through its normal template path. |
| **2XYS** (SY9, 25) | 4 modes | same | No: same, 4 of 4 modes. |
| **3GNW** (XNC, 44) | 9 modes | same | No: same, 9 of 9 modes. |
| **3SU3** (SU3, 53) | 9 modes | same | **Yes, a second cause.** The prepared ligand is a closed ring (1.54 Å between the two `CG0` carbons); in all 9 docked poses it is open by 18.7–20.8 Å, so the macrocycle is not closed in the pose and the pose cannot be matched to the ligand's SMILES. The shipped metric then only returns a number through its fallback path. |
| **1IGJ** (DGX) | never docked | not this cause: `ligand_chemistry_source: ccd_mismatch`, `poses: []`, no pose file exists | separate case, untouched |

**Cause, precisely.** `calculate_docking_rmsd` converts the pose with `_pdbqt_line_to_pdb`, which writes the AutoDock
type into the element columns: `CG0` as `CG` (RDKit: `Element 'Cg' not found`) and `G0` as `G0` (RDKit: `Element 'G'
not found`). `Chem.MolFromPDBFile` returns `None` for the pose, and the silent `if native_mol is None or docked_mol is None: return None` fires. This closes the open item
in `docs/validation/2026-12-30-heldout-58/README.md` ("which of `native_mol` and `docked_mol` was `None`"): **on all
four it is `docked_mol`; the crystal ligand parses and has the expected heavy-atom count.**

**One correction and one clarification to what PR #336 states; neither changes its user-facing behaviour:**

1. *"One CG0 line turns a measurable pose into None"* is true on a clean pose, but **on these four, retyping `CG0`
   is not enough**: `G0` is fatal by itself too (RDKit's message moves from `Element 'Cg' not found` to
   `Element 'G' not found`). Only handling both gives a number (the 2×2 table in section 4 of the output).
2. *`CG0` is a real carbon, `G0` is a dummy.* After `CG0 → C` and dropping the `G0` lines the pose has exactly the
   ligand's heavy-atom count (24 / 25 / 44 / 53), which is what licenses calling `CG0` a carbon.

## The validity pass's `pose_parsed: False`: same cause, different reader; a second cause only for 3SU3

`validity.pose_parsed` comes from `pose_mol_from_pdbqt`, whose converter (`_pdbqt_model_to_pdb`) maps every atom
type RDKit would not know to **carbon**. That is right for `CG0` and wrong for `G0`: each `G0` becomes a phantom
carbon sitting 0.001–0.039 Å from a `CG0` carbon in the three closed poses (every mode; 1.54 Å in 3SU3). Host
re-reads equal the benchmark's stored `pose_parsed` on all 31 poses and its reason text on the 22 that have one, and
the minimal pair (drop only the two `G0` lines) separates the cases:

| | stored in the arm file | after dropping the `G0` lines | verdict |
|---|---|---|---|
| 2XYS | `pose_parsed: False`, `AtomValenceException … atom # 0 O, 3` | reads, 4/4 modes | **same cause**; the message "atoms do not match the SMILES" is misleading, they match once two dummies are removed |
| 3GNW | `pose_parsed: False`, `AtomValenceException … atom # 0 N, 4` | reads, 9/9 modes | same |
| 2IWX | `pose_parsed: True`, but `bond_angles` failed, mode-1 strain 1.86 × 10⁷ kcal/mol | built-in checker: `bond_angles` failure gone | same cause, surfacing as bad geometry instead of a parse failure |
| 3SU3 | `pose_parsed: False`, `ValueError: No matching found` | **still `No matching found`**, 9/9 modes | **second cause**: pose has 57 bonds, the ligand 58; the two closure carbons are not bonded. The message is accurate here. |

## Control and breadth

* **1KEL** (scored, 1.388 Å): no glue atom in any of 9 modes; both molecules parse; the "cleaned" edit is a byte
  no-op on it; all four edit variants return a number; host RMSD for all 9 modes equals the stored per-pose values.
* **All 58** (`scan-58-run-*.txt`, read-only on the sealed workspace): glue types occur in the pose file of exactly
  these four and **none of the 53** complexes with a stored RMSD; every stored RMSD is `None` in exactly these four
  (31 poses); no complex is partly blank; 1IGJ is the only complex without a pose file.
* The probe can go red: on a copy with 2IWX's glue stripped, `reproduce.py` exits 1 with 6 `[FAIL]` lines.

## What fixing it would cost, and could move

**Making them scorable means changing what the metric reads, so the published 34/58 would stop describing the shipped
pipeline, and that set cannot be re-measured: it was measured once, on 2026-12-30, and is sealed.**

Bounds from counts, not estimates (the script runs the shipped metric on the cleaned poses and reports only that it
returns a number; **it does not print the values, on purpose: reading them off a spent held-out set under a metric
that is not the shipped one is how the seal gets broken. Overrule that if you want them.**):

| | top-1 within 2 Å | exact Clopper-Pearson 95 % |
|---|---|---|
| published | 34/58 = 58.6 % | 44.9 – 71.4 |
| at most, 2IWX + 2XYS + 3GNW all < 2 Å | 37/58 = 63.8 % | 50.1 – 76.0 |
| at most, 3SU3 too | 38/58 = 65.5 % | 51.9 – 77.5 |

The upside is 5 to 7 points on a figure whose own interval is 26.5 points wide; the floor is unchanged. **3SU3 is a product
choice, not a metric bug:** after the glue fix the number it gets comes from an open-ring pose, via the fallback path
(template path failed on 9/9 modes). Whether such a pose may count as a hit is the owner's call.

## Not established

* **Why the ring opens in 3SU3.** Only that the prepared ligand is closed and all 9 poses are open. Whether the
  glue attraction is too weak for a 53-atom macrocycle, or a different seed would close it, was not tried (no re-dock).
* **Not run in the benchmark's container** (RDKit 2025.09.6, Python 3.11): the suite lock is held by another chat, so
  this ran on the host (RDKit 2026.09.1, Python 3.12.10). The agreement checks that stand in for it: the metric
  function's source hash equals the arm's (`57aaeae3016f`), the host result equals the stored per-pose RMSD on all
  31 + 9 poses, and the host reproduces the stored validity message text exactly.
* **PoseBusters is not installed on the host**, so the 2IWX geometry line uses the built-in checker (also
  `bond_angles`); the benchmark's PoseBusters strain figure is quoted from the arm file, not reproduced.
* `CG0 → C, drop G0` is *a* counterfactual that licenses the diagnosis, not a proposed fix or its spec.

## Reproduce

```
python -I docs/validation/2026-12-31-heldout-rmsd-blank-cause/reproduce.py
```

Needs only the repo (inputs are committed); exits 0, prints `[PASS]` lines only and ends `RESULT: PASS`. **Run twice:
`output-run-1.txt` and `output-run-2.txt` are byte-identical** (`cmp` silent). stderr carries RDKit's own
complaints and is not part of the comparison.

`scan_sealed_workspace.py --workspace <…/_heldout58>` needs the sealed workspace and is read-only on it; its output,
also run twice and identical, is `scan-58-run-1.txt` / `scan-58-run-2.txt`. `collect_inputs.py` is how `inputs/` was
made (`.gitattributes` here pins those bytes and the outputs against `core.autocrlf`): the five docked PDBQTs byte for byte (`MANIFEST.json` holds sealed and copy hashes; **these exist nowhere else
in the repo**) and each crystal ligand cut out of the raw PDB with the shipped `native_ligand_selector`, checked to
give the same shipped-metric result as the full PDB on every mode (0 mismatches).

**Addendum, 2027-01-01 (PR #359).** The validity reader no longer reads `G0` dummies as carbons, so with that fix in the tree this command exits 1 on exactly three checks, each of which asserts the old reader: 2XYS and 3GNW `host as-is pose_parsed equals the stored one on every mode`, and 2IWX `geometry failure (bond_angles) disappears when the two G0 phantoms are removed`. That run is recorded in `../2027-01-01-validity-glue-fix/pr338-reproduce-after-fix.txt`; nothing above was re-measured or edited.

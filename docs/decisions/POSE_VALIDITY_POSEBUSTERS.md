# Pose validity: PoseBusters, plus the three checks it cannot make

Date: 2026-12-26. Introduced with `src/docking_pro/pipeline/pose_validity.py`.

Before this, nothing in the app asked whether a pose it was about to show a
chemist was physically possible. AutoDock Vina will return a pose with internal
clashes, distorted geometry, a buckled aromatic ring, an inverted stereocentre
or a ligand half outside the search box, and give it a perfectly respectable
score; the 3D viewer, the publication figures, the ChimeraX session and the PDF
report all rendered it without comment. One such pose spotted by a customer in
a report discredits the whole run.

## 1. PoseBusters, not a hand-rolled geometry checker

[PoseBusters](https://github.com/maabuu/posebusters) (Buttenschoen, Morris &
Deane, *Chem. Sci.* 2024, 15, 3130) is the de-facto standard for this exact
question, and citing it is itself a credibility win — "checked with PoseBusters"
is a sentence a reviewer recognises, "checked with our own geometry code" is not.

### It installs cleanly, and that was checked before deciding

`pip install --dry-run posebusters` in `docking-pro:1.0.4`:

```
Collecting posebusters
  Downloading posebusters-0.6.5-py3-none-any.whl.metadata (3.9 kB)
Requirement already satisfied: rdkit>=2024.9 ... (2025.9.6)
Requirement already satisfied: pandas ... (3.0.2)
Requirement already satisfied: numpy ... (2.4.4)
Requirement already satisfied: pyyaml ... (6.0.5)
Would install posebusters-0.6.5
```

A pure-Python wheel, MIT-licensed, and every dependency it declares is already
pinned in `requirements-docker.txt`. It adds no new transitive package, no
compiled extension, and no licence question — none of the three things that
made GNINA a problem.

### The install is verified in the build, with no `|| true`

`docker/verify_posebusters.py` runs as its own `RUN` step. It imports
PoseBusters, embeds a real conformer, runs the real check set, asserts that
every column the app consumes is present and that a clean MMFF94s-relaxed
conformer passes all of them, and then runs `check_pose` end to end and asserts
it did not fall back. If any of that fails, the image does not build.

This is not belt-and-braces. `docs/VALIDATION.md` records that the GNINA binary
shipped unable to start, in a release, because its install step was allowed to
fail quietly — the app advertised a scoring engine that could not run. A
pose-validity checker that silently degraded to "nothing was checked" would be
the same failure with a worse consequence, because an unchecked pose and a
valid pose must never be mistakable for one another. An import check alone is
also not enough: a wheel can import and still be unable to run a check, which
is why the verification builds a molecule and busts it.

### What PoseBusters supplies

From its `mol` configuration: `bond_lengths`, `bond_angles`,
`internal_steric_clash`, `aromatic_ring_flatness`, `double_bond_flatness`,
`non-aromatic_ring_non-flatness`. Those are mapped onto the app's check names
in `_POSEBUSTERS_COLUMN_MAP`; its loading and sanitisation columns are folded
into a single `pose_parsed` check.

`internal_energy` is deliberately **excluded from the verdict**. It is
PoseBusters' strain-ratio heuristic, and this app reports strain separately and
captions it as a heuristic (see §4). A force-field number does not get to fail
a pose.

## 2. Three checks PoseBusters cannot make, implemented here

PoseBusters knows about a ligand and, in its `dock` configuration, about a
protein. It does not know about *this* app's receptor preparation, *this* run's
search box, or *this* ligand's input SMILES.

**Receptor clash, metal-aware.** PoseBusters' intermolecular-distance check is
not metal-aware, and the app can now keep catalytic metals in the receptor
(§3). A Zn–carboxylate coordination contact at 2.0 Å is chemistry, and it is
far inside 0.75 × (1.39 + 1.52) = 2.18 Å — so a naive clash check rejects every
*correct* metalloprotein pose. `receptor_clash_contacts` exempts
receptor-metal–to–ligand-donor pairs between `METAL_COORDINATION_MIN_ANGSTROM`
(1.7 Å) and `METAL_COORDINATION_MAX_ANGSTROM` (3.0 Å), and still calls anything
below 1.7 Å a clash, metal or not. `tests/test_pose_validity.py` asserts both
halves on the same pose: with metal awareness it passes, without it fails. A
test that only asserted the pass would not show that the exemption is what
saved it.

**Grid-box containment.** The search box is the app's own parameter; no
general-purpose checker knows it. Tolerance is 0.5 Å, which absorbs PDBQT
coordinate rounding (three decimals) and post-docking local optimisation;
Vina keeps atom centres inside the box, so anything further out is a real
signal.

**Stereochemistry preserved from input.** Compared against the SMILES the run
actually docked, which again only the app holds. The comparison is made on
**canonical SMILES**, not atom by atom: an atom-by-atom comparison needs a
pose-to-template atom mapping, and on any molecule with graph symmetry that
mapping is not unique, so picking the wrong automorphism would report an
inversion that is not there. Canonical SMILES are symmetry-safe by
construction, and they also catch double-bond (E/Z) inversions that an
atom-centred comparison misses entirely. Stereo elements the input leaves
*undefined* are cleared from the pose before comparing, so an open centre does
not flag a pose for a choice the input never made — the app reports undefined
centres separately through `Stereocenters` / `Stereo_Warning`.

### Bond orders, and why the input SMILES is required

A PDB file carries no bond orders. Without them an aromatic ring is six single
bonds and its flatness means nothing, so the pose is loaded by converting the
PDBQT model to PDB with the app's existing converter
(`analysis._pdbqt_model_to_pdb` — there is one converter in this codebase and
this is not a second one) and then assigning bond orders from the input SMILES
via RDKit's `AssignBondOrdersFromTemplate`. That makes the match itself a
check: a pose that does not correspond to the ligand we think we docked fails
`pose_parsed`.

It also means a ligand with **no** recorded SMILES cannot be checked at all.
That case records every check as "not run", not as failed. Marking correct
poses red because the run did not record a SMILES would teach users to ignore
the marker, which is the only way this feature can fail completely.

### A limit worth knowing about

RDKit perceives a PDB file's bonds by proximity. Two non-bonded carbons driven
closer than about 2.2 Å are perceived as *bonded*, and the pose then stops
matching its SMILES — so a grossly self-overlapping pose is reported as
unreadable (`pose_parsed`) rather than as a clash. Both outcomes mark the pose,
so nothing slips through, but the check named is not always the most
informative one. Real Vina output lives above that threshold anyway (its
repulsion term is steep), and the self-clash fixture is built in the 2.25–2.45 Å
window where a real bad pose sits.

## 3. Metal and cofactor awareness, and the prep option behind it

`docs/SCIENTIFIC_LIMITATIONS.md` states that receptor prep removes heterogens by
default. Two consequences followed, and both had to be addressed for the checks
to be right rather than merely present:

- A genuine metal-coordinating pose has contacts a naive clash check calls a
  violation — handled above.
- A metalloprotein docked without its metal is wrong before any pose is scored.
  The policy machinery for keeping ions and cofactors already existed
  (`prep_ions` / `prep_cofactors`), and the validation benchmark had been
  reaching it through `--keep-ions` since those flags existed, but a user had to
  know to assemble it from two dropdowns. It is now one named switch,
  `prep_keep_metals_and_cofactors`, resolved in
  `ReceptorPrepPolicy.from_config` and offered in the Setup UI as "Keep metals
  and cofactors".

It sits **below** the explicit per-category keys in precedence: somebody who set
`prep_ions: remove` alongside the switch meant it, and letting the shorthand
override the finer control would make that control a lie. Waters are not part of
it — a conserved bridging water and a catalytic metal are different decisions,
and a docking engine treats a retained water as a rigid obstacle.

**The default does not change.** Unset or false, prep is byte-for-byte what it
was: ions removed, cofactors removed. The redocking numbers published in
`docs/VALIDATION.md` were measured on that default, and
`tests/test_receptor_prep_keep_metals.py` exists mostly to keep it there.

## 4. Strain is reported, not enforced

`Pose_Strain_kcal_mol` is the MMFF94s (or UFF) energy of the docked conformer
minus the energy of the same conformer after local relaxation. High strain is
the quiet reason a beautifully-scored pose is nonsense, so it is worth
reporting — and it is a heuristic, so it is captioned as one on every surface
and is **not** part of the `Pose_Valid` verdict.

Two honest limits, both in the caption: the relaxed reference is the nearest
local minimum rather than the global one, so the number is a lower bound on true
strain; and it is not comparable between ligands of different size.

## 5. Mark, never hide

A pose that fails is marked wherever it is rendered — the hits table badge, the
ligand drawer, the 3D viewer banner, the figure axis labels and captions, the
ChimeraX script (as a 2D label over the scene and a red ligand, not merely a
comment, because a comment never reaches the rendered image), and the PDF's own
section naming each failing compound.

It is never dropped from the results and never reordered. A chemist may well
want to see *why* a pose failed, and silently removing a row would be a worse
failure than showing a bad one: the user would not know the row had ever
existed.

The third state matters as much as the other two. A pose with no verdict is
drawn as "not checked", in grey, saying so — never as a pass. "We checked and
it is fine" and "we did not check" must never look the same, which is the same
fail-closed stance `Heuristic_Binder_Band` takes for Vinardo rows and
`Efficiency_Basis` takes for GNINA rows.

## 6. One thing this found immediately

Building the "a real crystal pose must pass every check" fixture from 1GPK —
one of the 20 complexes in the shipped redocking benchmark set — the
stereochemistry check reported both of huperzine A's stereocentres inverted. It
is not a bug in the checker. The RCSB chemical-component record for HUP gives
`InChI=1S/C15H18N2O/.../t10-,15+/m0/s1`; the deposited 1GPK coordinates are
`.../m1/s1`. Open Babel perceives the same `/m1` from the same file. The 2001
deposit and the chemical-component dictionary disagree about which enantiomer
is in the crystal.

Nothing in the app is wrong today — the redocking benchmark discovers its
ligand from the structure at run time, which is the safe path. But anything
that took a ligand's SMILES from the component dictionary while taking its
coordinates from the deposit would be docking the wrong enantiomer, and
`test_crystal_pose_against_the_component_descriptor_flags_only_stereo` pins the
discrepancy down so it stays visible.

## 7. Flexible side-chain docking: the ligand is the ligand

Added 2026-12-29, after F11 in `docs/reviews/A5-FIRST-HOUR-2026-12-29.md`.

Flexible side-chain docking is **on by default on the Run page**, and Vina's
output for it carries the receptor side-chains it was allowed to move, in
`BEGIN_RES`/`END_RES` blocks after the ligand. This module had no handling for
them, so it read them as ligand atoms: the aspirin pose in the review loaded as
**27 atoms in 3 fragments** — the ligand, ASN A 217 and TYR A 276 — PoseBusters
correctly reported `all_atoms_connected=False`, and `pose_parsed` failed. Every
geometry check after it was skipped, and every surface printed *PHYSICALLY
IMPLAUSIBLE POSE* over a sound pose. That was the result of a first run with
the shipped defaults.

Two decisions, and why each went the way it did.

**The ligand is parsed without them.** `analysis._pdbqt_model_to_pdb` grew a
`drop_flexible_residues` flag rather than this module growing a second PDBQT
reader; `iter_pdbqt_model_atoms` beside it is now the one state machine that
knows the block layout. The default is unchanged, so the PLIP path still gets
every atom.

**The moved side-chains go to the receptor side of the clash check, replacing
their input rotamer** — rather than being discarded. Discarding them looks
tidier and is wrong in a way that would have shipped: fixing only the parse
newly *reaches* `receptor_clash`, which is handed the receptor file, in which
every side-chain stands in its input rotamer, the moved ones included. Flexible
docking exists because the ligand wants the space such a side-chain vacates, so
a ligand checked against the input rotamer is checked against a conformation the
protein is not in — and the verdict would have gone back to red under a
different check's name. The substitution matches on chain, residue number with
insertion code, residue name and atom name, so the backbone, which does not move
and which the `BEGIN_RES` block does not carry past CA, stays in the receptor.

With no receptor file there is no merge: two side-chains are not a receptor, and
`receptor_clash` stays unrun rather than answering "no clash" after looking at
fourteen atoms of it. Section 5's rule again — "we did not check" must not look
like "we checked".

`tests/test_pose_validity.py` runs this against the unmodified pose the review
committed, at `docs/reviews/a5-pose-validity-repro/`, not a reconstruction of
it. Reverting the one operative line turns six of those tests red.

# Covalent docking cannot run on AutoDock Vina at all

**2027-01-01 (runs 2026-12-31 21:1x–21:3x UTC). Tier-test row 2.09, third cause.**
Tree: `TREE-STAMP path=.../ecstatic-jennings-df4cdc head=1c175687b953 branch=claude/musing-torvalds-80f314
origin_main=1c175687b953 behind=0 ahead=0 dirty=0 fetched=2026-12-31T21:25:53Z`.
Container: `docking-pro:1.0.4-dev` (the running `docking-pro-api`), `vina==1.2.7`, `meeko==0.7.1`.

## The result

`src/docking_pro/pipeline/covalent_engine.py` hands Vina the Meeko conjugate as the only
flexible layer and never sets a ligand. **Vina 1.2.7 refuses every entry point that could
produce a number** when no ligand is initialized — not only the global search. There is no
calling convention that makes the pinned protocol work, and the engine that can run it
(AutoDock-GPU) is not in the image. Choosing what to do instead changes what number a lab
reads next to a non-covalent score, and nothing in this repo benchmarks any of the
candidates, so the protocol is the owner's call, not a fix.

## The row, reproduced

`run_covalent_vina_docking` from **origin/main**'s own file (loaded explicitly from a copy of
this tree; `sha256` of the module in use, CR-stripped, `4b0cd8a74a7701a3`, equal to
`git cat-file -p origin/main:src/docking_pro/pipeline/covalent_engine.py`), against a real
Meeko conjugate and a real receptor PDBQT built from `proteins/raw/6WV3.pdb`:

```
ROW {"ligand_name": "acrylamide_probe", "target_name": "VKORC1_Human",
     "best_affinity": Infinity, "all_affinities": [], "success": false,
     "scoring_engine": "vina_covalent", "runtime_seconds": 1.67,
     "error": "\n\nVina runtime error: Cannot do the global search. Ligand(s) was(ere) not initialized.\n"}
```

`verify_covalent_tether(conjugate, "A:277")` returns `(True, "")` on the same file, and
`(False, "... tether residue A:277 does not match the requested covalent_residue 'A:123'.")`
for a wrong token — the tether check agrees with the conjugate; the search is what fails.

## What Meeko actually writes (it is a correct tether)

`mk_prepare_ligand.py -i conj.sdf --receptor 6WV3.pdb --rec_residue A:CYS:277
--tether_smarts SCC --tether_smarts_indices 3 2 -o conj.pdbqt` exits 0 and writes 40 lines,
18 atoms, 7 `BRANCH` torsions:

```
BEGIN_RES CYS A 277
REMARK SMILES N[CH]CSCCC(=O)Nc1ccccc1
ROOT
ATOM      1  CA  UNL     1      -7.788  31.177  57.988  1.00  0.00     0.111 C
ENDROOT
BRANCH   1   2
ATOM      2  CB  UNL     1      -8.884  31.434  56.960  1.00  0.00     0.079 C
...
END_RES CYS A 277
```

The `ROOT` is the residue's **own Cα**, and the conjugate's Cα/Cβ sit **0.001 Å** from
6WV3's own Cα/Cβ for A:277. So the conjugate is genuinely anchored: a flexible-residue
search over its seven torsions would be a real tethered covalent search. The file carries
no backbone N/C/O and no separate SG (the sulfur is the `S` atom now bonded to the ligand),
which is what Meeko's tutorial describes.

## Why no Vina call can run it

Strings in the shipped extension
(`/opt/venv/lib/python3.11/site-packages/vina/_vina_wrapper.cpython-311-x86_64-linux-gnu.so`,
`grep -a`), and then the behaviour, measured:

| call | result with `flex=conjugate` and no ligand |
|---|---|
| `set_receptor(rigid, flex)` | OK |
| `compute_vina_maps(..., force_even_voxels=True)` | OK |
| `dock()` | `RuntimeError: Cannot do the global search. Ligand(s) was(ere) not initialized.` |
| `optimize()` | `RuntimeError: Cannot do the optimization. Ligand(s) was(ere) not initialized.` |
| `score()` | `RuntimeError: Cannot score the pose. Ligand(s) was(ere) not initialized.` |
| `randomize()` | `RuntimeError: Cannot do ligand randomization. Ligand(s) was(ere) not initialized.` |
| `energies()` | `[]`, with `WARNING: Could not find any pose energies.` |

`energies()` returning `[]` is why the row reads `success=false, best_affinity=inf`:
`result.success = bool(affinities)`.

Loading the conjugate as a **ligand** instead:

```
set_ligand_from_file(conjugate)
  -> TypeError: PDBQT parsing error: Unknown or inappropriate tag found in flex residue or ligand.
     > BEGIN_RES CYS A 277
```

**Control, same Vina, same receptor, a plain ligand PDBQT:** `set_receptor` OK,
`set_ligand_from_file` OK, `compute_vina_maps` OK, `dock(exhaustiveness=1, n_poses=1)` OK,
`energies()` `[[-4.257 -4.755 -0.169 0.498 -0.169]]`. Vina docks in this container, so the
refusals above are about the protocol, not the setup.

## What the documentation says

Meeko's tethered-docking tutorial runs the conjugate on **AutoDock-GPU with an empty ligand
file**, not on Vina:

```
touch empty
./adgpu --lfile empty --flexres HIE_AMP.pdbqt \
--ffile 3kgd_receptorH_rigid.maps.fld \
--resnam HIE_AMP
```

and says "we will be passing ``HIE_AMP.pdbqt`` as a flexible residue file instead of a ligand
file to AD-GPU", "In this docking calculation, the ligand will be ``empty`` which is indeed an
empty file", and that the method "needs an empty ligand file, which is allowed in
AutoDock-GPU that requires grid map computation with AutoGrid4 before the docking
calculation". Neither the tutorial nor Meeko's CLI options page mentions Vina.
(`rwxmeeko.readthedocs.io/en/latest/tutorial3.html`, `apidocmeeko.readthedocs.io/.../tutorial3.rst`.)

AutoDock Vina's own documentation has **no covalent-docking page** — its tutorial list is
`docking_requirements, docking_basic, docking_flexible, docking_multiple_ligands,
docking_in_batch, docking_zinc, docking_hydrated, docking_macrocycle, docking_python` — and
both commands in its flexible-side-chain tutorial pass `--ligand` alongside `--flex`.

**Engines in the shipped image** (`command -v` inside the container; `nope-control` absent and
`python` present as controls): `vina` at `/usr/bin/vina`; `autodock_gpu`, `autodock-gpu`,
`adgpu`, `autodock4` **all absent**. `/opt/adfrsuite/bin/` carries `autogrid4` (and `adfr`,
`agfr`, `autosite`, `prepare_receptor`) — the map generator the protocol needs, but no engine
that accepts an empty ligand.

## Two further defects in the same path, found on the way

1. **The rigid receptor still holds the residue's own side chain.** The covalent branch in
   `orchestrator.py` passes the plain prepared receptor, never a carved one. Measured on the
   receptor PDBQT: residue A:277 is present as `['N', 'HN', 'CA', 'C', 'O', 'CB', 'SG']`,
   and `CA`, `CB` and `SG` are also in the conjugate (control: residue A:9999 in the same
   file is `[]`). Those three atoms would be counted twice in any run that did start. A
   tethered protocol needs `mk_prepare_receptor.py -f <chain>:<resnum>`, which
   `prepare_flexible_receptor` in `docking_engine.py` already knows how to drive.
2. **`tether_smarts = "SCC"` matches the conjugate twice.** For
   `acrylamide_probe` (`C=CC(=O)Nc1ccccc1`) the matches are `((3, 2, 1), (3, 4, 5))`: the
   first is SG–Cβ–Cα, the second runs into the ligand. Meeko's docs ask for a pattern
   specific enough to match once; whichever match Meeko takes is not pinned by anything here.

## The free-ligand route, measured, and why it is not a quiet fix

Stripping `BEGIN_RES`/`END_RES` leaves `PDBQT parsing error: Missing TORSDOF keyword.`
Appending `TORSDOF 7` as well makes the conjugate load as an ordinary ligand, and then:

| step | number |
|---|---|
| `score()` on the tethered geometry as handed in | **+176.7** kcal/mol (it clashes with the uncarved side chain) |
| `optimize(max_steps=0)`, then the Cα/Cβ distance to the receptor's own Cα/Cβ | **13.34 Å / 13.44 Å** |
| `dock(exhaustiveness=8, n_poses=5)` best affinity | **-4.214** kcal/mol |
| the same pose's Cα/Cβ distance to the receptor's own Cα/Cβ | **9.52 Å / 10.30 Å** |

So this route does produce a believable-looking affinity attached to a pose with no covalent
bond at all. Vina has no positional restraint, so keeping the tether would need a distance
filter with a cut-off nobody here has measured.

## The choice, and what each option would make the number mean

| | protocol | runs today? | what the score is |
|---|---|---|---|
| **A** | Ship AutoDock-GPU or AutoDock4 for covalent runs: the documented tethered protocol, `autogrid4` maps + conjugate as `--flexres` + empty ligand | no — needs a new binary, GPF/map generation and `.dlg` parsing; AD-GPU wants a GPU, and whether AutoDock4 proper accepts an empty ligand file is **not verified** | an AutoDock4 free energy, not a Vina affinity: not comparable to the non-covalent column without a conversion nobody here has validated |
| **B** | Redefine the feature as a flexible reactive side chain: carved rigid receptor + the side chain as `--flex` + the **plain** ligand. Vina's own documented flexres run | yes, with the carving from defect 1 | an ordinary Vina affinity, directly comparable — but **no bond is formed**, so the Pro feature, `ui/app.py`, `helpTips.ts` and `docs/TIER_COMPARISON.md` would have to stop calling it covalent, and `verify_covalent_tether` would no longer apply |
| **C** | Conjugate as a free ligand plus a tether-distance filter | mechanically yes (table above) | a Vina affinity for a conjugate that drifts ~10 Å off its anchor unless a cut-off nobody has benchmarked rejects it. **Not recommended** |
| **D** | Refuse covalent runs up front with the reason, until A or B is chosen — **chosen, owner 2027-01-01** | yes, small | no number at all, instead of today's `success=false, best_affinity=inf` row labelled `docking_mode="covalent"` |

A dummy ligand parked far away would satisfy Vina's guard and let the flexres torsions sample,
but its own contribution lands in the same total `energies()` reports, so the number could not
be attributed. Rejected, not measured.

## The decision: D, refuse (owner, 2027-01-01)

Asked to choose between **B** (flexible reactive side chain) and **D** (refuse), the owner
chose **D**. The reasoning put to them, and the reason it is the right one for a lab:

Under **B** nothing holds the warhead carbon near the reactive sulfur. The lab gets a pose and
an ordinary-looking Vina affinity, and would have to check by hand, on every run, whether the
warhead reached the residue at all — a check this product does not perform and does not
display. The realistic outcome is a figure captioned as a covalent pose with no bond in it,
and the lab carries that, not us. **D** costs a lab nothing it cannot get elsewhere: it reads
why, and keeps trusting every other number the product reports. No Pro installs are in the
field (owner, 2026-12-29), so nothing has to be migrated or retracted.

**B** is not bad science — it is mis-sold science. The honest version of it is a separate mode,
named for what it does, reporting a warhead-to-reactive-atom distance per pose so a lab can see
whether the pose is even compatible with the covalent step. That is a new feature, which the
goal section of `CLAUDE.md` parks until the Academic first hour has passed twice, and it still
needs the carving from defect 1.

## What this change does and does not do

It removes `test_run_covalent_vina_docking_uses_flexres_only`, which asserted
`set_ligand_from_file.assert_not_called()` against a `MagicMock` and so pinned a protocol no
engine in this product can run, and puts a real-Vina test in its place.

It then implements D. `covalent_unavailable_reason()` in `covalent_engine.py` is the one place
that decides, and both the dry run and the orchestrator call it by symbol, so neither can keep
its own copy of the rule — a second spelling of a covalent rule is how the dry run and the run
came to disagree about the warhead in row 2.09. The refusal sits **ahead of**
`tier_manager.require_pro("Covalent docking")`, which it replaces, so an Academic lab is not
told to buy Pro for a mode that would refuse the moment they had it. Both UIs say the same
sentence, character for character, checked by a test. The two tier tables stop promising the
feature and say "not in this build" rather than dropping the row, so the capability stays
documented and can come back.

The real-Vina test `test_real_vina_covalent_run_returns_a_pose` stays `xfail(strict=True)`:
it is the record of what is missing, and it will pass the day a protocol lands.

The GNINA and Vinardo covalent refusals in the orchestrator are now unreachable behind this
one. They are kept, annotated, because they are the right refusals for when it lifts; the dry
run still reports both, since it collects every error rather than raising on the first.

**Not run / not verified:** the station → dry run → job walk through the API (queued behind
two older suite-lock tickets at the time of writing), so the lab-visible symptom here is the
engine's refusal and the result row, not a screenshot of the Run tab; whether AutoDock4
proper accepts an empty ligand file with `--flexres`; whether a carved receptor plus
AutoDock-GPU reproduces Meeko's tutorial on this target; and any score comparability claim
for options A, B or C.

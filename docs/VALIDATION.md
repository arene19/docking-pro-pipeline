# Validation

What Arene Docking has actually been measured to do, with the commands to
reproduce it. This page reports real numbers, including the bad ones. For how
to act on a result, see [VALIDATION_CHECKLIST.md](VALIDATION_CHECKLIST.md);
for what docking fundamentally cannot tell you, see
[SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md).

> Scope. This page covers **docking power** — can the app put a ligand in the
> right place? It does **not** yet report **screening power** (enrichment of
> actives over decoys). See [Not yet measured](#not-yet-measured).

## Reproducing these numbers

One command, from the repository root, with the app running:

```bash
./scripts/run-validation-benchmark.sh
```

That runs the full set inside the `docking-pro-api` container (Vina, plus
GNINA when the container is the GPU edition), which is where every engine and prep tool is installed together.
It clears the benchmark workspace first (`--fresh`): published numbers must
come from a clean workspace, never from leftover state. Useful variants:

```bash
./scripts/run-validation-benchmark.sh --engines vina     # Vina only
./scripts/run-validation-benchmark.sh --limit 2          # quick smoke test
./scripts/run-validation-benchmark.sh --keep-ions        # metalloprotein-friendly prep
./scripts/run-validation-benchmark.sh --host             # host venv (no GNINA there)
```

Results are written to
`workspaces/_validation_benchmark/benchmark/<set>/` as `results.json`
(complete record, including the environment and every setting),
`results.csv` (one row per attempt) and `summary.md`.

The benchmark drives `validate_target_redocking()` — the same code path as the
Setup tab's "Validate this target" button — which in turn calls the production
receptor prep, grid-box derivation and docking engine. It is deliberately not
a separate simplified pipeline, so what is measured here is what users run.

## The benchmark set

`casf2013_core_subset20`: 20 complexes drawn from the PDBbind v2013 core set,
the set used for the CASF-2013 docking-power assessment. Structures are
fetched from RCSB at run time, so no registered PDBbind download is needed and
anyone can reproduce this.

The complexes, in full:

```
10GS  1A30  1BCU  1E66  1F8D  1GPK  1H23  1HFS  1HNN  1LOL
1NVQ  1O3F  1OYT  1PS3  1Q8T  1SLN  1YC1  2BRB  2GSS  4TMN
```

Set definition and provenance:
[`src/docking_pro/validation/benchmark_sets/casf2013_core_subset20.json`](../src/docking_pro/validation/benchmark_sets/casf2013_core_subset20.json).
The PDB ids were taken from the public mirror of the v2013 core set listed in
that file's `source_url`, not from memory; one complex was kept per
near-duplicate cluster (e.g. 1F8B/1F8C/1F8D) so 20 complexes span 20 different
systems.

**The co-crystal ligand is not hard-coded.** For each structure the harness
picks the largest non-solvent, non-buffer HETATM residue with at least 12 heavy
atoms, and records which residue it chose. Every results table names the ligand
that was actually redocked.

### Why not CASF-2016

CASF-2016 (285 complexes) is the current standard, but its composition is
distributed through the registered PDBbind/CASF download, which cannot be
fetched unattended. The harness takes any set file, so once you have that list:

```bash
./scripts/run-validation-benchmark.sh --set /path/to/casf2016_core.json
```

with a file of the form `{"name": "...", "complexes": ["1abc", ...]}`. **We have
not run CASF-2016.** Do not cite a CASF-2016 number for this app.

## Protocol

| | |
|---|---|
| Task | Self-docking (redocking) of the co-crystal ligand into its own receptor |
| Ligand input | Regenerated in 3D from SMILES (ETKDGv3 + MMFF94s) — **not** the crystal coordinates |
| Ligand chemistry | Chemical Component Dictionary template where available, else the library SMILES; PDB bond-guessing is refused |
| Receptor prep | App defaults: waters, ions and other heteroatoms removed; missing loops and side chains rebuilt by PDBFixer; protonated at pH 7.4 |
| Box | From the co-crystal ligand, 6.0 Å padding |
| Engines | AutoDock Vina 1.2.x and GNINA 1.3.2, exhaustiveness 16, 9 modes, 20 conformers, seed 42 |
| Success | **Top-ranked pose RMSD < 2.0 Å** to the crystal pose (the CASF docking-power criterion), symmetry-corrected |

RMSD is symmetry-aware, so a flipped-but-equivalent ring does not count as a
failure.

<!-- RESULTS:BEGIN -->

## Results — 2026-12-06

Command: `./scripts/run-validation-benchmark.sh --engines vina`, in a clean
workspace. The complete records behind every number on this page — settings,
environment, and one row per attempt — are committed alongside it in
[`docs/validation/2026-12-06/`](validation/2026-12-06):
`default_results.json`, `default_repeat_results.json` (the reproducibility
re-run) and `keep_ions_results.json`, each with a `.csv` and a `summary.md`.
A fresh run of the script writes the same files to
`workspaces/_validation_benchmark/benchmark/<set>/`.
Environment: Vina 1.2.7, Meeko 0.7.1, RDKit 2025.09.6, Open Babel 3.2.1,
Python 3.11.16, Linux x86_64 (WSL2), CPU only. Wall clock 11 minutes for
20 complexes, one engine.

| Engine | Evaluated | Pass (< 2 Å) | **Success rate** | Median RMSD | Mean RMSD | Best | Worst | Errors | Excluded |
|---|---|---|---|---|---|---|---|---|---|
| AutoDock Vina | 19/20 | 15 | **78.9 %** | 1.07 Å | 1.22 Å | 0.07 Å | 3.48 Å | 0 | 1 |
| GNINA | 0/20 | 0 | **not measurable** | — | — | — | — | 19 | 1 |

### These numbers reproduce exactly

The set was run twice, from scratch, in two separate workspaces with the same
command. **Every one of the 19 RMSDs matched to three decimals.** That is the
bar a published number has to clear, and it took a fix to reach — see
[Reproducibility](#reproducibility-and-what-had-to-be-fixed-to-get-it) below.

### GNINA could not be benchmarked at all

**Every GNINA run failed**, on all 19 complexes, before docking started:

```
/usr/local/bin/gnina: error while loading shared libraries:
libcudnn.so.9: cannot open shared object file: No such file or directory
```

The CPU image installs the upstream GNINA release binary, which is linked
against the CUDA runtime (`libcudnn`, `libcudart`, `libcublas`, `libcufft`,
`libcusolver`, `libcusparse`, `libnvToolsExt`). None of those are present in
the CPU image, so GNINA is **non-functional in any CPU-only deployment** —
it is not slow or degraded, it cannot start. Only the GPU image
(`Dockerfile.gpu`, built on `nvidia/cuda:12.8.1-cudnn-runtime`) can run it.
The installer's post-install check is `|| true`, so the broken binary passes
the image build silently.

**There is therefore no GNINA accuracy number for this app.** Anything
claiming otherwise is unmeasured. This also means a CPU-deployed lab that
selects GNINA as the scoring engine gets a failed run, not a Vina fallback.

**Resolution (2026-12-06):** GNINA cannot run on CPU without NVIDIA's CUDA and
cuDNN libraries, and NVIDIA licenses those only for systems with NVIDIA GPUs
(`docs/decisions/GNINA_CPU_AND_ADFR.md`). GNINA is therefore a GPU-edition
feature: the CPU image no longer ships the binary, the app hides GNINA and
defaults to Vina on the CPU edition, and a run that asks for GNINA there is
rejected at validation with a clear message. A GNINA accuracy number needs a
benchmark run on the GPU edition.

### Per-complex Vina results

Default preparation, and the same set re-run with `--keep-ions`:

| PDB | Ligand | RMSD (Å) | Outcome | `--keep-ions` RMSD |
|---|---|---|---|---|
| 10GS | VWW | 2.93 | ❌ miss (marginal in the UI) | 2.93 |
| 1A30 | — | — | — excluded, no HETATM ligand | — |
| 1BCU | PRL | 0.07 | ✅ pass | 0.07 |
| 1E66 | HUX | 0.23 | ✅ pass | 0.23 |
| 1F8D | 9AM | 1.01 | ✅ pass | 1.02 |
| 1GPK | HUP | 0.19 | ✅ pass | 0.19 |
| 1H23 | E12 | 2.57 | ❌ miss (marginal in the UI) | 2.57 |
| 1HFS | L04 | 0.88 | ✅ pass | 0.63 |
| 1HNN | SAH | 1.13 | ✅ pass | 1.13 |
| 1LOL | XMP | 1.17 | ✅ pass | 1.17 |
| 1NVQ | UCN | 0.13 | ✅ pass | 0.13 |
| 1O3F | 696 | 0.64 | ✅ pass | 0.64 |
| 1OYT | FSN | 1.20 | ✅ pass | 1.20 |
| 1PS3 | KIF | 1.07 | ✅ pass | 1.07 |
| 1Q8T | Y27 | 1.06 | ✅ pass | 1.06 |
| 1SLN | 8MI | 2.13 | ❌ miss (marginal in the UI) | 2.12 |
| 1YC1 | 4BC | 0.37 | ✅ pass | 0.37 |
| 2BRB | PFQ | 1.18 | ✅ pass | 1.18 |
| 2GSS | EAA | 1.84 | ✅ pass | 1.84 |
| 4TMN | 0PK | 3.48 | ❌ fail | 3.31 |

"Marginal" is the app's own UI label for 2–3 Å. **This page counts marginal as
a miss**: the criterion is < 2.0 Å and nothing else.

**1A30 was excluded, not failed.** Its inhibitor is a tripeptide deposited as
a polymer chain (chain C, ATOM records), not as a HETATM residue, so the
harness's ligand discovery — largest non-solvent HETATM with ≥ 12 heavy atoms
— finds nothing to redock. Peptide ligands deposited as chains are a known
blind spot of that heuristic.

### Keeping ions does not rescue the metalloproteins

`--keep-ions` gives **the same 78.9 %** (15/19). It changed only the four
receptors that actually contain metal (1F8D, 1HFS, 1SLN, 4TMN), and of the
two that missed, neither crossed the line:

- 4TMN (1 Zn + 4 Ca): 3.48 Å → 3.31 Å, still a fail
- 1SLN (2 Zn + 3 Ca): 2.13 Å → 2.12 Å, still a miss

So the default "remove ions" policy is **not** the explanation for these two
failures, and an earlier draft of this page that implied it was has been
corrected. Keeping the catalytic zinc is still the right choice for a
metalloprotein target on scientific grounds — a receptor without its
catalytic metal is not the structure the crystal supports, and the app raises
a run warning naming every ion it removed — but on this set it buys no
measured accuracy.

### Reproducibility, and what had to be fixed to get it

The first numbers measured for this page did not reproduce: 10GS came out at
1.47 Å, then 2.06 Å, then 2.93 Å at identical settings and the same seed.
Tracing it found receptor preparation, not docking, was the source. Two
identical runs of 1H23 produced receptors differing in **901 hydrogen
positions, up to 2.18 Å apart, with zero heavy-atom differences** — and a
redocked pose that moved from 2.57 Å to 3.14 Å.

Three causes, all now fixed in `pipeline/protein_prep.py`:

1. `openmm.app.Modeller.addHydrogens` (used by PDBFixer's
   `addMissingHydrogens`) places every new hydrogen at a **random** position
   from the stdlib `random` module and then runs only a short local
   minimisation, so the result depended on process-wide RNG state. The prep
   block now pins that RNG (`PREP_RANDOM_SEED`) and restores it afterwards.
2. `PDBFixer.addMissingAtoms` minimises rebuilt atoms with a Langevin
   integrator whose seed defaulted to a nondeterministic value. It is now
   given an explicit seed.
3. Both minimisations run on OpenMM's CPU platform, which sums forces in
   thread-dependent order. Even with both seeds pinned, two calls in the same
   process still disagreed; the platform is now pinned to one thread for the
   duration of prep only. (`OPENMM_CPU_THREADS` is no use here — the plugin
   reads it when it loads, not when a context is created.)

A fourth, separate reproducibility hazard: the container ships **two Open
Babel builds** (3.1.1 in `/usr/bin`, 3.2.1 in `/opt/venv/bin`), and
`subprocess` resolves a bare `obabel` against the *launching shell's* PATH.
The same code therefore used a different Open Babel depending on how the
process was started — which matters, because Open Babel does the receptor
typing for the 5 receptors below. Prep now resolves `obabel` to an absolute
path, and the run manifest's recorded version is resolved the same way, so it
cannot report a build other than the one that did the work.

`./scripts/run-validation-benchmark.sh` also passes `--fresh` by default, so
a published number always comes from a cleared workspace.

### Where it does worse

- **Four of nineteen complexes did not recover the crystal pose**: 4TMN
  (3.48 Å), 10GS (2.93 Å), 1H23 (2.57 Å) and 1SLN (2.13 Å). Three of the four
  land in 2–3 Å, which the UI labels "marginal" — close enough to look
  plausible on screen and still wrong by the standard criterion. **A user
  cannot tell a 2.6 Å pose from a 1.2 Å pose by its score.**
- **Ion handling does not explain the two metalloprotein misses** (see above).
  We do not have an explanation for them, or for 10GS and 1H23. 1H23 has no
  metal at all — its heteroatoms are the ligand plus N-acetylglucosamine
  glycosylation.
- **Meeko receptor preparation failed on 5 of 19 receptors** (1BCU, 1E66,
  1GPK, 1H23, 1HNN), which fell back to the lowest-fidelity OpenBabel typing
  (the "🟠 OpenBabel" prep badge). The failures were 8 RDKit
  `AtomValenceException`s and 2 "no template matched for residue" errors,
  all after PDBFixer prep. One of the four pose failures (1H23) is among
  them; with n = 1 that is an observation, not a demonstrated cause.
- **The ADFR middle tier is not installed in the image.** `prepare_receptor`
  exits 127 ("No such file or directory") on every attempt, so there is no
  second-chance toolchain: each Meeko failure goes straight to OpenBabel.
  The code is written for a three-tier Meeko → ADFR → OpenBabel fallback and
  the deployed image only has two of the three.
- **No missing-residue loops were rebuilt on this set** (0 gaps), so the
  loop-modelling path is exercised by unit tests but **not** measured here.
  7 implausible terminal OXT placements were corrected.
- **This is self-docking, the easiest honest test.** The box is centred on the
  crystal ligand, and the receptor is the structure that ligand was solved in.
  Prospective docking into a different structure of the same protein
  (cross-docking), or into a predicted pocket, is materially harder and is
  not measured here.
- **n = 19 is small.** The 95 % confidence interval on 78.9 % is roughly
  56–93 %. Treat it as "Vina self-docking works on this app's pipeline", not
  as a precise figure, and do not compare it with a published CASF number
  computed on 195 or 285 complexes.

<!-- RESULTS:END -->

## Vinardo and consensus ranking — 2026-12-26

Vinardo (a second physics-based scoring function, shipped by the same pinned
`vina==1.2.7` wheel as Vina, no GPU and no extra binary) and the cross-engine
consensus rank were measured before being shipped. **The result is negative on
the one target tested: Vinardo was worse than Vina, and the consensus did not
beat Vina alone.** The feature ships anyway, off by default, with this page
saying so.

### What was run

One target, 1HSG (HIV-1 protease, chains A+B, box from the co-crystal MK1,
6 Å padding), the app's own receptor and ligand prep, `exhaustiveness=16`,
`seed=42`, 9 poses, inside `docking-pro:1.0.4`. Fourteen ligands: seven
approved HIV-protease inhibitors (indinavir, saquinavir, ritonavir,
nelfinavir, amprenavir, lopinavir, darunavir) as actives and seven unrelated
oral drugs (aspirin, ibuprofen, caffeine, paracetamol, metformin, naproxen,
warfarin) as presumed inactives, plus a redock of the native MK1 ligand.

> **This is a probe, not a benchmark.** One target, fourteen ligands and seven
> hand-picked "decoys" that are not property-matched. It is enough to show
> that the two functions differ and roughly how much they agree; it is not an
> enrichment measurement and no enrichment claim should be made from it. Real
> screening power is still in [Not yet measured](#not-yet-measured).

### Results

| | Vina | Vinardo | Consensus (mean rank) | Consensus (RRF) |
|---|---|---|---|---|
| Actives-over-decoys AUC (7×7 pairs) | **1.000** | 0.980 | 1.000 | 1.000 |
| EF@20% | 2.00 | 2.00 | 2.00 | 2.00 |
| Native MK1 redock RMSD | **1.70 Å** (pass) | 3.95 Å (fail) | n/a | n/a |
| Wall clock, 15 ligands | 573 s | 1028 s | 1601 s (both) | 1601 s |

- **Vinardo ranked worse than Vina here.** Its one inversion was ritonavir,
  which it placed 8th — below warfarin, a decoy — where Vina placed it 5th.
  That is the single pair that drops its AUC from 1.000 to 0.980.
- **Consensus recovered Vina's ordering but did not improve on it.** Both
  aggregators return AUC 1.000, the same as Vina alone. On a target where one
  engine is already perfect, a consensus can at best match it.
- **The two functions mostly agree.** Spearman ρ between the two rank orders
  is 0.956, so Vinardo adds little independent information on this target —
  which is the mechanism behind the result above, not a separate finding.
- **Vinardo is slower, not faster.** 1028 s versus 573 s for the same 15
  ligands (1.8×). A consensus run therefore cost **2.8× a Vina-only run**
  here, not the 2× a naive "two engines" estimate suggests. The pre-run
  complexity estimate reports a task multiplier, which is a task count, not
  wall clock — treat it as a floor.
- **Vinardo lost the pose, not just the rank.** The native MK1 redock is
  1.70 Å under Vina (inside the conventional 2 Å success bar) and 3.95 Å under
  Vinardo. One complex is one complex, but it is the complex this box was
  built from.
- **The scales really are different.** Vinardo scored every ligand *less*
  negative than Vina, by 0.86 to 3.22 kcal/mol (mean 2.03). A Vinardo −7.3 and
  a Vina −7.3 are not the same statement, which is why nothing in the app
  averages them and why the Vina-derived `Heuristic_Binder_Band` is suppressed
  for Vinardo rows.

### What was useful

`Rank_Disagreement` found the one place the engines genuinely diverged:
ritonavir, spread 3 ranks (Vina 5th, Vinardo 8th) against a spread of 0 or 1
for every other ligand. Vina was right. A chemist reading the consensus
column alone would have seen ritonavir at rank 6 with nothing to flag it; the
disagreement column is what says "these two functions do not agree about this
compound, look at it yourself". That is the honest value on offer here, and it
is why the column is reported next to the rank rather than in a sidecar.

### What this does and does not license

Shipping: Vinardo and consensus are available on Pro, **off by default**, with
the cost shown before the run starts. Not shipping: any claim that consensus
ranking improves this app's hit rate. One target cannot support that claim,
and on this target it was not true. The literature case for rank aggregation
across scoring functions is an average-case argument over many targets; this
app has not measured that average and does not assert it.

Reproducing: the script is not part of `run-validation-benchmark.sh` (it is a
single-target probe, not a benchmark set). The procedure is written out above
in full — prep 1HSG chains A+B with the app's own `clean_protein` →
`add_hydrogens_pdbfixer` → `protein_to_pdbqt`, box from MK1 chain B with 6 Å
padding, then dock each ligand twice through `vina.Vina(sf_name=...)`.

## Not yet measured

- **Screening power / enrichment (DUD-E).** Not run. A DUD-E target carries
  tens of thousands of decoys; at the measured throughput a single target is
  many CPU-hours, so it does not fit the "one command, reasonable time" bar
  this page is held to. The machinery exists and is exercised by the product's
  Benchmark pack (`docking_pro.benchmark`, ROC-AUC and EF1%/EF5% over a
  user-supplied actives/decoys CSV) — but **no enrichment number for this app
  has been measured by us**, and none should be quoted.
- **Scoring power / ranking power** (correlation of predicted with measured
  affinity). Not run. Docking scores are for ranking within one target; see
  [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md).
- **Cross-docking** (ligand into a *different* structure of the same protein),
  which is closer to a real prospective campaign than self-docking and is
  always harder. Not run.
- **Pocket-detection accuracy.** When no co-crystal ligand is available the
  app can place the box on an fpocket/p2rank prediction. The accuracy of that
  prediction is **not** measured here; every run that uses it is flagged
  `"guessed": true` in the manifest and raises a loud run warning.

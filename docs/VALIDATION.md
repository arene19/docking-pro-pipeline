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

That runs the full set with Vina and GNINA inside the `docking-pro-api`
container, which is where every engine and prep tool is installed together.
Useful variants:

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

Command: `./scripts/run-validation-benchmark.sh`. Full record:
`workspaces/_validation_benchmark/benchmark/casf2013_core_subset20/results.json`.
Environment: Vina 1.2.7, Meeko 0.7.1, RDKit 2025.09.6, Open Babel 3.1.1,
Python 3.11.16, Linux x86_64 (WSL2), CPU only. Total wall clock
19 minutes for 20 complexes × 2 engines.

| Engine | Evaluated | Pass (< 2 Å) | **Success rate** | Median RMSD | Mean RMSD | Worst RMSD | Errors | Excluded |
|---|---|---|---|---|---|---|---|---|
| AutoDock Vina | 19/20 | 16 | **84.2 %** | 1.07 Å | 1.21 Å | 3.48 Å | 0 | 1 |
| GNINA | 0/20 | 0 | **not measurable** | — | — | — | 19 | 1 |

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

### Per-complex Vina results

| PDB | Ligand | RMSD (Å) | Outcome |
|---|---|---|---|
| 10GS | VWW | 1.47 | ✅ pass |
| 1A30 | — | — | — excluded, no HETATM ligand |
| 1BCU | PRL | 0.07 | ✅ pass |
| 1E66 | HUX | 0.23 | ✅ pass |
| 1F8D | 9AM | 1.01 | ✅ pass |
| 1GPK | HUP | 0.19 | ✅ pass |
| 1H23 | E12 | 3.14 | ❌ fail |
| 1HFS | L04 | 0.88 | ✅ pass |
| 1HNN | SAH | 1.13 | ✅ pass |
| 1LOL | XMP | 1.69 | ✅ pass |
| 1NVQ | UCN | 0.13 | ✅ pass |
| 1O3F | 696 | 0.64 | ✅ pass |
| 1OYT | FSN | 1.20 | ✅ pass |
| 1PS3 | KIF | 1.07 | ✅ pass |
| 1Q8T | Y27 | 1.06 | ✅ pass |
| 1SLN | 8MI | 2.12 | ⚠️ marginal (counts as a miss) |
| 1YC1 | 4BC | 0.37 | ✅ pass |
| 2BRB | PFQ | 1.18 | ✅ pass |
| 2GSS | EAA | 1.84 | ✅ pass |
| 4TMN | 0PK | 3.48 | ❌ fail |

**1A30 was excluded, not failed.** Its inhibitor is a tripeptide deposited as
a polymer chain (chain C, ATOM records), not as a HETATM residue, so the
harness's ligand discovery — largest non-solvent HETATM with ≥ 12 heavy atoms
— finds nothing to redock. Peptide ligands deposited as chains are a known
blind spot of that heuristic.

### Where it does worse

- **Three of nineteen complexes did not recover the crystal pose**: 4TMN
  (3.48 Å), 1H23 (3.14 Å) and 1SLN (2.12 Å, "marginal" in the UI but counted
  here as a miss — the criterion is strict). 4TMN and 1SLN are
  zinc hydrolases — the deposited structures contain 1 Zn + 4 Ca (4TMN) and
  2 Zn + 3 Ca (1SLN) — and the default preparation policy removes ions, so
  the catalytic zinc was **not** in the receptor that was docked. That is the
  shipped default behaving exactly as documented, and it is the wrong default
  for a metalloprotein: set ion handling to *keep* on the Setup tab for such
  targets. We have **not** re-run the set with `--keep-ions`, so we cannot
  claim how much that would recover.
- **1H23 has no metal** (its heteroatoms are the ligand plus N-acetylglucosamine
  glycosylation), so its 3.14 Å miss is not an ion-handling problem.
- **Meeko receptor preparation failed on 5 of 19 receptors** (1BCU, 1E66,
  1GPK, 1H23, 1HNN), which silently fell back to the lowest-fidelity
  OpenBabel typing (the "🟠 OpenBabel" prep badge). The failures were 14
  RDKit `AtomValenceException`s, 4 "no template matched for residue" errors
  and 2 chain-break padding errors, all after PDBFixer prep. One of the three
  pose failures (1H23) is among them; with n = 1 that is an observation, not
  a demonstrated cause. A user cannot tell from the score that this happened —
  only from the prep badge and the run manifest.
- **This is self-docking, the easiest honest test.** The box is centred on the
  crystal ligand, and the receptor is the structure that ligand was solved in.
  Prospective docking into a different structure of the same protein
  (cross-docking), or into a predicted pocket, is materially harder and is
  not measured here.
- **n = 19 is small.** The confidence interval on 84.2 % is wide (roughly
  62–94 % at 95 %). Treat it as "Vina self-docking works on this app's
  pipeline", not as a precise figure.

<!-- RESULTS:END -->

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

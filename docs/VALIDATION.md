# Validation

What Arene Docking has actually been measured to do, with the commands to
reproduce it. This page reports real numbers, including the bad ones. For how
to act on a result, see [VALIDATION_CHECKLIST.md](VALIDATION_CHECKLIST.md);
for what docking fundamentally cannot tell you, see
[SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md).

> Scope. This page covers **docking power** — can the app put a ligand in the
> right place? — and **screening power** — do known binders out-rank
> property-matched presumed non-binders? Both are measured, both are reported
> per item including the bad results, and both are guarded by a CI gate
> (see [Release gates](#release-gates-what-ci-will-not-let-you-lose)). What is
> still unmeasured is listed under [Not yet measured](#not-yet-measured).
>
> The machine-readable form of every number on this page is
> [`docs/validation/latest.json`](validation/latest.json) — cite that from a
> benchmark pack or a script rather than parsing this Markdown.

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

For **screening power**, the same script with `--screening`:

```bash
./scripts/run-validation-benchmark.sh --screening                 # the whole set
./scripts/run-validation-benchmark.sh --screening --targets cdk2  # one target
./scripts/run-validation-benchmark.sh --screening --engines vinardo
```

Neither benchmark is tied to a scoring function: `--engines` is passed
straight through to the pipeline's `scoring_engine`, and the screening harness
resolves the score column by name (`--score-column` to name one explicitly),
so a new engine or a consensus column is measurable without touching the
harness.

Results are written to
`workspaces/_validation_benchmark/benchmark/<set>/` as `results.json`
(complete record, including the environment and every setting),
`results.csv` (one row per attempt) and `summary.md`.

The benchmark drives `validate_target_redocking()` — the same code path as the
Setup tab's "Validate this target" button — which in turn calls the production
receptor prep, grid-box derivation and docking engine. It is deliberately not
a separate simplified pipeline, so what is measured here is what users run.

## The redocking set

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

## The screening set

`pdb_ccd_screen_v1`: three targets, 60 actives and 1,356 property-matched
decoys — 1,416 dockings. Set file and full provenance:
[`src/docking_pro/validation/benchmark_sets/pdb_ccd_screen_v1.json`](../src/docking_pro/validation/benchmark_sets/pdb_ccd_screen_v1.json).
Rebuild it with `python scripts/build_screening_set.py`.

| Target | Protein | Receptor | Box ligand | Res. | Actives | Decoys | Prep |
|---|---|---|---|---|---|---|---|
| `cdk2` | Cyclin-dependent kinase 2 | 6GUK | FC8 | 1.30 Å | 20 | 464 | app defaults |
| `thrombin` | Thrombin α chain | 1OYT | FSN | 1.67 Å | 20 | 455 | app defaults |
| `ca2` | Carbonic anhydrase II | 1G52 | F2B | 1.80 Å | 20 | 437 | **ions kept** |

A kinase ATP site, a serine-protease S1 pocket and a zinc metalloenzyme — three
different reasons a pose can be right or wrong. 1OYT is also in the redocking
set above, so its docking power on this exact structure is already published
(1.20 Å, pass). Carbonic anhydrase II is prepared with **ions kept**: nearly
every active coordinates the catalytic Zn²⁺, and the app's default
`ions=remove` would measure a receptor the crystal does not support. That
override is recorded in the set file, not hidden in a script.

### Where the compounds come from, and what they are not

Everything is from the RCSB PDB and its Chemical Component Dictionary, which
the wwPDB released under **CC0 1.0** (public domain) in 2023. No coordinates
are vendored — only identifiers, SMILES and computed properties; receptors are
fetched from RCSB at run time, exactly as the redocking set does. The licence
is recorded in [`THIRD_PARTY_NOTICES.txt`](../THIRD_PARTY_NOTICES.txt) Part 7.

**Actives** are drug-like components observed co-crystallised with the target.
Candidates were de-duplicated by InChIKey skeleton and then picked greedily so
that no two actives exceed ECFP4 Tanimoto 0.6 — forty analogues of one
chemotype would make a screen look better than it is, because one good pose
generalises to all forty. 20 were kept of 365 (CDK2), 233 (thrombin) and 499
(CA II) candidates.

**Decoys** are components that have never been seen with the target *nor with
any protein in the target's EC class* — 4,371 components excluded for CDK2
(EC 2.7.11, protein Ser/Thr kinases), 1,839 for thrombin (EC 3.4.21, serine
endopeptidases), 1,425 for CA II (EC 4.2.1). Each is matched to one active
within **MW ± 25 Da, cLogP ± 1.0, rotatable bonds ± 2, HBD ± 1, HBA ± 2 and
net formal charge exactly equal**, and must be below **ECFP4 Tanimoto 0.35** to
*every* active. Charge is matched exactly rather than binned because a charged
active among neutral decoys is the easiest way to inflate an enrichment number
with Vina's scoring function. Matching is on the neutral deposited form; the
pipeline then protonates actives and decoys alike at pH 7.4 with the same code.
Crystallisation additives and ubiquitous cofactors (glycerol, PEG, sugars,
ATP/NAD/FAD and the rest — the full list is in the set file) are excluded from
both sides.

**Three things this set is not.**

1. **It is not DUD-E and not LIT-PCBA.** Neither states redistribution terms we
   can rely on, so neither is shipped. Its decoys come from the PDB rather than
   from purchasable chemical space, and it is far smaller. **Do not compare
   these figures with published DUD-E numbers.** To benchmark a DUD-E target,
   download it yourself and ingest your copy:
   `python scripts/build_screening_set.py --from-dude /path/to/dude/cdk2`.
2. **"Active" means demonstrated binder, not potent binder.** There is no
   affinity threshold — a ligand that crystallised at 100 µM counts the same as
   one at 1 nM — and the actives are biased towards what crystallises.
3. **"Decoy" means presumed inactive, not measured inactive.** A decoy that
   really binds is mislabelled, and every one of those pushes the measured
   enrichment *down*. The numbers below are conservative in that direction, not
   flattered by it.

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

### Protocol — screening power

| | |
|---|---|
| Task | Rank a mixed library of actives and property-matched decoys by docking score |
| Code path | `run_pipeline()` — the same entry point as the UI's Run button and the REST API |
| Ligand input | 3D from SMILES (ETKDGv3 + MMFF94s), protonated at pH 7.4, same as any run |
| Receptor prep | App defaults, except carbonic anhydrase II which keeps ions |
| Box | From the receptor's co-crystal ligand, 6.0 Å padding |
| Engine | AutoDock Vina 1.2.x, exhaustiveness 16, 9 modes, 20 conformers, seed 42 |
| Ranking | `best_affinity`, lower is better. Resolved **by column name**, so any engine or a consensus column can be measured with `--score-column` |
| Threads | App default — **not** pinned to one, unlike the redocking gate |
| Metrics | ROC-AUC, EF@1 %, EF@5 %, BEDROC (α = 20) — all from `docking_pro.chemistry.vs_metrics`, the same code the product's Benchmark pack runs |
| Reported | **Per target.** A mean across targets can hide a target at chance |

Two deliberate departures from a normal run, both of which change the number:

- **The pre-dock PAINS and synthetic-accessibility filters are off.** With them
  on, the shipped defaults would silently remove compounds and quietly change
  the denominator of every metric. Off, every compound reaches the engine.
- **The library is sent to the pipeline in chunks of 50.** When these numbers
  were measured this was not a choice: a single run of roughly 500 ligands
  failed outright — see
  [A 500-compound run used to fail](#a-500-compound-run-used-to-fail) below.
  That defect is fixed; the benchmark still chunks, for the reasons given
  there.

There is deliberately **no pooled across-target AUC**. Docking scores from
different receptors are not on a common scale, so pooling them measures the
receptors rather than the method.

Two qualifications on these numbers that the redocking results do not carry:

- **The screening scores are not bit-reproducible.** The redocking gate pins
  `--n-cpu 1` precisely because Vina is only bit-reproducible single-threaded;
  this run used the app's default thread count, because a 1 400-compound run at
  one thread is not something we can afford to repeat. So a re-run can move a
  score in its last decimals, and that can reorder compounds that were already
  near-ties. It will not move a 0.9 AUC to 0.6, but do not expect the AUCs
  below to repeat to three decimals the way the RMSDs do.
- **The seconds reported here are VM-active seconds, not elapsed time.** The
  harness times with `time.monotonic()`, which does not advance while the
  Docker VM is suspended. The host slept partway through this run, so the
  figures exclude that sleep — they are genuine compute time, but a field named
  `wall_clock_seconds` in the results file is wall clock only if nothing
  suspended the machine.

## A 500-compound run used to fail

Found while building this benchmark, in the shipped code, on the path a
customer uses. It is not a benchmark problem and it is recorded here because
this page is where we write down what we found out by measuring. **It is
fixed.** The account stays because the numbers on this page were measured
before the fix landed, and because the shape of the bug is worth remembering.

Until the fix, sending more than roughly 480 ligands to `run_pipeline()` in one
call — a Setup tab run with a big SDF, or one POST to the REST API — failed the
whole run with:

```
[Errno 7] Argument list too long: '/opt/venv/bin/python'
```

Nothing docked. The cause was in `src/docking_pro/pipeline/docking_engine.py`:
the entire job list was serialised into a single `argv` entry for the worker
process, and Linux caps one argument at `MAX_ARG_STRLEN`, 128 KiB. At roughly
270 bytes a job that is a little under 500 ligands. The failure was abrupt and
the message said nothing about library size.

The Batch tab never hit it, because the batch queue already splits work at
`BATCH_CHUNK_SIZE = 50`. That is why it went unnoticed: the one screen built
for large libraries was the one screen that avoided the bug.

The fix hands the worker its payload in a temporary file instead of on the
command line, and a test asserts that no worker reads its payload from `argv`.
**If you are running a large library on a build from before that fix, use the
Batch tab.**

The benchmark still sends each library in chunks of 50, now by choice. Two
reasons, neither of them the bug: a chunk boundary is the only point at which a
run of several hours reports progress, and a failure costs one chunk rather
than a whole target.

<!-- RESULTS:BEGIN -->

## Results — docking power (2026-12-06)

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

## Release gates: what CI will not let you lose

Publishing a number once is a press release. Keeping it true is engineering.
Every figure on this page is now backed by a gate that fails a build when the
measurement moves.

Floors live in
[`src/docking_pro/validation/release_floors.json`](../src/docking_pro/validation/release_floors.json),
**not inline in CI YAML**, so loosening one is a reviewable diff with a stated
reason and a date. Each entry records why it has the value it has. A floor
left `null` is reported by the gate as *skipped*, never as passed — an
unmeasured gate must be visible as unmeasured.

```bash
python scripts/check_release_gates.py \
    --redock  a/results.json --redock-repeat b/results.json \
    --screening s/results.json
```

Exit 0 if every gate that ran passed, 1 if any failed.

### On every pull request — `validation-smoke-gate` (ci.yml)

Runs a four-complex redocking subset **twice**, in two clean workspaces, at
identical settings, and fails if **any** RMSD differs at three decimals.

This is the cheap half, and deliberately the half that runs per PR. Exact
reproducibility is the strongest claim on this page and it took three separate
fixes to nondeterministic receptor preparation to earn (see
[Reproducibility](#reproducibility-and-what-had-to-be-fixed-to-get-it)). A
dependency bump can destroy it in one line, and only a repeat run can see
that. ~15 minutes.

The gate pins `--n-cpu 1`: AutoDock Vina is only bit-reproducible for a given
seed when single-threaded, so without it the gate would fail on thread
scheduling rather than on a real regression. It also fails when the two runs
evaluate *different* complexes — a run that silently dropped one would
otherwise agree trivially on the rest.

**It does not give a wall-clock verdict.** The subset runs at exhaustiveness 8
with 4 conformers, and the 33 s baseline was measured at exhaustiveness 16 with
20 conformers; a complex is faster here for reasons that are not a regression.
The gate detects that mismatch from the run's own recorded settings and reports
the wall-clock check as *skipped*, naming the parameters that differ. Passing a
cut-down run against a full-protocol ceiling would be worse than not checking,
because it reads as evidence. Wall clock is judged in the nightly, which runs
the baseline's own settings.

### Nightly — `validation-nightly.yml`

The expensive half: the full 20-complex redocking set, and the screening set
cut to 300 compounds per target so it fits a runner's budget. Applies the
success-rate, median-RMSD, enrichment and wall-clock floors.

Nightly rather than per-PR because the full redocking set is ~11 minutes of
docking on a workstation and longer on a shared runner, and a full enrichment
screen is hours. Adding most of an hour to every PR to catch an accuracy
regression that no single PR reaches production ahead of is a bad trade; a
determinism regression is not, which is why that one runs per PR.

A cut-down run marks itself as such in every output it writes and must never
be quoted as a published number.

### What each gate actually checks

| Gate | Fails when |
|---|---|
| `redocking.vina.success_rate` | Below 70 % (measured 78.9 %) |
| `redocking.vina.median_rmsd` | Above 1.6 Å (measured 1.07 Å) |
| `redocking.vina.evaluated_fraction` | Fewer than 90 % of complexes produce an RMSD |
| `redocking.determinism.rmsd_drift` | **Any** complex differs between two runs at three decimals |
| `redocking.determinism.same_complexes` | The two runs did not evaluate the same complexes |
| `redocking.performance.seconds_per_complex` | Above 5× the measured 33 s — but **only** for a run made at the baseline's own settings. The gate compares the run's recorded docking parameters against the ones in the floors file and skips, naming the differences, when they do not match |
| `screening.<engine>.mean_roc_auc` | Below the committed floor |
| `screening.<engine>.worst_roc_auc` | Any single target falls below the floor — a mean must not hide a target at chance |
| `screening.<engine>.mean_ef_1pct` | Below the committed floor |
| `screening.<engine>.scored_fraction` | More than a tenth of the library never produced a score |
| `screening.performance.seconds_per_compound` | **Not set.** The only screening run we have was made on a machine that was doing other work, and its per-chunk throughput varies several-fold; a floor off that would be a number we invented. The gate reports this as *skipped*, never as passed |

The gate is itself tested, including that it fails: `tests/test_release_gate.py`
feeds it below-floor results and injected RMSD drift and asserts a non-zero
exit. A gate nobody has seen fail is not a gate.

## Not yet measured

Measured now, and no longer on this list: **screening power** — see
[Results — screening power](#results--screening-power). What follows has still
never been measured for this app, and none of it should be quoted.

- **GNINA accuracy — docking power or screening power.** Still nothing. The
  CPU image cannot start GNINA at all (see
  [GNINA could not be benchmarked](#gnina-could-not-be-benchmarked-at-all)),
  and nobody has run the GPU edition against a benchmark. **No GNINA accuracy
  number exists for this product.** The path to one is built and unused: the
  harness takes any engine label, and `.github/workflows/validation-nightly.yml`
  carries a `gnina-gpu` job that is switched off unless a self-hosted runner
  labelled `gpu` exists and the repository variable `ENABLE_GPU_VALIDATION` is
  `true`. By hand, on a machine with an NVIDIA GPU and the NVIDIA container
  runtime:

  ```bash
  docker compose -f docker-compose.gpu.yml up -d          # GPU edition, GNINA_GPU=1
  ./scripts/run-validation-benchmark.sh --engines gnina   # docking power
  ./scripts/run-validation-benchmark.sh --screening --engines gnina
  ```

  Until someone runs that and publishes the output here, treat every GNINA
  accuracy claim — ours or anyone else's — as unmeasured.
- **DUD-E and LIT-PCBA.** The screening number below comes from the shipped
  `pdb_ccd_screen_v1` set, not from either of those. Neither is bundled and
  neither has been run. A DUD-E target is tens of thousands of decoys and many
  CPU-hours; the ingest path exists
  (`scripts/build_screening_set.py --from-dude`) and has not been used for a
  published number.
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

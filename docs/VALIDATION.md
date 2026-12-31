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
> **The machine-readable form of the docking-power, screening-power,
> reproducibility, screening-wall-clock and Vinardo/consensus results is**
> [`docs/validation/latest.json`](validation/latest.json) (keys `docking_power`,
> `screening_power`, `reproducibility`, `screening_wall_clock`,
> `vinardo_consensus`) — cite that from a benchmark pack or a script rather than
> parsing this Markdown. The first four are derived by
> [`scripts/publish_validation_results.py`](../scripts/publish_validation_results.py)
> from the results files committed under `docs/validation/`. **`vinardo_consensus`
> is not derived:** that probe's raw output was never committed, so its figures
> are transcribed from
> [this page's section](#vinardo-and-consensus-ranking--2026-12-26) and the
> block says so (`raw_results_committed: false`); a test pins each figure to
> this page. Every success rate in the file carries its 95 % Clopper-Pearson
> interval with the estimator named. Where a number is absent, read the file's
> own `citation_rules`: a `null` *value* means unmeasured.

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

For **screening power**, the same script with `--screening` (this one needs
`DOCKING_PRO_TIER=pro` or `enterprise`: the enrichment metrics come from the
product's own benchmark-pack code rather than a private copy, so they are
behind the same feature gate a customer's Benchmark pack is. The check runs
before any docking):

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
near-duplicate cluster (e.g. 1F8B/1F8C/1F8D). That removes near-identical
copies, **not** repeats of the same protein: the 20 complexes span **14 distinct
receptor proteins**, and the 19 that could be evaluated span **13**.

**These 19 are the tuning set, and that is a second caveat on the figure.** The
pose-selection levers — which scoring function ranks the poses, whether a
pose-validity filter is applied — were measured on these complexes, so a rate
measured on them is the optimistic end of what to expect. The 94-complex
`casf2013_pose_v1` was split for exactly this reason before any result on it was
looked at
(`src/docking_pro/validation/benchmark_sets/casf2013_pose_v1_split.json`):
every protein system containing one of the 19 went wholly to the 36-complex
**tuning** half, and the remaining **58 complexes, one per protein system, are
held out**. Those 58 were measured once, on 2026-12-30, and the result **is**
published: **34 of 58 within 2.0 Å — 58.6 %, exact Clopper-Pearson 95 % interval
44.9–71.4 %**. The denominator is the whole set of 58: five complexes could not
be evaluated and count against the figure, which is the conservative reading. It
is in `latest.json` under `held_out_pose_accuracy`, with the per-complex table
and the full protocol in `docs/validation/2026-12-30-heldout-58/`. It is measured
once and no more — a held-out set measured twice is a tuning set.

**And the interval is not the run-to-run spread.** On the tuning half, changing
only the random seed moved `vina_top` from 48.6 % to 34.3 % — 14.3 points —
while the pose-selection oracle over the same poses moved 2.8. As paired data
that is 5 of 35 complexes going pass-to-fail and 0 the other way: exact McNemar
*p* = 0.0625, which is the floor for 5 discordant pairs, so **not significant**,
and with a 5–0 split and 19 of 35 distances moving, **not noise at the 2 Å
threshold** either. Both clauses are required. Two arms at the same seed are
identical (0 discordant, 0 distances moved), which is the control that this is
the seed. Arms:
`docs/validation/2026-12-30-selection-levers/`.
Acetylcholinesterase appears three times (1E66, 1GPK, 1H23); Chk1 (1NVQ, 2BRB),
thrombin (1BCU, 1OYT), stromelysin-1 (1HFS, 1SLN) and glutathione
S-transferase P1-1 (10GS, 2GSS) twice each. Grouped by the UniProt accession of
each entry's receptor chain in RCSB's own entity records. An earlier version of
this page said the 20 complexes span 20 different systems; they do not, and the
difference matters to how far a success rate on this set reaches — see
[Where it does worse](#where-it-does-worse).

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
  below to repeat to three decimals.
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

## Results — docking power (2026-12-30)

Command: `./scripts/run-validation-benchmark.sh --engines vina`, in a clean
workspace. The complete records behind every number on this page — settings,
environment, and one row per attempt — are committed alongside it in
[`docs/validation/2026-12-30/`](validation/2026-12-30):
`default_results.json` and `default_repeat_results.json` (the reproducibility
re-run), each with a `.csv` and a `summary.md`. The superseded 2026-12-06
bundle is kept in [`docs/validation/2026-12-06/`](validation/2026-12-06) and
still includes `keep_ions_results.json`, which has **not** been re-measured.
A fresh run of the script writes the same files to
`workspaces/_validation_benchmark/benchmark/<set>/`.
Environment: Vina 1.2.7, Meeko 0.7.1, RDKit 2025.09.6, Open Babel 3.2.1,
Python 3.11.18, image `docking-pro:1.0.4`, Linux x86_64 under Docker Desktop
(WSL2 backend) on a Windows 11 host, CPU only, tree bind-mounted at `/app`.
The long-lived `docking-pro-api` service was up and idle alongside; nothing
else was running. Wall clock 13.9 minutes for 20 complexes, one engine
(40.8 s per complex against 32.7 s for the 2026-12-06 run).

| Engine | Evaluated | Pass (< 2 Å) | **Success rate** | Median RMSD | Mean RMSD | Best | Worst | Errors | Excluded |
|---|---|---|---|---|---|---|---|---|---|
| AutoDock Vina | 19/20 | 10 | **52.6 %** | 1.65 Å | 2.82 Å | 0.23 Å | 7.82 Å | 0 | 1 |
| GNINA | 0/20 | 0 | **not measurable** | — | — | — | — | 19 | 1 |

95 % **Clopper-Pearson** interval on Vina's 10/19: **28.9–75.6 %** (Wilson
31.7–72.7 %). The 19 complexes come from 13 distinct proteins, so read that
interval as a lower bound on the uncertainty — see
[Where it does worse](#where-it-does-worse).

> **This figure is lower than the 78.9 % this page published until 2026-12-30,
> and the cause is a metric fix, not a regression in the pipeline.** Every RMSD
> behind the old figure was produced by `AllChem.GetBestRMS`, which
> *superimposes* the pose onto the crystal ligand before measuring, so it
> scored conformational similarity and discarded where the pose actually sat.
> [PR #281](https://github.com/arene19/docking-pro-pipeline/pull/281) replaced
> it with `rdMolAlign.CalcRMS`, which is symmetry-aware and moves neither
> molecule. The section below separates that change from everything else that
> moved in the same interval.

### Why 52.6 % replaces 78.9 %: the change, separated

Two things differed between the 2026-12-06 publication and this run: the RMSD
metric changed, and the receptor-preparation path got stronger (ADFR's
`prepare_receptor` is in the image now, so no receptor falls through to Open
Babel any more). A plain before-and-after confounds them. To separate them,
**this run's own 19 poses were re-measured under each RMSD path in turn**, which
holds the pose fixed and varies only the measurement:

| | Poses | Metric | Bond orders | Pass | **Rate** | Median | Worst |
|---|---|---|---|---|---|---|---|
| **A** | 2026-12-06 | `GetBestRMS` | perceived | 15/19 | **78.9 %** | 1.07 Å | 3.48 Å |
| **B** | 2026-12-30 | `GetBestRMS` | perceived | 17/19 | **89.5 %** | 1.07 Å | 3.91 Å |
| **C** | 2026-12-30 | `CalcRMS` | perceived | 10/19 | **52.6 %** | 1.65 Å | 7.82 Å |
| **D** | 2026-12-30 | `CalcRMS` | template | 10/19 | **52.6 %** | 1.65 Å | 7.82 Å |

Row **D** is what this page now publishes. Reading the three steps:

- **A → B, everything that changed about the poses: +10.6 points.** Measured
  under the *old* metric, this run's poses would have scored **89.5 %**, not
  78.9 %. **This step is a residual, not an isolated measurement of the
  preparation path.** It is the only step here that does *not* hold the pose
  fixed: between 2026-12-06 and 2026-12-30 the receptor-preparation tier changed
  (ADFR is installed, so no receptor falls through to Open Babel) and so did
  everything else about the image, Python 3.11.16 → 3.11.18 included. The prep
  improvement is the documented and most plausible cause, and the direction is
  not in doubt — the poses got better — but attributing all 10.6 points to ADFR
  would assert what has not been measured; isolating it would need the old
  image, which is not kept. What this step *does* settle is that the page's
  long-standing caveat — that 78.9 % was "a floor, measured on a weaker
  preparation path" — was right about the sign and the rough size.
- **B → C, no longer superimposing: −36.9 points.** This is the whole of the
  drop and more. It is not a regression: it is the measurement starting to
  count a quantity the old one threw away.
- **C → D, assigning bond orders from the CCD template: exactly zero.** On all
  19 complexes the template-assigned and coordinate-perceived measurements agree
  to three decimals. PR #281 fixed two things at once — a dead template branch
  (`Chem.AssignBondOrdersFromTemplate` does not exist; the attribute lives on
  `AllChem`, and a bare `except Exception: pass` swallowed the `AttributeError`)
  and the metric. **Only the metric moved any number on this set.** The dead
  branch is still worth having fixed: every one of the 19 complexes resolves its
  template from the CCD (`chemistry_source: ccd`), so before #281 that branch
  could never execute for *any* published row, not merely for the one where it
  was first noticed.

**Why B ≤ C must hold, and did.** `GetBestRMS` minimises over symmetry mappings
*and* rigid-body superposition; `CalcRMS` minimises over mappings alone. The
first optimises over a strict superset of the second, so for a fixed pair of
molecules `GetBestRMS ≤ CalcRMS` always. It held on all 19 rows. That is the
check that makes this table evidence rather than arithmetic: had any row come
back with B > C, the harness would have been wrong. Note the guarantee is only
sound per *fixed molecule pair* — the bond-order change alters the graph and so
the mapping set — which is exactly why the C column exists instead of comparing
A with D directly.

**What the new metric is actually catching: mis-orientation, not just
mis-placement.** Alongside each RMSD the probe recorded the heavy-atom centroid
separation, which no metric choice can change:

| PDB | RMSD (Å) | Centroid shift (Å) | Reading |
|---|---|---|---|
| 1SLN | 7.82 | 3.26 | displaced *and* turned |
| 1Q8T | 7.64 | 1.05 | nearly the right place, wrong orientation |
| 1PS3 | 5.82 | 4.56 | genuinely displaced |
| 2BRB | 5.66 | 3.31 | genuinely displaced |
| 1F8D | 4.76 | 0.56 | centred almost exactly, wrong orientation |
| 1H23 | 4.52 | 0.61 | centred almost exactly, wrong orientation |
| 2GSS | 3.16 | 1.89 | displaced |
| 10GS | 2.92 | 1.47 | displaced |
| 1LOL | 2.81 | 1.76 | displaced |

Three of the nine misses (1F8D, 1H23, 1Q8T) sit within ~1 Å of the crystal
ligand's centre and are wrong by rotation. `GetBestRMS` rotated them into
agreement and reported 1.07, 3.91 and 1.08 Å. For redocking accuracy that is
the wrong answer: a ligand in the right pocket pointing the wrong way does not
reproduce the crystal pose.

### The 2026-12-30 pair reproduced to three decimals

The set was run twice on 2026-12-30, from scratch, in two separate workspaces with
the same command. **Every one of the 19 RMSDs matched to three decimals**, and both
runs evaluated the same 19 complexes and failed the same 9. The 2026-12-06 pair
cleared the same bar under the old metric. That is
the bar a published number has to clear, and it took a fix to reach — see
[Reproducibility](#reproducibility-and-what-had-to-be-fixed-to-get-it) below.

**What this establishes, and what it does not.** It is a statement about that pair
of runs, and it is what the `reproducibility` block in
[`latest.json`](validation/latest.json) is derived from. Reproducibility across
machines, loads and configurations has **not** been established, and this page does
not claim it. An earlier version of this section was headed "These numbers
reproduce exactly", which said more than one pair of runs supports.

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

Default preparation. The last two columns are the withdrawn 2026-12-06
measurement and what the *same* 2026-12-30 pose scores under that withdrawn
metric — the B column of
[the separation above](#why-526--replaces-789--the-change-separated), which is
how a row's move is attributed to the pose or to the metric. `prep` is the
toolchain that typed the receptor.

| PDB | Ligand | RMSD (Å) | Outcome | Prep | 2026-12-06 (withdrawn) | Same pose, withdrawn metric |
|---|---|---|---|---|---|---|
| 10GS | VWW | 2.92 | ❌ miss (marginal in the UI) | Meeko | 2.93 | 1.88 |
| 1A30 | — | — | — excluded, no HETATM ligand | — | — | — |
| 1BCU | PRL | 0.50 | ✅ pass | Meeko | 0.07 | 0.07 |
| 1E66 | HUX | 0.57 | ✅ pass | ADFR | 0.23 | 0.23 |
| 1F8D | 9AM | 4.76 | ❌ fail | Meeko | 1.01 | 1.07 |
| 1GPK | HUP | 0.35 | ✅ pass | ADFR | 0.19 | 0.19 |
| 1H23 | E12 | 4.52 | ❌ fail | ADFR | 2.57 | 3.91 |
| 1HFS | L04 | 1.29 | ✅ pass | Meeko | 0.88 | 1.21 |
| 1HNN | SAH | 1.24 | ✅ pass | ADFR | 1.13 | 1.13 |
| 1LOL | XMP | 2.81 | ❌ miss (marginal in the UI) | Meeko | 1.17 | 1.20 |
| 1NVQ | UCN | 0.23 | ✅ pass | Meeko | 0.13 | 0.13 |
| 1O3F | 696 | 1.34 | ✅ pass | Meeko | 0.64 | 0.59 |
| 1OYT | FSN | 1.65 | ✅ pass | Meeko | 1.20 | 1.20 |
| 1PS3 | KIF | 5.82 | ❌ fail | Meeko | 1.07 | 1.06 |
| 1Q8T | Y27 | 7.64 | ❌ fail | Meeko | 1.06 | 1.08 |
| 1SLN | 8MI | 7.82 | ❌ fail | Meeko | 2.13 | 2.02 |
| 1YC1 | 4BC | 0.48 | ✅ pass | Meeko | 0.37 | 0.34 |
| 2BRB | PFQ | 5.66 | ❌ fail | Meeko | 1.18 | 0.98 |
| 2GSS | EAA | 3.16 | ❌ fail | Meeko | 1.84 | 1.84 |
| 4TMN | 0PK | 0.81 | ✅ pass | Meeko | 3.48 | 0.70 |

"Marginal" is the app's own UI label for 2–3 Å. **This page counts marginal as
a miss**: the criterion is < 2.0 Å and nothing else.

**Six complexes crossed from pass to miss and one crossed the other way.**
1F8D, 1LOL, 1PS3, 1Q8T, 2BRB and 2GSS were passes and are not; **4TMN was the
set's worst pose at 3.48 Å and is now a pass at 0.81 Å**. The last column says
which is which: 4TMN scores 0.70 Å under the *withdrawn* metric too, so its
pose genuinely changed — a de-superimposing metric cannot lower a number — and
the change belongs to the preparation path, not to #281. The same reading
applies to 10GS, which barely moved (2.93 → 2.92) but whose pose did change:
under the withdrawn metric this run's 10GS pose scores 1.88 Å, a pass.

**1A30 was excluded, not failed.** Its inhibitor is a tripeptide deposited as
a polymer chain (chain C, ATOM records), not as a HETATM residue, so the
harness's ligand discovery — largest non-solvent HETATM with ≥ 12 heavy atoms
— finds nothing to redock. Peptide ligands deposited as chains are a known
blind spot of that heuristic.

### Keeping ions does not rescue the metalloproteins

**Measured on 2026-12-06 under the withdrawn metric, and NOT re-measured.**
Everything in this subsection is a statement about the 2026-12-06 run; the
`--keep-ions` arm has not been run again under `CalcRMS`, so no figure here
is comparable with the 52.6 % above.

> **Do not compare the 78.9 % below with the 52.6 % above.** They are different
> quantities, not two arms of one experiment: the first superimposes the pose
> before measuring and the second does not. Read side by side they would suggest
> that keeping ions *improves* the success rate by 26 points, which is not
> something anyone measured. The only honest comparison for the ions arm is
> against the 78.9 % default arm of the same 2026-12-06 run, which is what this
> subsection does. It is kept because the conclusion it
reached — that ion handling is not the explanation for the metalloprotein
misses — was about which receptors changed at all, which the metric does not
affect.

On 2026-12-06, `--keep-ions` gave **the same 78.9 %** (15/19). It changed only
the four receptors that actually contain metal (1F8D, 1HFS, 1SLN, 4TMN), and of
the two that missed, neither crossed the line:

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

- **Nine of nineteen complexes did not recover the crystal pose**: 1SLN
  (7.82 Å), 1Q8T (7.64 Å), 1PS3 (5.82 Å), 2BRB (5.66 Å), 1F8D (4.76 Å), 1H23
  (4.52 Å), 2GSS (3.16 Å), 10GS (2.92 Å) and 1LOL (2.81 Å). Two of the nine
  land in 2–3 Å, which the UI labels "marginal" — close enough to look
  plausible on screen and still wrong by the standard criterion. **A user
  cannot tell a 2.6 Å pose from a 1.2 Å pose by its score**, and until
  2026-12-30 this page could not tell a mis-oriented pose from a correct one
  either.
- **Three of the nine are in the right place and pointing the wrong way**:
  1F8D, 1H23 and 1Q8T sit within ~1 Å of the crystal ligand's centroid (0.56,
  0.61 and 1.05 Å) and are wrong by rotation. This class of failure was
  invisible before #281, because superimposing the pose first removes exactly
  the error that defines it.
- **Ion handling does not explain the metalloprotein misses** — on the
  2026-12-06 measurement, which is the only one that ran the `--keep-ions` arm
  (see above). That arm has not been re-run under the current metric, and
  2026-12-30 changes which complexes need explaining: 4TMN, a metalloprotein,
  is now a pass, while 1SLN is now the set's worst pose at 7.82 Å. We do not
  have an explanation for the nine. 1H23 has no metal at all — its heteroatoms
  are the ligand plus N-acetylglucosamine glycosylation.
- **Meeko receptor preparation failed on 4 of 19 receptors on 2026-12-30**
  (1E66, 1GPK, 1H23, 1HNN), and every one of them was caught by ADFR's
  `prepare_receptor` rather than falling through to Open Babel. **No receptor
  in this run was typed by Open Babel**: the split was **15 Meeko, 4 ADFR, 0
  Open Babel**, recorded per complex in `receptor_prep_tool`, and all 19
  receptors were protonated by PDBFixer. On 2026-12-06 *five* receptors failed
  Meeko (1BCU, 1E66, 1GPK, 1H23, 1HNN) and all five fell to the lowest-fidelity
  OpenBabel typing (the "🟠 OpenBabel" prep badge), because the middle tier was
  not installed — see the next bullet. 1BCU now succeeds with Meeko, which is
  the one prep difference beyond the tier change. The original failures were
  8 RDKit `AtomValenceException`s and 2 "no template matched for residue"
  errors, all after PDBFixer prep. One of the nine pose failures (1H23) is
  among them; with n = 1 that is an observation, not a demonstrated cause, and
  1H23 missed under both preparation paths.
- **The ADFR middle tier was missing when the 2026-12-06 numbers were
  measured, and this caveat is now retired.** Back then `prepare_receptor`
  exited 127 ("No such file or directory") on every attempt, so there was no
  second-chance toolchain: each Meeko failure went straight to OpenBabel. The
  code is written for a three-tier Meeko → ADFR → OpenBabel fallback and the
  image of 2026-12-06 had two of the three.

  **This page used to say "treat 78.9 % as a floor on this set rather than as
  the current number", because the figure was measured on a weaker preparation
  path than the product ships. That has now been measured instead of
  asserted, and the caveat was right:** re-measured on the current image under
  the *old* metric, this set scores **89.5 %**, not 78.9 % — the B row of
  [the separation above](#why-526--replaces-789--the-change-separated). The
  preparation path was worth +10.6 points. The published figure fell anyway,
  to 52.6 %, because the metric changed at the same time and cost more than the
  preparation gained. **Do not read 52.6 % as a floor of the same kind.** It is
  measured on the shipped preparation path, and the only reason to expect it to
  move is new work on pose accuracy, not a known-stale input.
- **No missing-residue loops were rebuilt on this set** (0 gaps), so the
  loop-modelling path is exercised by unit tests but **not** measured here.
  7 implausible terminal OXT placements were corrected.
- **This is self-docking, the easiest honest test.** The box is centred on the
  crystal ligand, and the receptor is the structure that ligand was solved in.
  Prospective docking into a different structure of the same protein
  (cross-docking), or into a predicted pocket, is materially harder and is
  not measured here.
- **n = 19 is small, and it is 13 proteins, not 19.** The 95 %
  **Clopper-Pearson** ("exact") interval on 10/19 is **28.9–75.6 %**; the
  Wilson score interval, for anyone recomputing with it, is 31.7–72.7 %. (On
  the withdrawn 15/19 those intervals were 54.4–93.9 % and 56.7–91.5 %.) An
  earlier version of this page printed "roughly 56–93 %", which was neither: it
  took Wilson's lower bound and Clopper-Pearson's upper, and so was narrower
  than the exact interval at both ends. Both intervals assume 19 independent
  trials, and these are not: the 19 come from **13 distinct proteins**, five of
  them represented more than once (see [The redocking set](#the-redocking-set)).
  Complexes of one protein share its pocket and its preparation, so the real
  uncertainty is wider than either interval says. Clopper-Pearson's extra width
  over Wilson is the discreteness of the binomial, **not** an allowance for that
  clustering, and should not be read as one. Treat 52.6 % as "Vina self-docking
  recovers the crystal pose on about half of these 13 proteins in this app's
  pipeline", not as a precise figure and not as a rate for proteins outside the
  set, and do not compare it with a published CASF number computed on 195 or
  285 complexes. **The interval is wide enough to contain the 70 % release
  floor** (see [What each gate actually checks](#what-each-gate-actually-checks)):
  the measurement does not rule the floor out, it simply no longer meets it.


## Results — screening power (2026-12-26)

Command: `./scripts/run-validation-benchmark.sh --screening`, in a clean
workspace. Complete records in
[`docs/validation/2026-12-26/`](validation/2026-12-26):
`screening_results.json`, `screening_results.csv`, `screening_summary.md`.
Machine-readable: [`docs/validation/latest.json`](validation/latest.json).
Environment: Vina 1.2.7, Meeko 0.7.1, RDKit 2025.09.6, Open Babel 3.2.1,
Python 3.11.18, Linux x86_64 (WSL2), CPU only. 1 416 compounds across 3
targets, 23.9 hours of VM-active time.

**The headline: on this set AutoDock Vina ranks actives barely better than
chance, and on one of the three targets worse than chance.**

| Target | Prep | Scored | Actives | ROC-AUC | EF@1 % | EF@5 % | BEDROC α=20 | random BEDROC |
|---|---|---|---|---|---|---|---|---|
| ca2 (1G52) | ADFR | 456/457 | 20 | **0.481** | 0.00 | 0.00 | 0.035 | 0.075 |
| cdk2 (6GUK) | Meeko | 483/484 | 20 | 0.633 | 0.00 | 0.97 | 0.066 | 0.074 |
| thrombin (1OYT) | Meeko | 475/475 | 20 | 0.660 | 4.75 | 0.99 | 0.159 | 0.074 |
| **Mean** | | | | **0.591** | **1.58** | **0.65** | **0.087** | |

Read the random-BEDROC column next to the measured one. BEDROC's random
expectation is **not** 0.5 — at these actives fractions and α = 20 it is about
0.075 — so ca2 (0.035) and cdk2 (0.066) have *worse than random* early
enrichment, and only thrombin (0.159, about 2× random) does better.

There is no pooled across-target AUC, deliberately: see
[Protocol — screening power](#protocol--screening-power).

### What these numbers mean for a user

A chemist's question is "if I screen a library and take the top 1 %, how many
more actives do I get than picking at random?" On this set the answer is:

- **ca2 and cdk2: none at all.** EF@1 % is exactly 0.00 for both, which is not
  a rounding artefact — the 1 % cut is 5 compounds, and **not one of the top 5
  is an active** on either target. The ceiling, had all five been actives,
  would have been about 23.
- **thrombin: 4.75**, which means one active in the top five. Real, modest,
  and from a single compound.
- **EF@5 % is below 1.00 on all three targets** (0.00, 0.97, 0.99). Below 1.00
  means the top 5 % is *depleted* of actives relative to the library as a
  whole. Averaged, 0.65. On this set, triaging by Vina score would have left a
  chemist slightly worse off than not triaging at all.

An AUC near 0.6 with an EF@1 % near zero is a coherent picture rather than a
contradiction: the ranking carries a little signal across the whole list and
none at all where a screening user actually looks.

### Where it does worse

- **ca2 is below chance (0.481), and it was predicted to be before the run
  finished.** Carbonic anhydrase II inhibition is dominated by direct
  sulfonamide-to-zinc coordination, and **Vina's scoring function contains no
  metal-coordination term**. It is being asked to rank binders by the one
  interaction it cannot represent. The geometry shows the same thing from the
  other side: 61 of the 66 poses examined put an atom within 4 Å of the
  catalytic zinc, and the closest approach across them is 1.50 Å — *shorter*
  than a real Zn–N/O coordination bond, because the contact is being scored
  sterically rather than as coordination. The zinc is present and the poses
  find it; the function cannot score it.
- **Two of three targets have EF@1 % of zero.** See above. This is the number
  a virtual-screening user cares about most and it is the worst one here.
- **The decoys are harder than DUD-E's.** Every decoy is a real, drug-like
  molecule that crystallised with *some* protein, property-matched to an
  active and below ECFP4 Tanimoto 0.35 to all of them. They are not random
  purchasable compounds. That legitimately depresses enrichment — and it is an
  explanation of the difficulty, **not an excuse for the number**. Do not
  compare these figures with published DUD-E AUCs; see
  [Where the compounds come from](#where-the-compounds-come-from-and-what-they-are-not).
- **"Active" here has no affinity threshold.** A ligand that crystallised at
  100 µM counts the same as one at 1 nM, so part of what is being asked of the
  scoring function is to rank weak binders above plausible non-binders. That
  is harder than the question DUD-E asks.
- **n = 3 targets, 20 actives each.** This says "Vina's enrichment on this app's
  pipeline is weak on these three targets". It does not support a general
  claim about the product, and it must not be quoted as one.
- **One target was prepared by a different toolchain.** 1G52 carries mercury,
  Meeko has no covalent radius for Hg and raises, so ca2 alone fell back to
  ADFR `prepare_receptor`, whose own warning concedes atom typing and charges
  may differ. ca2 is also the only target that keeps its metals
  (`prep_ions: keep`); thrombin discards calcium and sodium under the default
  policy. The per-target `receptor_prep` block in the results file records all
  of this. **The weakest target is also the differently-prepared one**, and
  with n = 1 that is an observation, not a demonstrated cause.

### Honest notes on the timing

- **Throughput varied 3.1–4.9× between chunks of the same target.** The cause
  is measured, not guessed: per-chunk seconds-per-compound correlates with the
  chunk's mean heavy-atom count at **r = +0.92** (and with mean rotatable bonds
  at +0.89). Vina costs more on bigger, floppier ligands and the chunks differ
  in what they hold. The competing explanation — the run using more or fewer
  cores at different times — is ruled out by the data rather than argued away:
  `effective_workers` (engine seconds ÷ elapsed) stayed between 0.46 and 0.80
  across all thirty chunks of all three targets.
- **The run was effectively serial, and about 40 % of it was not docking.** An
  effective worker count near 0.6 means engine time was roughly 60 % of elapsed
  time; the rest went to receptor prep, ligand embedding, protonation, pose IO
  and reporting.
- **Two per-compound runtimes were rejected as clock artefacts.** The host
  slept twice mid-run. The pipeline times a compound on a clock that keeps
  running through a VM suspend, while the harness times a chunk with
  `time.monotonic()`, which does not — so the single ligand in flight when the
  machine slept absorbed the whole sleep as its own docking time:
  `cdk2_D_YZV` reported 41 583 s inside a chunk measured at 1 198 s. A compound
  cannot outlast the chunk containing it, so both values are excluded from the
  timing aggregates and named in the results file, with the raw figure left on
  the outcome. Left in, they turned cdk2's 14 s a compound into 100 s. **No
  enrichment number is affected** — scores do not come from the clock.
- **Seconds here are VM-active seconds, not elapsed time**, for the same
  reason. The run reports 23.9 hours; it spanned rather more than that.
- **No performance floor is set from this run**, and none ever will be: a
  per-chunk figure cannot found a per-run gate. A floor was measured separately
  on 2026-12-28 from repeats of a *fixed* compound cut — see
  [Results — screening wall clock](#results--screening-wall-clock-2026-12-28)
  and [What each gate actually checks](#what-each-gate-actually-checks).

### What would make this number better, and what would not

Honest about our own position: we have measured a weak result and we are not
going to present tuning as a fix.

- **A metal-aware scoring function** would be the right answer for ca2. Vinardo
  does not add a coordination term either; GNINA's CNN rescoring might, and
  **GNINA remains unmeasured** — see [Not yet measured](#not-yet-measured).
- **Consensus ranking across scoring functions** is now in the product and is
  not measured here. The harness takes the score column by name, so
  `--score-column consensus_score` will measure it without any change to this
  code.
- **Raising exhaustiveness** is unlikely to help: this is a scoring-function
  limitation, not a search failure. The poses find the zinc.
- **Dropping ca2 from the set would improve the mean and would be dishonest.**
  It stays.

<!-- RESULTS:END -->

## Results — screening wall clock (2026-12-28)

Measured for this document, on a quiet machine, to replace the null performance
floor the screening run above could not support. **These figures are from a
separate run and are not the 2026-12-26 run's**; nothing above has been changed.
Reasoning in
[`docs/decisions/SCREENING_TIMING_BASELINE.md`](decisions/SCREENING_TIMING_BASELINE.md).

Protocol, identical on every repeat:

```
python scripts/run_screening_benchmark.py --set pdb_ccd_screen_v1 \
    --targets cdk2 --limit 40 --engines vina --exhaustiveness 8 --seed 42 --fresh
```

| repeat | elapsed | s/compound |
|---|---|---|
| 1 | 361.2 s | 9.03 |
| 2 | 359.9 s | 9.00 |
| 3 | 362.0 s | 9.05 |
| 4 | 363.0 s | 9.08 |
| 5 | 362.7 s | 9.07 |

**Median 9.05 s/compound, range 9.00–9.08 — a run-to-run spread of 1.01×.**
Five repeats, none voided. No mean is published.

- **Machine:** Windows 11 host, Docker Desktop WSL2, image
  `docking-pro:1.0.4-dev` (`sha256:4e597251b3e5…`), **8 cores visible to the
  container** of 16 logical host cores, tree mounted at `/app`.
- **What else was running:** the long-lived `docking-pro-api` service, up and
  idle. Nothing else; `docker ps` checked before each repeat and never during
  one.
- **Both clocks were reconciled either side of every repeat.** Monotonic and
  wall agreed to under 0.03 s against a ~5.6 s tolerance, and the host's own
  clock put each repeat 1.3–1.8 s longer than the container's monotonic —
  container start and teardown, outside the measured interval. A repeat whose
  clocks disagree is discarded, not corrected; none had to be.

### Why 1.01× here and 3.1–4.9× above

They are not the same measurement. The spread above is **between chunks of one
run**, and those chunks held different molecules — per-chunk throughput tracked
mean heavy-atom count at r = +0.92. That is the library's chemistry, not the
code or the machine. Holding the compound set fixed removes it, and what is left
between runs of the *same* 40 molecules is 1 %.

### What this floor does not cover

- **The full three-target run.** It took 86 117 s on 2026-12-26, so the three
  repeats a median needs are roughly three days of exclusive machine time. Not
  measured, not gated, and closing the gap costs machine days rather than a
  better harness.
- **Any regression smaller than about 5×.** A 2× slowdown passes cleanly. That
  is the price of a ceiling that never fires on a busy afternoon.
- **Other hardware.** Never measured on a GitHub-hosted runner.
- **Correctness.** A wall-clock ceiling is indifferent to whether the poses are
  right; the enrichment and determinism gates are what guard that.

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
> screening power is measured separately and on a proper set — see
> [Results — screening power](#results--screening-power-2026-12-26), which
> postdates this probe. The consensus column below has **not** been run
> against that set; the harness takes the score column by name, so
> `--score-column consensus_score` would measure it.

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
is why the column sits next to the rank rather than in a sidecar.

Where the consensus columns live: `Consensus_Rank`, `Consensus_Engines`,
`Rank_Disagreement`, `Consensus_Score` and `Consensus_Method` are written to the
run's `results/docked_poses/<target>/<target>_screening_results.csv` and are
reachable through the Python API. They are **not** in the exported CSV, the Excel
workbook, the PDF report, the `/results/export` payload or the results table.
An earlier version of this page implied they were. Consensus is off by default
and every exported column is filled on every row, so exporting them would ship
five permanently-empty columns to nearly every run; the reasoning, and what would
earn them a surface, is in
[decisions/DERIVED_COLUMN_SURFACES.md](decisions/DERIVED_COLUMN_SURFACES.md).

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

Runs a four-complex redocking subset **twice on one machine**, in two clean
workspaces, at identical settings, and fails if **any** RMSD differs at three
decimals.

This is the cheap half, and deliberately the half that runs per PR. It checks
**same-machine repeatability** and nothing wider: that is what the three
separate fixes to nondeterministic receptor preparation earned, shown on the
2026-12-06 pair (see
[Reproducibility](#reproducibility-and-what-had-to-be-fixed-to-get-it)).
Repeatability across machines, loads and configurations has not been
established, and this gate does not test it. A dependency bump can destroy
same-machine repeatability in one line, and only a repeat run can see that.
~15 minutes.

The gate pins `--n-cpu 1`: AutoDock Vina is only bit-reproducible for a given
seed when single-threaded, so without it the gate would fail on thread
scheduling rather than on a real regression. It also fails when the two runs
evaluate *different* complexes — a run that silently dropped one would
otherwise agree trivially on the rest.

**It does not give an accuracy verdict either**, for the same reason, and this
was found by running it rather than by reading it. Over 4 complexes, 3 of
which produce an RMSD, the only achievable success rates are 0, 33, 67 and
100 %, so the 70 % floor cannot be met short of perfection; and the set's one
ligand-less entry (1A30) takes the evaluated fraction to 0.75 against a 0.9
floor whenever it is drawn. On a clean tree the gate failed on both. Those are
arithmetic, not regressions, and a gate that fails every PR for a reason no
author can fix is a gate people learn to ignore. The accuracy floors now apply
only to runs of at least 20 complexes and report *skipped* below that.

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
| `redocking.vina.success_rate` | Below 70 % — **the 2026-12-30 measurement of 52.6 % does not meet this floor; see the note below** — full set only |
| `redocking.vina.median_rmsd` | Above 1.6 Å — **the 2026-12-30 measurement of 1.65 Å does not meet this floor either** — full set only |
| `redocking.vina.evaluated_fraction` | Fewer than 90 % of complexes produce an RMSD — full set only |
| `redocking.vina.accuracy` | Reports *skipped* on a run of fewer than 20 complexes: on a handful the figures are too coarse to carry a floor |
| `redocking.determinism.rmsd_drift` | **Any** complex differs between two runs at three decimals |
| `redocking.determinism.same_complexes` | The two runs did not evaluate the same complexes |
| `redocking.performance.seconds_per_complex` | Above 5× the measured 33 s — but **only** for a run made at the baseline's own settings. The gate compares the run's recorded docking parameters against the ones in the floors file and skips, naming the differences, when they do not match |
| `screening.<engine>.mean_roc_auc` | Below 0.50, i.e. the mean stops beating chance (measured 0.591) |
| `screening.<engine>.worst_roc_auc` | Any single target below 0.40 — a mean must not hide a target at chance (measured worst 0.481, which is *already* below chance; the floor sits under it deliberately) |
| `screening.<engine>.mean_ef_1pct` | **Not set.** Measured 1.58, but that is the mean of 0.00, 0.00 and 4.75, and the 4.75 is one active inside a five-compound cut. One compound moving one rank takes it to zero, and the screening run is not bit-reproducible, so a floor here would fire on noise rather than regression |
| `screening.<engine>.scored_fraction` | More than a tenth of the library never produced a score |
| `screening.performance.seconds_per_compound` | Above 45.2 s, i.e. 5× the median 9.05 s measured on 2026-12-28 — but **only** for a run of the cdk2 40-compound cut at exhaustiveness 8. The gate compares the run's set, targets, per-target cut *and* docking parameters against the floors file and skips, naming the differences, when any of them differ, because seconds per compound depends on which molecules a run holds. The **full three-target run is not gated for wall clock** |

The gate is itself tested, including that it fails: `tests/test_release_gate.py`
feeds it below-floor results and injected RMSD drift and asserts a non-zero
exit. A gate nobody has seen fail is not a gate.

> **Two redocking floors are currently not met, deliberately.** The 2026-12-30
> re-measurement gives 52.6 % against a 70 % success-rate floor and a median
> RMSD of 1.65 Å against a 1.6 Å ceiling. **Both floors are unchanged.** Lowering
> a floor to accommodate a new measurement is a decision with a date and a
> reason, not a number edit, and the decision taken on 2026-12-30 was to leave
> them failing rather than to re-floor. So a full-set benchmark run through
> `scripts/check_release_gates.py` now reports a failure, which is the intended
> behaviour and the point at which a human sees it.
>
> This does **not** turn `scripts/merge-check.sh` red. `check_release_gates.py`
> takes a run's own results as input rather than reading
> [`latest.json`](validation/latest.json), and the suite's release-gate tests
> exercise the gate's *logic* against synthetic payloads. The failure appears
> only when someone runs the gate against a real full-set benchmark.
>
> Note the floors are not *excluded* by the measurement: 70 % sits inside the
> 95 % Clopper-Pearson interval 28.9–75.6 %, near its top. The failure is
> against the point estimate.

## Not yet measured

Measured now, and no longer on this list: **screening power** — see
[Results — screening power](#results--screening-power-2026-12-26). What follows has still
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

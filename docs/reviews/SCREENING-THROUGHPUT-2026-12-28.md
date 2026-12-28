# Screening throughput: fan-out measured, and it loses at 8 cores

**Conclusion: at 8 container cores, running several compounds at once cannot pay.
Unproven at 16, and not provable from inside this container.** A working implementation exists on branch
`claude/bold-greider-915b1b` (commit `6469980`, deliberately unmerged). Nothing in
this document changes any docking parameter, so no recorded release floor is
affected by it.

## Scope: this is a container result, and the host is untouched

**The finding below is measured at 8 CPU cores. Nothing in this investigation could
reproduce or refute the 16-core host figure that motivated the work, and a later
reader must not read "fan-out cannot pay" as settled for the host.**

The 281-799% CPU that started this was measured **outside the container**, on the
16-core host. Docker Desktop's WSL2 VM exposes **8** cores to the container, so
`multiprocessing.cpu_count()` is 8 in every arm here and the idle capacity the
defect describes — roughly half of a 16-core machine — simply cannot appear in
these measurements. The two are different machines. Confirming or killing the
host case needs a host-side run or Docker's CPU limit raised; neither was
attempted, by decision, and both remain open.

What the arms do settle: at 8 cores, fan-out loses, and it loses for reasons
(inter-process contention on a resource that is not cores) that *might or might not*
have slack on a 16-core box. The contention penalty is the part that would have to
be re-measured there, not the fixed per-worker cost.

## The defect this started from

Measured on the 16-core **host**, 2026-12-26: the container holds exactly one Vina
worker at a time. `resolve_cpu_count(None)` hands every core to Vina, which
parallelises the Monte Carlo search inside *one* docking, while the serial
per-compound work either side of it does not parallelise at all. CPU sat at
281-799% of a possible 1600%; memory 848 MB of 11.7 GB. Half the machine idle.

The proposed lever: dock several compounds concurrently with fewer threads each,
`workers x threads ~ cores`. Not exhaustiveness and no other docking parameter --
`release_floors.json` compares runs whose docking parameters match on every key, so
changing one voids every historical floor.

## Method

Fixed set: the first 24 compounds of the repo's own
`src/docking_pro/validation/benchmark_sets/pdb_ccd_screen_v1.json`, cdk2 target
(mean heavy atoms 24.04), prepped once and shared byte-for-byte by every arm.
Receptor `test_data/smoke_test/1HSG.pdb` (clean -> PDBFixer -> meeko), box from the
MK1 co-crystal ligand. exhaustiveness 16, num_modes 9, energy_range 3.0,
min_rmsd 1.0, seed 42, Vina. Image `docking-pro:1.0.4`, tree mounted at `/app`,
`-p no:randomly`, a private `DOCKING_PRO_ROOT` and `TMPDIR` per arm so no arm
inherits another's receptor maps.

**Ran-alone record.** Every arm and the probe were gated: `docker ps` checked clear
of everything but the idle `docking-pro-api` service before starting, then polled
throughout, and each labelled `RAN ALONE: yes/no`. All four arms and the probe
reported `yes`. An earlier set of arms was **discarded** because
`suite-verify-117` started two minutes before the baseline; a baseline measured
under load makes every speed-up derived from it wrong, so nothing from that set is
reported here.

## The arms

| arm | split | elapsed | vs main | ran alone |
|---|---|---|---|---|
| before_main (`1301f91`) | 1 worker x 8 threads | 244.3 s | 1.00x | yes |
| after_w1 | 1 x 8 | 245.2 s | 1.00x | yes |
| after_auto | 2 x 4 | 265.6 s | **0.92x — slower** | yes |
| after_w4 | 4 x 2 | 299.9 s | **0.81x — slower** | yes |

`after_w1` is the control: the refactor by itself costs 0.4%.

## It is not a scoring change

Per arm, against main: **240 affinity values** (`best_affinity` plus all nine modes
per compound) and **5805 pose coordinates** parsed out of the docked PDBQT files.
**Maximum absolute difference 0** on every arm, scores and coordinates alike. Vina's
output does not depend on thread count at a fixed seed. That half of the question is
settled and needs no re-testing.

## Why it loses

### Vina's search does plateau — within one process

Same seed, same three fixture ligands, measured alone at each thread count:

| threads | map build | 3 ligands | per ligand | vs 8 threads |
|---|---|---|---|---|
| 8 | 2.6 s | 21.6 s | 7.20 s | 1.00x |
| 4 | 2.4 s | 29.4 s | 9.82 s | 1.36x (perfect would be 2.00x) |
| 2 | 2.6 s | 44.7 s | 14.89 s | 2.07x (4.00x) |
| 1 | 2.6 s | 86.5 s | 28.84 s | 4.00x (8.00x) |

Half the threads cost only 1.36x the time, so this curve predicts a 2-way split
should win **1.47x** and a 4-way **1.93x**. The arms measured 0.92x and 0.81x.

**The single-process curve is not the curve that decides the lever.** This was the
probe's own error and it is worth recording: thread counts inside one process and
concurrent worker processes are different axes, and only the second one answers the
question.

### Concurrent processes contend on something that is not cores

Per-ligand `runtime_seconds` recorded by the arms themselves, mean over 24:

| arm | split | mean s/ligand | same threads, alone | inflation |
|---|---|---|---|---|
| before_main | 1 x 8 | 10.03 | 7.20 | 1.39x |
| after_auto | 2 x 4 | 19.60 | 9.82 | 2.00x |
| after_w4 | 4 x 2 | 34.96 | 14.89 | 2.35x |

The 1.39x on the baseline is a composition offset, not contention: the probe used
three light ligands, the arms all 24. Net of it, concurrent workers slow each
other's search by **1.44x at two workers and 1.69x at four**, beyond anything the
thread count explains. Each worker is a separate process holding its own copy of the
receptor grid; four copies do not fit the machine the way one does.

### And each worker carries a fixed cost

Wall time minus parallel search time: 3.5 s at one worker, 30.3 s at two, 90.2 s at
four — about **27 s per extra worker**: a fresh interpreter, its imports over a
Windows bind mount, and its own map build.

**The map build is 2.6 s of that.** The first hypothesis for the regression was
duplicated map computation, inferred from an 18.5 s/shard residual. Measurement
refuted it: maps are ~3% of the per-worker cost, and hoisting the grid out of the
workers would not have rescued the lever. That change was written and then stripped
rather than shipped unmeasured.

## What would have to be true for fan-out to win

- **More cores than Vina can use.** The original 281-799% of 1600% is idle capacity
  an 8-core container cannot reproduce — the figure was taken on the host, and no
  arm here could either confirm or contradict it. A 2 x 8 split on 16 cores might
  consume it, if the contention measured above has slack there. **Untested and
  untestable from inside this container.** Needs a host-side run or a raised Docker
  CPU limit; neither was attempted, by decision.
- **Much larger batches.** The ~27 s/worker is fixed and amortises — 12% of wall
  time at 24 compounds, ~1.2% at 240. The contention penalty is proportional and
  does **not** amortise. At infinite batch size the ceilings are
  `2 / 1.36 / 1.44 = 1.02x` for 2 x 4 and `4 / 2.07 / 1.69 = 1.15x` for 4 x 2. A 15%
  ceiling at best, negative at realistic sizes.
- **The contention relieved** — workers sharing one grid instead of each holding a
  copy. A much larger change than hoisting the build, and unjustified until the
  16-core case says there is something to win.

## What is on the unmerged branch

`claude/bold-greider-915b1b`, commit `6469980`, **not for merge**:

- `resolve_screening_concurrency()` in `pipeline_utils.py`, with
  `DEFAULT_SCREENING_WORKERS = 1` — exactly main's behaviour. The split is reachable
  by the `screening_workers` workflow setting or `DOCKING_PRO_SCREENING_WORKERS`.
- Round-robin sharding and concurrent worker dispatch in `docking_engine.py`, each
  shard with its own `map_cache_suffix` (sharing one would race: each worker deletes
  stale maps matching its prefix before writing).
- The setting lives in `workflow`, never in `docking_params`, so it cannot enter the
  protocol identity that the cache fingerprint and the release floors compare on.
- A test guarding the default constant, so raising it without re-running the arms
  above cannot pass quietly.
- A pinned `n_cpu` keeps the single-worker behaviour it always had: `n_cpu=1` caps
  what a run may take of the machine, and deriving a worker count from it would hand
  that run many times the CPU it asked for.
- `MAX_SCREENING_WORKERS` now binds an explicit override too, not only the automatic
  path; before that fix an override of 1024 would have spawned 1024 interpreters.
  **Branch-local, and not a defect on `main`:** that constant, `DEFAULT_SCREENING_WORKERS`
  and `screening_workers` exist nowhere in `src/` on `main`, so there is no override to raise
  and nothing here to extract as a fix. Read as a statement about the product rather than
  about this branch, the sentence above invites a chat to go after a bug that is not there —
  the trap `CLAUDE.md` records as of #195.

If anyone gets 16 cores into the container, the implementation is there and the arms
in this document are the comparison to re-run.

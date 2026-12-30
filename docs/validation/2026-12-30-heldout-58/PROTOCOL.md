# Held-out 58: the protocol, registered before the run

**Status: registered and corrected once, not yet run.** This file exists so the configuration is
frozen in advance and in the tracked tree, which is the condition the split file
itself attaches to the run: *"The benchmark itself, run ONCE, after the levers
are chosen."* Written before the window opens, so a mistake in it is visible
while it is still free to fix.

Registered at commit `d773c1d` (`d773c1d2dfe34b04bec98e37bb2b940f681ad1b4`),
2026-12-30, by the chat in worktree `heldout-58-benchmark-f0a94c`.

## 1. What runs, exactly

One command, once:

```
python scripts/run_pose_levers.py dock \
  --arm heldout58 \
  --subset held-out \
  --held-out-authorisation heldout58-2026-12-30 \
  --workspace workspaces/_heldout58 \
  --out-dir workspaces/_heldout58/arms
```

Then three post-passes that **re-dock nothing** — they read the poses already
on disk, exactly as the three tuning arms were finished:

```
python scripts/run_pose_levers.py remeasure --arm heldout58 --workspace workspaces/_heldout58 --out-dir workspaces/_heldout58/arms
python scripts/run_pose_levers.py rescore   --arm heldout58 --engines vinardo --workspace workspaces/_heldout58 --out-dir workspaces/_heldout58/arms
python scripts/run_pose_levers.py validity  --arm heldout58 --workspace workspaces/_heldout58 --out-dir workspaces/_heldout58/arms
```

**Corrected 2026-12-30, before the run: in the container, not on bare WSL.**
This file first said the run goes through `wsl.exe -d Ubuntu`, which was wrong.
The three tuning arms record `in_container: "True"` in their `run_location`
key, and their README says each leg "runs in `docking-pro:1.0.4-dev` with the
tree mounted at `/app`". So this run goes in the same image, the same way, or
the comparison to the tuning arms is a comparison of two toolchains:

```
docker run --rm --name heldout58-a868e5c6-dock \
  -v "$(cygpath -w "$PWD")":/app -w /app \
  docking-pro:1.0.4-dev \
  sh -c 'python scripts/run_pose_levers.py dock --arm heldout58 --subset held-out \
         --held-out-authorisation heldout58-2026-12-30 \
         --workspace workspaces/_heldout58 --out-dir workspaces/_heldout58/arms'
```

Mounted at `/app` because anywhere else splits the code from the project-root
files and `tests/conftest.py` refuses to start. From Git Bash both
`MSYS_NO_PATHCONV=1` and `MSYS2_ARG_CONV_EXCL='*'` are needed, which is why the
host side of `-v` converts itself with `cygpath -w`. The container will read
`(unhealthy)`: every image here probes `http://127.0.0.1:8000/health` and a
container running the benchmark serves nothing, so that status is decorative by
construction and says nothing about the leg.

A separate `--workspace` and `--out-dir` from the lever arms on purpose:
`report` globs its out-dir, and a held-out arm sitting beside the tuning arms
would be summarised into the same table as though it were a lever.

**No `--limit`, no `--only`, no second arm, no repeat.** The CLI now refuses
both flags on this subset rather than honouring them, because a partial run
spends the set's independence as finally as a whole one does and "just the
first five, to check the harness" is the most plausible way it gets spent by
accident.

## 2. Settings: the product's shipped defaults, no overrides

Every docking parameter is `DEFAULT_DOCKING_PARAMS` as committed at `d773c1d`,
and every workflow setting is `DEFAULT_WORKFLOW`, with **no** `--dock-overrides`,
`--prep-overrides` or `--workflow` on the command line. That is the point of the
figure: it is what a professor's own install does, not what this harness can be
tuned into doing. The values the arm will record:

```json
{"docking_mode": "standard", "exhaustiveness": 16, "num_modes": 9,
 "energy_range": 3.0, "min_rmsd": 1.0, "num_conformers": 20,
 "random_seed": 42, "n_cpu": null, "dock_timeout_s": 900,
 "scoring_engine": "vina", "cnn_scoring": "rescore", "cnn_model": "default"}
```

```json
{"results_policy": "additive", "physiological_protonation": true,
 "physiological_ph": 7.4, "prep_waters": "remove", "prep_ions": "remove",
 "prep_cofactors": "remove", "prep_rebuild_missing_loops": true,
 "prep_complete_side_chains": true, "max_protonation_states": 2,
 "protonation_dominant_only": false, "tautomer_enum": false,
 "max_tautomers": 3, "stereo_enum": false, "max_stereoisomers": 8,
 "stereo_only_undefined": true, "cloud_backend": "local",
 "pre_dock_filter_pains": true, "pre_dock_filter_sa": true,
 "pre_dock_max_sa": 6.0, "required_hbond_residues": [],
 "post_dock_enforce_hbond": false, "allow_flexible_rigid_fallback": false,
 "run_enable_flexible": true, "run_enable_plip": false,
 "run_force_reprotonation": false, "run_report_current_only": true}
```

Plus the two box settings the harness adds, at their defaults:
`padding_angstrom: 6.0`, `box_offset_angstrom: 0.0`, `force_cubic_size: null`.
Box centred on the co-crystal ligand, which is redocking's definition and is
the same box the three tuning arms used.

`n_cpu: null` means Vina takes every core it can see, and Vina seeds its random
stream per thread — so this is the one input that can move a pose while every
version string stays equal. The arm records `effective_n_cpu`; **it is recorded,
not controlled**, and the run must therefore hold the suite lock alone.

`random_seed: 42` is the shipped default and is what makes this reproducible in
principle. It is not a choice made for this run: arm `seed7` on the tuning half
(2026-12-30) exists precisely because the seed was questioned there, and the
answer was that a different seed makes the levers no better.

### Why the rescore and validity passes are not a tuned setting

`vina_top` — the published figure — is the **first mode of the Vina ensemble**,
which is fixed the moment docking ends. The Vinardo rescore and the PoseBusters
validity pass cannot change it; they only populate the other columns, including
the `oracle` ceiling, so the per-complex table can say whether selection or
search is the binding constraint. Running them costs nothing in independence
and is what makes this arm comparable to the three tuning arms.

## 3. The figure this publishes

**`vina_top` top-1 success: RMSD < 2.0 Å against the crystal pose**, with an
**exact Clopper-Pearson 95 % interval, estimator named** — computed by
`pose_levers.clopper_pearson_interval`, the house estimator, not reimplemented.

**The headline policy is pre-registered here, before any number exists:
`vina_top`**, the shipped Vina ranking. The harness scores six policies in one
pass, and publishing "consensus does better on held-out" after seeing the
numbers would be choosing a lever on the held-out set — the one thing this
split exists to prevent. The other five are reported as a ceiling and as
post-hoc scores that **choose nothing**. `oracle` is explicitly not a usable
policy: it reads the answer.

### The denominator is 58

The headline is **`n_pass` / 58**. `score_policy` divides by `n_evaluated`,
which excludes errored and no-ligand complexes, and that rate is reported
**beside** the headline, labelled, with every excluded id and its status — but
it is not the published sentence. "X % on the held-out 58" over a denominator
below 58 is a false sentence, and an `error` row is a pipeline failure: for the
claim *a professor installs this and docks*, it is a miss, not an exclusion.
The interval is computed on n = 58.

This is a change from how the tuning numbers were reported, and the change is
deliberate: `summary.json` publishes 17/**35** (48.6 %) because `1Q8U` errored
out of a 36-complex arm. So the README must compare like with like — both
halves in both forms, never 58-denominated against 35-denominated.

A `no_native_ligand` row on *this* set would be an **anomaly, not an
exclusion**: `build_pose_benchmark_set.py` records `expected_native_ligand`
for all 94 entries at build time, so a held-out complex returning no ligand
means the set file and the harness disagree, and that is a finding to report
rather than a row to drop.

The denominator is reported next to `n_protein_systems`, which for this half is
**58 systems for 58 complexes, one each** — the property that makes a binomial
interval defensible here and does not hold on the tuning half. It is **not** a
clustering correction, and neither is Clopper-Pearson: its width comes from the
discreteness of the binomial.

### The seed sentence goes beside the figure, not in a methods tail

This run is **one draw at the shipped seed**, and the interval does not cover
that. Measured on the tuning half and committed in `summary.json` (#298):

| arm | `vina_top` | `oracle` |
|---|---|---|
| `baseline`, seed 42 | 48.6 % (17/35) | 71.4 % (25/35) |
| `repeat`, seed 42 | 48.6 % (17/35) | 71.4 % (25/35) |
| `seed7`, seed 7 | **34.3 % (12/35)** | 68.6 % (24/35) |

`baseline` and `repeat` agree to the complex and both record
`effective_n_cpu.effective: 8`, so the pipeline is deterministic at a fixed
seed and thread count: the **14.3-point** move is the seed and nothing else,
while the oracle moves **2.8**. The search finds a sub-2 Å pose about as often;
what the seed moves is which pose gets ranked first.

So the figure must carry, beside it: it is measured at the shipped seed, the
shipped seed is the only seed a user gets, and on the tuning half a different
seed moved this same measurement by 14.3 points — which the Clopper-Pearson
interval **does not include**, because that interval covers sampling of
complexes only. Presenting the interval as *the* uncertainty would make the
number unpublishable.

One qualifier of my own, so the seed caveat is not itself overstated: those two
arms are **paired** — same 35 complexes — so 14.3 points is five complexes
flipping, and the swing has its own wide uncertainty. It is a measured property
of the product at the shipped seed, not an estimate of seed variance in
general. Both of those are true at once and the report says both.

`random_seed` stays at the shipped **42**. It is what the professor gets, and
that is the only thing that makes a one-shot number a statement about the
product rather than about a configuration.

## 4. Expected runtime, and what the number rests on

| arm | complexes | wall clock | per complex |
|---|---|---|---|
| `baseline` (tuning, 2026-12-28) | 36 | 1930.4 s (32.2 min) | 53.6 s |
| `repeat` (tuning, 2026-12-30) | 36 | 1654.3 s (27.6 min) | 46.0 s |
| `seed7` (tuning, 2026-12-30) | 36 | 1836.5 s (30.6 min) | 51.0 s |

Read off the three committed arm files, not from memory. At 46–54 s/complex,
58 complexes is **44–52 minutes** — but the honest estimate is **higher**, and
the ticket says 75 minutes, for a reason worth stating: the tuning half's 36
complexes span only **13 protein systems**, so receptor preparation is reused
across the three-ish structures of each system, while the held-out half is **58
systems, one complex each** — 58 distinct receptors, 58 preparations, no reuse.
The held-out ligands are smaller (median 21 heavy atoms against 25), which cuts
the other way. Net: expect 50–75 min, and the ticket will be corrected in place
if it runs long rather than left to look like a death.

**One tuning complex first, inside the same window.** Before the 58, the arm
runs once over a single *tuning* id to confirm by eye that the provenance
fields populate: `effective_n_cpu.effective` an integer, `run_location`
populated, `prep_tool_tally` filled. This is not ceremony —
`baseline_arm.json` has `run_location`, `prep_path_versions` and
`effective_n_cpu` present and **null**, because that arm predates them, and a
null field reads exactly like a recorded one. The levers payload is the better
artefact for an unrepeatable run precisely because it records the thread count
that `benchmark_redocking`'s payload does not, so it has to actually record it.
Cost: about one minute of a 75-minute window, spent on tuning, which is what
tuning is for.

**The run log is committed.** Stdout and stderr are teed to
`run.log` in this directory and committed with the results.
`calculate_docking_rmsd` has three paths of materially different reliability —
template-assigned `CalcRMS`, perceived-bond-order `CalcRMS`, and a coordinate
fallback — and which one produced a given number survives only in a
`logger.warning`. `ligand_chemistry_source` is a proxy, not the answer. A
one-shot run loses whatever it does not write down.

`fail_fast` stays on (the default): a harness that cannot dock the first
complex will not dock 58, and the checkpoint is rewritten after **every**
complex, so an interrupted window leaves usable results instead of nothing.

**What an interrupted window would mean, decided in advance.** Re-docking a
complex this arm already docked is not a second measurement of it, provided
nothing changes: the `repeat` arm on the tuning half re-ran `baseline` at seed
42 and its poses came out **byte-identical**, which is why that arm is kept.
The qualifier matters and is part of this protocol: identical settings,
identical seed, and the same `effective_n_cpu` — 8 in that container — because
Vina seeds its random stream per thread, so a different core count is a
different ensemble even with every version string equal. So if the window dies
mid-run, the arm is restarted **under this same protocol, in the same image,
before the status flip**, and the result is the same measurement rather than a
second one. What is forbidden is re-running it with anything changed, or after
seeing a result — and the docking gate enforces the second of those once the
status records this run.

## 5. The seal, and why opening it this way keeps the property

`refuse_held_out` was not skippable, by design, and could not be: the benchmark
could not run. This branch adds an authorisation path with **two gates that
permit different things** (`pose_levers._authorise_held_out`):

* **Docking gate** (`require_unmeasured=True`, from `run_arm`): opens only
  while `held_out_status` reads `UNMEASURED`. Once this run writes its date and
  commit there, the gate refuses **for good — token or no token**, including
  the token that opened it. So "run it once" becomes a property of the
  committed tree rather than of anybody's memory, which matters because the
  mistake a later chat makes in good faith is re-running the benchmark with the
  string that authorised it the first time. `tests/test_pose_levers.py` pins
  that refusal.
* **Rate gate** (`require_unmeasured=False`, from `summarize_arm`): after the
  flip, it asks whether the payload carries the authorisation the committed
  status actually names. The one published arm does; an arm from another
  machine, an older harness or a hand edit does not. It stays open for that arm
  forever on purpose — a published rate nobody can re-derive from the committed
  file is worse than one nobody checked.

Three properties of this change, stated because each is the kind of thing that
otherwise gets discovered later:

1. **A window exists between this commit and the status flip.** While the split
   still reads `UNMEASURED`, the gates are open to any non-empty token. Nothing
   but this protocol stops a second chat docking the subset in that window.
   `test_before_the_flip_any_token_opens_the_rate_gate` pins it as a known
   shape rather than leaving it to be found. It closes when the run's results
   land.
2. **`subset` is no longer hardcoded to `"tuning"` in the arm payload.** It
   was, and a held-out arm would have labelled itself with the one word that
   says a number must never be published.
3. **`test_held_out_is_declared_unmeasured` will have to change** when the
   status flips — it asserts the literal string `UNMEASURED`. It is not being
   retired: it becomes an assertion that the status records a date and a commit
   and is no longer `UNMEASURED`, which is strictly the stronger claim once the
   run has happened. The reasoning is stated here and will be restated where
   the test changes.

## 6. What this figure does not do

It **does not govern the two release floors** in
`src/docking_pro/validation/release_floors.json`. Those are measured on
`casf2013_core_subset20`, a different set, and two of them are failing by the
owner's decision of 2026-12-30, which this run does not revisit, inform or
override. Nothing in this directory may be read as moving them.

It is also **not** a clustering correction, and the Clopper-Pearson interval is
not one either: its width comes from the discreteness of the binomial. What
makes the interval defensible on this half is the set's construction — one
complex per protein system — not the estimator.

## 7. The comparison this run makes possible, and its known asymmetry

Every accuracy figure this project has is a tuning figure: the published 52.6 %
(10/19), and the tuning half's top-1 and oracle rates. The 19 and the 36
overlap by construction. This is the first figure measured on complexes the
code was not tuned on.

A reader is owed one caveat in advance, recorded here before any result so it
cannot be mistaken for an excuse made afterwards. The split file's own
`stratification_check` has tuning at 25.0 % metal-coordinated against the
held-out half's 13.8 %, so **tuning is the harder half**, and a held-out figure
may read a little high for reasons that have nothing to do with any lever. The
decision document's words: redrawing the split after seeing that would be worse
than saying it.

## 8. Where this protocol came from, and what changed it

Registered at `7d0aa2d`, then corrected twice before the run. Recording the
provenance rather than editing silently, because "the protocol said so all
along" is the shape this project's documented errors take.

* **`1a1222e`, my own correction.** I had written that the run goes through
  `wsl.exe -d Ubuntu`; the tuning arms record `in_container: "True"` and run in
  `docking-pro:1.0.4-dev` mounted at `/app`. Found by reading the arm files
  instead of trusting what I had just written about them.
* **This commit, from the pre-run review** by the held-out oversight session
  (`heldout-58-oversight-41e8e9`): the seed framing, the 58 denominator, the
  pre-registered headline policy, the committed run log, and the one-complex
  provenance pass. Every checkable claim in that review was re-derived here
  before being acted on, not relayed:
  - The seed swing: read out of the committed `summary.json` — 17/35, 17/35,
    12/35 and oracle 25/35, 25/35, 24/35. Correct to the digit.
  - `baseline`'s `docking_params` is byte-identical to
    `DEFAULT_DOCKING_PARAMS` (control: the same comparison on `seed7` returns
    False, differing in `random_seed` alone, so the check can fail).
  - `ARM_DESCRIPTIONS["seed7"]` reads as quoted.
  - The tuning arms' error row is `1Q8U`, one complex, which is where the 35
    comes from.

**One item of the review's sign-off belongs to the other harness.** It signs
off `--fresh` ("the wrapper forces it; leftover workspace state has moved an
RMSD at identical settings"). `scripts/run_pose_levers.py dock` has no such
flag — `--fresh` count 0 in its `--help`, against a control count of 2 for
`--padding`, so the probe can find a flag that is there — and `grep` finds
`--fresh` only in `scripts/run_validation_benchmark.py`. The hazard it names
is real even though the flag is not, so freshness here is a property of the
workspace instead: `workspaces/` does not exist in this worktree at all, so
`workspaces/_heldout58` is created empty by the run. **Checked again at run
time, immediately before the dock**, because an empty-looking directory and a
directory with one stale receptor in it read the same from a protocol. The
one-complex provenance pass therefore uses a *separate* workspace,
`workspaces/_heldout58_dryrun`, so the benchmark's own workspace is untouched
by it.

The review also signed off, and these stay as registered: `--engines vina`
only (GNINA is in neither the CPU image nor the Academic pack); no `--n-cpu 1`,
which would buy reproducibility by measuring a configuration no user runs; no
`--limit`; padding 6.0, exhaustiveness 16, 20 conformers, `prep_ions: remove`.
`DOCKING_PRO_TIER=enterprise` in the environment does not contaminate a Vina
run under shipped defaults — PLIP, tautomer and stereo enumeration, GNINA and
consensus are the tier-gated paths and all are off or unreachable here — and
the report says so rather than leaving a reader to work it out.

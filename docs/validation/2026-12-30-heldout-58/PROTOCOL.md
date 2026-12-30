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

**`vina_top` top-1 success: RMSD < 2.0 Å against the crystal pose**, as a rate
over the complexes that produced an RMSD at all, with an **exact
Clopper-Pearson 95 % interval, estimator named** — computed by
`pose_levers.clopper_pearson_interval`, the house estimator, not reimplemented.
`oracle` is reported beside it as the ensemble ceiling and is explicitly **not a
usable policy**: it reads the answer.

The denominator is reported next to `n_protein_systems`, which for this half is
**58 systems for 58 complexes, one each** — the property that makes a binomial
interval defensible here and does not hold on the tuning half.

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

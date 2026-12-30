# Held-out 58: the protocol, registered before the run

**Status: registered and corrected once, not yet run.** This file exists so the configuration is
frozen in advance and in the tracked tree, which is the condition the split file
itself attaches to the run: *"The benchmark itself, run ONCE, after the levers
are chosen."* Written before the window opens, so a mistake in it is visible
while it is still free to fix.

Registered at commit `d773c1d` (`d773c1d2dfe34b04bec98e37bb2b940f681ad1b4`),
2026-12-30, by the chat in worktree `heldout-58-benchmark-f0a94c`.

## 1. What runs, exactly

One command, once. **Amended 2026-12-30 after invocation 1 aborted at complex 1
of 58: `--no-fail-fast` is part of the registered command, and is the only
difference.** The reasoning, the two defects the abort exposed and the review that
confirmed the amendment are at the end of this file; the command registered here is
the command that runs.

```
python scripts/run_pose_levers.py dock \
  --arm heldout58 \
  --subset held-out \
  --held-out-authorisation heldout58-2026-12-30 \
  --no-fail-fast \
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
         --held-out-authorisation heldout58-2026-12-30 --no-fail-fast \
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
The interval is computed on n = 58 — **and that takes a deliberate call,
because the harness does not do it.** `summarize_arm` passes `n_evaluated` to
both estimators, so `summary.json`'s `success_rate_ci95_pct` is the
`n_evaluated` interval and **must not be quoted as the headline**: at 28 passes
with one error the two are `cp(28, 58) = (35.0, 61.8)` against
`cp(28, 57) = (35.6, 62.7)`, and a reader quoting the stored field beside a
denominator of 58 publishes a mismatched pair. The headline interval is
obtained by calling `clopper_pearson_interval(n_pass, 58)` directly — the same
house estimator, a different denominator — and the README labels which is
which.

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

The two arms are **paired** — the same 35 complexes — so the swing has its own
uncertainty, and the paired numbers say what shape it has. Re-derived from both
arms' per-pose rows:

| pair, `vina_top` | pass→fail | fail→pass | concordant | exact McNemar p | RMSDs moved > 0.05 Å |
|---|---|---|---|---|---|
| baseline vs seed7 | **5** | **0** | 30 | **0.0625** | 19/35 |
| baseline vs repeat (control) | 0 | 0 | 35 | 1.0 | 0/35 |

and on `oracle`, baseline vs seed7: 3 pass→fail, 2 fail→pass, p = 1.0, 24/35
RMSDs moved. The control shows the instrument discriminates: the same-seed
repeat moves nothing at all, on either policy.

**Both clauses go in the report, because either alone misleads.** p = 0.0625 is
the *floor* for five discordant pairs (2 × 0.5⁵), so this difference cannot
reach 0.05 however it is tested, and must not be reported as significant. But
"five complexes flipped" read alone sounds like noise around the 2 Å line, and
it is not: all five went the same way, and more than half the set's RMSDs
moved. Meanwhile the oracle is statistically unmoved while 24 of 35 of its
RMSDs moved — the same sentence as before, now with numbers behind it: the
search is about as good, the ranking is what the seed moves. The wording to
carry:

> Five of thirty-five complexes changed verdict and all five went the same
> way, while nineteen of thirty-five RMSDs moved by more than 0.05 Å. With
> five discordant pairs the exact McNemar p is 0.0625, so this is not a
> statistically significant difference and must not be reported as one — but
> neither is it noise at the threshold.

**And the seed itself was never chosen on a result.**
`git log -S'"random_seed": 42' -- src/docking_pro/pipeline/run_defaults.py`
returns exactly one commit, `6ecc16e` of 2026-12-06, the first commit of this
history, so no commit has ever changed the value: it predates every lever
measurement and cannot have been picked to flatter one. Two honest limits on
that probe — and **one caveat withdrawn, because it was false**:

* **Withdrawn:** I first wrote that the probe cannot distinguish "never
  changed" from "never touched", on the control that `-S'exhaustiveness'` over
  the same path also returns only `6ecc16e`. The premise is wrong for this
  file. `run_defaults.py` has **six** commits — five after the initial one, on
  2026-12-06, 12-27 (×2) and 12-28 (×2) — and the seed string's count moved
  through **none** of them. That is *never changed*. The pickaxe is also not a
  one-answer instrument here: across `src/**/*.py` it returns 5 commits for
  `random_seed`, 4 for `num_conformers` and 8 for `exhaustiveness`. My
  `exhaustiveness` result said only that a second value in the same file also
  never changed. A caveat is as citable as a claim, and that one would have
  weakened a true fact with a false reason.
* **The real limit is the pathspec**, which neither of us stated at first. `-S`
  scoped to `run_defaults.py` cannot see a seed passed or defaulted anywhere
  else. Counted over `src/**/*.py` at `d773c1d`, on content with the
  `path:lineno:` prefix stripped: **52** `random_seed` occurrences in 13 files;
  **4** pass a seed of `1` (`compliance/pack/evidence.py` and three sites in
  `compliance/pack/iqoq.py`); **11** carry a literal `42`, of which **one** is
  `run_defaults.py` itself and **ten** default to 42 independently of it —
  `covalent_prep.py` ×2, `ligand_prep.py`, `orchestrator.py`, `prep_policy.py`
  ×2, `ui/app.py` and `receptor_validation.py` ×3. So what is established is
  **"the shipped default in that file has been 42 throughout this history"**,
  not "42 is what every caller passes", and changing that file tomorrow would
  leave all ten on 42. For the arms it is not the binding evidence anyway: each
  records its own `settings.docking_params.random_seed` — 42, 42 and 7 — so
  what each arm used is a fact about the arm, not an inference from a default.
* **Three undercounts in one exchange, all the same shape.** I first reported
  the seed-1 callers as *two files* where the quantity is *four sites*. The
  review's correction of that was itself one short: ten, not nine, because a
  pattern shaped like `.get("random_seed", 42)` or `= 42` misses
  `prep_policy.py`'s `random_seed=_int(dock.get("random_seed"), 42)`, where the
  default sits **outside** the `.get()` in a `_int(value, fallback)` wrapper —
  a house idiom there, used identically for `num_conformers` and
  `max_stereoisomers` on the adjacent lines. Those two shapes also miss
  `run_defaults.py`'s own `"random_seed": 42,`, so a sweep built from them
  would have lost the defining site. And my own recount matched the string `42`
  against `git grep -n` output, which counted the **line number** of
  `ui/app.py:2429`. Three instruments, three wrong answers, none of them empty;
  the count above is from content with the prefix stripped, controlled against
  `random_seed` (52, a string no line number can contain).
* **The re-root:** "first commit of this history" means 2026-12-06 and not
  necessarily the project's true start. This replaces an argument from
motive — that `seed7` "exists precisely because the seed was questioned" is
about intent, and a fact about the file is what disposes of the question.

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
58 complexes is **44–52 minutes**, trending to the lower end because the
held-out ligands are smaller (median 21 heavy atoms against 25).

Two defensible per-complex rates exist for `baseline` and they are not a
contradiction, so both are named here before either gets quoted: its
`wall_clock_seconds` is 1930.4 (53.6 s/complex → 51.8 min for 58), while the
**sum of its per-complex `seconds` is 1870.6** (51.96 s/complex → 50.2 min).
The difference is the per-complex overhead outside the timed section —
fetching and bookkeeping. Wall clock is what a window has to budget; the sum is
the docking itself. Both land inside the 44–52 min estimate. (Both copies of
`baseline_arm.json`, under `2026-12-28-levers-tuning/` and
`2026-12-30-selection-levers/`, agree on both numbers.) The ticket
says 80 minutes as schedule padding, not as a prediction, and will be corrected
in place if it runs long rather than left to look like a death.

> **Retracted, 2026-12-30, before the run.** This section first argued the
> estimate should be *higher* than the extrapolation, because the tuning half's
> 36 complexes span only 13 protein systems and so reuse receptor preparation,
> while 58 systems cannot. **That mechanism does not exist**, and the claim is
> withdrawn. The prepared-receptor cache is keyed on
> `target_name = f"lever_{arm}_{pdb_id}"`, which is unique per complex per arm,
> so no prepared receptor is ever reused between two complexes — and two
> structures of one protein system share a UniProt accession, not a crystal
> structure, so there would be nothing to reuse even without that key. The
> timings show no sign of it either, though they cannot refute it: grouping
> `baseline`'s per-complex `seconds` by occurrence index *within* its own
> protein system gives mean 34.3 s / median 21.5 (#1, n=13), 24.0 / 19.8
> (#2, n=12), 103.3 / 38.7 (#3, n=11) — no speedup, with the third occurrence
> the slowest. That third mean is carried by one 628.5 s complex against a
> next-highest of 131.4; drop it and the mean is 50.8. At n = 11–13 with that
> dispersion the timings are **consistent with** no reuse and show none, but
> the decisive argument is the cache key, which makes reuse impossible. It is recorded rather than deleted because the conclusion it
> supported (pad the window) was roughly right while the reason given for it
> was invented, and that is the harder error to catch: every check of the
> padding confirms the padding.

**Step 0, before any complex: assert the toolchain, and abort if it is not the
one the tuning arms used.** This is the hazard `fail_fast` cannot see. On the
Windows host `prep_path_versions()` reports `pdbfixer: "not importable"`,
`openmm: "not importable"` and `prepare_receptor: "not on the prep PATH"`;
`protein_prep.py` catches that `ImportError` and protonates with OpenBabel
instead, rebuilding no missing residues or side chains. **That run still
produces poses**, and `fail_fast` only trips when the first complex produces
*none* — so a one-shot benchmark launched in the wrong shell would silently
measure a different pipeline while its settings block still read
`prep_rebuild_missing_loops: true`. The run therefore asserts, inside the
container and before the first complex:

```
prep_path_versions() == {"pdbfixer": "1.12.0", "openmm": "8.6.1",
                         "prepare_receptor": "/usr/local/bin/prepare_receptor"}
rmsd_metric_identity()["source_sha256_12"] == "57aaeae3016f"
```

Both values are taken from what the `repeat` and `seed7` arms recorded, so the
assertion is "the same toolchain and the same metric as the arms this will be
compared with", not a guess. **It is shown able to pass as well as to fail**:
red on the Windows host (exit 9, all three prep paths mismatched, metric sha
matching), and green in `docking-pro:1.0.4-dev`, where `prep_path_versions()`
returns the expected three values and `visible_cpu_count()` is 8 — the same
thread count `repeat` and `seed7` recorded, which is what makes the comparison
legitimate.

**It must run with the tree mounted, like every other step.** The image ships
its own older `/app/src/docking_pro/validation/pose_levers.py`, which has no
`rmsd_metric_identity` at all; the `-v <tree>:/app -w /app` mount shadows it.
Run this script in a bare container or a plain `docker exec` against the live
API container and it dies with `ImportError`, exit 1 — neither the 0 nor the 9
it documents, and for a reason that has nothing to do with the toolchain.
Verified that step 0 of the runner carries the same mount as the dock. (`baseline` has no `prep_path_versions` key at all — it
predates the field — and all three agree on the metric sha.) Anything else
aborts with the 58 untouched.

**What exit 9 means after an image rebuild.** `prepare_receptor` is guaranteed
by the image — `Dockerfile` symlinks it to `/usr/local/bin/prepare_receptor`
and the build fails if it does not run — but **`pdbfixer` and `openmm` are
unpinned** in `requirements-docker.txt` and `requirements.txt`, sitting under a
pinned `posebusters==0.6.5`. So `1.12.0` and `8.6.1` are build-time pip
resolutions, not guarantees, and a rebuilt image can trip exit 9 on what may be
a cosmetic bump. The rule if that happens: **re-derive, do not edit the
constant.** The constant's job is to say "the same toolchain as the arms this
is compared with"; editing it to match a new image silently redefines the
comparison. Pinning both is the real fix and is a separate change.

**One tuning complex next, inside the same window.** Before the 58, the arm
runs once over a single *tuning* id to confirm by eye that the provenance
fields populate: `effective_n_cpu.effective` an integer, `run_location`
populated, `prep_tool_tally` filled. This is not ceremony —
in `baseline_arm.json` those keys are **absent** — and I first wrote here that
they were "present and null", which was my own `.get()` mistake: `.get()`
answers `None` for a missing key and a null one alike, so my probe printed
`run_location = null` for a key that is not in the file. Tested with
`k not in d`, `effective_n_cpu`, `run_location`, `prep_path_versions` and
`prep_tool_tally` are all absent from `baseline` and all present with values in
`repeat` and `seed7`; the control is that **no** top-level key in any of the
three is present-with-null, so the phrase described nothing in them.

That correction changes what this pass is for. Absent means the baseline arm
predates the recording code, so `effective_n_cpu()` has no history of returning
nothing, and the dry pass confirms that **new code populates** — not that
known-broken code has been fixed. The levers payload is the better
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
is real even though the flag is not, and saying "that flag belongs to the other
harness" reassigns the question rather than answering it. The answer:
`workspaces/_heldout58` exists in **neither** tree — this worktree has no
`workspaces/` directory at all, and the main checkout's holds only `A` and the
team database — so the workspace is clean by construction on first use, and the
run mounts this worktree in any case. **Checked again at run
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

## 9. Closing the seal: a command, not a hand edit

**Found by the pre-run review and fixed before the run.** The protocol said the
docking gate "shuts permanently once this run's date and commit land in the
split file". Nothing wrote them. `build_pose_benchmark_set.py` writes
`held_out_status` once, as the literal `UNMEASURED`, and no other writer exists
in the tree (probe over `*.py` on `origin/main` finds that line and the test
asserting it, and nothing else). So the permanence rested on a hand edit nobody
had specified, and **both ways of getting it wrong were live**: forget it and
the subset stays dockable by any token; write it in different words and the
rate gate stops recognising the authorised arm, locking the published figure
out of its own provenance while looking exactly like the seal working.

The flip is now `scripts/seal_held_out.py`, and the status text is built by
`pose_levers.held_out_status_text` — the same function the gate's matcher is
derived from, so the two cannot drift:

```
python scripts/seal_held_out.py --token heldout58-2026-12-30 \
    --date 2026-12-30 --commit <sha of the run> \
    --arm-file docs/validation/2026-12-30-heldout-58/heldout58_arm.json
```

It refuses an already-sealed subset (exit 3; re-sealing is how a second run
would be laundered into looking like the first), refuses an arm file whose
`held_out_authorisation` is not the token or whose `subset` is not `held_out`
(exit 4, 5), refuses a malformed or drifting token (exit 7), and verifies the
written status against the **real gate** (exit 6).

**Two defects in the first version of this script, both found before the run
and both fixed.** The exit-6 check compared the gate's phrase against the
template the status was built from, so it was a check that *could only pass* —
44 token/date/commit combinations, none able to fire it. Worse, it was blind
to the one drift it existed to prevent: the gate did `.strip()` on its token
and this script did not, so a token with a trailing space — one shell-quoting
slip on `--held-out-authorisation`, which the runner passes through unstripped
— wrote a status with a double space, after which the gate **refused the
authorised arm its own figure** while the docking gate stayed shut. Figure
unre-derivable, set unmeasurable, exit 0, no warning: exactly the failure this
script's docstring names. Now a malformed token is **rejected rather than
repaired**, at the earliest point (`pose_levers.validate_held_out_token`, which
also rejects a token containing ` at commit ` — that re-opened the prefix
attack), and exit 6 calls `refuse_held_out` with the token *as the arm payload
carries it*, before the write and again re-read from disk, reverting the file
if the written status would lock the arm out.

Verified able to fail and to pass, on copies: exit 7 for a space-suffixed CLI
token, exit 7 for an arm file whose token differs only in whitespace, exit 7
for a delimiter-bearing token, exit 3 on a sealed fixture, and exit 0 with
`verified: the rate gate accepts the arm against the written status` on a clean
one. The committed file still reads `UNMEASURED` and will until the run lands.

**The rate gate was also too loose and is now tightened.** It asked
`token in status`, a bare substring test on free text, so against a real status
the tokens `e`, `2026`, `MEASURED`, `arm` and `heldout58` all opened it. It now
matches the token in its delimited context (`by arm <token> at commit `), and
`test_the_rate_gate_is_not_a_bare_substring_test` pins all five of those as
refused and the real token as accepted. Said plainly, because the first
docstring overstated it: this gate is **not** authentication — anyone who can
write `held_out_authorisation` into a payload can write the authorised arm's
token. What protects the set is the docking gate, which no token re-opens; this
one protects the published figure's provenance, and only that.

**`score_policy` is now gated too.** It is public, and it is the *earlier*
point: `render_per_complex_table` reaches a success rate through it without
going near `summarize_arm`, so the claim that `summarize_arm` is "the last
point before a held-out complex would become a published-looking number" was
false while that was open.

## 10. Limits to state beside the figure

* **The interval is about this benchmark, not about a lab's own target.**
  CASF-2013 is a curated set of well-behaved co-crystal structures, and
  redocking a ligand into its own crystal receptor is the easiest honest form
  of the task. "What a professor's own install does" invites the reading that
  this is what they will get on a new target; it is not, and the report says so.
* **`n_protein_systems` is computed over evaluated **plus** errored complexes,**
  so it can print a number below 58 beside a denominator of 58. If it does,
  that gap gets a sentence rather than being left to look like a discrepancy.
* **All four arms dock rigid.** `flex_res_list` resolves to `[]` because
  nothing sets `flexible_residues`, while the workflow block lists
  `run_enable_flexible: true`. Identical across all arms, so it costs the
  comparison nothing, but a reader comparing the settings block to the
  behaviour deserves the sentence.
* **Neither half of `run_location` is a same-machine signal, and this arm's
  will differ from the tuning arms' by construction.** `host_fingerprint`
  differs between `repeat` (`a89e299c98d4`) and `seed7` (`e73e868d3464`)
  simply because container hostnames are per-run. I then told the oversight
  session that `root_fingerprint` was one of the real signals, and **that was
  wrong**: it is `sha256` of the workspace path, which `_workspace()` sets as
  `DOCKING_PRO_ROOT`, so inside the container it is a constant string for any
  host tree mounted at `/app` and says nothing about machine or tree.
  Verified: `sha256("/app/workspaces/_pose_levers")[:12]` is `c73b0cc1a559`,
  exactly what `repeat` and `seed7` recorded (controls: `/app` →
  `f53b52ad6d21`, `/app/workspaces` → `6c27e02101f0`).

  **Recorded in advance so nobody has to wonder later:** this run uses
  `--workspace workspaces/_heldout58`, so it will record
  `root_fingerprint: e7de74356211`, and the provenance pass, in
  `workspaces/_heldout58_dryrun`, will record `bfef5d3a9ad1`. Both differ from
  the tuning arms' `c73b0cc1a559` **because the workspace was deliberately
  given a different name**, and for no other reason. On a set that can never be
  re-run, an unexplained fingerprint mismatch reads like evidence the run
  happened somewhere else; it is written down here before the run so it reads
  as what it is.

  What genuinely establishes the same environment: `prep_path_versions`, the
  RMSD metric sha, the `environment` block, and
  `effective_n_cpu.visible_to_process`. `baseline` carries neither
  `prep_path_versions` nor `run_location` at all.
* **One artefact, one shape, deliberately.** This run emits a levers payload
  whose rows are keyed `runs` (`pose_levers.py:822`) and **no**
  `benchmark_redocking`-shaped file, whose rows are keyed `outcomes`
  (`benchmark_redocking.py:446`); nothing in `run_pose_levers.py` or
  `pose_levers.py` emits that key at all. So the independent re-derivation runs
  through `score_arm_policies.py`, not through the redocking scorer. A reviewer
  may reasonably ask why there is only one file: **writing the same rows out in
  the other shape would not be a second measurement**, it would be one
  measurement reshaped, and two readings of one source agreeing is not
  corroboration. The cross-check that is worth having is a different
  *estimator* path over the same rows, which is what the oversight review does.
* **The publishing surface is a second implementation, not a second
  measurement.** `scripts/publish_validation_results.py` does not call the
  house estimator; it **reimplements** it as `clopper_pearson_pct`, with its
  own Wilson beside it (`clopper_pearson_pct`, `wilson_pct`). They agree today,
  exhaustively over the n values this figure can take: **every k for n = 58, 57,
  35 and 19 — 173 pairs — gives identical bounds from both implementations, 0
  disagreements, for Clopper-Pearson and for Wilson alike**, edges `0/58`,
  `1/58`, `57/58` and `58/58` included, which is where a naive implementation
  breaks. Negative controls: the two *estimators* must and do differ at 15/19
  (CP 54.4–93.9 vs Wilson 56.7–91.5), and a shifted denominator must and does
  move the answer (`cp(28,58)` 35.0–61.8 vs `cp(28,57)` 35.6–62.7). So no
  published number is wrong from this.
* **Do not move that first control to an edge — a control needs its own
  control.** "CP must differ from Wilson" is sound at 15/19 and is **unable to
  fail** at exactly the points a careful person would pick for a boundary test.
  Swept over every k: in **n = 58** the two estimators agree to the printed
  precision at `k = 0` (both 0.0–6.2) and `k = 58` (both 93.8–100.0) and
  nowhere else — `k = 1` is already 0.0–9.2 against 0.3–9.1, `k = 57` is
  90.8–100.0 against 90.9–99.7. Same in **n = 57** (edges only), and **never**
  in n = 35 or n = 19. Placed at `0/58` or `58/58` that control reports no
  difference, which reads as the comparison being broken or as the estimators
  agreeing. The denominator-shift control does not have this property, because
  it moves the *input* rather than comparing two methods, and two methods that
  coincide at a point cannot satisfy it.
  **Retracted, and sharper for it:** I first wrote that the trap is "specific to
  the denominators this figure actually uses". It is not. Sweeping n instead of
  k, the two edge bounds converge as n grows and a one-decimal grid merges them
  from **n = 39** onward — **68 of the 162 values in 39…200 coincide at both
  edges, and none below 39 does**, 57 and 58 being two of the sixty-eight. It is
  also **intermittent rather than monotone** above the threshold (47, 52 and 53
  do not coincide), so no n above it can be trusted without checking. The usable
  rule, which is the oversight review's: **this control can only fail for
  n < 39, and cannot be relied on to fail at or above it.** What makes it bite
  here is that the set whose figure it guards (58) sits above that line while
  the sets anyone would naturally validate it against — the tuning 35 and the
  published 19 — sit below, so a reader checking it on the tuning half finds it
  well-behaved. That tells a reader what to check; "it breaks at 57 and 58" only
  told them which numbers to avoid.
  **And the rule is not about position at all** — that was still wrong while
  being right about the instance. At `0/58` and `58/58` the estimators are
  indistinguishable, so *no* assertion evaluated only there can separate them,
  in either direction: the near-miss control and the suite's working test are
  the same two points in opposite roles, and only the **margin** separates them.
  The quantity is whether the expected answer at the chosen point differs from
  the broken answer — not where the point sits. Someone following the
  position-based version would avoid edges and still place a control with no
  margin in the middle.
  **Negative result, so nobody "improves" it:** the suite's own estimator test,
  `test_the_two_estimators_nearly_agree_once_n_is_the_held_out_size`, does not
  have this defect. Its agreement arm sits at 46/58 with margins of 0.60 and
  1.10 against a bound of 1.5, and its divergence arm at 15/19 reads 2.30
  against a bound of 2.0 — both able to fail. Moved to `0/58` or `58/58` the
  agreement arm would pass at 0.00 and become unfailable, and the divergence arm
  would fail outright. Leave the points where they are; they are load-bearing. The hazard is drift: two implementations
  of one definition are one measurement, nothing tests that they agree, and the
  house rule is to use `pose_levers.clopper_pearson_interval` rather than
  reimplement it, and this check lives in a protocol note rather than the suite,
  so it expires the moment any of the three copies is touched. That script also
  hardcodes its interval to `n_evaluated` and
  carries a caveat asserting non-independence unconditionally, which is false
  for this half and would understate the one clean figure. **Out of scope for
  this PR and left alone**, but whoever puts this figure onto
  `docs/validation/latest.json` inherits all three.
* **`cnn_scoring: "rescore"` is inert on this path** — it is read only inside
  the GNINA branch, and `scoring_engine` is `vina` — so it cannot reorder modes
  and does not make the figure a CNN-rescored one.

---

## Invocation 1 aborted at complex 1 of 58. What it produced, and what it did not

Written before anything was decided about a second invocation, because a one-shot run
loses whatever it does not write down, and the thing most worth writing down is a failure.

**Facts, from `run.log` beside this file.**

* Started `2026-12-30T19:14:49Z` on `docking-pro:1.0.4-dev`, head `6cc6f1a`, authorisation
  `heldout58-2026-12-30`, overrides `dock={} prep={} workflow={}`.
* Exited 1 at `19:14:56Z`, seven seconds in, at `[1/58] 1IGJ`.
* Cause, quoted: `1IGJ produced no pose (status=error). CCD chemistry for DGX does not match
  the crystal residue (atom count / bond assignment failed). Refusing PDB bond-guessing
  because it saturates aromatic rings.`
* Raised by `run_arm`'s own `fail_fast`, which trips **only** when `index == 1` and the
  complex produced no pose.
* The checkpoint `workspaces/_heldout58/arms/heldout58.json` holds **one row** — `1IGJ`,
  `status: error` — and **no RMSD for any complex**, `complete: false`.
* `held_out_status` in the split is untouched: still `UNMEASURED`.

**What it reveals and what it does not.** It reveals that the product cannot prepare DGX in
1IGJ. It reveals nothing about where any pose lands relative to any crystal pose, for 1IGJ or
for the other 57: no RMSD was computed, for anything.

**The protocol contradicted itself, and the ordering exposed it.** Registered above: *an
`error` row is a pipeline failure … it is a miss, not an exclusion*, with the headline
`n_pass / 58`. But `fail_fast` trips at `index == 1` alone. Had 1IGJ sorted thirtieth, the arm
would have recorded it as an error row and carried on — which is precisely what the
denominator rule says must happen. 1IGJ sorts first (`held_out[0]`, registered order), so a
stopping rule silently overrode a denominator rule that the pre-run review had confirmed.
The default suits a *tuning* arm, where an un-dockable first complex means a broken harness.
On this half an un-dockable complex is a finding, and the set exists to produce findings.

**The amendment put to review: add `--no-fail-fast`, change nothing else.**

* It is a shipped flag of the harness (`scripts/run_pose_levers.py`, `--no-fail-fast`), not a
  tuned setting, and `cmd_dock`'s held-out branch does not refuse it — it refuses `--limit`
  and `--only` only.
* **It cannot flatter the headline.** The denominator is fixed at 58 and an error is a miss,
  so every row it adds is a pass or a miss, and 1IGJ stays a miss either way. There is no
  lever here to select on. Against any denominator that excluded errors it could only lower
  the figure; that denominator is pre-registered as a false sentence.
* It changes no docking, prep or workflow setting.
* The docking gate still opens for it: the gate requires `held_out_status == UNMEASURED`,
  which it still is.

**What is deliberately not being done.** The DGX chemistry is not being fixed. Pipeline
science is out of scope for this task, and repairing a preparation failure after watching it
fail on a held-out complex is the exact tuning this half exists to prevent. **1IGJ counts as
a miss.** Nor is any setting being changed after seeing a result: the one outcome seen is
already pinned at *miss* by the pre-registered denominator rule, whatever any later
invocation does.

**Answered here so no reviewer has to ask it: was the set run more than once?** The harness
was invoked twice. Invocation 1 aborted at complex 1 of 58 and computed no RMSD for any
complex; its log and its one-row checkpoint are committed beside this file, unedited.
Invocation 2's registered terms are `--no-fail-fast` and nothing else changed. No
complex is excluded from the denominator by either, and nothing is selectable between
them. Both logs ship. *(This paragraph states the amendment's terms, not a past run.
It is rewritten in the past tense only once `invocation-2.txt` exists to support it.)*

### A second latent defect the abort exposed: the promised run log was gitignored

This protocol registered "the committed run log" as one of the things the pre-run review
confirmed. It would never have been committed. The waiter wrote `run.log`, and `.gitignore`
carries `*.log` at line 17, so `git add -A` over the output directory stages it silently and
adds nothing — `git check-ignore -v` names the rule for `run.log` and prints nothing at all
for `PROTOCOL.md` in the same invocation, which is the discriminator (the exit status is not,
once a pipe has replaced it).

Nobody would have noticed on the happy path: the run would have finished, the figure would
have published, and the log a reviewer needs to check the figure against would have been
absent from the tree with no error anywhere. **A promise to commit an artefact is not a
mechanism for committing it**, and `git add -A` reports success either way.

Both of invocation 1's artefacts are therefore committed here under names `*.log` cannot
swallow: `invocation-1-aborted.txt` (the log, byte-for-byte) and
`invocation-1-checkpoint.json` (the one-row arm file). Invocation 2 writes
`invocation-2.txt` for the same reason. The gitignore rule itself is left alone: it is right
about logs in general, and this directory is the exception, not the rule.

### Added after the abort: the miss rate must be decomposed before it is published

Registered now, before any result is seen, because the abort made it obvious and
because deciding it afterwards is how a reporting choice becomes a flattering one.

`n_pass / 58` is the headline and stays the headline. But 1IGJ already shows that a
miss on this half can be of two different kinds, and a reader cannot tell them apart
from the rate alone:

* **could not prepare** — the product never produced a pose (`status: error`), as with
  DGX in 1IGJ. For *a professor installs this and docks*, that is a miss, which is why
  it is in the denominator. It is not a statement about pose accuracy.
* **docked and landed wrong** — a pose exists and sits at or beyond 2 Å.

So the README must print, beside the headline, the split of the misses into those two
kinds, taken from `score_policy`'s own `n_errors` / `errors` and the per-complex table.
If the error count turns out to be material, the honest sentence is *"the product
placed a ligand within 2 Å in k of 58 held-out complexes; of the 58 − k that it did
not, e produced no pose at all"* — not a bare percentage. A reviewer who asks "is this
a docking accuracy figure or a format-coverage figure?" is asking a fair question, and
the answer has to be in the README rather than in whoever ran it.

This changes no setting and no denominator. It is a constraint on what gets written
once the rows exist, pre-registered so that it cannot be quietly dropped if the
decomposition turns out to be unflattering.

### The amendment was reviewed and confirmed, and the review supplied the argument

Confirmed by the held-out oversight session, which verified it at `ea4322b` rather than
relaying this file. Two things it established that the case above did **not** state, and
needed:

**There is no resume path, which is what makes the flag safe rather than merely inert.**
`checkpoint_path` is written after every complex and **never read** — every occurrence in
`pose_levers.py` and `run_pose_levers.py` is a write, a `mkdir`, a parameter default or a
pass-through, with no reader anywhere (control: `pdb_ids`, a symbol that is read, occurs 11
times in the module). `run_arm` always starts from the full `pdb_ids` list. So invocation 2
re-attempts **all 58, 1IGJ included**, and the checkpoint cannot drop a complex. Had a
resume path existed, `--no-fail-fast` would have been exactly the lever that silently
removed 1IGJ from a denominator of 58 while presenting as a stopping-rule change. The
argument this file first gave — that the flag is innocuous — is the weaker one.

**Zero Bernoulli trials were observed, which is why this is not a second measurement.** A
58-trial binomial needs 58 trials; invocation 1 produced one row with `top_rmsd_angstrom`
null, `n_poses` 0, `evaluated` false, and no row at all for the other 57. There is no first
figure for a second to be selected against. The innocuousness of the flag is a separate and
weaker argument than that.

**Where the set *would* be spent, stated so the line is explicit:** fixing the DGX chemistry
and re-running. That is a prep change chosen *because* a held-out complex failed, and it
converts an observed miss into something else. The line is that, not the invocation count.
If DGX-style chemistry proves to hit several complexes, that is a finding to publish beside
the figure, never a licence to repair anything on this half.

### Annotation, not a correction: invocation 1's log header says `subset='tuning'`

`invocation-1-aborted.txt` carries a `provenance:` line ending `subset='tuning'`, and the
checkpoint beside it says `subset: held_out`. Both are right and the file is not being
edited. The header line is the **one-complex provenance pass**, computed from the dry-run
arm (`workspaces/_heldout58_dryrun/arms/dryrun.json`, a single tuning complex, 10GS), and
`prep_tool_tally={'meeko': 1}` on the same line is what shows it describes one complex.

It is recorded here because a reviewer reading only that file has every reason to take the
line for the run's own subset, and the artefact that heads a held-out run should not appear
to declare the tuning half. Invocation 2's header does not carry the line at all.

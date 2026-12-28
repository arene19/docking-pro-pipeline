# A wall-clock baseline for the screening benchmark, and whether it can be gated

Date: 2026-12-28. Answers `docs/reviews/PROMPT-Q8-timing-baseline.txt`. Follows
the screening-power benchmark (Q2, `docs/validation/2026-12-26/`), which
measured the first full run of `pdb_ccd_screen_v1` and then declined to publish
a seconds-per-compound figure from it.

**Outcome: a floor is defensible here, and it is set.** Median 9.05 s/compound
over five repeats on a quiet machine, run-to-run spread 1.01x, ceiling 45.2.
`release_floors.json`'s `screening.performance` is no longer null — for the
cut-down cdk2 protocol only. The full three-target run stays ungated, and no CI
job yet runs the protocol this was measured on; both gaps are stated below
rather than papered over.

## Why there was nothing to gate

`release_floors.json` carries `screening.performance.baseline_seconds_per_compound`
and `max_seconds_per_compound` as `null`. A null floor is reported as *skip* and
never as *pass* — deliberately, so an unmeasured gate is visible as unmeasured —
so the screening benchmark's wall clock is guarded by nothing at all.

Q2 left it null for two stated reasons, and both are correct:

1. **The figure is not a property of the code.** Per-chunk throughput on the one
   full run ranged 3.1-4.9x, and seconds per compound correlated with the
   chunk's mean heavy-atom count at r = +0.92. Vina costs more on bigger,
   floppier molecules, so a bare seconds-per-compound number says as much about
   which molecules a run happened to contain as about how fast the code is.
2. **Two of its per-compound runtimes were clock artefacts.** The host slept for
   eleven and a half hours mid-run and the single ligand in flight absorbed the
   whole sleep as its own docking time: 41 583 s inside a chunk that
   `time.monotonic()` put at 1 198 s.

Q8 adds the third, which is about the gate rather than the measurement: Q2's
proposed gate wanted to fail a regression at 5x against a noise floor of 2.8x.
A gate whose threshold is less than twice its noise cannot tell a regression
from a busy afternoon.

## What is being measured, and what is deliberately not

**Measured: the per-PR smoke protocol, and only that.**

```
scripts/run_screening_benchmark.py --set pdb_ccd_screen_v1 \
    --targets cdk2 --limit 40 --engines vina --exhaustiveness 8 --seed 42 --fresh
```

That is the protocol `release_floors.json` already names as
`screening.smoke_protocol`, and it is the only screening run CI will ever
execute. Reusing it rather than inventing a timing set means the baseline is
directly applicable to the thing that will be gated.

**Not measured: the full run.** The full three-target set is 1 416 compounds and
took 86 117 s — just under 24 hours — on 2026-12-26. Q8 requires at least three
repeats of the whole run, and three repeats of that is three days of exclusive
machine time on a box that four other workstreams share. It is not measurable in
one sitting and no attempt was made. **The full screening run's wall clock
therefore stays ungated, and that is a stated gap, not an oversight.** The gate
below guards the cut-down run only.

### Why 40 compounds is enough, and why the same 40 every time

The median here is taken **over repeats of one fixed set**, not over compounds.
Every repeat screens exactly the same 40 molecules — the set file is committed,
and `_select_compounds` takes actives first and then decoys in file order, so
`--limit 40` is the same 20 actives and 20 decoys on every run. Composition is
therefore held constant by construction, and the r = +0.92 chemistry effect that
made Q2's single figure meaningless cancels between repeats completely. What is
left varying between repeats is the machine, which is the thing being measured.

Forty compounds is also large enough that no single molecule dominates a repeat:
one unusually floppy ligand is 2.5 % of the run rather than, as in a four-compound
cut, a quarter of it.

### The gate is pinned to that protocol, in code

`release_gate.check_screening_performance` previously compared any screening
payload against the ceiling. It now refuses to give a verdict unless the run's
docking parameters, set, targets and per-target cut all match the ones the
ceiling was measured on (`_screening_comparability`), reporting *skip* with the
differences named. Without that, a full three-target run would be judged against
a 40-compound cdk2 baseline and read as a catastrophic slowdown, while a cheaper
cut would be read as an improvement. The redocking ceiling already checked
docking parameters this way; screening needs set, target and cut as well, because
for screening the compound composition *is* most of the protocol.

## Setting the floor is not enough: no CI job runs the protocol it is measured on

Audited 2026-12-28, before measuring, because a floor that cannot be applied is
worse than the null it replaces.

**No caller anywhere treats a skipped gate as a failure.** `--fail-on-skip`
exists in `scripts/check_release_gates.py` and is passed by none of the three CI
call sites (`ci.yml:398`, `validation-nightly.yml:72`, `validation-nightly.yml:134`).
`GateReport.ok` is `not self.failures`, so a report in which every check skipped
is `ok`. `scripts/publish_validation_results.py` imports only `rmsd_by_key` and
reads no verdict, so nothing downstream mistakes a skip for a pass either.

**And the sharper problem.** `ci.yml` has **no screening gate at all** — the
per-PR job gates redocking determinism only. The one screening gate runs
nightly, and it runs `--limit 300` over **all three targets at app defaults**
(no `--exhaustiveness` override, so 16). The baseline in this document is
measured on cdk2 / 40 compounds / exhaustiveness 8. Those do not match on any of
the four axes `_screening_comparability` checks, so **setting the floor without
also running the protocol it was measured on produces a gate that skips for ever
while every build reports green.**

Measuring the nightly protocol instead is not the way out: 900 compounds at the
~29 s/compound that Q2's run implies is ~7.3 h per repeat, so three repeats is
~22 h — the same wall that rules out the full run.

So the floor needs a cheap CI leg that runs exactly the measured protocol, with
`--fail-on-incomparable`, in the nightly job that has already built the image.
Cost: about 8 minutes of Actions time a night. **That is an owner-money
decision, so it is not on this branch** — it is batched with the other
owner-only items. Until that leg exists, this document's floor, once measured,
guards the command a human runs by hand and nothing else, and that is the
honest description of it.

Two changes landed from the audit, neither of them requiring the leg:

- **Skips are classified.** `SKIP_NO_FLOOR` (nothing measured yet — a known
  gap) is now distinct from `SKIP_NOT_COMPARABLE` (a floor exists and could not
  be applied — a gate that looks configured and guards nothing). Every one of
  the nine skip sites in `release_gate.py` carries one, and the verdict JSON
  counts them separately.
- **`--fail-on-incomparable`** fails on the second kind only, so a step whose
  run is supposed to match a floor can demand that it did, while floors that are
  null on purpose (`min_mean_ef_1pct`) stay tolerated. `--fail-on-skip` still
  fails on both. The flag is deliberately *not* for the cut-down smoke steps,
  which skip the full-set accuracy and wall-clock gates by design; its help text
  says so.
- **`render()` no longer headlines an all-skip report "All gates passed."** It
  says `NO GATE RAN` instead. `ok` is unchanged — a skip is still not a failure
  — but the headline is the line that gets quoted out of context.

## How the clocks are reconciled, and what voids a run

`src/docking_pro/validation/timing_baseline.py`. Every repeat reads
`time.monotonic()` **and** the wall clock either side of the benchmark, and the
two deltas are compared:

- **Wall ahead of monotonic** is the suspension case. The Docker Desktop VM's
  monotonic clock does not advance while the host is suspended, while the VM's
  wall clock is re-synced to the host on resume. The gap is real time the
  measurement cannot account for, so a figure computed from the monotonic delta
  is too small and flatters the machine.
- **Monotonic ahead of wall** means the wall clock was stepped backwards, so the
  recorded start and end times are not the interval the work ran in.

Either way the repeat is **void: discarded, not corrected**. Tolerance is
2 s + 1 % of the interval. NTP slews a clock at no more than 500 ppm, which over
a five-minute repeat is 0.15 s, so 2 s sits two orders of magnitude above
ordinary correction and three below any suspension worth catching.

A repeat is also void when the benchmark exited non-zero, when the host
confirmed something else was running (`--ran-alone no`), or when no compounds
were screened. `--ran-alone unknown` does **not** void: a CI runner cannot see
the host's other tenants at all, and treating honest ignorance as a positive
finding of contention would make the harness unusable there.

`summarise_repeats` refuses to publish a median from fewer than three surviving
repeats, and publishes no mean at any count — a test asserts that no key in the
summary contains the word.

## Turning a median and a spread into a ceiling, or into a refusal

`recommend_ceiling` sets the ceiling at `median x 5`, the shape the redocking
floor already uses, but only when two conditions hold.

**The threshold must clear the noise floor.** With healthy runs landing anywhere
in `[min, max]`, a uniform regression of factor `R` lands in `[R x min, R x max]`.
A ceiling that stays clear of healthy runs *and* catches every regressed one
needs `max < ceiling < R x min`, which is possible only when `R > max / min`.
**The smallest regression a gate can reliably catch is the spread factor
itself.** A nominal 5x threshold over a 2.8x spread is not a 5x gate however it
is labelled — which is Q8's objection to Q2's proposal, as arithmetic. The
harness requires the threshold to be at least twice the spread.

**The ceiling must sit clear of what the machine already does.** With three to
five samples the observed maximum is a weak estimate of the tail, especially when
the variation comes from other tenants on the machine, which have no ceiling. The
harness requires the ceiling to sit at least 2x above the worst counted repeat.

Both constants are judgements, not measurements, and the arithmetic they are
applied to is reported beside them so a later reader can disagree with the
numbers without re-deriving the run.

**Fail either and the answer is "do not gate".** That is a complete deliverable.
`scripts/measure_timing_baseline.py aggregate` reports it, and only exits
non-zero on it if asked with `--require-gate`; by default a refusal is a result,
not a failure.

## Measured

Five repeats, 2026-12-28, 08:14:55Z to 08:45:13Z. **All five counted; none
voided.**

| repeat | monotonic | wall clock | skew | s/compound | ran alone |
|---|---|---|---|---|---|
| 1 | 361.2 s | 361.2 s | -0.018 s | 9.03 | yes |
| 2 | 359.9 s | 359.9 s | -0.018 s | 9.00 | yes |
| 3 | 362.0 s | 361.9 s | -0.019 s | 9.05 | yes |
| 4 | 363.0 s | 363.0 s | -0.015 s | 9.08 | yes |
| 5 | 362.7 s | 362.7 s | -0.021 s | 9.07 | yes |

- **Median 9.05 s/compound. Range 9.00-9.08, a spread of 1.01x.** No mean is
  published; the harness has no code that could compute one.
- **Repeats: 5** (three is the minimum; five makes the median a middle value
  rather than a coin toss and gives the range five samples for the same sitting).
- **Protocol:** `--set pdb_ccd_screen_v1 --targets cdk2 --limit 40 --engines vina
  --exhaustiveness 8 --seed 42 --fresh`, identical on every repeat — 20 actives
  and 20 decoys in committed file order, so composition is held constant by
  construction.
- **Machine:** Windows 11 host, Docker Desktop WSL2. **8 cores visible to the
  container**, of 16 logical host cores. Image **`docking-pro:1.0.4-dev`,
  `sha256:4e597251b3e5a4d2565858267b57ad5bff7bd5a17ffcc1e99c05dee9836cee3d`**,
  built 2026-12-27 20:15:50 +03, tree mounted at `/app`.
- **What else was running:** the long-lived `docking-pro-api` service, up and
  idle, as it was throughout the previous night's runs. Nothing else. `docker ps`
  was checked before each repeat; all five recorded `ran_alone: yes`. This is not
  an empty machine and is not claimed as one.

**What the quiet check does and does not establish.** It samples `docker ps`
*between* repeats, not throughout one, so a container that started and finished
inside a repeat would not have been caught by it, and `docker events` retains
nothing far enough back to settle it afterwards — that was tried. **The spread is
the better evidence, and it is the evidence relied on here:** no repeat deviates
more than 0.9 % from the median, and a foreign process landing on one of five
repeats would show as an outlier among them. One workstream has since confirmed
running two 2-second containers on this box, both after the last repeat ended.

### The clocks agreed, three ways

Monotonic and wall clock agreed to **under 0.03 s** on every repeat, against a
tolerance of about 5.6 s. The skew is systematically about -0.018 s because
`read_clock` takes its monotonic reading between two wall readings; it is a
read-ordering artefact, not drift.

The host's own wall clock, recorded outside the container, put each repeat
**1.3-1.8 s longer** than the container's monotonic delta — container start and
teardown, which sit outside the measured interval. Consistent across all five.
**No repeat slept**, and the void path was therefore never exercised on real
data; it is covered by tests with fabricated readings instead, because a
suspension cannot be reproduced by waiting.

### Why this spread is 1.01x when Q2's was 2.8x

Not a contradiction, and not a quieter machine alone: **they measure different
things.** Q2's 3.1-4.9x was *between chunks of one run*, and its chunks held
different molecules — per-chunk throughput tracked mean heavy-atom count at
r = +0.92. That is the chemistry, and it is a property of the library, not of the
code or the machine. Pinning the compound set removes that term completely, and
what remains between runs of the *same* 40 molecules on a quiet box is 1 %.

This is the whole reason a gate is possible here and was not possible from Q2's
figures: **a per-chunk number can never found a per-run gate.** Anyone tempted
to re-derive a floor from chunk spread later should read this paragraph first.

### The resulting floor

```
screening.performance.baseline_seconds_per_compound = 9.05
screening.performance.max_seconds_per_compound      = 45.2   (median x 5)
```

- Threshold clears the observed noise floor **4.96x** over (2x required).
- Ceiling sits **4.99x** above the worst counted repeat (2x required).

One basis note, so a reviewer's arithmetic matches: the gate divides the
benchmark's own `wall_clock_seconds` by the compound count, and that runs
**0.091 s/compound lower** than the figures above because it excludes interpreter
start and imports (gate-basis median 8.96, same 1.01x spread). So 45.2 is 5.05x
the gate's own metric rather than exactly 5.00x. The published baseline is the
harness figure because it is the honest "what a caller waits" number, and the
0.9 % difference moves nothing.

## What the gate will and will not catch

This follows from the design rather than from the numbers, and was written
before the figures were in:

**It will catch** a gross, uniform slowdown of the cut-down cdk2 screen on
hardware comparable to the box it was measured on — the dependency bump that
makes docking several times slower, which is a customer-facing defect rather
than a tuning matter.

**It will not catch:**

- Any regression smaller than about **5.03x** — `ceiling / fastest repeat`, the
  point at which even the quickest healthy repeat would have tripped it. The
  nominal 5x understates it, and the harness reports the honest figure under
  `reliable_detection_factor`. A 2x slowdown passes cleanly. That is a wide
  blind spot and it is the price of a ceiling that never cries wolf; with a
  1.01x spread a tighter factor than 5 would in fact be defensible here, and 5
  is kept only for consistency with the redocking ceiling and because a
  dependency bump that matters is rarely subtle.
- Anything about the **full** screening run, which is not measured and stays
  ungated.
- A slowdown that only appears on other hardware. The baseline is one
  workstation's Docker Desktop container at 8 cores; the host has 16, and the
  container cannot see them (see
  `docs/reviews/SCREENING-THROUGHPUT-2026-12-28.md`). GitHub-hosted runners have
  never been measured for this benchmark at all, and the comparability check
  will not save a reader from that — it compares protocols, not machines.
- Anything about **correctness**. A wall-clock gate is indifferent to whether the
  poses are right. The enrichment and determinism gates are what guard that, and
  a performance ceiling must never be read as a substitute.
- A slowdown in receptor preparation large enough to matter on its own: prep is
  roughly 4 s of a ~361 s repeat, about 1 %, so prep could get several times
  slower without moving this number past the ceiling.

## The fan-out branch is abandoned, and what survives it

**Decided 2026-12-29 (MASTER 3), recorded here so the branch stops reading as pending.**
`claude/bold-greider-915b1b` (commit `6469980`, 6 files, +563) implements concurrent screening
workers. It is **not for merge and is not to be revived as it stands.** The branch is kept —
this project deletes no branch — and this paragraph is what makes it documentation rather than
litter.

**Why it was abandoned, in the order the reasons actually weigh:**

1. Its own arms are negative: **0.92x and 0.81x against main's 244.3 s** on the 8-core
   container, measured by its author with the scores shown bit-identical. The full method, the
   per-process plateau, the contention analysis and the fixed per-worker cost are in
   `docs/reviews/SCREENING-THROUGHPUT-2026-12-28.md`, merged as #126; they are not repeated
   here.
2. The valuable half is therefore already on `main` without the branch — the measurement, the
   negative result and the manifest execution record all landed in #126.
3. It ships **off** (`DEFAULT_SCREENING_WORKERS = 1`, exactly main's behaviour), so the 563
   lines buy a configuration surface and no measured gain.
4. It conflicts with `main` in `workflow/run_manager.py`, which took changes from #163, #183
   and this branch on 2026-12-28, so the conflict grows with every merge and the author's
   session is long dead.

**The sentence that must survive, and the reason this is a record rather than a deletion: the
fan-out was never measured on the 16-core host where the original defect was seen** — one Vina
process at 281-799 % CPU of a possible 1600 %, half the machine idle. Docker Desktop exposes 8
cores to the container, so no arm run here could either confirm or contradict that figure.
**Concurrency is therefore unproven on the hardware it was written for, not disproven**, and the
branch's author said so rather than claiming the win. Anyone who gets 16 cores into the
container, or runs host-side, has the implementation on that branch and the arms in #126's
write-up as the comparison to re-run. **Do not re-derive the 8-core result; it is done.**

**One claim on that branch must not be carried forward as a defect report.** Its commit message
says `MAX_SCREENING_WORKERS` *"had only ever capped the automatic path; an override of 1024
would have spawned 1024 interpreters. It now binds every path."* That describes a real and
alarming bug — and **nothing a customer can reach**, because `MAX_SCREENING_WORKERS`,
`DEFAULT_SCREENING_WORKERS` and `screening_workers` do not exist in `src/` on `main` at all. The
whole feature including its cap is branch-local, so the sentence is true of its own branch and
false as a statement about the product. `CLAUDE.md` carries the general rule as of #195: a
commit message is an artefact that resembles the code, and a past-tense claim in one is a claim
about a tree it does not name.

## Files

- `src/docking_pro/validation/timing_baseline.py` — clock reconciliation, median
  and spread, and the gate recommendation. No docking; unit-tested with
  fabricated clock readings, because the sleep case cannot be reproduced by
  waiting.
- `scripts/measure_timing_baseline.py` — `run` times one repeat and writes
  `repeat-NN.json`; `aggregate` turns a directory of those into a median, a
  spread and a recommendation. Split that way so a voided repeat is cheap to
  redo without re-running the ones that survived.
- `src/docking_pro/validation/release_gate.py` — `_screening_comparability`.
- `tests/test_timing_baseline.py`, `tests/test_release_gate.py`.

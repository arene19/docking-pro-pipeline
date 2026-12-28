# A wall-clock baseline for the screening benchmark, and whether it can be gated

Date: 2026-12-28. Answers `docs/reviews/PROMPT-Q8-timing-baseline.txt`. Follows
the screening-power benchmark (Q2, `docs/validation/2026-12-26/`), which
measured the first full run of `pdb_ccd_screen_v1` and then declined to publish
a seconds-per-compound figure from it.

> **STATUS: METHOD SETTLED, FIGURES NOT YET MEASURED.** The harness below is
> written, tested and dry-run. The measured median, the spread and the verdict
> on whether to set a floor are **not in this document yet**: the machine was
> held by another workstream for a multi-hour image and pack rebuild when this
> was written, and a timing run taken against that is not a measurement. Until
> the "Measured" section below carries numbers, `release_floors.json` keeps
> `screening.performance` null and the gate keeps reporting *skip*. Nothing in
> this document is a figure anybody has measured.

## Why there is nothing to gate today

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

> Not yet. See the status note at the top of this document. This section will
> carry: the median and the range (never a mean), the number of repeats
> attempted and the number voided with reasons, the machine and the cores
> visible to the container, what else was on the box, and the resulting verdict
> on `release_floors.json`.

## What the gate will and will not catch

Stated here in advance of the figures, because it follows from the design rather
than from the numbers:

**It will catch** a gross, uniform slowdown of the cut-down cdk2 screen on
hardware comparable to the box it was measured on — the dependency bump that
makes docking several times slower, which is a customer-facing defect rather
than a tuning matter.

**It will not catch:**

- Any regression smaller than the spread factor. Below that, a slowdown trips
  the gate on some runs and not others; the honest detection figure is
  `ceiling / fastest repeat`, not the nominal 5x, and the harness reports it
  under that name.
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
  roughly 4 s of a 40-compound repeat, so it is inside the noise of this figure.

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

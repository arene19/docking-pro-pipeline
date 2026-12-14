# Handoff: the review fix order, and what is unclaimed

Written 2026-12-14. State of play verified against GitHub and the local branches at the
time of writing — **re-check it before you start**, because several sessions have been
working in parallel and this file has already gone stale once.

**To start the next chat, paste this:**

> Read `docs/reviews/NEXT_PR_PROMPT.md`, check the state of play is still true, then do the
> task it names.

---

## 1. Where things stand

A 16-area bug review of this repo is finished and committed. `docs/reviews/00-summary.md`
holds 159 verified findings (7 critical, 70 high, 82 medium), nine merged duplicate
clusters, and a fix order in 24 PR-sized groups. Read that summary first; the per-area
files `01-*.md` … `16-*.md` carry the full write-up for any finding, each with
`file:line`, a concrete trigger, quoted evidence and a confidence rating.

`main` is at the review docs plus this file. **Nothing has merged yet.**

### Open PRs — do not touch, merge, or duplicate these

| PR | Branch | Covers | Fix-order slot |
|---|---|---|---|
| [#5](https://github.com/arene19/docking-pro-pipeline/pull/5) | `claude/fix-station-isolation-f66557` | Station isolation, cluster **D1** | PR 1 |
| [#6](https://github.com/arene19/docking-pro-pipeline/pull/6) | `claude/gnina-score-direction` | GNINA score direction, cluster **D2** | PR 2 |
| [#7](https://github.com/arene19/docking-pro-pipeline/pull/7) | `claude/fix-compliance-data-loss` | Compliance data loss, 10#1–10#3 | PR 3 |
| [#8](https://github.com/arene19/docking-pro-pipeline/pull/8) | `claude/docking-hangs-stale-conjugates` | Docking hangs and stale conjugates, 07#1, 07#3, 07#4, 07#7, 07#11, 07#12 | PR 4 |

### Branches with work but no PR

- `claude/upgrade-safety-7c1505` — `0f4bfd0 Upgrade safety: keep customer config, load GPU
  image, gate what ships`. That is PR 5 (16#1–16#4). Someone is mid-task; leave it alone.
- `claude/gracious-shamir-28594b` — `f6b9a2f Desktop: never attach to a stale container on
  the already-healthy path`. Predates the review; unrelated to the fix order.

So **all of Wave 1 is in flight or done.** The first unclaimed work is Wave 2.

### One scope overlap to know about

PR #8's branch carries `3c93984 Cancel: report a killed worker as cancelled, not as a
finished job`. That is cluster **D4** (the process-global cancel flag), which
`00-summary.md` had assigned to PR 7, not PR 4. Before starting any cancel work, read that
commit and re-scope: part of D4 may already be fixed, and the run-lock half (D5) may now be
all that is left of PR 7.

---

## 2. Your task: PR 6 — path containment (cluster D3)

The largest remaining cluster: unsanitised names used as file paths, found independently by
six areas. A sanitiser already exists at `api/setup_ligands_routes.py:43-52` and is called
at exactly one of the many sinks.

### Findings to close

| ID | Severity | Where | What |
|---|---|---|---|
| 04#2 | high | `api/setup_ligands_routes.py:1388-1401` → `workflow/cache_manager.py:91-103, 140-151` | `ligand_ids` go unvalidated into paths and globs: `../` deletes files outside the station, `*` deletes every docked pose. |
| 11#6 | high | `workflow/cache_manager.py:68-125, 128-170` | Same sink from the second area's pass; the route never checks names against `library_ids`. |
| 04#3 | high | `api/setup_ligands_routes.py:924, 988, 1232-1236`; `pipeline/orchestrator.py:866-875` | Names stored unsanitised by validate-add, CSV import, enantiomer/stereo expansion and batch start. |
| 06#6 | high | `pipeline/orchestrator.py:866-875, 941` | The orchestrator then unlinks and writes `.sdf` / `.pdbqt` / `.meta` at those paths. |
| 15#4 | high | `ui/components/library_tables.py:357-367`, `receptor_input.py:95` → `pipeline/protein_prep.py:885-889` | A target name writes `<name>.pdb` outside `proteins/custom/`, including into another station. |
| 05#1 | high | `workspace/transfer.py:148-166, 187-210` | Station transfer uses receptor and ligand names, and stored file paths, unchecked. |
| 04#9 / 11#11 | medium | `workflow/ensemble_io.py:85-101`, written at `api/setup_ligands_routes.py:562-563` | Cluster **D7**: `ensemble_members` accepts absolute paths and `..`. Same fix; fold it in. |

Full text: findings 2, 3 and 9 in `04-setup-ligands-batch.md`, 6 and 11 in
`11-integrations-workflow.md`, 6 in `06-pipeline-orchestration.md`, 4 in
`15-streamlit-ui.md`, 1 in `05-workspace-db.md`.

### Do this first — it decides the size of the fix

Four of these are rated **plausible**, each missing one reachability step, and §3c of
`00-summary.md` lists them. They need reading, not running:

- Does an unsanitised ligand name survive pre-dock filtering and tautomer/protomer
  expansion to reach `orchestrator.py:866`? (04#3, 06#6 — expansion appends suffixes, which
  would preserve a leading `../`.)
- Does a planted `ensemble_members` path reach an output file? (04#9, 11#11)
- Which route hands a file copied by `workspace/transfer.py` back to the caller? (05#1)

Settle those before choosing the fix's shape. They change the severity, not the design.

### Shape of the fix

Two layers, and the review was explicit that the second is the one that matters:

1. A single shared sanitiser for user-supplied names, replacing the one-off at
   `setup_ligands_routes.py:43-52`, applied at every sink above.
2. **A containment check inside `rel()`** (`paths.py:117-122`), which today is a plain
   `joinpath` with no check at all. That is the backstop which makes the whole class
   unreachable rather than fixed one caller at a time.

Note the collision risk: **PR #5 also changes `paths.py`**, in `get_active_station` and
`active_station_context`. `rel()` is a different function in the same file, so a conflict
is likely but small. Read #5's diff before you touch that file, and say in your PR that it
is expected to land after #5.

### Out of scope

Everything else in `docs/reviews/`. One cluster per PR.

---

## 3. Standing context — true regardless of which task you take

### Testing: do not trust a green suite here

A recurring pattern in this codebase is a test that hides the bug it covers. PR 1 found the
station-isolation regression test marked **xfail**; the Vina batch test patches out the
very function that deadlocks; the covalent-prep test writes the output file itself, so the
real `-o` argument is never exercised; the pocket-detection test encodes the same wrong
fpocket layout the code assumes. Check the tests over your paths for the same thing, and
write regression tests that **fail against the current code** — prove it by stashing your
fix and re-running.

### Local environment (Windows)

Fine for pure-Python logic, which covers most of Wave 2. Baseline on `main` after a
dependency repair on 2026-12-14:

```
2060 collected — 1808 passed, 63 failed, 89 skipped, 1 xpassed, 102 errors
```

```
python -m pytest tests -q --continue-on-collection-errors
```

Compare the FAILED/ERROR **name sets**, not the counts. Two cautions:

- Nobody has examined that 63/102 baseline — it is not known whether all of it is
  environmental. Establish a baseline on an untouched tree before comparing. (An attempt to
  group it by file had its output mangled by a binary byte in pytest's output; use
  `grep -a`.)
- The `1 xpassed` deserves a minute: an xfail-marked test now passes on `main`, and a
  silently-passing xfail is exactly how P3-019 came to be mis-tagged as fixed.

### Docker, for anything the engines touch

Local Windows cannot run the full suite and never will: 14 of the 26 packages in
`requirements.txt` are not installed — including `vina`, `meeko`, `openbabel-wheel`,
`prody`, `scipy`, `openmm`, `pdbfixer` — and two test modules import `fcntl`, which is
Unix-only. Do not try to fix that locally; it is a day of yak-shaving with a poor success
rate. The image has all of it (`requirements-docker.txt`), and CI runs the main suite
inside it:

```
docker compose run --rm --no-deps docking-pro python -m pytest tests/ -q --tb=line -p no:cacheprovider
```

That is also the only way to test the run lock (`fcntl`), which matters for whatever is
left of PR 7. `fpdf2`, `cryptography`, `seaborn` and `Authlib` were installed locally on
2026-12-14 and are fine.

### House conventions

- Findings and PR descriptions cite `file:line`, and explain the trigger, not only the
  change.
- `AUDIT_BACKLOG.md` tags items `[FIXED]`, `[ALREADY OK]` or `[WONTFIX]`. Untagged does not
  mean open. Do not re-litigate a tagged item without regression evidence — but a tag is not
  proof either: the review reopened eight of them with evidence (P3-019, P3-001, N-006,
  N-017, N-009, N-015, H-06/P4-001, P1-010).
- One cluster per PR. Branch from `main`. Do not merge your own PR.
- **Keep docs out of code PRs.** Two separate incidents already: PR #5 initially carried the
  whole review because `main` was unpushed when its worktree was cut, and this file was
  briefly committed onto PR #8's branch. Check `git rev-parse --abbrev-ref HEAD` before
  committing — this checkout is not always on `main`.

### Loose ends nobody owns

- `AUDIT_BACKLOG.md` still tags **P3-019** `[FIXED v2026-07-07 — re-verified Batch 20]`.
  Re-tag when #5 merges. The same applies to the other seven reopened items as their fixes
  land, and D2 has no row at all — add one.
- The review's **§3b** parks five findings on tools that are absent locally but present in
  the Docker image (07#3 Meeko, 07#6 GNINA, 07#8 Open Babel, 03#7 and 10#8 fpdf2). One short
  script in the container would settle all five.
- Wave 2 after this task: PR 7 (run lock, D5, plus whatever D4 survives #8), PR 8 (SSRF,
  11#1–11#4), PR 9 (export correctness — note **03#2**, both med-chem endpoints returning
  HTTP 500, is a dead-endpoint bug and the cheapest confirmed fix in the whole review),
  PR 10 (auth and SCIM), PR 11 (desktop trust).

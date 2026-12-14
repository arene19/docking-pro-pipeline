# Handoff: PR 2 (GNINA score direction) and the state of play

Written 2026-12-14, to continue the review-fix work in a fresh chat.

**To start the next chat, paste this:**

> Read `docs/reviews/NEXT_PR_PROMPT.md` and do PR 2.

---

## Where things stand

A 16-area bug review of this repo is finished and committed. `docs/reviews/00-summary.md`
holds 159 verified findings (7 critical, 70 high, 82 medium), nine merged duplicate
clusters, and a fix order in 24 PR-sized groups. Read that summary first; the per-area
files `01-*.md` … `16-*.md` have the full write-up for any finding, each with
`file:line`, a concrete trigger, quoted evidence and a confidence rating.

- `main` is pushed through `ca2bb6e` (the review docs) and `ed95825` (a stray-shortcut
  cleanup). Branch from `main`.
- **PR 1 is open and not merged:** [#5](https://github.com/arene19/docking-pro-pipeline/pull/5),
  branch `claude/fix-station-isolation-f66557`. It fixes cluster D1, the station-isolation
  bug in `paths.py`. Auto-fix is on, and its own session handles its CI. PR 2 does not
  touch those files, so work from `main` and ignore it. Do not merge it.
- Still open from PR 1: `AUDIT_BACKLOG.md` tags **P3-019** as
  `[FIXED v2026-07-07 — re-verified Batch 20]` and needs re-tagging once #5 merges. Not
  your job unless #5 has merged by the time you read this.

## Your task: PR 2 — GNINA score direction (cluster D2)

Two of the review's seven criticals. With GNINA scoring, `best_cnn_affinity` is sorted
**ascending** in four places, but for CNN affinity **higher is better** — the opposite of
Vina's kcal/mol, where lower is better. The code treats the two engines the same, so with
GNINA the product silently reports the worst compound as the best. Nothing crashes, and
no user-visible error ever surfaces it.

The convention is set at `pipeline/gnina_engine.py:636, 681`.

### Findings to close

| ID | Severity | Where | What |
|---|---|---|---|
| 08#1 | **critical** | `chemistry/ensemble_tools.py:99-124`, `protonation.py:230-237`, `tautomer_tools.py:108-114`, `enantiomer_tools.py:370-378` | All four variant-collapse helpers sort ascending and keep the first row, so the **worst** protomer / tautomer / stereoisomer / ensemble frame survives into results and exports. `scoring='worst'` is inverted too. Called from `orchestrator.py:1159, 1226, 1231, 1233`. |
| 08#2 | **critical** | `pipeline/analysis.py:902-906` (`_primary_score_column`), `:937` (plot sort), `:1060`, `:1075-1080` | `docking_summary_report.txt` names the lowest-CNN-affinity ligand "Best binder", and the affinity plot is ordered backwards. |
| 03#6 | high | `api/results_export_routes.py:462-466`, `:1825-1845`; values from `workflow/run_manager.py:232-234` | Run comparison takes the **min** of CNN affinity and labels it kcal/mol, so the deltas and the sort come out backwards. |
| 03#8 | medium | `api/results_export_routes.py:738-755` | The overview's affinity series drops duplicate ligands before sorting (keeping an arbitrary row) and lists GNINA worst-first. |

Full text: finding 1 and 2 in `docs/reviews/08-analysis-chemistry.md`, findings 6 and 8 in
`docs/reviews/03-results-export.md`.

### Shape of the fix

Write **one engine-aware comparison helper** — which direction wins, given the scoring
engine — and call it from every site above, instead of repeating a sort direction in four
modules. Decide where it belongs by reading the code; `shared/` already holds
cross-cutting helpers. The engine comes from `dock_cfg` / `scoring_engine` at each call
site, so the helper needs that as an input rather than guessing from the column name.

Check for other callers of the same columns that the review did not list. Grep for
`best_cnn_affinity`, `best_affinity` and `_primary_score_column` across `src/`, `web/` and
`tests/` before deciding the helper's signature.

### Related, and a judgement call for you

**07#6** (`pipeline/gnina_engine.py:54-57`, high, plausible) is a *different* root cause in
the same area: the pose-table regex uses `\s+`, so on a table with fewer than five numeric
columns (`--cnn_scoring none`) matches run across row boundaries and the parsed CNN score
is taken from the next row. The misparse then feeds the same sort at `:635-636`. Include it
only if it keeps the PR coherent; otherwise leave it and say so. Verifying it properly
needs a real GNINA table, which is why the review left it at "plausible" — see
`docs/reviews/07-engines-prep.md` finding 6.

### Out of scope

Everything else in `docs/reviews/`. One cluster per PR.

## Testing

**Read this before trusting a green suite.** A recurring pattern in this codebase is a test
that hides the bug it covers: PR 1 found the station-isolation regression test marked
xfail, the Vina batch test patches out the function that deadlocks, the covalent-prep test
writes the output file itself so the real argument is never exercised, and the
pocket-detection test encodes the same wrong fpocket layout the code assumes. Check the
existing tests over these paths for the same thing, and write regression tests that fail
against the current code — verify that they do, by stashing your fix.

### Local environment (Windows)

Good enough for pure-Python logic, which is most of this PR. Current baseline on `main`,
after a dependency repair on 2026-12-14:

```
2060 collected — 1808 passed, 63 failed, 89 skipped, 1 xpassed, 102 errors
```

Run it the same way to compare, and diff the FAILED/ERROR **name sets** rather than the
counts:

```
python -m pytest tests -q --continue-on-collection-errors
```

Two cautions:

- That 63/102 baseline has not been examined. Nobody has checked whether those are all
  environmental or whether some are real bugs. Establish a clean baseline on an untouched
  tree first, then compare. (An attempt to group them by file had its output mangled by a
  binary byte in pytest's output — use `grep -a`.)
- The `1 xpassed` is worth one minute of your time: an xfail-marked test now passes on
  `main`, and a silently-passing xfail is exactly how P3-019 came to be mis-tagged as
  fixed.

### Docker, for anything the engines touch

Local Windows cannot run the full suite and never will: 14 of the 26 packages in
`requirements.txt` are not installed, including `vina`, `meeko`, `openbabel-wheel`,
`prody`, `scipy`, `openmm` and `pdbfixer`, and two test modules import `fcntl`, which is
Unix-only. Do not try to fix that locally — it is a day of yak-shaving with a poor success
rate.

The image already has all of it (`requirements-docker.txt`), and CI runs the main suite
inside it:

```
docker compose run --rm --no-deps docking-pro python -m pytest tests/ -q --tb=line -p no:cacheprovider
```

Use Docker if you take on 07#6, or if any analysis test needs RDKit-adjacent packages that
are missing locally. `fpdf2`, `cryptography`, `seaborn` and `Authlib` were installed
locally on 2026-12-14 and are fine.

## Done means

A PR open from a branch off `main`, not merged, whose description names cluster **D2**,
lists the finding IDs it closes (08#1, 08#2, 03#6, 03#8, and 07#6 if included), explains
the trigger rather than only the change, and states what you did about test coverage.
Note in the PR that `AUDIT_BACKLOG.md` has no existing row for this cluster, so a new one
should be added when it merges.

## House conventions

- Findings and PR descriptions cite `file:line`.
- `AUDIT_BACKLOG.md` tags items `[FIXED]`, `[ALREADY OK]` or `[WONTFIX]`. Untagged does not
  mean open. Do not re-litigate a tagged item without regression evidence — but note that
  the review reopened eight of them with evidence (P3-019, P3-001, N-006, N-017, N-009,
  N-015, H-06/P4-001, P1-010), so a tag is not proof either.
- Review only touched docs; all source fixes go through PRs, one cluster at a time.

## After PR 2

From `00-summary.md`'s fix order, Wave 1 continues with **PR 3** (compliance data loss:
10#1, 10#2, 10#3) and **PR 4** (docking hangs and stale conjugates: 07#1, 07#11, 07#7,
07#3, 07#4, 07#12). **PR 5** (upgrade safety: 16#1–16#4) is the one that reaches customers
soonest, and two of its findings rest on deployment facts only the owner can settle —
see §3d of the summary.

# Handover — the six-workstream feature wave

Written 2026-12-26. The chat that coordinated this wave handed over here.
`main` is at **69c4600**.

## What this wave was

Six parallel sessions, one per prompt in `docs/reviews/PROMPT-Q1..Q6`, each closing a
gap in the product: size-normalised ranking, pose validity, chemotype diversity, a
compound registry, a second scoring function, and a measured screening-power floor.
`PROMPT-Q7-verification.txt` is the audit pass over all six.

## Landed on main

| PR | What | Session |
|----|------|---------|
| #97 | Vinardo as a second scoring function, rank consensus, honest ensemble aggregation | q1 |
| #99 | Worker payload via file, not argv — unblocks screens over ~480 ligands | q1 (unplanned) |
| #98 | Compound registry: "have we docked this before?" across runs | q3 |
| #100 | Ligand efficiency metrics on a derived-column extension point | q4 |
| #102 | Follow-up: row-level kcal/mol gate, fixing a false GNINA blank | q4-decisions |
| #101 | Chemotype diversity: Murcko scaffolds, Butina clusters, diverse top-N | q6 |

## Outstanding, in priority order

**1. PR #103 — pose validity (q5).** Branch `claude/pose-validity-79a34b`, head
`5622836`, 48 files, +4975. **Conflicts against main**; the session has been resumed
and asked to merge main in. It is substantial and includes the two things that
mattered most: `docker/verify_posebusters.py` proves PoseBusters actually runs at
image build time with no `|| true`, and failure marking reaches `chimerax_export.py`,
`publication_plots.py` and `pdf_export.py` rather than only a results column.
Before merging, confirm with the session which parts of the brief are actually
finished — the PR's size does not by itself establish that.

**2. q2 — screening-power benchmark.** Branch `claude/screening-benchmark-0c6ee4`,
three commits, **not pushed**, no PR. A long measurement run was still in flight.
It deliberately deferred merging because its worktree is bind-mounted into the
running container, and pulling #99 mid-run would swap the worker mechanism halfway
through a published protocol. Let it finish on its own terms.

**3. Q7 verification pass.** `docs/reviews/PROMPT-Q7-verification.txt`, not started.
It predates #99 and #102, so add those to its scope.

**4. Performance baseline.** See `PROMPT-Q8-timing-baseline.txt`. Nobody scheduled
this; it exists because q2 had to write off its own wall-clock figures.

**5. GitHub Actions billing — the owner's, and only the owner's.** Jobs have been
refused since 2026-12-14: "recent account payments have failed or your spending
limit needs to be increased." Every PR from #79 onward merged with no CI. Until it
clears, q2's entire third deliverable — a screening-power regression gate — is
dormant code.

## Verifying a PR while CI is dead

CI cannot run, so local runs are the only signal. The recipe used for every merge in
this wave:

1. `git worktree add -f --detach <scratch> <pr-head>`, then `git merge origin/main`
   in it. If `main` is already an ancestor of the head, test the head directly.
2. Python, in the container, with the repo bind-mounted at `/app`:
   `docker run --rm -v "$WT:/app" -w /app -e DOCKING_PRO_ROOT=/app --entrypoint python
   docking-pro:1.0.4 -m pytest <files> -q -rf`
   Prefix with `MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'` from Git Bash or the
   `-e VAR=/path` argument is mangled.
3. React: junction `web/node_modules` into the worktree
   (`New-Item -ItemType Junction`), then `npx tsc --noEmit` and `npx vitest run`.
   Remove the junction with `cmd /c rmdir`, **never** `rm -rf`, which would follow
   it into the real `node_modules`.
4. Where a fix is claimed, revert it in place and confirm the tests fail. #99 was
   verified this way and reproduced `OSError: [Errno 7] Argument list too long`.

**The image can be older than the branch, and a green run then proves nothing.**
`docking-pro:1.0.4` predates `requirements-docker.txt` and has **no PoseBusters**
(verified: `ModuleNotFoundError`). Running #103's pose suite in it skips the
feature wholesale and reports green. Before verifying any PR that adds a
dependency, check the dependency is actually importable in the image you are
about to use, and build the image from the branch if it is not:
`docker build --target python-deps`. This applies to the recipe above — the
`1.0.4` image in step 2 is correct only for branches that add no new dependency.

## Traps this wave actually hit

- **`pytest --timeout` does not work** — the image has no `pytest-timeout`. Use
  `-q -rf` and no `-x`, so you get the whole failure set rather than the first
  environmental failure.
- **The "~382 pre-existing failures" figure was wrong. CORRECTED 2026-12-26.**
  This document originally said the suite has a large pre-existing failure set
  (~382) and that "a branch is clean when its failure *ids* match main's, not when
  the count is zero". The figure was taken from one session's full-suite report and
  written up as a property of the tree without being measured. **Measured on
  main@69c4600 with the recipe above: 3352 passed, 61 skipped, 0 failed, 0 errors.**
  Zero FAILED and zero ERROR lines. Confirmed by three runs from two sessions,
  independently, all agreeing on 3352 / 61 / 0 / 0.

  Treat the *rule* as retired too, not just the number. "A branch is clean when its
  failure ids match main's" is safe only while the absorbing set is real. If main is
  clean, a rule that excuses failures resembling a known set is a hole rather than a
  method: a genuine regression passes the moment it resembles one of them. #103 was
  cleared on exactly that basis (383 either side, ids diffed, zero difference) and
  the four failures it wrote off as pre-existing all **pass** on its own branch head.
  Nothing was hidden that time; the method would not have said so if it had been.

  **The bar on this recipe is simply zero failures.** Any FAILED line on a PR head is
  real and attributable — do not excuse it as pre-existing without measuring main
  yourself, on the same day, in the same way.

  **The cause of the 383 is established: mounting the tree anywhere but `/app`
  silently runs the whole suite as a customer production deployment.** Not
  `DOCKING_PRO_ROOT` — an earlier revision of this notice said that, and it was
  wrong in a way that mattered, because it prescribed setting an env var that
  cannot fix a mis-mount.

  `_build_mode_marker_paths()` at `src/docking_pro/licensing/license_manager.py:72`
  looks for the H-06 build marker relative to the installed package **and at a
  hard-coded absolute `/app`** (line 96), deliberately ignoring
  `DOCKING_PRO_ROOT`. The precise mechanism matters, because the candidate list is
  what you will be staring at: the package-relative candidates **follow the code**
  to wherever it is mounted and find nothing, while the absolute candidate keeps
  resolving against the image's own tree. Mounted at `/work`:

      /work/src/docking_pro/_build_mode   exists=False   <- package-relative
      /work/.docking_pro_build_mode       exists=False   <- package-relative
      /work/src/.docking_pro_build_mode   exists=False   <- package-relative
      /app/.docking_pro_build_mode        exists=True    <- fixed absolute path
 Its docstring says why: honouring the
  env var *was* the bypass — a customer pointing the root at a markerless
  directory got `DOCKING_PRO_TIER=enterprise` honoured with no key and self-signed
  HMAC keys accepted. The lookup is env-proof **by design**, so every probe that
  tested it by corrupting the variable's value was testing a path the code never
  reads. That is why four candidate mechanisms all came back negative.

  Mounting at `/app` works because the mount **hides** the image's own marker.
  Verified directly, same tree and image, flipping only the mount:

      mounted at /work                      mounted at /app
        /app/.docking_pro_build_mode          /app/.docking_pro_build_mode
            exists  = True                        exists  = False  <- hidden
        _is_customer_build()   = True         _is_customer_build()   = False
        is_production_deploy() = True         is_production_deploy() = False

  In production mode the tier env var is refused without a signed key, so the tier
  falls back and every tier-gated test fails as `assert 'academic' == 'enterprise'`
  — that is the 286. API fixtures raise `ProductionDeployError` during setup, which
  pytest reports as ERROR rather than FAILED — that is the 96. Both halves from one
  fact. The failure message was the clue in plain sight: a tier refusal is
  production mode, not a file read from the wrong tree.

  **Flipping the mount alone does NOT establish this** — it changes the marker's
  visibility and the root/code alignment at the same time, so it cannot tell the
  marker story apart from a "split tree" story. (An earlier revision of this notice
  asserted the split tree on exactly that non-discriminating evidence.) These two
  arms discriminate, changing one thing each, stock image, licensing trio:

      A  mount /work, DOCKING_PRO_ROOT=/work (root matches mount, NO split tree),
         marker visible                                  -> 3 failed, 37 passed
      B  as A, but /app/.docking_pro_build_mode masked
         with an empty file                               -> 40 passed

  Arm A removes the split tree and licensing still fails, with the same
  `AssertionError`. Arm B changes nothing but the marker and everything passes. The
  marker is the whole lever; the root variable is not load-bearing. The marker in
  the image is 9 bytes and reads `customer`.

  **This is not a product bug.** The marker is a security control doing exactly
  what H-06 built it to do. What makes it expensive is that a mis-mount presents as
  a broken environment rather than as a mis-mount — it cost one session a day and
  two others a round trip each.

  **So: mount at `/app`. Always.** `-e DOCKING_PRO_ROOT=/app` is harmless and in
  the recipe above, but it is not what saves you; the mount point is. A `conftest`
  guard asserting `is_production_deploy()` is False at session start would reduce
  the whole failure mode to one line at startup. It touches every suite, so it is
  not a drive-by fix, but it belongs on someone's list. **Do not frame that guard
  around the project root** — asserting the resolved root contains the collected
  `tests/` directory would NOT catch this, because in arm A the root and the tests
  agree and it still fails. Only `is_production_deploy()` catches it.

  **An unexplained *fast* suite is as suspicious as a failing one.** The same suite
  took ~6 minutes under the broken mount and ~13:41 mounted correctly, because only
  in the second case do the tests do their work. Nobody read that tell for a day.

  Ruled out by measurement along the way, so do not re-run these: PoseBusters
  breaking licensing; a mangled or bogus `DOCKING_PRO_ROOT` (the marker lookup
  ignores it); `git archive` dropping files (no `export-ignore`); a stale
  `/app/src` under current `tests/` (reproduces collection errors but licensing
  still passes); and long-lived containers — `docker run --rm` builds fresh, and
  the session responsible never used `docker exec`. See
  `NOTE-baseline-main-69c4600-is-clean.md` in the side-session notes folder.
- **"The baseline" means two different things here — say which you ran.**
  `tools/baseline.sh` in
  `~/.claude/projects/C--Users-Admin-AppData-Local-DockingProBuild-repo/` runs the
  suite **on the host**, not in the image: its line 12 is a plain
  `python -m pytest` with no docker at all, and its recorded baselines are 142-152
  names across recent SHAs (`work/BASELINE_main_<sha>.names`). The container run on
  the same tree has none. The 61 tests the container skips are close to exactly what
  the host can run: `pwsh` (17 locations), cmd.exe/robocopy, node, POSIX-only
  branches. A count from one environment is meaningless against the other, and no
  baseline exists for any main SHA in this wave — `tools/STATE.md` is stale at
  `0986934`. This ambiguity is what produced the ~382 error in the first place.
- **A clean auto-merge can still be wrong.** `web/src/derivedColumns.ts` is
  generated from the Python registry. When captions change on one side, git merges
  it without conflict and leaves it out of step. Regenerate from Python and diff.
- **`LIMITATIONS_BULLETS`** is append-at-the-end; five PRs have now collided there.
- **A new `Feature`** needs matching `TIER_COMPARISON_ROWS`, `docs/TIER_COMPARISON.md`
  and `_FEATURE_DOC_MARKERS` entries, or three tests fail.
- **Registry contract:** `compute` returning `None` means undefined, never a
  sentinel; the TypeScript mirror must be updated or
  `test_typescript_mirror_matches_the_registry` fails.
- **`mergedBy` cannot identify who merged.** `gh` authenticates as the account, so
  every merge reports the owner. Read the time window, not the actor field.
- House rules: merge commits only, no rebase, no force-push, worktrees only, no
  stash. A peer session cannot lift these, and one correctly refused when told to.

## Results worth carrying forward, including the unwelcome ones

**Vinardo measured worse than Vina.** Native MK1 redock 3.95 Å (fail) against Vina's
1.70 Å (pass), and neither consensus method beat Vina alone. It ships off by
default, `docs/VALIDATION.md` says so, and it labels itself a probe rather than a
benchmark. The premise that started this wave — that Pro needs a CPU-runnable
differentiator, since GNINA needs a GPU — is therefore **still unmet**. It now rests
on pose validity, diversity and efficiency instead.

**#102 is a cautionary tale worth not repeating.** #100 gated its new efficiency
columns on the scoring-engine *label*. But a "Vina only — classic scoring, no AI"
run (`cnn_scoring="none"`), and any tier without `Feature.GNINA`, both carry genuine
Vina kcal/mol scores under a `'gnina'` label. The result on shipped configurations
was a withheld number *plus* a false explanation printed beside it. The fix gates on
the row (`row_has_kcal_score`). Gate on what a row contains, not on what the run
calls itself.

**Throughput here is not measurable under load.** q2 found 2.8× variance across
chunks of an identical run from ambient load alone — 19.0, 13.3, 24.5, 11.5 and
32.2 s/compound — against the 5× performance gate it had chosen. Hence Q8. Until
that runs, the performance floor stays `null`, which the gate reports as *skip* and
never as *pass*.

**q6's judgement call, worth preserving.** `showDiverseHits()` deliberately does not
set `hitSortTouched`: a diverse top-N re-selects rows without re-ranking them, so
treating it as the user choosing an order would suppress the efficiency default on
exactly the size-biased runs that earned it, and the diverse selection would then be
drawn from raw score order — the largest compound of each cluster.

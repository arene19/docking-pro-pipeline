# Handoff: the review fix order — what is done, in flight, and next

Written 2026-12-14, evening. Replaces the earlier version of this file (`44a950a`), whose
state of play went stale within hours. Several sessions work in parallel, so **re-check
section 1 against GitHub before you start**:

```
gh pr list --repo arene19/docking-pro-pipeline --state all --limit 20
git worktree list
```

**To start the next chat, paste this:**

> Read `docs/reviews/NEXT_PR_PROMPT.md`, check the state of play is still true, then do the
> task it names.

---

## 1. Where things stand

The 16-area bug review is in `docs/reviews/`. `00-summary.md` has 159 findings, nine
duplicate clusters (D1–D9) and a fix order of 24 PR-sized groups. The per-area files
`01-*.md` … `16-*.md` have the full write-up for each finding.

**Naming trap:** "PR N" in `00-summary.md` is a *fix-order slot*. GitHub numbers differ,
for example summary PR 6 is GitHub #10. The table maps them.

**Nothing from the review has merged.** `main` is at `44a950a` (docs only since
`ca2bb6e`).

### Open on GitHub — do not touch, merge or duplicate

| GitHub | Summary slot | Branch | Covers | CI (at writing) |
|---|---|---|---|---|
| [#5](https://github.com/arene19/docking-pro-pipeline/pull/5) | PR 1 | `claude/fix-station-isolation-f66557` | Station isolation, **D1** | green |
| [#6](https://github.com/arene19/docking-pro-pipeline/pull/6) | PR 2 | `claude/gnina-score-direction` | GNINA score direction, **D2** (08#1, 08#2, 03#6, 03#8) | green |
| [#7](https://github.com/arene19/docking-pro-pipeline/pull/7) | PR 3 | `claude/fix-compliance-data-loss` | Compliance data loss, 10#1–10#3 | green |
| [#8](https://github.com/arene19/docking-pro-pipeline/pull/8) | PR 4 | `claude/docking-hangs-stale-conjugates` | Docking hangs and stale conjugates, 07#1, 07#3, 07#4, 07#7, 07#11, 07#12 | green |
| [#9](https://github.com/arene19/docking-pro-pipeline/pull/9) | PR 5 | `claude/upgrade-safety-7c1505` | Upgrade safety, 16#1–16#4 | green |
| [#10](https://github.com/arene19/docking-pro-pipeline/pull/10) | PR 6 | `claude/path-containment-f6fa4b` | Path containment, **D3** + **D7** | tests green, smoke jobs pending |

Auto-fix (the app's CI watcher) is on for #6, #7, #8 and #10. For #9 it may be off: check
the switch on its row in the app.

### In flight in other sessions (no PR yet when this was written)

| Summary slot | Worktree branch | Covers |
|---|---|---|
| PR 7 | `claude/run-lock-cancel-ab0129` | Run lock and cancel, **D5** (06#7–06#10, 15#2) + **D4** (02#4, 04#4, 04#8, 06#11) |
| PR 8 | `claude/ssrf-credentials-d9e567` | SSRF and credential forwarding, 11#1–11#4 |
| PR 9 | `claude/export-correctness-*` | Export correctness, 03#2, 03#3, 03#4, **D8** (03#5, 14#6) |

If one of these has no PR by the time you read this, look at its worktree under
`.claude/worktrees/` before assuming it was abandoned. Never pick up another session's
branch without asking the user.

**Correction to the previous version of this file:** it said `3c93984` on #8 was cluster
D4. It is not. `3c93984` fixes #8's own new subprocess runner, so a worker killed by a
cancel is reported as cancelled. D4 (one process-wide cancel flag and tracked process
shared by all jobs) is untouched by #8 and is fully in PR 7's scope.

### Overlaps between open PRs (expect small merge conflicts)

- `pipeline/cancel.py`: #8 adds `run_cancellable_subprocess()`. PR 7 makes cancel state per
  job. PR 7 was told to keep the public names #8 calls (`check_cancelled`, `is_cancelled`,
  `register_subprocess`, `clear_subprocess`, `terminate_subprocess_tree`).
- `paths.py`: #5 changes `get_active_station` / `active_station_context`. #10 adds
  `validate_path_component` and a containment check in `rel()`.
- `api/results_export_routes.py` and `export/report_export.py`: #6 and PR 9 (and possibly
  #10, for `run_id`).
- `db/workspace_db.py`: #7 adds `delete_audit_events_by_ids`. PR 10 (below) will touch the
  last-Admin guard at `:386-409`, a different function.

Suggested merge order: #5 → #10 → the rest in any order, resolving the overlaps above as
they come.

---

## 2. Your task: summary PR 10 — Auth and SCIM

First unclaimed group in Wave 2. All five findings reach either a lockout or a missing
permission check.

| ID | Conf. | Where | What |
|---|---|---|---|
| 01#2 | confirmed | `api/scim_router.py:233-239`, `identity_gov/scim.py:152-154`, `db/workspace_db.py:357-363` | A SCIM role PATCH bypasses the last-Admin guard and demotes Admins to the default role (**D9**) |
| 01#4 | confirmed | `api/scim_router.py:94-96`, `db/workspace_db.py:393-400` | SCIM deactivate/DELETE of the last Admin returns 500 and leaves the departed user as Admin (**D9**) |
| 05#5 | plausible | `db/workspace_db.py:386-409` | The last-Admin guard is check-then-act, so two concurrent demotions leave zero Admins (**D9**) |
| 15#6 | plausible | `db/workspace_db.py:386-407` | Same bug from the Streamlit side: two admins demoting each other (**D9**) |
| 01#3 | confirmed | `api/admin_routes.py:302-310, 326-335, 433-449` | Station-restricted Managers read audit trails and certificates, and e-sign runs, by omitting `station_id` |
| 01#6 | confirmed | `api/admin_routes.py:161-163, 903-907` | `expires_days` on API-key minting is accepted and ignored, so every minted key is permanent |

**D9 reopens backlog item N-006.** Update that `AUDIT_BACKLOG.md` row rather than adding
a new one. 05#5 and 15#6 need the concurrency repro from §3a of the summary: two
overlapping demotions in threads. Make the guard atomic in one transaction (for example a
conditional `UPDATE … WHERE (SELECT COUNT(*) …) > 1`, or `BEGIN IMMEDIATE`), and route
SCIM PATCH, deactivate and DELETE through the same guard.

**Testing the API side needs CI.** The SCIM and admin API tests import `fcntl`, so they
error on Windows. Write the DB-level guard tests so they run locally, and say in the PR
which tests only CI exercises.

After PR 10, the next unclaimed groups are PR 11 (desktop trust, 12#1, 12#2, 12#5, 12#6),
then Wave 3 (PR 12–18) and Wave 4 (PR 19–24), all listed in `00-summary.md` §4.

---

## 3. How every PR so far was done (keep doing this)

- Branch from a freshly fetched `origin/main`, in your own worktree. This main checkout is
  usually on someone else's PR branch, and Auto-fix sessions switch it. Check
  `git rev-parse --abbrev-ref HEAD` before any commit.
- Re-read every cited `file:line` and confirm each finding before fixing. Leave out any
  that don't reproduce, and say why.
- Fix at the root, then grep for other callers with the same defect.
- **Regression tests that fail on the old code.** Prove it in a throwaway detached
  worktree: `git worktree add --detach <tmp> origin/main`, copy the new test file in, run
  it, then remove the worktree. **Do not use `git stash`**: the stash stack is shared by
  every session in this repo. Report "N of M fail on old code" and explain the ones that
  pass on both (usually guards against over-blocking).
- Full suite, compare **name sets**, not counts:
  ```
  python -m pytest -q -p no:cacheprovider --continue-on-collection-errors tests -rfE > out.txt
  grep -aE "^(FAILED|ERROR) tests/" out.txt | sed -E 's/ - .*//' | sort -u
  ```
  `-a` matters, because pytest's output contains binary bytes. Without
  `--continue-on-collection-errors` the run stops after 20 s on three modules that can't
  import on Windows. Baseline name list from `main`:
  `C:\Users\Admin\AppData\Local\Temp\claude\s\817174173414\scratchpad\baseline.names`
  (62 failed, 102 errors). Filter it with the same `grep`, because it also holds four
  captured log lines that start `ERROR    docking_pro`. A scratchpad can be wiped; if it's
  gone, rebuild the baseline from a clean `main` worktree.
- Known differences that are not yours:
  - `test_beta_gate_fixes.py::test_assert_customer_pack_script_passes_scrubbed_release`
    fails whenever WSL `bash.exe` times out (`HCS_E_CONNECTION_TIMEOUT`), and always in a
    worktree, which lacks the gitignored `release/` packs.
  - The Windows-only failures in `test_cancel_workspace_validation.py`
    (`os.getpgid`/`killpg`) leave the process-wide cancel flag set, so later tests can fail
    or pass depending on order.
- PR description: say which summary slot it is, list the finding IDs, and give the trigger
  and fix per finding with `file:line`. Then cover test coverage with the old-code count,
  the suite diff, what was not verified here, and the `AUDIT_BACKLOG.md` rows needed on
  merge. Do not merge. One review group per PR. Keep docs out of code PRs.

### Environment (Windows 11)

- Python 3.12 at `python`. Not installed: `fcntl` (Unix-only), `vina`, `meeko`,
  `openpyxl`, `ruff`, and about a dozen scientific packages. Docker Desktop's engine has
  been unresponsive all day, so API, engine and image checks run only in CI. CI runs the
  suite in the Docker image for three tiers, plus image smoke jobs.
- To import `covalent_engine` without Vina, put a stub `vina.py` on `PYTHONPATH`. The new
  #8 tests do this through a fixture.
- Linux-only shell tests can run under Git Bash through a pytest plugin that sends `bash` to
  Git's `bash.exe` (otherwise Windows picks WSL's, which times out). The PR 5 session left
  one at `C:\Users\Admin\AppData\Local\Temp\claude\s\274901952339\scratchpad\plug\force_posix.py`
  (scratch, not committed).
- `tests/conftest.py` puts the checkout's own `src/` on `sys.path`, so a worktree tests its
  own code. Git has `core.autocrlf=true`.

---

## 4. Loose ends found along the way (nobody owns these yet)

| Where it came up | What | Belongs to |
|---|---|---|
| #6 | 07#6, the GNINA pose-table regex, was left out deliberately. The obvious `[ \t]+` fix would drop `best_affinity` under `--cnn_scoring none`, and it can't be tested without a GNINA binary. | §3b script / PR 21 |
| #8 | PLIP's subprocess runner (`pipeline/analysis.py:601`) has the same unread-pipe pattern as 07#1. Switch it to #8's `run_cancellable_subprocess` once #8 merges. | PR 17 (08#4) |
| #8 | `cancel._signal_process_tree` calls `os.getpgid`, which doesn't exist on Windows, so cancel/timeout raises `AttributeError` there. Matters only if Windows runs docking natively. | unassigned |
| #9 | 10#4 is still "plausible". The user doesn't know whether the AWS Batch job-definition image wraps the command with its own S3 upload. Settle this before PR 22. | PR 22 |
| #9 | `AUDIT_BACKLOG.md` P10-10 is tagged FIXED, but 16#4 shows `verify-release.sh` never tested a running stack. Update that row. | #9 on merge |
| #10 | `custom_pdb_path` is still unconfined (`pipeline/receptor_paths.py:23-26`). `PUT /config` can point it at another station's PDB. It needs a write-side check with grandfathering, because the IQ/OQ dry run (`compliance/pack/iqoq.py:337`) uses a temp file outside any station. | unassigned |
| #10 | The pose glob `{ligand}_*_docked.pdbqt` prefix-matches longer names (`foo` matches `foo_bar`) in cache clear and `ligand_detail`. This is the same class as D8, so check whether PR 9 covered it. | PR 9 or follow-up |
| review §3b | Five findings wait on tools present only in the Docker image (07#3 Meeko, 07#6 GNINA, 07#8 Open Babel, 03#7 and 10#8 fpdf2). One script in the container would settle all five. | unassigned |

### `AUDIT_BACKLOG.md` on merge

- No rows exist yet for D2, 10#1–10#3, 07#1/#3/#4/#7/#11/#12, 16#1–16#4, D3, D7, or the
  PR 7–9 findings. Add them as each PR merges.
- Re-tag the reopened rows as their fixes land: P3-019 (#5), P3-001 (PR 7), N-006
  (PR 10), N-017, N-009, N-015, H-06/P4-001, P1-010, and P10-10 (#9).

Each side session also left hand-over notes, with deployment answers and follow-ups, in
the app's shared notes folder:
`C:\Users\Admin\AppData\Local\Claude-Data\claude_pzs8sxrjxfjjc\side-session-notes\local_9b31b765-457d-4f48-8664-a77b39cf87c9\`

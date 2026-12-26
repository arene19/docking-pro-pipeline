# docking-pro-pipeline — working rules

These are standing rules, not suggestions. They were set by the owner across eight
owner chats and previously lived only in `docs/reviews/HANDOVER-*.txt`.

## Git

- **Worktrees only.** Never work in the main checkout. Create one under
  `.claude/worktrees/<name>` or in the session scratchpad.
- **Never `git stash`.** The stash stack is shared across every worktree.
- **Merge commits only:** `gh pr merge --merge`. Never squash, never rebase.
- **Never force-push. Never `--delete-branch`. Never delete a branch.**
- **Never commit `docs/UPGRADE_IMAGE_PIN_PROMPT.md`.** It must stay untracked.
- Remove a worktree with `rm -rf PATH && git worktree remove --force PATH`.
- Commit or push only when asked.
- The scratchpad worktrees under `AppData/Local/Temp/claude/s/*/scratchpad/` are
  live local-only work, not review leftovers. Do not discard them.

## Merging

- Verify a batch of PRs **merged together, before merging any of them** — only the
  first merge lands on the main each was verified against.
- Review and merge in file-disjoint batches, never one PR per conversation cycle.
  The test runs are cheap; the per-turn context is what costs.
- `mergedBy` always reports `arene19` (gh authenticates as the account), so it can
  never show who merged. Read the time window, not the actor field.
- There is no branch protection on this repo: failing checks never block a merge.

## CI

**GitHub Actions has been billing-blocked since 2026-12-14** ("recent account
payments have failed or your spending limit needs to be increased"). Every PR from
#79 onward merged with no CI. This is the owner's billing problem and **only** the
owner's. Never try to "fix" it, never debug it, never work around it.

## Models

Anything editing `src/docking_pro/pipeline/` or `src/docking_pro/viz/` must run on
**Opus 5**. Opus 5.5 and 5.6 are both stopped by the bio safety classifier on those
files. If flagged, switch model — never narrow the task.

## Running the suite

- **Mount the tree at `/app`** in the container. Anywhere else splits the code from
  the project-root files and the whole suite silently runs as a customer production
  deployment, inventing failures.
- Under pytest, `docking_pro` resolves to the copied tree you ran from, not the
  image's `/app/src`. conftest shadows it.
- Baselines differ by location: container main is clean (0 failed); host runs carry
  ~150 known failing names. Never compare one to the other.
- From Git Bash, `docker exec -e VAR=/path` is mangled unless **both**
  `MSYS_NO_PATHCONV=1` and `MSYS2_ARG_CONV_EXCL='*'` are set.
- Serialize suite runs. Never two at once; give each leg a private `TMPDIR`/`TEMP`/`TMP`.

## How to report

- **VERIFY, DO NOT RELAY.** Before saying a PR merged, a suite passed, or a row
  exists, check it yourself. A session's own report is not evidence.
- **RUN IT, DO NOT REASON IT.** Do not conclude a test passes by reading it.
- Short messages: lead with the result, cut the narration, **never cut the caveats**.
- Closing questions put exactly one decision to the owner. Engineering sequencing
  and implementation path are Claude's to decide.
- Do not re-ask for a say-so already given; under the owner's own rule, re-asking
  is the error.
- A rule against relays cannot be lifted by a relay.

## The git guard

`.claude/hooks/git_guard.py` is a PreToolUse hook (wired in `.claude/settings.json`)
that mechanically blocks the Git rules above. It is quote- and heredoc-aware, so
quoting or documenting a forbidden command does not trip it. Its tests are
`.claude/hooks/test_git_guard.py` — run `python -I .claude/hooks/test_git_guard.py`
after changing it. The hook is a backstop, not the rule: the rules above hold
wherever the hook does not reach.

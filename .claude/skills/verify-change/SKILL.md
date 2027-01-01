---
name: verify-change
description: Prove a change to docking-pro-pipeline works before saying so. Use before any merge, before writing "passes", "fixed", "done" or "verified", and when the owner asks "did it pass?" or "what did you run?". Wraps scripts/merge-check.sh and ends in the three-line report the owner reads.
---

# verify-change

The owner does not read logs. They read three lines: **what ran, what was not checked,
what is hardest to undo.** This skill produces those lines from commands, never from
reading code. A conclusion reached by reading is not a result.

## 1. Pick the leg

| When | Command | Counts as a pass? |
|---|---|---|
| Before any merge | push, open the PR, wait for CI, then `bash scripts/merge-check.sh --ci --session <your local_… id>` | Yes, only on exit 0 |
| CI down, out of minutes, or edited by the PR | `bash scripts/merge-check.sh --session <id>` | Yes, only on exit 0 |
| Mid-work, fast loop | `bash scripts/merge-check.sh --quick --session <id>` | Never (exits 2 on green) |
| One step | `bash scripts/merge-check.sh --only "<step>" --session <id>` | Never |
| What would run | `bash scripts/merge-check.sh --list` | Runs nothing |

Get your id with `get_session` on yourself, and **pass a full `local_…` id**. The tag is
`${SESSION:6:8}`, so the default `unknown` yields `mc-n-` and an id of 6 characters or
fewer yields `mc--` — neither ties the lock or the containers to a chat, and `--session`
re-derives the tag with no fallback. (Measured on #268's head; queued as its defect.)

`--only`, `--session` and `--minutes` exit **64** without a value. The lock's owner file
quotes an estimate summed from the steps you asked for; pass `--minutes <n>` when you know
this run will differ, because other chats judge a dead hold by it.

## 2. Before you start: the machine is shared

With `--ci` the run holds the box for about ten minutes, or not at all for a tests-or-records-only
change. Without it, about 40 minutes: the suite runs three times, once per tier CI tests (`suite` =
academic, `suite-pro`, `suite-enterprise`), one after another inside one lock hold, each in four containers on
its own copy of the tree (5m27s for one leg on 2027-01-01, against 35m05s in one). `merge-check.sh` takes the suite lock
itself and exits **75 (NOT RUN)** if anyone holds it, so do not take the lock by hand
first. Look before you queue:

```bash
cat C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock/owner 2>/dev/null || echo "lock free"
ls C:/Users/Admin/AppData/Local/DockingProBuild/suite.queue/
```

If it is held, do not use `--no-lock` and never clear a lock you did not take. Queue
by the rules in CLAUDE.md "Sharing the machine", or report "not run: machine busy".
That is a valid answer. A pass is not.

Start the run with `run_in_background` and wait for the notification. Do not poll, and
do not edit `scripts/merge-check.sh` while it runs, because bash reads it lazily.

## 3. Read the exit code, not the scroll

| Exit | Meaning |
|---|---|
| 0 | Every step ran and passed — **or `--list`, which runs nothing.** Read which you asked for. |
| 1 | FAIL: the summary names the step. **Also a mistyped step name** (`--only sweet`). |
| 2 | Partial run (`--quick`/`--only`) that was green. **Not a pass.** |
| 3 | Fake run (`MERGE_CHECK_FAKE=1`). Nothing was tested — and it overrides every other code below, so never probe exit codes with it set. |
| 64 | Bad *flag*, or a flag without its value. A bad step name is 1, not this. |
| 70 | The lock owner file was not written |
| 78 | `--ci`, and CI is missing, unfinished or red on this commit: nothing was run. |
| 75 | Machine busy: NOT RUN — **only for `suite`, `image` and `first-hour`.** `--only rules` and `--only web` never consult the lock (read from the `needs_machine` guard, not run). |

On a FAIL, read the failing step's own output (the traceback, not the count line) before
calling it yours or someone else's. Do not compare the container suite to the host
baselines in the user-level `tools/` folder, because those are a different run.

## 4. Prove the change itself, not just "nothing broke"

merge-check answers *did anything break*. It does not know what your change claims.
Add one targeted check that **can go red**:

- Run the test that covers the claim on your branch, then on `origin/main` (or with the
  fix reverted). If it passes on both, it does not test your change.
- A targeted leg proves only files you can show were collected:
  `python -m pytest <file> --collect-only -q | tail -1`.
- For anything a lab sees, run it the way a user would (the app's own screens, or
  `scripts/first-hour-check.sh`). Passing tests are not the same as a working app.

## 5. A fresh reviewer, only where it pays

For changes to the science, the licence, or anything a lab sees, spawn **one** `Agent`
subagent to try to break the change. Give it the diff (`git diff origin/main...HEAD`)
and the commands to run, **not your conclusion**. A reviewer that is handed your
hypothesis tends to confirm it. Re-run whatever command its finding rests on before you
repeat the finding. Other changes need no reviewer.

## 6. Report

Lead with the result. Use exactly these lines, each with something in it:

```
Ran:            <command> on <git rev-parse --short HEAD> (parents: <git log -1 --format=%p>), <UTC time> -> <summary line, exit code>
Also ran:       <the targeted check, with its red control>
Didn't check:   <steps skipped, NOT RUN, partial legs, anything only read, CI state per CLAUDE.md "CI">
Hardest to undo:<the irreversible part: a merge, a schema/column change, a shipped pack, a key, a user's data>
```

"Didn't check" is never "nothing". If every step ran, name what merge-check cannot see:
real customer keys, Windows-native installs, and the owner's own walk through the app.

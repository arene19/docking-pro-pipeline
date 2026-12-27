# Handover: test and merge PRs #73–#76

Written 2026-12-25. For a fresh chat. Everything needed is in here; you should
not have to ask the owner anything to finish this.

---

## Your authority on this task

**The owner lifted the per-PR merge rule permanently on 2026-12-25.** Asked
whether to relax it for this batch or for good, they said "Relax it
permanently". So merge this repository's PRs without stopping to ask.

Test, then merge #73, #74, #75 and #76 in that order. Report once at the end.

**What was lifted is merging, and only merging.** A force-push, a release,
deploying anything to AWS, deleting anything, or merging in another
repository still needs the owner's say-so. So does anything irreversible that
is not one of these merges.

And lifting the permission did not lift the engineering rule underneath it:
**verify before you merge.** Only the first merge lands on the base the rest
were verified against, so re-check as you go. A clean `git merge-tree` tells
you the merge applies, not that it works.

---

## What you are merging

`main` is at **039e2ad**. Merge in this order:

| PR | Branch | What it is |
|---|---|---|
| [#73](https://github.com/arene19/docking-pro-pipeline/pull/73) | `claude/error-catalogue-step13` | Error catalogue: 41 codes, the `errors` module, two FastAPI handlers, the same JSON embedded in the desktop shell, `docs/ERROR_CODES.md` |
| [#74](https://github.com/arene19/docking-pro-pipeline/pull/74) | `claude/report-a-problem-step14` | Report a problem: the bundle, its redaction and pseudonymisation, the React form |
| [#75](https://github.com/arene19/docking-pro-pipeline/pull/75) | `claude/report-endpoint-step15` | The report endpoint: `infra/reports/`, `scripts/report.py`, the privacy paragraph |
| [#76](https://github.com/arene19/docking-pro-pipeline/pull/76) | `claude/release-script-step12` | `release.sh`, `update_signing.py`, `build_update_manifest.py` |

**#73 must go before #74.** They both edit `web/src/api.ts`. It merges clean
either way, but #74's UI consumes the coded errors #73 defines, so a merged
tree with #74 alone is not a state anybody should bisect through.

#75 and #76 are file-disjoint from everything and from each other. They could
go in any order; the one above is just the plan's order.

As of 039e2ad all four were confirmed to merge clean, with
`git merge-tree --write-tree origin/main origin/<branch>`.

---

## What to do

### 1. Verify the batch together, before merging any of it

Make one throwaway worktree, merge all four into it, test, then throw it away.
Do **not** test each PR separately against `main`: only the first merge lands on
the base it was verified against, so a per-PR run tells you less than one
batch run.

```bash
cd /c/Users/Admin/AppData/Local/DockingProBuild/repo
git fetch origin
W=".claude/worktrees/merge-verify"
git worktree add --detach "$W" origin/main
cd "$W"
for b in claude/error-catalogue-step13 claude/report-a-problem-step14 \
         claude/report-endpoint-step15 claude/release-script-step12; do
  git merge --no-ff --no-edit "origin/$b" || { echo "CONFLICT in $b"; break; }
done
```

### 2. Run the suites on the merged tree

**Python — in the container, not natively.** The suite does not run on Windows:
`tests/test_api_server.py` imports `fcntl` through `job_store`. Mount the
worktree; `tests/conftest.py` puts the mounted `src` ahead of the image's own.
The full run takes about 17 minutes.

```bash
MSYS_NO_PATHCONV=1 docker run --rm \
  -v 'C:\Users\Admin\AppData\Local\DockingProBuild\repo\.claude\worktrees\merge-verify:/work' \
  -w /work -e MPLCONFIGDIR=/tmp/mpl docking-pro:1.0.4 \
  /opt/venv/bin/python -m pytest tests/ -q -p no:cacheprovider
```

Expect **3010 passed, ~61 skipped, 0 failed**. (3009 passed on 2026-12-25 with
one pre-existing failure, since fixed and merged as #77.)

Two suites skip tests in the container for environmental reasons, and that is
correct, not a problem to fix:
- `tests/test_release_tooling.py` skips 4 — the image has no `git`, and those
  four read `Fixes:` trailers out of a git log. Run that one file natively to
  cover them.
- `tests/test_report_endpoint.py` is skipped whole if `boto3` is missing; the
  image has it, so it should run.

**TypeScript.** The worktree has no `node_modules`; junction the main
checkout's in, and **remove the junction before removing the worktree** — git
otherwise follows it and deletes the real one.

```powershell
cmd /c mklink /J "C:\Users\Admin\AppData\Local\DockingProBuild\repo\.claude\worktrees\merge-verify\web\node_modules" "C:\Users\Admin\AppData\Local\DockingProBuild\repo\web\node_modules"
Set-Location "C:\Users\Admin\AppData\Local\DockingProBuild\repo\.claude\worktrees\merge-verify\web"
node .\node_modules\typescript\bin\tsc -p tsconfig.json --noEmit
```

Expect exit 0.

**Rust (#73 adds `desktop/src-tauri/src/errors.rs`).** Point
`CARGO_TARGET_DIR` at the main checkout's `target` so it does not rebuild from
scratch.

```powershell
$env:CARGO_TARGET_DIR="C:\Users\Admin\AppData\Local\DockingProBuild\repo\desktop\src-tauri\target"
Set-Location "C:\Users\Admin\AppData\Local\DockingProBuild\repo\.claude\worktrees\merge-verify\desktop\src-tauri"
cargo test --lib errors::
```

Expect 4 passed.

### 3. Check the two cross-branch seams

These are the places where two PRs meet, and where a clean merge can still be
wrong. Both were good on 2026-12-25; confirm they still are.

**`web/src/api.ts`** — #73 adds `CodedError`, `isCodedError`,
`codedErrorLabel`, `ApiError.coded` and `parseError`; #74 adds the report
types and client functions. `tsc` passing is the check.

**`build_update_manifest.py` against the real catalogue** — on #76 alone there
is no catalogue, so the `Fixes:` check only warns. Merged, it becomes strict.
Confirm it reads the file:

```bash
cd .claude/worktrees/merge-verify
python -c "import sys; sys.path.insert(0,'scripts'); import build_update_manifest as b; k=b.known_codes(); print(len(k), 'E3002' in k)"
```

Expect `41 True`.

### 4. Tear down, then merge

```bash
# junction first, or git deletes the real node_modules
cmd //c rmdir "C:\Users\Admin\AppData\Local\DockingProBuild\repo\.claude\worktrees\merge-verify\web\node_modules"
cd /c/Users/Admin/AppData/Local/DockingProBuild/repo
rm -rf ".claude/worktrees/merge-verify" && git worktree remove ".claude/worktrees/merge-verify" --force
```

Never `git worktree prune` — on Windows it follows links and deletes the
owner's files.

Then merge, **merge commits, in order**:

```bash
for n in 73 74 75 76; do
  gh pr merge $n --repo arene19/docking-pro-pipeline --merge \
    --subject "Merge pull request #$n from arene19/$(gh pr view $n --repo arene19/docking-pro-pipeline --json headRefName --jq .headRefName)"
  git fetch origin && git rev-parse --short origin/main
done
```

If any merge is refused, stop and report; do not use `--admin` and do not force
anything.

---

## Known conditions — do not try to "fix" these

**GitHub Actions is blocked account-wide.** Every job on every branch, `main`
included, fails in 5–8 seconds with:

> The job was not started because recent account payments have failed or your
> spending limit needs to be increased.

It is a billing problem, not a code problem, and it is why all four PRs show 7
red checks. Confirmed against `main`'s own push runs. **Do not attempt fixes,
do not rerun jobs, and do not treat red checks as a reason to hold a merge.**
The local runs above are the verification.

**Docker Desktop may be down.** If the engine is unreachable, start
`C:\Program Files\Docker\Docker\Docker Desktop.exe` and wait for
`docker version` to answer. **Never stop or remove the owner's containers or
images**, and never any WSL distro except `AreneDocking-spike*` ones you
created yourself.

**Do not touch `C:\Users\Admin\.wslconfig`** — it affects every WSL distro and
Docker Desktop. Ask first, and restore it after.

**Do not deploy anything.** #75 contains a CloudFormation template; no AWS
account exists for it yet and nothing has been deployed. Merging it deploys
nothing, which is correct.

---

## Repo rules that still apply

- Worktrees only; one branch per PR off `main`.
- Merge commits — never squash, never rebase.
- No force-push, ever.
- No bare `git stash` / `git stash pop`: the stash stack is shared with every
  other worktree and other sessions. Use a temporary WIP commit instead.
- Python tests run in `docking-pro:1.0.4`, never natively.
- Use Opus 5 for anything touching the docking pipeline or visualisation.
- Lab structures, SMILES and results must never leave a PC by default.

---

## After the merges — real follow-ups, each its own PR

In rough priority order. Each is its own PR, built and verified the usual way;
the lifted rule means you need not ask to *merge* them, but do not start
building them without the owner asking for them.

1. **The customer never sees their ticket.** #75's endpoint answers
   `{"accepted": true, "ticket": "AR-1042", "fixed_in": ...}` and #74's UI
   already renders both, but #74's `send_report` in
   `src/docking_pro/api/report_routes.py` reads only the HTTP status from
   `post_json`. A few lines: have `post_json` return the body, pass `ticket`
   and `fixed_in` through. This was only deferred because the two PRs could
   not depend on each other.
2. **Step 13, second half.** The shared React error view that shows
   `E2104 · ref 7KQ-4F2` with a Report button — `ReportProblem` already takes
   `code` and `reference` props, so it has something to open. Plus converting
   the existing `HTTPException(..., detail=...)` call sites to codes, which
   changes response bodies the UI parses and therefore wants its own PR.
3. **`report_routes.py` should report the manifest URL** in a report's facts.
   Without it you cannot tell which installs have migrated to a new update
   host, and the stragglers are invisible.
4. **The signed `manifest_url` redirect must ship before the first customer
   install.** It is in the plan's manifest spec and in
   `build_update_manifest.py`, but the client side is step 10, which does not
   exist. If an install ships without the client honouring the redirect, the
   move from GitHub Releases to our own CloudFront origin stops being
   reversible for that install. This is the single most time-sensitive item
   in the whole route B plan.

Context for all of it: `docs/INSTALL_ROUTE_B_PLAN.md`,
`docs/INSTALL_ROUTE_B_SPIKE.md` (the handover section at the end),
`docs/SHIPPING_RUNBOOK.md`, and
`docs/decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md` — all now on `main`.

Three questions are still open with the owner, from that decision brief: one
AWS Organization with two accounts or a single account; which region (it goes
in the privacy statement, so it is awkward to change later); and the domain.

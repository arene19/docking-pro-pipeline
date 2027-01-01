# Free CI on a self-hosted runner (WSL Ubuntu)

Hosted Actions minutes ran out on 2027-01-01 and the owner will not pay. This runs four CI jobs on
the owner's own box instead. **It is off until the repository variable `CI_RUNS_ON` is set to
`docking-ci`; unset it and CI is exactly what it was (hosted).**

## Trust assumption (read before turning it on)

**A job on this runner is arbitrary code running as the Linux user `amar` in WSL.** That user is in the
`docker` group (root on the Docker Desktop VM) and WSL mounts `C:` at `/mnt/c`, so a job can read the
signing keys in the main checkout (`vendor.env`), the licence key (`.env`), every chat's worktree and
the suite lock. This is acceptable only because:

- the repository is **private** with one collaborator (`arene19`), and fork pull requests do not run
  workflows (`gh api repos/arene19/docking-pro-pipeline/actions/permissions/fork-pr-workflows-private-repos`);
- nobody who can push a branch or open a PR is untrusted.

**If the repository ever goes public, gains a collaborator you do not trust, or enables fork-PR
workflows, remove the runner first** (`gh api -X DELETE repos/arene19/docking-pro-pipeline/actions/runners/<id>`
and `systemctl --user disable --now docking-ci-runner` in WSL). The hooks below protect the *shared
daemon* from honest mistakes; they do not contain hostile code.

## What runs where

`runs-on: ${{ vars.CI_RUNS_ON || 'ubuntu-latest' }}` on exactly four jobs: **`test`** (the three tier
legs), **`e2e`**, **`sdk-tests`**, **`web-build`**. With the variable set, every other job is
**skipped** (`if: vars.CI_RUNS_ON == ''`) rather than queued on a hosted runner that has no minutes
and turns red in seconds. Skipped is not passed: while the variable is set nothing runs
`customer-deploy`, `customer-image-smoke`, `api-smoke`, `desktop-cargo-check`, `desktop-launch-smoke`,
`gpu-image-smoke`, `validation-smoke-gate` or `desktop-build` (a `v*` tag builds no desktop artifacts),
and `ci-summary` is skipped too. `scripts/merge-check.sh` covers the customer image and the first hour
locally; the rest has no coverage until the variable is unset.

`tests/test_ci_runner_lock.py` fails if a fifth job is routed to the runner, if a non-runner job loses its
skip guard, or if a runner job gains `sudo`, `image prune`, `compose up/down` or `docker rm/stop/kill`.

## Why only those four: the daemon is shared

WSL's `docker` is the **same daemon** as Windows and as the live `docking-pro-api` container, so:

| Hazard | What keeps the runner off it |
|---|---|
| `docker-compose.yml` fixes `container_name: docking-pro-api` (live) | runner jobs only `compose run --no-deps` (run containers are named `dpci-docking-pro-run-*`); no job that runs `up` is routed here (`desktop-launch-smoke` is skipped) |
| `compose build` retags `docking-pro:1.0.4` | runner `.env`: `DOCKING_PRO_IMAGE=docking-pro:ci-runner` |
| compose project `repo` owns the live network/containers | runner `.env`: `COMPOSE_PROJECT_NAME=dpci` |
| `gpu-image-smoke` runs `sudo docker image prune --all --force` (every chat's images) | not routed; test asserts no `prune` in a runner job |
| `desktop-cargo-check` needs `sudo apt` (no passwordless sudo) | not routed |
| Both variables must actually reach jobs | `job-started.sh` **fails the job** if either is missing |
| A cancelled step leaves its container running in the daemon | `job-completed.sh` removes containers labelled compose project `dpci` (the literal, never the variable) and network `dpci_default` |

Left behind on purpose: the image `docking-pro:ci-runner` (layer cache), and the build cache, which is
shared with everyone. Nothing here prunes either.

## The suite lock

`CLAUDE.md` allows one heavy run at a time, so **each runner job holds `suite.lock` for its whole
duration** (runner job hooks; `scripts/ci-runner/ci-lock.sh`). Same protocol as every chat: write a
ticket `<epoch>-ci-<run>-<job>-<pid>` in `suite.queue/`, wait for every **older READY ticket under 3 h**
and for `mkdir suite.lock`, write the owner file, remove the ticket. Release removes the directory only
if the owner file carries the token this runner wrote. The hook waits up to 8 h, then fails the job.

**Timeouts.** The wait happens inside the job (the hook is the "Set up runner" step), and a job's
`timeout-minutes` is measured from when the runner takes it. So while the variable is set the four jobs get
`timeout-minutes: 720`, and their long steps carry their own `timeout-minutes` (the old job limits), which
bound the *hold*: a hung test step releases the lock after at most its step limit, not after 12 hours.

**CI yields to people.** A CI ticket is named `<epoch>-ci-<run>-<job>-<pid>` and is behind **every READY
non-CI ticket under 3 h, whatever its epoch**; among CI tickets epoch order applies. Without that rule a CI
job, which queues with a fresh epoch on every push, would outrank a merge-check a person is waiting on, because
local waiters yield to any older ticket. A CI job that waits costs minutes; a fix that waits costs the beta.
The runner declares its hold in the owner file and ticket (`expect ~N min`: test 45, e2e 30, sdk-tests 10,
web-build 15, otherwise 60), so it changes every other chat's queue arithmetic by that much per job.

**Cancelled jobs leave the queue.** The waiter stops when its `Runner.Worker` dies, its sleep is interruptible,
and `job-started.sh` forwards INT/TERM to it. (The first smoke run showed why: after `gh run cancel` the waiter
kept its ticket until it was ended by hand, and an orphaned waiter could later have taken the lock for a job
that no longer existed.)

Consequences: a CI job queues behind merge-checks (its ticket is always the newest), and the six jobs of
one run (three test legs, e2e, sdk-tests, web-build) each queue separately, so a PR's CI can take hours.
The lock is released between jobs, so another chat's gate can run in the gaps.

**The owner file** is written by `ci-lock.sh`, not `write-lock-owner.sh`, because that helper records
`MSYS <pid> / WINDOWS <pid>` and the holder here is a Linux process with **no Windows pid**. The file says
`pid: WSL Ubuntu <n> (Runner.Worker of this job; verified) -- NO WINDOWS PID EXISTS for it`, and the
command that tests it: `wsl.exe -d Ubuntu -- ps -p <n> -o pid,etime,cmd`. `<n>` is the job's
`Runner.Worker`, found by walking up from the hook (the hook itself exits at once); if no such ancestor
is found the file says `UNVERIFIED`. Container prefix is `dpci-`. Its `session:` line is
`docking-ci-runner`; that is how the runner recognises its own hold.

**Stale** (all of): no `dpci-*` container, the `ps -p` above empty, the runner service not `active`, and
the clock well past the estimate. Then tell the box owner; do not remove it. The runner itself clears
its own hold when it (re)starts or starts a job and finds the recorded `Runner.Worker` dead; it never
clears a lock whose owner file is not its own.

## Install / refresh (WSL Ubuntu, user `amar`, no sudo)

The runner tarball (v2.339.1, SHA-256 `54f81005…ba11f`) is verified by the script before extraction.

```powershell
gh api -X POST repos/arene19/docking-pro-pipeline/actions/runners/registration-token --jq .token |
  wsl.exe -d Ubuntu -- bash <repo>/scripts/ci-runner/install-runner.sh --token-stdin
wsl.exe -d Ubuntu -- bash <repo>/scripts/ci-runner/install-runner.sh --refresh    # after a hook changes
gh api repos/arene19/docking-pro-pipeline/actions/runners --jq '.runners[] | [.name,.status,.busy] | @tsv'
```

It installs hooks as **copies** in `~/ci-runner/hooks/`, writes `~/ci-runner/runner/.env`, registers the
runner `docking-ci-wsl` with label `docking-ci`, and starts a systemd **user** unit
`docking-ci-runner.service`. Refresh from a tree that has merged to `main`, not from a branch.

### Keeping WSL up

The runner is a systemd **user** unit and the installer runs `loginctl enable-linger` (it worked without sudo
here: `Linger=yes`), so it survives logins. It does **not** survive a Windows reboot: nothing starts the WSL
distro until something calls `wsl.exe`, and until then the runner is `offline`. Jobs sent to an offline runner
wait up to 24 h and then fail. Check with the `gh api .../actions/runners` line above; if it says `offline`,
`wsl.exe -d Ubuntu -- true` starts the distro and the service comes up with it. Making that automatic at logon
(a Windows scheduled task) is outside this repository and is the owner's call; it is **not** set up.

## Turning it on and off

```powershell
gh variable set CI_RUNS_ON --body docking-ci --repo arene19/docking-pro-pipeline   # on
gh variable delete CI_RUNS_ON --repo arene19/docking-pro-pipeline                  # off: hosted again
```

Set it only after a clean smoke run (below) and only when the runner shows `online`. When hosted minutes
return, delete the variable.

## Verifying a run

- **Health check:** `gh workflow run ci-runner-selftest.yml --repo arene19/docking-pro-pipeline` (manual only).
  It fails unless the hook held the lock with a verified `Runner.Worker` pid, the isolating variables
  reached the steps, `docker compose config` resolves to project `dpci` / image `docking-pro:ci-runner`,
  and `setup-python` 3.11 and `setup-node` 24 work on this box. Run it after a reboot or a hook change.
- **What a job changed on the shared daemon:** `docker-audit.sh` snapshots containers, images, networks and
  volumes at job start (lock held) and prints the difference at job end, before the lock is released, with a
  `WARNING` for anything that is not `dpci`, `docking-pro:ci-runner` or untagged layers. Report-only.

- Lock visibly held: the job's **"Set up job" / hook step log** prints `LOCK HELD` and the owner file; while
  it runs, `cat C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock/owner`.
- Nothing of anyone else's changed: `docker ps -a`, `docker images`, `docker network ls` before and after;
  the only new things are image `docking-pro:ci-runner` and, during a job, `dpci-*` containers.

## Established on this box (2027-01-01) and what is not

Observed in a real run of `ci-runner-selftest.yml` on the runner: the hook's environment and ancestry (the
hook's parent is `Runner.Worker`), `COMPOSE_PROJECT_NAME` / `DOCKING_PRO_IMAGE` reaching steps, `docker compose
config` resolving to project `dpci` and image `docking-pro:ci-runner`, `actions/setup-python@v5` 3.11.18 and
`actions/setup-node@v4` 24.24.0 on Ubuntu 26.04, and the completed hook running.

Not established: runner behaviour on a **cancelled** job (`cancel-in-progress` from PR #367) - the completed hook
is expected to run; disk growth of the shared build cache over weeks; that a job's wait in the hook counts
against its `timeout-minutes` (assumed, hence the 720; see the PR for what was observed).

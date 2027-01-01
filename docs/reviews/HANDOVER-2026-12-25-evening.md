> **Superseded by `HANDOVER-2026-12-29.md`.** `main` has moved from `e29acb5` to `3003adf`
> (638 commits), the update client and the `verification_policy` defect listed below as open
> are both done, the CI and model rules here are out of date, and "no open PRs" is false.

# Handover — Arene Docking, end of 2026-12-25

For the next chat. `main` is at **e29acb5**. No open pull requests.

---

## What landed today

Eleven pull requests, all merged, each verified against the `main` it landed on.

| PR | What it is |
|----|------------|
| #72 | Route B plan, spike log, shipping runbook, update-hosting decision brief |
| #73 | Error catalogue — 41 codes, the `errors` module, two FastAPI handlers, the same JSON in the desktop shell |
| #74 | Report a problem — the bundle, its redaction and pseudonymisation, the React form |
| #75 | The report endpoint — `infra/reports/`, `scripts/report.py`, the privacy paragraph |
| #76 | `release.sh`, `update_signing.py`, `build_update_manifest.py` |
| #77 | A test whose hard-coded date had crossed the 7-day job TTL |
| #78 | The customer now sees the ticket their report was given |
| #79 | **The signed `manifest_url` redirect** — route B step 10's time-sensitive half |
| #80 | A report says which update host the install uses |
| #81 | `ErrorNotice` — a coded failure shows its code, its ref and a Report button |
| #83 | `HTTPException(detail=…)` → codes for the job routes |
| #84 | The report form's labels, which sat beside their boxes instead of above them |
| #85 | **A frontend test runner** — vitest + Testing Library, 21 tests |

Last full verification on `main` (e29acb5): **3081 passed, 61 skipped, 0 failed**
in `docking-pro:1.0.4`; `npm test` 21 passed; `tsc --noEmit` and `vite build` clean.

### Two bugs worth remembering

**The form nobody had rendered.** #74's report form shipped with its labels inline
beside their controls. `tsc` and `vite build` both passed. It was found by mounting
`ErrorNotice` against a stub API and *looking* at it — a year after the repo
started shipping React. #84 fixed it, #85 added the runner so it cannot recur
silently. The first test in `ReportProblem.test.tsx` is the regression test, and it
was checked both ways: pre-fix markup fails it, the fix passes it.

**A test that armed itself.** `test_jobs_dict_is_bounded` hard-coded
`completed_at: 2026-12-18`, the job TTL is 7 days, so from 2026-12-25 every fixture
job expired and the test asserted on an empty list. It had been testing *expiry*,
not bounding, for its whole life. Fixed in #77.

---

## The local Docker-free app

Built today, by hand, at **`C:\Users\Admin\AreneDocking\NoDocker\`**. A desktop
shortcut, **Arene Docking (no Docker)**, launches it.

This is **not** the customer installer. It is route B assembled manually to prove
the shape works and to give the owner a current build to use.

| Piece | Where |
|---|---|
| WSL distro `AreneDocking` | `NoDocker\distro` — imported from the spike's 1.0.4 rootfs, then overlaid with a `git archive` of `main` and a fresh `web/dist` |
| Data | `NoDocker\data` — `workspaces`, `runs`, `results`, `config`, `backups`, `logs`, symlinked into `/app`, so replacing the distro never touches a project |
| `serve` | `/opt/arene/bin/serve` in the distro — restores the env `docker export` drops, strips CRLF from `.env`, binds `127.0.0.1` only |
| `start` | `/opt/arene/bin/start` — `setsid -f`, so the API outlives its launcher |
| Desktop shell | `NoDocker\Arene Docking.exe`, a release build of `desktop/src-tauri` |
| Launcher | `Arene Docking.vbs` → `start-arene.ps1`: brings the API up if `/health` is quiet, then opens the window with `DOCKING_PRO_DESKTOP_SERVER_URL=http://127.0.0.1:8000`, which the shell resolves to `LocalAttach` instead of starting Docker |

Port **8000**, loopback only, API key generated into `NoDocker\data\.env`. 3.7 GB on disk.

**It is a different install from the owner's Docker ones.** `AreneDocking\Academic`,
`Pro` and `Enterprise` are the Docker installs, with their own shortcuts and their
own data; they were not touched. Neither were the `Ubuntu` and `docker-desktop`
distros, nor `AreneDocking-spike`.

### Running it

```powershell
# start (or just use the Desktop shortcut)
wsl.exe -d AreneDocking -u root -- /opt/arene/bin/start

# stop
wsl.exe -d AreneDocking -u root -- pkill -f docking_pro.api.server

# logs
wsl.exe -d AreneDocking -u root -- tail -40 /var/lib/arene/logs/serve.log
```

### What it is missing, versus a customer install

Everything the plan's steps 2–9 are for: an installer, the update client that
*honours* the signed `manifest_url`, code signing, the licence flow, a Start-menu
entry, uninstall. Refreshing it to a newer `main` today means repeating the
`git archive` + overlay by hand.

---

## What to do next

**1. The update client — the rest of step 10.** #79 built the signing, the
redirect field and the server side; what does not exist is the client that checks
for an update, verifies it, and applies it. Until that ships, the move off GitHub
Releases is only reversible on paper. This is the most time-sensitive item in the
plan: an install that ships without honouring the redirect is stuck on GitHub for
good.

**2. The rest of the `HTTPException` conversion.** #83 did the job routes. The
other call sites still return `detail` strings, and `formatErrorDetail` in
`web/src/api.ts` still parses four shapes. Each converted route widens
`ErrorNotice`'s reach.

**3. A stale docstring.** `src/docking_pro/updates/source.py` points at a
`verification_policy()` that exists nowhere. The behaviour it describes is real and
enforced in `product_routes.py`; only the signpost is wrong.

**4. More frontend tests.** #85 covers `ErrorNotice` and `ReportProblem`. The Run
and Results pages — where `ErrorNotice` is actually wired in — have none, and
reaching those paths needs a station and a job.

---

## Rules

- Worktrees only, never the main checkout. One branch per PR off `main`.
- **Per-PR merge say-so was lifted by the owner on 2026-12-25**: merge verified PRs
  without asking. Everything else irreversible — releases, deploying to AWS,
  force-push, deletions — still needs the owner's say-so.
- Verify before merging. Only the first merge lands on the base the rest were
  verified against; main moved under two of today's merges.
- Merge commits only. Never force-push or rebase a shared branch.
- Never `git stash`: the stack is shared with other sessions and worktrees.
- Never stop or remove the owner's Docker containers or images, or any WSL distro
  but `AreneDocking` and `AreneDocking-spike`.
- Ask before touching `C:\Users\Admin\.wslconfig`, and restore it after.
- Use Opus 5 for docking-pipeline or visualisation code.
- Lab structures, SMILES and results must never leave a PC by default.

## How to test

Python does not run natively on Windows (`test_api_server.py` imports `fcntl` via
`job_store`). In the container, worktree mounted; `conftest.py` puts the mounted
`src` ahead of the image's own:

```bash
MSYS_NO_PATHCONV=1 docker run --rm -v '<ABS_WORKTREE>:/work' -w /work \
  -e MPLCONFIGDIR=/tmp/mpl docking-pro:1.0.4 \
  /opt/venv/bin/python -m pytest tests/ -q -p no:cacheprovider
```

Frontend: `npm test` in `web/` (vitest), plus `npm run build`. A worktree has no
`node_modules` — either `npm ci` in it, or junction the main checkout's and
**remove the junction before removing the worktree**, or git follows it and deletes
the real one. Never `git worktree prune` on Windows.

Note: this checkout's local `main` branch is ~190 commits behind `origin/main`. Cut
worktrees from `origin/main`.

## Do not try to fix

**GitHub Actions is blocked account-wide** — failed payment or spending limit. Every
job on every branch including `main` fails in 5–8 s with that annotation. Red checks
are not a reason to hold a merge; the local runs are the verification. #85's new
`Test React UI` step has therefore never run in CI.

Nothing is deployed to AWS and no account exists; `infra/reports/` is a template.

## Open decisions, the owner's

One AWS Organization with two accounts, or a single account; which region (it goes
in the privacy statement); the domain and a support address to replace the Gmail
one. SES must also leave the sandbox before any real customer can be answered.

Untested for want of machines: a clean Windows 11 PC, a locked-down corporate
image, a VPN client, a second PC for the `0.0.0.0` LAN question, and an NVIDIA
machine for the GPU edition. Probe scripts are in `scripts/spike/`.

# Prompt: make customer upgrades always run the new image (launcher + update script)

Repo: `C:\Users\Admin\AppData\Local\DockingProBuild\repo` (Arene Docking), GitHub
`arene19/docking-pro-pipeline`, branch `main`. Run Linux steps in WSL Ubuntu at
`/mnt/c/Users/Admin/AppData/Local/DockingProBuild/repo`. Git Bash mangles `/mnt/c`
paths passed to `wsl`, so call WSL from PowerShell. PowerShell also mangles `$var`
and quotes inside `wsl ... bash -lc "..."`. For anything non-trivial, write a script
file and run `wsl -d Ubuntu -- bash /mnt/c/.../script.sh`.

## Problem

1.0.4 is an Enterprise security release (deny-by-default station access). The
packs are built in `release/docking-pro-{academic,pro,enterprise}-v1.0.4/` but
**not yet sent**. With today's scripts, a customer who follows the normal
upgrade keeps running 1.0.3:

1. **`update-from-pack.bat` never changes the image.** It runs
   `docker compose down`, robocopies the new pack over the install excluding
   `.env` (`/XF .env`), runs `docker load -i docking-pro-image.tar`, then prints
   "Patch complete. Double-click open.bat". The customer's `.env` still says
   `DOCKING_PRO_IMAGE=docking-pro:1.0.3`, and that image is still loaded.
2. **The launchers trust `.env` over `VERSION`.** `open.bat` (around lines 82-90)
   sets `IMAGE=docking-pro:<VERSION>`, then overrides it with
   `DOCKING_PRO_IMAGE` from `.env`. `start.sh` (around lines 60-100, 147) does the
   same: `.env` is sourced, and `DEFAULT_CPU_IMAGE` is only a fallback. So the
   new `VERSION` file (1.0.4) is ignored.
3. **The launchers attach to any healthy API.** `open.bat`'s first step
   (`:pick_ui`, around line 17 and 198-215) opens whatever answers
   `/health` on :8001, :5173 or :8000, before any Docker check. The `OWN_API`
   path (around line 116-142) also attaches when healthy. A still-running
   1.0.3 container is reused forever. "Stop services & quit" in the desktop
   app runs `docker compose stop`, not `down`, so the old container persists.
   `/health` (`src/docking_pro/api/server.py::_health_payload`,
   `install_identity.identity_payload`) reports no version.
4. **There is no Linux update script.** Linux customers follow the manual
   steps in the pack's `RELEASE_NOTES.txt`
   (generated in `scripts/update-customer.sh`), and step 3 is "edit `.env` by hand".

The only safeguard today is that manual "edit `DOCKING_PRO_IMAGE` in `.env`"
step. For a security fix, that step will be missed.

## Goal

Upgrading is "run one script, then open the app", and the app is then
guaranteed to run `docking-pro:<pack VERSION>`. Customer keys and settings are
untouched, and rollback still works. Do **not** change Python code or the
Docker image: the 1.0.4 image is built and verified, and rebuilding it takes
about an hour. Everything below is launcher, script, doc and test changes, plus
re-assembling the packs.

## Design (follow this unless you find a concrete reason not to; if so, say why)

### A. One shared rule: "which image should run"

Given `.env`'s `DOCKING_PRO_IMAGE` (may be missing) and the pack's `VERSION`:

| `.env` value | Result |
|---|---|
| missing or empty | `docking-pro:<VERSION>` (append the line) |
| `docking-pro:<X>` with X **older** than VERSION | `docking-pro:<VERSION>` |
| `docking-pro-gpu:<X>` with X older than VERSION | `docking-pro-gpu:<VERSION>` (keep GPU) |
| X equal to VERSION | unchanged |
| X **newer** than VERSION | unchanged (never downgrade), log a warning |
| anything else (custom registry, `latest`, digest, non-semver tag) | unchanged, log a warning |
| `.env` contains `DOCKING_PRO_IMAGE_PIN=1` | unchanged (explicit pin, used for rollback) |

Compare versions numerically (1.0.10 > 1.0.9). When the value changes:
- Write a backup first: `.env.pre-upgrade.<oldX>.<YYYYMMDD-HHMMSS>`.
- Replace **only** the `DOCKING_PRO_IMAGE=` line (or append it). Every other
  byte stays the same, including line endings (packs and customer `.env` may be
  CRLF or LF) and file permissions (re-apply `chmod 600` on Linux, best effort).
- Never print or log other `.env` values. The file holds the API and license keys.
- The rewrite must be idempotent, and safe if interrupted: write to a temp
  file in the same folder, then rename it over `.env`.

Implement the rule twice, once per platform, with the same table and the same
log wording:
- **Windows:** `scripts/set-env-image.ps1`. Customers have PowerShell 5.1;
  don't rely on Python on the Windows host (`open.bat` deliberately avoids it).
  Use `-NoProfile -ExecutionPolicy Bypass`. Read and write bytes or with explicit
  encoding so there's no BOM and no line-ending conversion.
- **Linux/macOS:** `scripts/set-env-image.sh`, POSIX sh + awk, no bash-only
  features, `sort -V` or awk for the version comparison.
Both take `<install-dir>` and optional `--check` (print what would change, write
nothing). Exit codes: 0 changed or unchanged, non-zero on a real error such as
an unreadable `.env`.

### B. Update scripts

**`update-from-pack.bat`** (fix it) and a new **`update-from-pack.sh`** (the same
flow for Linux). Order matters: a failed upgrade must leave the old install
running as before.
1. Validate the source pack: it has `VERSION`, `docker-compose.customer.yml`,
   `docking-pro-image.tar`, and isn't the current folder. Read the old version
   (current `VERSION`) and the new one.
2. Stop services (keep the existing `docker compose -f docker-compose.customer.yml down`).
3. Copy files, keeping the existing exclusions (`.env`, `workspaces`, `runs`,
   `results`, `backups`, `.git`). On Linux, use `rsync` if present, else `cp -a`,
   with the same exclusions.
4. `docker load -i docking-pro-image.tar`, then `docker image inspect
   docking-pro:<new VERSION>` must succeed. If either fails: stop, **do not
   touch `.env`**, and say how to restart the old version.
5. Run `set-env-image` (A).
6. Print a short, plain summary: `Updated 1.0.3 -> 1.0.4. Image:
   docking-pro:1.0.4. Your .env keys were kept (backup: <file>).` Then: open
   the app with `open.bat` / `./start-desktop.sh`.
Copy `scripts/set-env-image.*` and `update-from-pack.sh` into the packs (see E).

### C. Launchers self-heal (covers people who copy files by hand)

- **`open.bat`:** before resolving `IMAGE`, call `scripts\set-env-image.ps1`
  (skip quietly if the script is missing, so older layouts still start). Then
  resolve `IMAGE` as today.
- **`start.sh`:** call `scripts/set-env-image.sh` before sourcing `.env`. Keep
  the existing shell overrides (`DOCKING_PRO_IMAGE=... ./start.sh` still wins).
  Keep `--gpu` forcing `docking-pro-gpu:<VERSION>`.
- `start-desktop.sh` goes through `start.sh`; confirm that, and cover it too if not.

### D. Never attach to a stale container

The image tag on the running container is the version signal. `/health` has
none, and the image must not be rebuilt.
- **`open.bat`:** the `:pick_ui` first step may still use :8001 and :5173
  (dev). For :8000, attach only if this install's compose API container
  (`docker compose -f docker-compose.customer.yml ps -q docking-pro-api`)
  exists and `docker inspect --format "{{.Config.Image}}"` equals `IMAGE`.
  - If it differs, log it and run `docker compose -f docker-compose.customer.yml up -d`.
    Compose recreates the container because the image changed. Then do the
    existing health wait.
  - If Docker isn't reachable yet but :8000 is healthy, keep today's behaviour
    (attach) and log that the version couldn't be checked.
  - Keep the existing safety: never touch containers or processes on :8000
    that aren't this install's (`container_port_conflict` / `process_port_conflict`).
- **`start.sh`:** the same check before any "already running" or health fast path.
- **Desktop app (`desktop/src-tauri/src/lib.rs`, `startup_sequence`, "already_healthy"
  fast path):** **out of scope.** Changing it means rebuilding the desktop
  binaries. On Windows the customer path is `open.bat` (it owns Docker
  startup, and the app attaches afterwards). On Linux it's `start-desktop.sh`.
  So C and D cover customers. Note it as a follow-up in your report: for direct
  launches of the binary, the desktop app should also check the image tag.

### E. Packs, docs, release notes

- `scripts/update-customer.sh` (`assemble_release`): copy `update-from-pack.sh`
  (chmod +x) and `scripts/set-env-image.{ps1,sh}` into every pack.
- Rewrite the "Customer upgrade" and "Rollback" text in the `RELEASE_NOTES.txt`
  heredoc.
  - Upgrade becomes:
    1. Snapshot (keep the existing step 0).
    2. Run `update-from-pack.bat <new pack folder>`, or
       `./update-from-pack.sh <new pack folder>`.
    3. Open the app.
    4. Check `/health`.
    Keep a short "manual upgrade" fallback that ends with "start the launcher;
    it updates `DOCKING_PRO_IMAGE` for you".
  - Rollback: restore the `.env.pre-upgrade.*` backup, add
    `DOCKING_PRO_IMAGE_PIN=1` to `.env` (otherwise the launcher re-upgrades it),
    `docker compose -f docker-compose.customer.yml down`, then start. Undo by
    removing the pin line.
- Update the same instructions in `CUSTOMER_INSTALL.md`, `docs/UPDATES.md` (the
  v1.0.4 "Customer upgrade" line), `update-from-pack.bat`'s usage text (example
  path → v1.0.4), and `release/README.md` only if it's tracked (it's under
  gitignored `release/`, so probably not).
- `scripts/assert-customer-pack.sh`: fail if a pack lacks
  `update-from-pack.bat`, `update-from-pack.sh`, `scripts/set-env-image.ps1` or
  `scripts/set-env-image.sh`. Also fail if `open.bat` doesn't call
  `set-env-image`, or lacks the `.Config.Image` check. Follow the existing
  grep-style checks around lines 190-205.

## Tests (the host suite runs in Linux CI, so .bat/.ps1 can't run there)

- **`tests/test_set_env_image.py`:** run `scripts/set-env-image.sh` against temp
  install dirs and cover every row of table A:
  - Missing line; older → bumped; GPU kept; equal; newer (no downgrade);
    custom registry; `latest`; pin.
  - 1.0.9 vs 1.0.10.
  - CRLF file stays CRLF; LF stays LF; no trailing-newline file.
  - Only the one line changes (byte diff of the rest), and the backup is
    created exactly when the value changes.
  - Idempotent second run; `--check` writes nothing.
  - Secrets never appear on stdout/stderr (put fake key values in `.env` and
    assert they're absent from the output).
- **The `.ps1` twin:** if `pwsh` is on PATH, run the same cases against it
  (`pytest.mark.skipif` otherwise). Plus static tests in the style of
  `tests/test_customer_deploy_boot.py` (`test_open_bat_*`):
  - `update-from-pack.bat` calls `set-env-image.ps1` only after a successful
    `docker load` + `image inspect`.
  - `open.bat` calls `set-env-image` before resolving `IMAGE`.
  - `open.bat` compares `.Config.Image` before attaching on :8000.
- **`update-from-pack.sh`:** an end-to-end test with `docker` stubbed by a fake on
  PATH (records calls, can be told to fail `load`):
  - Success → `.env` bumped, keys byte-identical, backup present, summary printed.
  - Failed load → `.env` untouched, non-zero exit.
- **`start.sh`:** a stubbed-docker test that a running container with the old image
  triggers `up -d` instead of attaching, and the matching image attaches.
- Update or extend existing tests that assert the old manual-edit wording,
  e.g. `test_update_customer_release_notes_snapshot_and_rollback`,
  `test_customer_install_warns_against_overwriting_env`. The
  "never overwrite `.env` / keys" guarantees must still hold and still be tested.

## Verify

1. Full host suite in WSL:
   `.venv/bin/python -m pytest -q --continue-on-collection-errors`.
   Known, ignore: the 2 pypdf collection errors (`test_medchem_pack`,
   `test_pdf_export`) and the flaky xfail `test_paths_station_isolation`.
   Report anything else.
2. Re-assemble the packs **without rebuilding the image**:
   `./scripts/update-customer.sh 1.0.4 --all-tiers --skip-image` (no `--with-gpu`;
   1.0.3 and 1.0.4 ship CPU only). Then `bash scripts/assert-customer-pack.sh`
   on each of the three packs must PASS, and the secret scan must say OK.
3. **Real upgrade rehearsal, Linux (WSL + Docker Desktop):**
   - Copy `release/docking-pro-enterprise-v1.0.3` to a temp folder outside the
     repo (it has a real `.env` naming `docking-pro:1.0.3`).
   - Stop any dev stack on :8000 first, and say so. Start it with
     `./start.sh` and confirm the `docking-pro:1.0.3` container is healthy.
   - Run `./update-from-pack.sh <path to release/docking-pro-enterprise-v1.0.4>`.
     Check: `.env` now says 1.0.4, `DOCKING_PRO_API_KEY` and
     `DOCKING_PRO_LICENSE_KEY` are byte-identical to before, and a backup exists.
   - Run `./start.sh`: the running container's `.Config.Image` must be
     `docking-pro:1.0.4` and `/health` OK.
   - Also: with the 1.0.3 container left running, copy the 1.0.4 files in by
     hand (no update script) and run `./start.sh`. It must self-heal to 1.0.4.
   - Then test rollback with `DOCKING_PRO_IMAGE_PIN=1`.
   - Clean up the temp install's containers afterwards (`docker compose ... down`
     in that folder only).
4. **Windows rehearsal:** the same flow in a temp folder with
   `update-from-pack.bat` + `open.bat`, if Docker Desktop is up. If you can't run
   it, say so plainly; don't claim it passed.
5. Commit to `main` with clear messages ending in
   `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, push, and confirm the
   GitHub CI run passes every job (`gh run list/view --repo arene19/docking-pro-pipeline`).

## Don'ts

- Don't change Python under `src/`, the Dockerfiles, or rebuild/retag any image.
  `docking-pro:1.0.3` and `docking-pro:1.0.4` stay as they are.
- Don't bump `VERSION`. This is still 1.0.4, and the packs haven't been sent.
- Don't touch `release/*-v1.0.1..v1.0.3` except copying v1.0.3 to a temp folder
  for the rehearsal.
- Don't send or upload packs anywhere.
- Never print, log or commit `.env` contents or keys.

## Report back

What changed, per file. The table-A behaviour as tested. Rehearsal results with
the image tag observed at each step. Pack assert results. CI run link and job
results. Anything you couldn't verify (e.g. the Windows rehearsal). The
desktop-app follow-up from D.

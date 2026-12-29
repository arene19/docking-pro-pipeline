# Plan: Windows install without Docker (option B, bundled WSL distro)

Date: 2026-12-24. Status: **plan only, nothing built.** Follows the route chosen in
[INSTALL_OPTIONS.md](INSTALL_OPTIONS.md) (option B) and confirmed in
[decisions/PLIP_AND_INSTALL_ROUTE.md](decisions/PLIP_AND_INSTALL_ROUTE.md) (section B).
Items marked **[spike]** are assumptions about WSL that nobody has tested on this
product yet; the spike in step 1 exists to confirm or kill them. **First spike results
(developer machine, 2026-12-24):** [INSTALL_ROUTE_B_SPIKE.md](INSTALL_ROUTE_B_SPIKE.md);
items it settled are marked *(spike: pass)*. The runbook that this plan ends in is
[SHIPPING_RUNBOOK.md](SHIPPING_RUNBOOK.md).

**Re-read against the goals on 2026-12-24** (ship, support and update a lab with no
manual packaging; a lab that downloads once, activates once and clicks once to update).
Six things were making that harder than it needs to be, and are now changed above:

1. **One updater, not two.** The Tauri updater plugin is dropped: it would add a second
   key, a second signature format and a second prompt, and covers none of the code,
   full or offline updates we have to build anyway. (*Updates*, step 10, −½ week.)
2. **The error catalogue is a data file, not a Python module**, because Python, the
   Rust desktop and the help page all read it, and a hand-copied Rust table drifts.
   (*Errors*, step 13.)
3. **First-launch activation writes the licence key only.** Writing the tier as well was
   based on a wrong reading of the code; in a customer build the verified key decides
   the tier and an unverified `DOCKING_PRO_TIER` cannot raise it. (*One installer*.)
4. **The manifest's `fixes` list is collected from commit trailers**, not typed by hand
   on release day. (*From report to fix to the lab*.)
5. **The signing certificate has to sign unattended**, or "one command to release" has a
   human plugging in a USB token in the middle of it. (*Long lead time*.)
6. **The release gate runs on a self-hosted Windows runner**, for the same reason.
   (Step 8.)

One decision is still open and now blocks step 12: where updates are hosted
(*Decisions for the owner*, 4).

## What the lab sees

| Who | Today | With option B |
|---|---|---|
| IT, once | Docker Desktop (paid seat at most pharma), WSL2, virtualization | Only if WSL is off: the installer's **Turn on WSL** button (one admin prompt, one restart, setup then carries on by itself), or IT runs one command. Nothing else. |
| Scientist, install | Extract pack to `C:\AreneDocking`, run `open.bat`, wait for a 1.9 GB `docker load` | Download one `AreneDocking-Setup.exe` (the same file for every customer and tier), run it (per-user, no admin). On first launch, paste the licence key or double-click the licence file we email. Start-menu icon. |
| Scientist, every day | `open.bat` starts Docker Desktop, compose, waits for health | Click the icon. The window opens. |
| Upgrade | `update-from-pack.bat` + image re-pin in `.env` | The app says **Update available**; one click. Bug fixes download a few MB, not the whole runtime. Data and `.env` kept; the previous version kept for rollback. Offline labs install the same update from a file. |
| Uninstall | Manual | Apps & features. Data folder kept unless ticked. |
| Something goes wrong | Read `launch.log`, download diagnostics, write an email to support, attach the file | The error shows a code and a reference (`E2104 · ref 7KQ-4F2`), what to try, and **Report this problem**. One click sends the report, or saves it for email when the lab is offline. If the bug is already fixed, the error says so and offers the update. |

No Docker, no compose, no terminal, no `open.bat`, no per-customer pack.

## Design

### Runtime: one WSL distro per version, built from the published image

- The rootfs is exported from **the same customer image** `scripts/publish-image.sh`
  builds today (same digest as `docking-pro-image.tar`). Same binaries, so the same
  scores; the `/app/.docking_pro_build_mode` marker that `is_production_deploy()`
  trusts comes along unchanged.
- Imported as `AreneDocking-<version>`; its disk lives at
  `%LOCALAPPDATA%\AreneDocking\distros\<version>\ext4.vhdx`. `wsl --import` needs no
  admin once WSL itself is enabled.
- A `wsl` stage, `Dockerfile.wsl`, built `FROM` the published customer image (CPU or
  GPU) that bakes in. *(Not `FROM runtime` at the foot of the Dockerfile as first
  written: `runtime` is the last stage and no build names a target, so a stage
  appended there becomes the default and every Docker customer image turns into the
  WSL one. As its own file the Dockerfiles are untouched and the rootfs sits on the
  exact image that ships.)*
  - user `arene`, uid/gid 1000, matching compose's `user: 1000:1000`;
  - `/etc/wsl.conf`: `[user] default=arene`, `[boot] systemd=false`,
    `[interop] appendWindowsPath=false`. The last one matters for science parity:
    otherwise Windows `PATH` entries are appended and a lab's own `obabel.exe` or
    `vina.exe` could be found by `shutil.which` (the risk `pipeline_utils.py:57`
    already guards against for `docker exec`);
  - `/opt/arene/bin/serve` (below) and the data symlinks.

### Data: outside the distro, same layout as today

- One Windows folder holds exactly what compose bind-mounts today (`workspaces`,
  `runs`, `results`, `config`, `data`) plus `.env` **and `backups`**. Default
  `%LOCALAPPDATA%\AreneDocking\data`; a migrating customer points it at their existing
  `C:\AreneDocking`.
- In the distro, `/app/<dir>` are symlinks to `/var/lib/arene/<dir>`, and the installer
  points `/var/lib/arene` at the folder's `/mnt/c/...` path (`wslpath`).
- **Why outside:** upgrades swap whole distros. Data inside the distro would be
  destroyed on upgrade the same way container-layer backups are today
  ([FOLLOWUP-02](reviews/FOLLOWUP-02-ephemeral-api-backups.md)). Including `backups`
  in the set fixes that finding for this route.
- **Not a new risk class:** Docker Desktop's bind mounts of `C:\AreneDocking` already
  cross the Windows/Linux file share. SQLite (WAL, 4 concurrent writers) kept integrity on
  `/mnt/c`, and the **full 20-complex validation benchmark gave RMSDs identical to
  Docker on every complex** — single-threaded with a fixed seed, which is the only way
  Vina is comparable at all — for about 17% more wall clock, spent in preparation rather
  than in docking *(spike: pass)*.

### Process: the desktop app owns the API

- No systemd, no compose, no service supervisor. The desktop exe spawns
  `wsl.exe -d AreneDocking-<version> -u root --exec /opt/arene/bin/serve` as a child
  and waits for `/health`, as `open.bat` does today (90 s).
- Quit dialog: **Stop services** = end the child and `wsl --terminate` the distro;
  **Leave running** = the `wsl.exe` child simply outlives the app, and the next launch
  attaches to it. Holding a `wsl.exe` open is what stops WSL idling the distro out, so
  `setsid -f`, which the spike used, was not needed *(built; still confirm on a PC where
  ours is the only distro)*.
- `serve`:
  - loads `.env` through an **allowlist equal to the `environment:` list in
    `docker-compose.customer.yml`**, so exactly the variables compose passes today
    reach the API, no more. A test keeps the two lists equal;
  - sources `/etc/arene/env`, the image's `ENV` written by CI from `docker image
    inspect`, because `docker export` drops it (spike finding 1; without it Open Babel
    and P2Rank break). A test keeps it equal to the image's `Config.Env`;
  - strips CR from `.env` before loading it, since it may be edited on Windows;
  - sets what compose hard-codes (`DOCKING_PRO_DEPLOY=customer`, `DOCKING_PRO_ROOT=/app`,
    `MPLCONFIGDIR=/tmp/matplotlib`, port 8000);
  - binds **127.0.0.1**, never `0.0.0.0`. Windows reaches a WSL `127.0.0.1` listener in
    **both NAT and mirrored mode** *(spike: pass, both)*; the repo already needed
    `scripts/ensure-windows-loopback.ps1` for a failure of this kind on `:8001`. Two
    things the mirrored-mode test changed (spike 14):
    - **It works because the Hyper-V firewall has `LoopbackEnabled: True`.** In mirrored
      mode that firewall sits in front of WSL, and a managed PC whose policy turns
      loopback off would stop the app reaching **its own API**. That is an `E1025`
      case, it belongs on the IT page, and the corporate-image probe reads the setting.
    - `0.0.0.0` is not *automatically* the lab LAN: a `0.0.0.0` listener was unreachable
      even on the host's own address, because the same firewall blocks inbound by
      default on all three profiles. The rule stands, for a better reason — `0.0.0.0`
      puts the socket on interfaces the lab can see and leaves only a firewall default
      we do not control in front of it.
    - **Through a VPN client: still [spike].** No VPN on the developer machine.
  - memory: compose caps the API at 4 GB (8 GB GPU). `serve` starts as root, creates a
    cgroup v2 group with that `memory.max`, moves itself in, then drops to `arene`
    (`setpriv`). No systemd needed *(spike: pass, a 256 MB cap OOM-killed a 600 MB
    allocation)*. We never rewrite the user's `.wslconfig`.

### Desktop shell

- New `DesktopMode::LocalWsl { distro, url }` in
  `desktop/src-tauri/src/server_config.rs`, chosen when the installer's settings name a
  distro. `LocalDocker`, `LocalAttach` and `RemoteServer` stay as they are for Linux,
  Docker and thin-client installs.
- Port open.bat's safety checks to Rust: refuse if `:8000` belongs to another process;
  terminate an older `AreneDocking-*` distro left running by "Leave running" (we own
  those, so stopping them is safe, unlike unrelated containers).
- Version check: `/health` reports no version (see the comment in `open.bat`), so the
  desktop reads `/app/VERSION` in the distro and shows `E1026` when it is older than
  `MIN_RUNTIME_VERSION`. The distro's name is not enough: a code-only update raises the
  version without renaming it.
- **What step 5's installer must leave behind:** `arene-wsl.json` beside the exe,
  `{"distro": "AreneDocking-1.0.4", "data_dir": "C:\\...\\data"}`, UTF-8, with a distro
  already imported and `init-data` already run on that folder. Its presence is what makes
  an install a WSL install; a damaged one is `E1022`, never a fall back to Docker. The API
  key is written to `.env` on first launch if there is none.
- A failed start stops only what it started itself. A runtime that was already running,
  is slow, or is healthy but unreachable is left alone, so **Try again** can attach to it
  and an overnight job is never the price of an error card.
- **Download diagnostics**: add `wsl --status`, `wsl -l -v`, and the `serve` log.

### GPU edition

- **Still one installer.** The installer carries only the CPU runtime. When the app sees
  an NVIDIA GPU with a working WSL driver **and** a Pro or Enterprise licence, it offers
  **Download the GPU edition** and installs it as a full update. CPU-only labs never
  download CUDA, and nobody has to pick the right file.
- Same scheme from the `Dockerfile.gpu` image (`nvidia/cuda:12.8.1-cudnn-runtime`).
  Under WSL the Windows NVIDIA driver supplies `libcuda` at `/usr/lib/wsl/lib`; no
  NVIDIA Container Toolkit. `serve` adds that path to `LD_LIBRARY_PATH`.
- GNINA (CUDA 12.8) running against the WSL driver is **[spike]**.
- Before shipping: confirm the CUDA and cuDNN files in the rootfs are on NVIDIA's
  redistributable list (already required by the decision brief).

## Build and release

- **CI:** after the customer image build, `docker create` + `docker export` the `wsl`
  stage into `arene-rootfs-<version>.tar`, then compress. `wsl --import` takes the
  `.tar.gz` directly on WSL 2.6.3 (1.34 GB instead of 3.35 GB, 18 s to import) *(spike:
  pass)*; set the minimum WSL version accordingly, or unpack first on older ones.
- **Installer:** Tauri's own NSIS bundle, per-user, code-signed, with installer hooks
  for the WSL steps. Not Inno Setup: Tauri already produces this bundle from the same
  build, and a full update re-runs it silently (see *Updates*), so one installer serves
  both first install and upgrade. Steps:
  1. Check the Windows build and `wsl --status`. If WSL is off, show two choices:
     **Turn on WSL** (one UAC prompt runs `wsl --install --no-distribution`; Windows
     restarts and setup resumes by itself through a RunOnce entry), or
     **My IT department does this** (a page with the exact command to send them).
     Enterprise packs can hide the button by policy. Standard users without admin get
     only the IT page.
  2. Data-folder page (default, or an existing `C:\AreneDocking`). No licence step here:
     the installer is the same file for everyone (see *One installer, licence on first
     launch*).
  3. `wsl --import AreneDocking-<version> <dir> <rootfs> --version 2`, point
     `/var/lib/arene`, delete the rootfs file.
  4. Install the desktop exe and shortcuts.
- **Release gate** (`scripts/assert-customer-pack.sh`, new WSL-pack mode): rootfs
  present and exported from the same image digest as `docking-pro-image.tar`; build
  marker is `customer`; `THIRD_PARTY_NOTICES.txt` in the pack and
  `/usr/share/doc/*/copyright` kept in the rootfs (we now distribute a whole Linux
  filesystem); the secret-file scan from the Dockerfile run again on the rootfs.

## One installer, licence on first launch

Today every customer gets their own pack with a pre-filled `.env` (built by
`update-customer.sh`). With option B there is **one installer per release** for all
customers and tiers, and the licence arrives separately:

- First launch shows **Activate Arene Docking**: paste the key, or double-click the
  `.arenelicense` file we email (the installer registers the extension). The key is the
  same vendor-signed Ed25519 key as today. The app verifies it, then writes
  **`DOCKING_PRO_LICENSE_KEY` only** to `.env` and restarts the API.
  **Correction to an earlier draft of this plan:** the tier does *not* have to be
  written too. In a customer build `TierManager.resolve_tier`
  (`licensing/tier_manager.py:142`) returns the tier carried by the verified key, and
  when `is_production_deploy()` is true — which the baked `/app/.docking_pro_build_mode`
  marker makes true for every pack and every distro built from one — an unverified
  `DOCKING_PRO_TIER` can only ever resolve to Academic. So writing the tier would add a
  second place for it to be wrong (an edited `.env` saying `enterprise` next to a Pro
  key) and buy nothing. Write `DOCKING_PRO_TIER=enterprise` only for an Enterprise
  install, where `validate_deploy_secrets()` uses it to *tighten* the secret checks.
- Values today's packs pre-fill are generated on that first launch instead: the
  Academic `DOCKING_PRO_API_KEY`, and for Enterprise the `DOCKING_PRO_AUDIT_HMAC_KEY`.
  `.env` is written once and never overwritten by an update, as today.
- Without a key the app runs as Academic, as it does today when no key is set.
- What you gain: one build to test and one file to host, instead of a pack per customer;
  a customer changing tier needs a new key, not a new install.

## Updates

Three kinds of update, all described by one signed manifest the app checks:

| Kind | What changes | Size | How it is applied |
|---|---|---|---|
| **Code** | `/app/src` (pipeline, API) and `/app/web/dist` (React UI), `VERSION` | a few MB | Swapped inside the installed distro (below) |
| **Desktop** | The Tauri exe (window, launcher, quit dialog) | ~10–20 MB | The same NSIS bundle, run silently (below) |
| **Full** | Anything else in the rootfs: Vina, GNINA, fpocket, Open Babel, Python packages, Debian packages, CUDA | ~1–2 GB | Download the new installer; it imports a new distro (*Upgrade* below) |

Most bug fixes and features touch only `src/` and `web/`, so most releases are **code**
updates. CI picks the kind, never a person (next section).

### Code-only updates

- The rootfs is split into a **base** (everything except the app paths) and an
  **app layer**: `/app/src`, `/app/web/dist`, `/app/VERSION`, `/app/pyproject.toml`.
  The package is an editable install (`pip install -e .` in the Dockerfile), so the
  venv already loads code from `/app/src`; replacing that directory changes the code
  without reinstalling anything. Python dependencies come from `requirements*.txt`
  and live in the base.
- In the distro the app layer lives at `/opt/arene/app/<version>/`, and `/app/src`,
  `/app/web/dist`, `/app/VERSION` are symlinks to the current one. The build-mode
  marker `/app/.docking_pro_build_mode` stays in the base, so a code update can never
  change what `is_production_deploy()` sees.
- **CI decides the kind.** Each build records a hash of the base (the exported rootfs
  minus the app paths) in `/opt/arene/base.sha256` and in the manifest. A code update
  is offered only to installs whose base hash equals the new build's. Any change to the
  Dockerfile, requirements or apt packages changes the hash and forces a full update,
  so a code update can never land on tools it was not tested with.
- **Applying one**, from the desktop app:
  1. download the app-layer tarball and verify its signature and sha256;
  2. run the existing project backup into `data/backups` (the new code may migrate
     SQLite schemas);
  3. stop `serve`, unpack into `/opt/arene/app/<new>/`, switch the symlinks;
  4. start `serve` and wait for `/health`. If it fails, switch the symlinks back, start
     the old version and show the error. The user is never left without a working app;
  5. keep the previous app layer for **Start previous version**; delete older ones.

### Checking for updates and installing them

- **Manifest:** `latest.json` on an HTTPS host we run (decision 4): version, kind,
  base hash, download URLs, sha256 and signature for each file, release notes.
  Channels `stable` and `beta`.
- **`manifest_url`: the field that lets us change hosts later.** Optional, and **inside
  the signed payload**. When the client reads a manifest carrying a `manifest_url` that
  differs from the one it asked, it verifies the signature, writes the new address into
  its own configuration, and uses it from the next check onwards. That one field is the
  whole migration mechanism, and it costs nothing to build now while the updater does not
  exist yet. It **must** be signed: an unsigned redirect would let anyone who can answer
  one manifest request take over every future update for that install. See
  [`docs/decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md`](decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md).
- **Signing: one key, one manifest, one updater — ours.** A dedicated Ed25519 update
  key, kept with the release tooling and never in a pack. It is **not** the
  licence-signing key in `vendor.env`, so a leak of one does not compromise the other.
  The app holds the one public key and refuses anything unsigned or mismatched.
  **We do not use the Tauri updater plugin.** We need our own signed manifest anyway,
  for code updates, full updates and the offline `.areneupdate` file, and Tauri's
  updater covers none of those. Adding it would mean a second key pair, a second
  signature format, a second server contract and a second "update available" path,
  for the one thing we already have to do for full updates: run the signed NSIS
  bundle silently (`/S`) and relaunch. One mechanism, three payload kinds; an offline
  lab gets the same three from a file.
- **Check:** on launch and every 24 h, the app requests the manifest. The request sends
  the installed version and channel only: no licence key, tier, user or data.
- **Prompt:** **Update available: 1.0.6** with the release notes, **Install now** /
  **Later**. A code update takes under a minute and restarts the API; a desktop update
  restarts the window; a full update downloads in the background and runs the installer
  when the user agrees.
- **Lab control:** `DOCKING_PRO_UPDATE_CHECK=0` in `.env` turns checking off; Enterprise
  admins can pin a version or a channel. Many regulated labs must approve each version
  before it reaches users (GxP change control), so they need this switch.
- **Offline / air-gapped:** each release also ships as one `.areneupdate` file (manifest
  plus payload). Settings → **Install update from file** verifies the same signatures
  and applies it the same way.
- **Rollout:** releases are published to `beta`, then promoted to `stable`. The
  manifest can say "stop offering" for a bad release.

## Errors, codes and bug reports

Today: an error is free text, `open.bat` has a few codes (`DOCKER_MISSING`,
`PORT_8000_IN_USE`, ...), the API has none, and reporting means **Download
diagnostics** (`/ui/diagnostics`, already redacted by `shared/diagnostics.py`) and an
email with the file attached. That works but is four manual steps and leaves you to
match a vague description to a log.

### Every error gets a code and a reference

- **One catalogue, in data, not in code** (`src/docking_pro/errors/catalogue.json`):
  each code has a number, a short title, what the user can try, and a help link. It is
  data because it has **three** consumers — the Python API, the Rust desktop shell (for
  the failures that happen before the API exists), and the help page — and a catalogue
  copied into Rust by hand drifts from the Python one within two releases. Python loads
  the file; the desktop embeds it at build time (`include_str!`); the help page is
  generated from it; one test asserts all three agree and that no released code has
  changed its meaning. Ranges by area: `E1xxx` install and
  start-up (WSL, port, data folder; the `open.bat` names move here), `E2xxx`
  receptor and ligand preparation, `E3xxx` docking and rescoring (Vina, GNINA),
  `E4xxx` analysis and export, `E5xxx` licence and sign-in, `E9xxx` unexpected.
  Codes never change meaning once released; retired codes stay reserved.
- **Raising one:** `raise AreneError("E2104", detail=...)`. A FastAPI exception
  handler turns it into `{code, title, hint, ref}`, the React UI shows it the same way
  everywhere, and job failures store the code with the job.
- **Unexpected crashes** (any other exception) become `E9000` with the traceback in
  the log, so nothing reaches the user as a bare stack trace.
- **The reference** (`ref 7KQ-4F2`) is a short random id written into the log line
  that records the error. A report that says `E2104, ref 7KQ-4F2` takes you straight to
  the lines around it.
- The desktop app uses the same catalogue file for failures before the API is up (WSL
  off, distro failed to start, port taken), so even "it does not open" comes with a
  code — and the hint text has to stand on its own, because the help link needs the
  domain and the network, and this is exactly the case where neither may be there.

### Report this problem

- Every error, plus **Help → Report a problem**, opens one small form: what were you
  doing (optional), and a preview of **exactly what will be sent**.
- The report holds: the code, ref and version; OS, WSL and GPU facts; the last few
  hundred redacted log lines (the existing diagnostics bundle); the user's text.
  **Never** structures, SMILES, compound names or result files unless the user ticks
  **Attach this job's input files**, which is off by default. Proprietary targets and
  compounds are the main reason labs refuse cloud tools, so this must hold.
- **Send** posts it over HTTPS to our report endpoint (next section) and shows a ticket
  number. No network or blocked by policy: **Save report** writes one file and opens an
  email draft to support with it attached.
- Optional, off by default, a setting **Send crash reports automatically**: code,
  version and redacted traceback only, for `E9xxx`. Enterprise can lock it off.

### The report endpoint (ours)

Decided: reports go to a small service we run, not to a third-party error service, so
lab logs never reach anyone but us.

- **Shape:** one HTTPS endpoint, `POST https://reports.<our-domain>/v1/reports`.
  Recommended on AWS, which the product already uses (`cloud/aws_batch.py`): a Lambda
  function behind a function URL, a private S3 bucket, and SES for email. Region
  `eu-central-1` (Frankfurt), so EU labs' logs stay in the EU. Cost at beta volume is
  cents a month and there is no server to patch. A small FastAPI app on any VPS is the
  fallback with the same contract.
- **What it accepts:** JSON plus an optional zip, 5 MB cap. Fields: code, ref,
  version, channel, OS/WSL/GPU facts, redacted log lines, the user's text, an optional
  reply-to email, and a **licence fingerprint** (SHA-256 of the key, never the key) so
  you can see which customer sent it without the report holding a secret.
- **What it does:**
  1. checks size and shape, and redacts again on the server (emails, IPs, Windows user
     names in paths, anything that looks like a key), because the client may be an old
     version with weaker redaction;
  2. stores the report as `reports/<year>/<ticket>.json` in S3, encrypted, no public
     access;
  3. emails the support inbox: ticket, code, version, customer (from the fingerprint),
     the user's text and a link to the stored report;
  4. answers `{ticket: "AR-1042"}`, plus `{fixed_in: "1.0.6"}` when the code is listed in
     a released manifest's `fixes`, so the app can offer the update at once.
- **Abuse:** rate limit per licence fingerprint and per IP (for example 20 reports a
  day), reject anything over the cap, no attachments other than the zip. No login, so a
  lab with a broken licence can still report.
- **Retention and privacy:** reports deleted after 12 months (S3 lifecycle rule), and on
  request by ticket or fingerprint. One paragraph in the EULA/privacy notice says what a
  report contains, where it is stored and for how long; Enterprise contracts may need it
  in the DPA.
- **For you:** `scripts/report.py list` (newest first, filter by code or customer),
  `scripts/report.py get AR-1042` (downloads it, opens the log at the ref), and
  `scripts/report.py reply AR-1042` (sends the reporter an answer through the same SES
  identity; `--fixed-in 1.0.6` fills in the "this is fixed, update to" wording). Codes
  that appear most are what to fix first. Those three are the whole support loop, so
  answering a report never needs a mail client or the AWS console.
- **Infrastructure as code:** the Lambda, bucket, lifecycle rule, SES identity and
  IAM role live in the repo (`infra/reports/`), deployable with one command, so it can
  be rebuilt or moved.

### From report to fix to the lab

- You receive: ticket, code, ref, version, redacted logs. Reproduce, fix, push.
- `scripts/release.sh 1.0.6 --channel beta` does the rest (row 12): builds, decides
  code/desktop/full, signs, uploads, writes `latest.json`, builds the `.areneupdate`
  file and the installer. Promote with `--promote stable`.
- The manifest lists the codes a release fixes (`"fixes": ["E2104"]`). **Nobody types
  that list.** `release.sh` collects it from a `Fixes: E2104` trailer on the commits
  since the previous tag, the same way the release notes are collected, and fails the
  release if a trailer names a code the catalogue does not define. A hand-maintained
  list is the kind of step that gets skipped on the release where it matters.
- An install that hits `E2104` on an older version shows **Fixed in 1.0.6 · Update
  now** in the error itself, and tickets for that code can be answered with one line.

## Upgrade, rollback, uninstall, migration

- **Upgrade (full update):** the new installer imports `AreneDocking-<new>` beside the old one. Before
  the new version first starts, the desktop runs the existing project backup into
  `data/backups`, because a newer version may migrate SQLite schemas that the old one
  cannot read. The old distro is unregistered after the new one's first healthy launch
  plus one more successful launch; until then Settings offers **Start previous version**.
- **Uninstall:** unregister every `AreneDocking-*` distro, remove the exe and
  shortcuts; keep the data folder unless the user ticks the box.
- **From a Docker install:** choose the existing folder as the data folder. The installer
  stops that stack with `docker compose -f docker-compose.customer.yml stop` if Docker
  is present (never `down`, never other containers). Backups made through the API
  before this were inside the container and are not in that folder (FOLLOWUP-02); the
  installer says so instead of implying they move.

## Start now: things with a long lead time

None of these are code, and each can hold up a release for weeks if left to the end.

| Item | Why it matters | Needed by |
|---|---|---|
| **Code-signing certificate — and it must sign unattended** | Without one, Windows SmartScreen shows *Windows protected your PC* on the installer, and many labs' IT blocks unsigned software outright. A new publisher also builds SmartScreen reputation slowly, so the earlier the better. **Choose a certificate a build machine can use with no person present:** Azure Trusted Signing, or an OV certificate whose key lives in a cloud HSM. Since June 2023 every new OV and EV certificate's key must sit on hardware, and the usual answer — an EV certificate on a USB token in a drawer — means a human plugs it in for every release. That one choice decides whether "one command to release" is true or whether every release has a manual step in the middle of it. | Step 5 |
| **A domain** | For `updates.` and `reports.`, and a support address on it instead of the current Gmail address (seven docs reference it). | Steps 10, 15 |
| **AWS set-up** | Two accounts in one Organization: `arene-dist` (update bucket, CloudFront) and `arene-reports` (the step 15 stack). The reports one also needs a region chosen once — the privacy statement names it — a verified SES domain and sender, **SES out of the sandbox** (a day or two, and until then a real customer cannot be answered), a mailbox that actually receives the replies, and a budget alarm. See [`docs/decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md`](decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md). | Steps 10, 15 |
| **Test machines** | A clean Windows 11 VM, and one locked-down corporate image, ideally borrowed from a friendly lab's IT. The spike cannot finish without the second one. | Step 1 |
| **Privacy and EULA wording** | One paragraph on reports and update checks; Enterprise DPAs may need it. Counsel, not code. | Step 14 |
| **NVIDIA redistribution check** | Already required before a GPU rootfs ships (decision brief). | GPU edition |

## Plan of work

| # | Step | Estimate |
|---|---|---|
| 1 | **Spike, go/no-go.** Settled on the developer machine *(spike: pass)*: export and import, the API with no Docker, tool paths, the memory cap, stop/leave-running, SQLite on `/mnt/c`, the **full validation benchmark with identical scores** to Docker, and Defender scanning `ext4.vhdx` unexcluded. Still needs machines this developer does not have: a clean Windows 11 PC (**Leave running** with ours as the only distro, first-run WSL), one locked-down corporate image (policy, AppLocker on `wsl.exe`, a managed EDR product), mirrored networking with a VPN, and an NVIDIA machine for GNINA. Probes are written: `scripts/spike/`. | 1 week |
| 2 | `wsl` Dockerfile stage, CI export, WSL-pack mode in `assert-customer-pack.sh` *(built: `Dockerfile.wsl` is the stage, built on the customer image; `scripts/wsl/distro-setup.sh` is its body -- the `arene` user, `/etc/wsl.conf`, the launcher, the seed and the data symlinks -- and `scripts/wsl/export-rootfs.sh --apply-setup` builds it, refuses unless its layers begin with the customer image's own, and exports the rootfs with the image ENV `docker export` drops and the customer image's id in it. CI does not yet run the export. The gate is `scripts/wsl/check_rootfs.py` plus `--wsl` mode in `assert-customer-pack.sh`, tested in `tests/test_wsl_pack_gate.py`.)* | 3–4 days |
| 3 | `serve` script and the env-allowlist parity test against the compose file *(built: `scripts/wsl/serve.sh`, `scripts/wsl/init-data.sh`, and `tests/test_wsl_serve_parity.py`, which runs `serve --print-env` and compares it with both customer compose files -- names, defaults, the memory cap, the run user and the data directories, with one documented difference, the listen address.)* | 2 days |
| 4 | Desktop `LocalWsl` mode: spawn, health, port and stale-distro checks, quit/stop, diagnostics *(built: `desktop/src-tauri/src/wsl_runtime.rs`, tested against a scripted PC in `wsl_runtime_tests.rs`. Run on the developer machine with Docker Desktop stopped on 2026-12-29: first launch to the workspace in 17 s, demo docked on Run-tab defaults in 139 s, PDF and CSV exported; port taken `E1009`, stale runtime `E1026`, missing distro `E1022`. Still needs other machines: WSL really off on a clean Windows 11 PC (`E1020` was shown with a stand-in `wsl.exe`), and a policy block on the corporate image (`E1021`, tests only).)* | 1 week |
| 5 | Installer: WSL check, import, data folder, shortcuts, signing | 1 week |
| 6 | Upgrade with pre-upgrade backup, rollback, uninstall, migration from Docker | 4–5 days |
| 7 | Docs: Windows section of `CUSTOMER_INSTALL.md`, one-page IT prerequisites (WSL, AV exclusions), release checklist | 2 days |
| 8 | Validation: rows in `docs/DESKTOP_TEST_MATRIX.md`; **a self-hosted Windows runner**, because GitHub-hosted Windows runners are not a reliable WSL2 host (verify) — and because a manual release gate is the second thing that would stop `release.sh` being one command. One Windows box that imports the new rootfs, starts the API and runs the smoke test is enough | 2–3 days |
| 9 | **Code-only updates:** base/app-layer split in the `wsl` stage, base hash in CI, symlinked app layers, apply with backup and automatic switch-back, tests that a changed requirement or apt package forces a full update | 3–4 days |
| 10 | **Auto-update** *(the check is built: PR for the signed `manifest_url` redirect — manifest verification against the install's update public key, a verified redirect written to `data/product/update_source.json` and used from the next check, `DOCKING_PRO_UPDATE_CHECK=0`, and the address in use reported in Settings and in a problem report. Downloading and applying a payload, the prompt, **Install update from file**, channels and version pinning are the rest of this row. The redirect went first because it is the one part that cannot be retrofitted after installs are in the field.)*: one update signing key; manifest check, prompt, download, signature and hash verification; silent re-run of the signed NSIS bundle for desktop and full updates; **Install update from file**; `DOCKING_PRO_UPDATE_CHECK` and Enterprise pinning; channels and "stop offering" | 1 week |
| 11 | **One installer + first-launch activation:** licence paste and `.arenelicense` file, first-launch generation of the API and audit keys; **Turn on WSL** button with restart-and-resume | 3–4 days |
| 12 | **`scripts/release.sh`** *(built: PR #76; cannot cut a real release until steps 2–10 provide the payloads)*. One command from tag to signed, uploaded release, plus `--promote` and `--pull`. It orchestrates `verify-release.sh`, `update-customer.sh`, `check_release_secrets.py` and `assert-customer-pack.sh` rather than replacing them | 3 days |
| 13 | **Error catalogue:** `catalogue.json` plus the `errors` module that loads it, `AreneError`, the FastAPI handler, refs in logs, one error view in React, the same file embedded in the desktop for pre-start codes, the generated help page, and the test that holds all three in step; convert the most common existing failures first (receptor prep, docking, licence, start-up), the rest as they are touched | 1 week |
| 14 | **Report a problem** *(built: PR #74)*. Form with preview, redaction tests (no SMILES or structures leave by default), send or save-and-email, "Fixed in" from the manifest. Two corrections to this row as written: the **opt-in crash reporter already existed** end to end (`web/src/crashReporter.ts`, `product_routes.py`), so step 14 built the user-initiated report beside it and left it alone; and redaction alone was **not** enough to keep the promise — a log line keeps the molecule's name even after paths and SMILES go, so the names this install uses are pseudonymised into `<ligand-1>` tokens, with the map shown to the user and never sent | 1 week |
| 15 | **Report endpoint** *(built: PR #75, not deployed)*. SAM template, Lambda, server-side redaction, rate limits, retention rule, `scripts/report.py`, privacy paragraph. Two notes for whoever deploys it: the stack needs **an SES identity, a verified sender and a region** that nobody has chosen yet, and the retention number lives in two places (template default and `privacy.md`) with a test holding them equal. One correction to this row: "server-side redaction" is not a second copy of the client's — it was written separately and is stricter, because an old client runs rules we have since improved and two passes from one set of regexes fail the same way | 3–4 days |

**Total, as hand-coded engineer time: 1 week of spike, then about 10–11 weeks**
(4–5 weeks install route, 2–2.5 weeks updates and release command, about 3 weeks
activation, error codes, reports and the report endpoint). The install-route part is the top of the 3–5
weeks in INSTALL_OPTIONS, mostly because of rollback and the migration path. With
Claude writing the code, the writing shrinks to days; calendar time is then set by
testing on real Windows machines, signing and hosting set-up, benchmark runs and
review. Steps 9–15 can start once step 2 exists, in parallel with 4–6; 13-15 do
not depend on WSL at all and help the Docker installs too.

**Fallback if the spike fails on `/mnt/c` (step 1):** keep the SQLite files inside the
distro and export/import them on upgrade, about one more week. If WSL itself is
blocked at many target labs, this route fails as a whole and option E (lab server +
thin clients) is the answer for those labs.

## Unchanged

The Docker image stays the source of truth; the WSL pack is derived from it. Linux
(`.deb`/AppImage and Docker), Mac (browser + Docker) and lab-server installs (E) do
not change. Keep the Docker route for Windows as a fallback for at least one release.

## Decisions for the owner

1. ~~Default data location~~ **Decided (2026-12-24):** `%LOCALAPPDATA%\AreneDocking\data`,
   per-user, no admin; a migrating customer can still point it at `C:\AreneDocking`.
2. ~~Enabling WSL~~ **Decided:** the **Turn on WSL** button plus the IT page; Enterprise
   policy can hide the button.
3. ~~Windows Docker route~~ **Decided:** kept for one release as a fallback.
4. ~~Where updates are hosted~~ **Decided 2026-12-25: GitHub Releases for now**, from the
   public `arene19/arene-docking-releases` repository, moving to our own S3 + CloudFront
   origin later. The move stays possible because the manifest carries a signed
   `manifest_url` redirect — **that field has to ship before the first customer install,
   or it stops being reversible.** The reasoning, and the three questions still open
   (accounts, region, domain), are in
   [`docs/decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md`](decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md).
   Originally recommended: **our own S3 bucket behind CloudFront**, on a
   domain of ours, because pulling a bad release is then a rewrite of one small file
   rather than deleting the asset clients are mid-download on, and because a lab's IT
   allowlists one name instead of `github.com` *and*
   `objects.githubusercontent.com`. **Written up in full, with the three other answers
   it needs from you, in [`docs/decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md`](decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md).**

   *Correction to an earlier draft of this plan:* it said the update bucket should sit
   in the **same account** as the reports bucket. The brief recommends two accounts in
   one Organization instead. The report endpoint takes unauthenticated writes from the
   public internet and the update origin is the code-delivery path to every customer;
   they should not share a blast radius, the cost of separating them is zero, and
   "is your download path separated from your inbound data collection?" is a question
   pharma IT asks in writing. **Needs your yes before step 12.**
5. ~~Default for update checks~~ **Decided:** on for Academic and Pro, off or pinned by
   default for Enterprise.
6. ~~Where bug reports go~~ **Decided:** our own endpoint (see *The report endpoint*).

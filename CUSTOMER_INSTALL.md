# Arene Docking — Customer Installation Guide

**You do not need Python, RDKit, Vina, or any scientific software.**  
Everything runs inside a single Docker container.

**Windows quick start:** install Docker Desktop, extract the complete pack to a
normal local folder such as **`C:\AreneDocking`**, then double-click
**`open.bat`**. That single launcher checks Docker, loads the bundled CPU image
on first use, starts the customer stack, waits for health, and opens the
desktop app. You do not need Python.

Prefer the **CPU** image (`docking-pro-image.tar`) unless your vendor confirmed
GPU. License keys are pre-filled in `.env` where applicable — **do not
overwrite `.env` on upgrade**. Help: sidebar **Download diagnostics** →
[arene.docking.support@gmail.com](mailto:arene.docking.support@gmail.com).

---

## Step 1 — Install Docker (one-time, ~5 minutes)

| Your computer | What to install |
|---------------|-----------------|
| **Windows** | [Docker Desktop for Windows](https://www.docker.com/products/docker-desktop/) |
| **Mac** | [Docker Desktop for Mac](https://www.docker.com/products/docker-desktop/) |
| **Linux / WSL** | Run once: `sudo bash scripts/install-docker-wsl.sh` |

After installing, **open Docker Desktop** (Windows/Mac) or run `sudo service docker start` (WSL) and wait until Docker reports **Running**.

---

## Step 2 — Load the application image (first time only)

Your vendor ships a pre-built Docker image as `docking-pro-image.tar`.
**Windows `open.bat` loads it automatically when the image named by `.env` (or
`VERSION` as fallback) is not present.** Mac/Linux operators can load it once
before their first start:

```bash
docker load -i docking-pro-image.tar
```

**Beta default:** load the CPU tar above. Only load `docking-pro-gpu-image.tar` if your vendor confirmed NVIDIA Container Toolkit and shipped the GPU edition (see [GPU edition](#gpu-edition-required-for-gnina) below).

---

## Step 3 — Start Arene Docking (every time)

### Recommended: Desktop app (no browser)

The UI is the **React** app inside a native window (not a browser tab). Tier bundles
ship as **Academic**, **Pro**, or **Enterprise** — each unlocks its licensed features
(license key / Google SSO stay on the Docker backend).

| OS | Action |
|----|--------|
| **Windows** | Double-click **`open.bat`**. Packs that ship the desktop app (`bin\Arene Docking.exe`) also get a single **Arene Docking** shortcut; a browser-mode pack has none, and `open.bat` opens http://127.0.0.1:8000/app instead. |
| **Linux / WSL** | `./start-desktop.sh`, or the `.deb` / `.AppImage` / `docking-pro-desktop` binary in `bin/` (tier is set by your pack’s `.env`) |
| **Mac** | **Browser mode only** for now (no native `.dmg` yet): `./start.sh`, then open **http://127.0.0.1:8000/app**. Do not use `./start-desktop.sh` on Mac — the shipped desktop binary is Linux/Windows. |

If your pack ships `bin\Arene Docking.exe` and Windows shows **"Open File -
Security Warning"** the first time, right-click it → Properties → check
**Unblock**, then double-click `open.bat` again. A browser-mode pack has no
such file and needs no unblocking.

The desktop app (Windows/Linux) starts Docker, waits for the UI at
`http://127.0.0.1:8000/app`, and opens a native window — you do not need to
open Chrome manually. On Windows, failures are written to `launch.log`.

**On quit:** choose **Stop services** to stop the containers (`docker compose -f docker-compose.customer.yml stop` — they are stopped, not deleted), or **Leave running** to keep them up for a faster next launch. (This prompt only appears when running your own local Docker stack — it's automatically skipped for thin-client installs connected to a central server; see [Thin-client deployment](#thin-client-deployment-one-central-server-many-desktops) below.)

### Alternative: Browser mode

| OS | Action |
|----|--------|
| **Windows** | Double-click **`open.bat`**, then open **http://127.0.0.1:8000/app** manually if you prefer a browser |
| **Mac / Linux / WSL** | `./start.sh` |

Then open **http://localhost:8000/app** if the browser did not open automatically.

**If the app asks for an API key**, open `.env` in the install folder and copy the value
of `DOCKING_PRO_API_KEY` into the box. The key is filled in for you only when the server
sees the connection as coming from the machine itself; on Docker Desktop (Windows and Mac)
a browser on the host arrives over Docker's own network instead, so the login card appears.
It is your install's key — keep it to yourself, and never paste it into an email.

(Optional Streamlit rollback — either edit `.env` to `DOCKING_PRO_UI=streamlit`, or run
`DOCKING_PRO_UI=streamlit ./start.sh` which **overrides** `.env` for that launch →
**http://localhost:8501**. The API container still runs on **:8000** (dual-stack).
Enterprise SSO: also register the Streamlit redirect URI `:8501/oauth2callback` — see
the SSO setup guide included with the Enterprise pack.)

**To stop Arene Docking:** use the desktop app's quit dialog (**Stop services**), or run
this from the install folder — `./stop-desktop.sh` on Mac/Linux/WSL does the same thing:

```bash
docker compose -f docker-compose.customer.yml down
```

The `-f` is needed: your pack ships `docker-compose.customer.yml`, so a plain
`docker compose down` answers `no configuration file provided: not found`. `Ctrl+C` does
not stop the services either — the launchers start them in the background and exit.

---

## Pro tier (GNINA, tautomers, ADMET dashboard)

Your vendor ships a `.env` with Pro settings. A **production Pro install requires**:

```bash
DOCKING_PRO_TIER=pro
DOCKING_PRO_LICENSE_KEY=<vendor-signed-key>
```

Vendors mint keys with `./scripts/generate-customer-license.sh pro <update-window-end>` on a **vendor-only** machine (`vendor.env` with `DOCKING_PRO_LICENSE_PRIVATE_KEY`). Customer packs never include that script or any signing secret.

Do **not** set `DOCKING_PRO_LICENSE_SECRET` or `DOCKING_PRO_LICENSE_PRIVATE_KEY` in a customer `.env` — production startups reject them.

Pro unlocks GNINA AI rescoring (GPU edition only), tautomer enumeration, P2Rank pocket detection, stereoisomer tools, run comparison, the REST API, the Benchmark / enrichment pack (ROC-AUC, EF, optional redock summary — `docs/BENCHMARK_PACK.md`, included with the Pro and Enterprise packs), the Medchem / investor pack (slide-ready PDF+ZIP from Results — `docs/MEDCHEM_PACK.md`, included with the Pro and Enterprise packs), and Library screening presets (demo mini-libraries — `docs/LIBRARY_PRESETS.md`, included with the Pro and Enterprise packs). The sidebar shows a **Pro** badge when active.

If Pro features appear locked, confirm `.env` contains a valid `DOCKING_PRO_LICENSE_KEY` and restart Arene Docking (stop it as above, then `./start.sh` or `open.bat` again).

### REST API and production TLS

Pro/Enterprise stacks start the REST API by default (`docking-pro-api` on port **8000**). Streamlit is optional via `docker compose -f docker-compose.customer.yml --profile streamlit up -d`.

- **Health:** `GET http://localhost:8000/health` → `{"status":"ok"}` (API container healthcheck uses the same path).
- **UI:** `http://localhost:8000/app` (React SPA served by the API).
- **Inside the container**, `DOCKING_PRO_API_BIND=0.0.0.0` lets Docker forward host port `8000`; compose maps **host** `127.0.0.1:8000` by default.
- **Production:** the API serves **plain HTTP only**. Do not expose it on a public interface without a **TLS-terminating reverse proxy** (nginx, Caddy, or your ingress) on HTTPS `:443`. See commented `tls` profile snippets in `docker-compose.customer.yml`.
- Details: the API quick start included with the Pro and Enterprise packs.

### Academic React API key

Academic packs use React by default and therefore ship `DOCKING_PRO_API_REQUIRE_KEY=1` plus a generated `DOCKING_PRO_API_KEY`. Keep `.env` mode `600` and do not commit it.

**In a pack install you do paste the key**, as the login step above describes. In a browser the app keeps it only until the tab or browser is closed, unless you tick **Remember this device** on the login card. The app hands the key to the page automatically only when the browser's own TCP connection comes from loopback. A pack runs the API in a Docker container and publishes the port, so every browser — including the one on the same PC — reaches it from the Docker bridge address instead, and the key is withheld on purpose: the server cannot tell your browser from anyone else who can reach that published port, and the key is shared. Automatic hand-off therefore applies to a direct, non-container run of the API on the same machine, not to the Windows or Linux packs. This is not a fault to report, and pasting it is the expected path.
---

## Enterprise tier (team workspace, audit trail, SSO)

Enterprise installations include team workspaces, tamper-evident audit certificates, and run history across users. These features support GLP and 21 CFR Part 11 workflows; validating the system for regulated use is the customer's responsibility. Enterprise installations optionally support single sign-on (Okta, Azure AD, Google). The SSO configuration guide `docs/SSO_SETUP.md` is included with the Enterprise pack. For the Compliance & validation pack (e-sign, legal hold, IQ/OQ), `docs/COMPLIANCE_PACK.md` and `docs/IQOQ_RUNBOOK.md` are included with the Enterprise pack. The Identity & metering guide `docs/IDENTITY_METERING.md` (SAML→OIDC bridge readiness, SCIM, seat/job quotas) is included with the Enterprise pack too.

Production Enterprise `.env` should include (your vendor may pre-fill these in `.env.customer.enterprise`):

```bash
DOCKING_PRO_TIER=enterprise
DOCKING_PRO_AUDIT_HMAC_KEY=<openssl rand -hex 32>
DOCKING_PRO_AUDIT_STRICT=1          # fail startup paths on audit write errors
DOCKING_PRO_API_REDACT_JOBS=1       # strip SMILES from REST job responses
DOCKING_PRO_STATION_ZIP_MAX_MB=500  # max station zip import size (default 500 MB)
```

The pack's compose file also passes these Enterprise settings from `.env` to the container, so adding them there takes effect after a restart: `DOCKING_PRO_ESIGN_REAUTH_SECRET` (e-signature PIN), `DOCKING_PRO_WEBHOOK_URL` / `DOCKING_PRO_WEBHOOK_SECRET` / `DOCKING_PRO_WEBHOOK_ALLOWLIST`, `DOCKING_PRO_SCIM_TOKEN`, `DOCKING_PRO_RETENTION_DAYS`, `DOCKING_PRO_ELN_ENABLED` with the connector settings it names, `DOCKING_PRO_LICENSE_SEATS`, and `DOCKING_PRO_FORCE_DOWNGRADE` (support only). Leave a name out, or empty, and it stays off — except the webhook pair: an Enterprise install with `DOCKING_PRO_WEBHOOK_URL` set and `DOCKING_PRO_WEBHOOK_SECRET` empty starts and runs normally but sends no notification at all — an unsigned webhook is never sent — and the app's banner says so, so set both or neither. Cloud batch (AWS Batch, Slurm) settings are not passed.

If `DOCKING_PRO_AUDIT_HMAC_KEY` is left empty, an Enterprise install still starts and the app's banner says so: the audit trail is off (an audit record is never signed with a built-in key), e-signatures are unavailable, and with `DOCKING_PRO_AUDIT_STRICT=1` the actions that must be audited fail until the key is set: starting a run, e-signatures, legal holds, data-retention purges and SSO sign-in are refused, and other audited admin actions (such as SCIM provisioning or role changes) can answer with an error after the change has already taken effect, with no audit record. Everything else works. Add the key to the install folder's `.env` and restart; keep the value, because records can only be verified with the key that signed them.

When **`DOCKING_PRO_SSO_ENABLED=1`**, do **not** use the shared `DOCKING_PRO_API_KEY` — the API rejects it. Mint per-user keys in **Admin → API Keys** (see the API quick start included with the Pro and Enterprise packs).

### Enterprise without SSO (single shared user)

If SSO is **not** enabled, the install runs in **single-shared-user mode**: everyone who can reach the UI or API shares one logical identity. `DOCKING_PRO_USER` is only a display label in run manifests and audit entries — it is **not** authentication and can be changed by anyone with shell or `.env` access. Do not treat it as security or per-user attribution.

**Beta guidance:** multi-chemist / shared-lab Enterprise installs **must enable SSO** (`DOCKING_PRO_SSO_ENABLED=1`) before treating audit trails or station RBAC as authoritative. Without SSO, the shared `DOCKING_PRO_API_KEY` grants full API access to anyone who can read it (including via loopback `/ui/client-config` on the same machine).

**Enterprise shared-lab checklist** (Enterprise pack / vendor docs only — not shipped in Academic/Pro packs): cold pack → SSO shared lab (IdP redirects, thin-client HTTPS, per-user keys, audit non-claims).

For multi-user teams with accountable audit trails, enable SSO per the setup guide included with the Enterprise pack or use the central lab server pattern below so one authenticated server backs all desktops.

### Shared filesystem (`workspaces/` and `_team.db`)

Enterprise stores team run history, users, station grants, and audit events in **`workspaces/_team.db`** (SQLite, single-writer).

- Run **one** Arene Docking server (or one container replica with one attached volume) per install.
- Do **not** mount `./workspaces` or `_team.db` on **SMB/NFS** (or similar network shares) accessed for **writes from multiple hosts** — SQLite corruption and lost audit integrity are likely.
- For many users, use the **thin-client** pattern: one central server with local disk storage; desktops connect without mounting the shared data folder.

See also §10 (team database) of the SSO setup guide included with the Enterprise pack.

### Thin-client deployment (one central server, many desktops)

For IT-managed rollouts, you don't have to run a local Docker stack on every
user's machine. Point every desktop install at one shared central server
instead:

1. Run Arene Docking (Enterprise tier, with SSO configured per the setup guide included with the Enterprise pack) on one central machine — this is the only machine that needs Docker.
2. On every user's desktop install, set the central server's URL once, either:
   - **In-app:** open the **Arene Docking → Server Settings…** menu in the desktop app, enter the central server's **HTTPS** URL (e.g. `https://arene.lab.yourcompany.com:8000/app`), click **Save**, and restart the app; or
   - **Pre-configured `.env`:** set `DOCKING_PRO_DESKTOP_SERVER_URL=https://arene.lab.yourcompany.com:8000/app` in the `.env` you ship with each install (no per-user setup needed).
3. Ship the **same desktop binary** to every user — no Docker, no per-user `.env` license keys, no local container lifecycle to manage on their machines. Users sign in with the same SSO providers configured on the central server.

Remote thin-client URLs **must** use `https://`. Plain `http://` is rejected except for loopback (`localhost` / `127.0.0.1`) during local development. Keep IdP client secrets on the **central server** `.env`, not on every laptop when possible.

The desktop app detects this automatically at launch: if a server URL is
configured it skips Docker entirely and connects straight to that server. See
the developer desktop guide in the vendor's repository (Thin-client mode section) for how this is implemented.

---

## GPU edition (required for GNINA)

GNINA runs only in the GPU edition. The standard CPU edition has no GNINA and
docks with AutoDock Vina, on every tier.

If your vendor shipped a GPU image (`docking-pro-gpu-image.tar`) and
`docker-compose.customer.gpu.yml`:

```bash
docker load -i docking-pro-gpu-image.tar
# Edit .env (keep your existing secrets). --gpu forces the GPU image tag
# automatically even if DOCKING_PRO_IMAGE still points at the CPU image:
#   DOCKING_PRO_USE_PREBUILT=true
#   DOCKING_PRO_IMAGE=docking-pro-gpu:1.0.4   # optional explicit set
#   DOCKING_PRO_TIER=pro
#   GNINA_GPU=1
./start.sh --gpu
# Desktop equivalent:
#   ./start-desktop.sh --gpu
#   # or: DOCKING_PRO_GPU=1 ./start-desktop.sh
```

The professor-facing Windows `open.bat` workflow deliberately remains
CPU-first. A Windows GPU deployment is an advanced, vendor-assisted setup;
confirm the NVIDIA driver and Container Toolkit before changing compose or
image settings.

`--gpu` selects `docker-compose.customer.gpu.yml` (NVIDIA device reservations) and forces the GPU image tag even if `.env` still lists the CPU image.
Requires an NVIDIA GPU with current drivers and [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html) on the host.

**Mac note:** There is no native Mac `.dmg` desktop build yet. On Mac, use Docker Desktop + `./start.sh` (browser at **http://localhost:8000/app**).

---

## Offline / air-gapped labs (no internet on lab PC)

Your vendor may provide `docking-pro-image.tar`. Load it once:

```bash
docker load -i docking-pro-image.tar
# Packs already ship a ready .env (mode 600) with API key + license.
# Do NOT run: cp .env.example .env  — that wipes DOCKING_PRO_LICENSE_KEY / API key.
# Only create .env from the example if your pack somehow lacks one, then ask
# your vendor for a replacement LICENSE_KEY / API_KEY.
./start.sh
```

Pre-built images do **not** mount source code. To upgrade, load a new image tar from your vendor — `./refresh.sh` only applies to developer installs with live source mounts.

**How updates reach you — two steps, on purpose.** *Settings → Check for updates* asks the vendor's signed update notice. When a newer version is out it says so and links the new pack; it checks the notice's signature and refuses one it cannot verify. It does **not** install anything itself: the app runs inside Docker and cannot replace its own image while it is running. You take the update in two steps:

1. Download and unzip the new pack from the link (or the copy your vendor sent).
2. Run the update script below from your existing install. On a typical machine this takes about a minute, and keeps your projects, runs, results and keys.

**When upgrading:** run the update script from your existing install folder, pointing it at the new pack folder:

- Windows: drag the new pack folder onto **`update-from-pack.bat`** in your install, then double-click **`open.bat`**.
- Linux: `./update-from-pack.sh /path/to/new-pack`, then `./start-desktop.sh`. Installs older than 1.0.4 have no `./update-from-pack.sh` yet: `cd` into your install and run `/path/to/new-pack/update-from-pack.sh /path/to/new-pack`.

The script loads the new image first (if that fails, nothing changes; GPU installs also need the pack's `docking-pro-gpu-image.tar`, and without it the script stops before changing anything), saves a copy of `config/` and `.env` in `backups/pre-upgrade-<old version>-<time>/`, copies the new files without touching your `.env`, `workspaces/`, `runs/`, `results/` or `backups/`, adds only new files to `config/` and `data/` (a config file you have is kept; when the pack's copy differs it is saved next to yours as `<file>.pack-<new version>`), and sets `DOCKING_PRO_IMAGE` in `.env` to the new version (backup: `.env.pre-upgrade.<old tag>.<time>`). It ends with `Updated <old> -> <new>. Image: docking-pro:<new>.` The launchers also do this on every start, and replace a still-running older version, so a manual copy of the new files is picked up too. Do **not** copy the new bundle's `.env` over yours — that replaces your `DOCKING_PRO_API_KEY` and license secrets and can lock Pro features. Check with `curl -sf http://localhost:8000/health`.

**Rolling back:** copy the backup over `.env` (`cp .env.pre-upgrade.<old tag>.<time> .env`), add the line `DOCKING_PRO_IMAGE_PIN=1` to `.env` (otherwise the launcher upgrades it again), run `docker compose -f docker-compose.customer.yml down`, then start as usual. Delete the `DOCKING_PRO_IMAGE_PIN=1` line to undo.

**Protein structures offline:** RCSB download requires network access. Before docking in an air-gapped lab, copy PDB files into each station's `proteins/raw/` folder (e.g. `workspaces/<station>/proteins/raw/6WV3.pdb`). Use **Dry-run validation** on the Run tab to confirm structures are cached.

---

## What is included in the container?

| Tool | Purpose |
|------|---------|
| AutoDock Vina | Molecular docking |
| GNINA (Pro, GPU edition) | AI-augmented rescoring and refinement |
| RDKit + Meeko | SMILES → 3D → PDBQT |
| PLIP | Protein–ligand interactions |
| Open Babel | File format conversion |
| PDBFixer / OpenMM | Receptor protonation |
| React UI (primary) | Chemist UI at `http://127.0.0.1:8000/app` (desktop or browser) |
| Streamlit (optional) | Legacy UI rollback via `DOCKING_PRO_UI=streamlit` / compose profile |

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `DISK_FULL` / `exec format error` | Keep **at least 5 GB free** on the Windows system drive (`C:`). Docker stores its disk image there; a full drive remounts overlayfs read-only and can leave a half-written image. `open.bat` fails fast with `DISK_FULL` when free space is too low. |
| `docker: command not found` | Install Docker Desktop or run `scripts/install-docker-wsl.sh` |
| `Cannot connect to Docker daemon` | Start Docker Desktop / `sudo service docker start` |
| Port 8000 in use | `open.bat` reports the unrelated container name/ID or local process PID in `launch.log` and stops nothing automatically. Close that owner yourself, then retry. |
| Port 8501 in use (Streamlit rollback) | Stop other apps on 8501 or change port in `docker-compose.customer.yml` |
| Desktop app missing | Some packs are browser-mode by design and ship no desktop binary at all: `open.bat` (Windows) or `./start.sh` opens the app in your browser, and there is nothing to fix. A pack that offers a desktop shortcut it cannot start is a different matter — contact support; customers should not rebuild Tauri from source. |
| Windows security warning on launch | Right-click `bin\Arene Docking.exe` → Properties → check **Unblock**, then double-click `open.bat` again. Browser-mode packs have no such file. |
| Windows launch fails | Confirm the pack is in a local path such as `C:\AreneDocking`, then read `launch.log`. `open.bat` is the supported customer launcher; WSL development shortcuts are not customer launchers. |
| Quit left Docker running | Expected if you chose **Leave running** — run `docker compose -f docker-compose.customer.yml down` from the install folder, or relaunch and choose **Stop services** |
| App crash / restart loop; logs show `PermissionError` on `workspaces/.api_jobs.json.lock` | Host `workspaces/` (or `runs`/`results`) is root-owned — common if Docker created the folder before your user did. From the pack folder: `sudo chown -R "$USER:$USER" workspaces runs results` (Linux/WSL), then `./start.sh` or `./start-desktop.sh` again. Launchers now `mkdir` these dirs as your user before compose. |
| WebView2 missing (old Windows) | Install [WebView2 runtime](https://developer.microsoft.com/en-us/microsoft-edge/webview2/) — usually preinstalled on Windows 10+ |
| First start is slow | **Pre-built image:** seconds after `docker load`. **Source build (dev only):** first compile ~10–20 min. |
| WSL: permission denied on docker | Run `./start.sh` (auto-fixes) or `sg docker -c './start.sh'` |
| UI looks stale after update | Restart desktop or `docker compose -f docker-compose.customer.yml restart docking-pro-api`. Do **not** use `./refresh.sh` on pre-built customer images (dev bind-mount only). |
| ChimeraX export fails | Install UCSF ChimeraX on your computer (optional — docking works without it) |

---

## Optional: ChimeraX visualization

Publication-quality renders and session files are generated from the **Results** tab when UCSF ChimeraX is installed on your computer. Docking, PLIP, and ADMET work without ChimeraX.

---

## Support

**Beta contact:** [arene.docking.support@gmail.com](mailto:arene.docking.support@gmail.com) — best-effort reply within 1 business day (Europe/Berlin weekday hours).

1. Prefer sidebar **Download diagnostics** (tier, version, recent logs) and attach that file.
2. Optionally include `workspaces/{your_station}/logs/docking_pro.log` after a run.
3. Do not paste raw `.env` secrets (`DOCKING_PRO_LICENSE_KEY`, `DOCKING_PRO_API_KEY`) into email — say the key name and mask values.

**Diagnostics bundle includes:** product tier, version/image tag, Python platform, last run manifest snippet (up to 2000 chars), and the last 50 lines of `docking_pro.log`. May contain project names and scientific metadata — review before sharing externally.

**Three interfaces:** see `docs/DUAL_TRACK.md` (desktop, REST API, CLI). **Upgrades:** `docs/UPDATES.md`. **Not sure whether to trust a docking score?** See `docs/VALIDATION_CHECKLIST.md`.

---

## Health checks (Docker, Kubernetes, monitoring)

| Service | Endpoint | Notes |
|---------|----------|-------|
| REST API + React UI (`docking-pro-api`, default) | `GET http://127.0.0.1:8000/health` | Returns `{"status":"ok"}`; SPA at `/app`. Optional `"tier"` when `DOCKING_PRO_HEALTH_SHOW_TIER=1`. |
| Streamlit UI (`docking-pro`, `--profile streamlit`) | `GET http://127.0.0.1:8501/_stcore/health` | Optional rollback only. Streamlit does **not** expose a standard `/health` path. |

**Kubernetes / orchestrator caveat:** for the default React ship path, probe `/health` on the API container. If you enable the Streamlit profile, probe `/_stcore/health` on that service — there is no first-class `/health` on Streamlit.

### Shared temp dirs and global mounts (ops note)

Compose sets `MPLCONFIGDIR=/tmp/matplotlib` so Matplotlib can write cache files inside the container. That path is **shared by every session in the same container** — concurrent users on one long-lived container can collide on Matplotlib cache files. Prefer one interactive session per container, or override `MPLCONFIGDIR` per session if you co-locate users.

Compose also mounts host `./runs` and `./results` at the project root alongside per-station trees under `./workspaces/<station_id>/`. Python `paths.rel()` resolves under the **active station** when `DOCKING_PRO_STATION` / `set_active_station()` is set; with **no** active station it falls back to those project-root paths. Always select a Docking Station before running or exporting so results do not land in the global mounts by accident.

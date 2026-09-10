# Arene Docking — Dev Desktop (WSL / Linux / Windows)

For **vendor development** on WSL, native Linux, or Windows Desktop. Customers use prebuilt mode instead ([CUSTOMER_INSTALL.md](../CUSTOMER_INSTALL.md)).

**Primary UI on this laptop:** React SPA at `http://127.0.0.1:8001/app` (live venv API). Leftover Docker on `:8000` is an older SPA — do not attach the desktop there. Recovery: [`LIVE_DESKTOP.md`](LIVE_DESKTOP.md). Streamlit (`:8501`, `--profile streamlit`) is optional rollback. Customer packs still ship on `:8000`.

---

## How it works

```mermaid
flowchart LR
  Cursor[Edit src in Cursor/WSL]
  WSLRepo[WSL repo docker-compose.yml]
  Desktop[Arene Docking Desktop shortcut]
  Docker[Docker Desktop shared daemon]
  UI[React /app in WebView]

  Cursor --> WSLRepo
  Desktop -->|start-desktop-dev.bat| WSLRepo
  WSLRepo -->|bind-mount ./src| Docker
  Desktop --> UI
```

The Desktop shortcut runs `wscript.exe //nologo start-desktop-<tier>-dev.vbs`, which attaches [`bin/Arene Docking.exe`](../bin/Arene Docking.exe) to the live `:8001/app` UI. Do not point the shortcut at the `.exe` directly (that skips UI repair and can start leftover Docker).

Dev mode is detected via `%LOCALAPPDATA%\DockingProBuild\dev-root.txt` — no env wrapper required when launching the exe directly.

---

## One-time setup

From the **repo root** (replace with your clone path):

```bash
./scripts/sync-desktop.sh
```

`sync-desktop.sh` verifies launcher manifests, builds `bin/docking-pro-desktop` when Rust/cargo is available, and prints the WSL UNC path for Windows shortcut linking.

**Windows only** — link Desktop shortcut to this repo:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\link-desktop-to-wsl.ps1
# Optional: -WslProjectPath '\\wsl.localhost\Ubuntu\home\you\docking_pro_pipeline'
```

Then rebuild the `.exe` once if the Rust launcher changed:

```powershell
# From Windows Explorer, double-click:
build-desktop-windows.bat
```

Or skip shortcut linking during build:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-desktop-windows.ps1 -SkipInstall -NoLink
```

---

## Daily workflow

| Action | What happens |
|--------|----------------|
| **Linux / WSL:** `./start-desktop-dev.sh` | Sets `DOCKING_PRO_DEV=1`, runs Tauri binary or falls back to `./start.sh --desktop` |

**Binary discovery (intentional difference):** Customer `./start-desktop.sh` also falls back to a PATH-installed `docking-pro-desktop` (then browser `./start.sh`). Dev `./start-desktop-dev.sh` only looks under `desktop/src-tauri/target/release/` and `bin/` — it never picks a PATH binary, so a stale system install cannot shadow the repo build you are iterating on.
| **Windows:** double-click **Arene Docking** on Desktop | Dev bat → `.exe` → Docker dev stack → WebView |
| Edit Python/UI in `src/` | Save file |
| Refresh app window | See changes immediately (no rebuild) |
| Stack already running from `./start.sh` | Desktop skips `compose up`, opens UI faster |

Smoke-test compose + Streamlit health (no Tauri binary required):

```bash
./scripts/verify_desktop_launch.sh
```

If Pro opens an old Ligands page or pops **Cannot reach …:8001/health**, see
[`LIVE_DESKTOP.md`](LIVE_DESKTOP.md). Shortcut launch now runs that repair
automatically.

---

## Thin-client mode (central server)

By default the desktop app runs its own local Docker stack (`LocalDocker` mode,
everything above this section). It can instead connect to a shared central
server and skip Docker entirely (`RemoteServer` / thin-client mode) —
`desktop/src-tauri/src/server_config.rs` resolves this once at startup:

```mermaid
flowchart LR
  Start[App launch] --> Resolve{DOCKING_PRO_DESKTOP_SERVER_URL set?}
  Resolve -->|No| Local[LocalDocker: docker compose up + health wait]
  Resolve -->|Yes| Remote[RemoteServer: skip Docker, navigate straight to the URL]
  Local --> ReactUI[React UI in WebView :8000/app]
  Remote --> ReactUI
```

**Setting it:**

- **In-app (recommended):** open the native **Arene Docking → Server Settings…**
  menu item (`Ctrl+,` / `Cmd+,`), enter the central server's **HTTPS** React URL
  (e.g. `https://arene.lab.yourcompany.com:8000/app`), click **Save**, then
  restart the app. Leaving the field blank and saving reverts to local Docker.
  This screen also shows the SSO providers currently configured on this install
  (read-only — the actual provider picker is on the login screen; see
  `docs/SSO_SETUP.md`).
- **Via `.env` (for scripted/IT-managed installs):** set
  `DOCKING_PRO_DESKTOP_SERVER_URL=https://arene.lab.yourcompany.com:8000/app` in
  the install's `.env` before shipping it — no code changes needed. The
  process env var of the same name takes precedence over the `.env` file if
  both are set.

Remote thin-client URLs **must** use `https://` (plain `http://` is rejected
except loopback). Optional Streamlit rollback uses `:8501` only when
`DOCKING_PRO_UI=streamlit` — do not use `:8501` as the default thin-client URL.

**CSP note:** `desktop/src-tauri/tauri.conf.json` CSP allowlists loopback
(`127.0.0.1` / `localhost` on `:8000` / `:8501` / `:5173`). Remote HTTPS
thin-client navigation is validated in settings (`validate_desktop_server_url`);
if a custom host is blocked by CSP after a desktop rebuild, extend the CSP
`connect-src` / `default-src` for that origin — do not point examples at `:8501`
to “avoid” CSP.

**What's different in thin-client mode day-to-day:**

- No `docker compose up` on launch and no `docker compose down` on quit —
  there's no local Docker to manage.
- The quit dialog's **Stop services** prompt is automatically skipped
  (`lib.rs`'s close handler only offers it when `desktop_mode` is
  `LocalDocker` — see "Quit, orphans, and cleanup" below); quitting the app
  just quits it.
- SSO (if enabled on the central server) still uses the same PKCE
  loopback flow as local Docker — see `docs/SSO_SETUP.md` §6.
- `./stop-desktop.sh` and `./scripts/verify_desktop_launch.sh` are
  local-Docker-only tools and don't apply to a thin-client install pointed at
  someone else's server.

See also `docs/adr/ADR-001-desktop-sso.md` for why the SSO handshake works
identically in both modes (`EFFECTIVE_SERVER_URL` makes it transport-agnostic).

---

## Quit, orphans, and cleanup

On window close, the desktop app prompts:

- **Stop services** — runs `docker compose down` for the active compose file (including the `api` profile on Pro/Enterprise tiers). **Local Docker mode only** — in thin-client (`RemoteServer`) mode this prompt is skipped entirely and the app just quits, since there's no local Docker to stop.
- **Leave running** — containers stay up for a faster next launch.

**Force-kill recovery:** Task Manager, `kill -9`, or OS logout bypass the quit dialog. Docker containers may keep running with no cleanup hook. From the repo root:

```bash
./stop-desktop.sh
```

This runs `docker compose down` using the same compose-file resolver as `start.sh`, including `--profile api` when `.env` has a licensed Pro/Enterprise tier (mirrors the desktop launcher).

On normal quit, the launcher also runs best-effort cleanup on `RunEvent::Exit` if **Stop services** was chosen but `docker compose down` had not finished yet.

Run history may flag genuinely running jobs as `orphaned: true` when a manifest stays `in_progress` after an abrupt exit — see [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md) and run-history UI for context; `./stop-desktop.sh` only stops Docker, not in-flight manifests.

Customer-facing quit copy: [DUAL_TRACK.md](DUAL_TRACK.md) and [CUSTOMER_INSTALL.md](../CUSTOMER_INSTALL.md).

---

## What to rebuild when

| You change | Redeploy |
|------------|----------|
| `src/` Python, Streamlit, API | Nothing — refresh app |
| `docker-compose.yml`, `.env` | Restart app (or `docker compose down && up`) |
| Launcher scripts, `scripts/resolve-compose-file.py` | `./scripts/sync-desktop.sh` (WSL) or re-run `build-desktop-windows.bat` (Windows) |
| Rust launcher (`desktop/src-tauri/`) | `./scripts/sync-desktop.sh` then `build-desktop-windows.bat` on Windows |
| Settings window (`desktop/settings.html`, `desktop/dist/settings.html`) | Same as Rust launcher — it's bundled into the desktop binary, not hot-reloaded |
| Customer release | `update-customer.sh` (prebuilt, no `DOCKING_PRO_DEV`) |

---

## Dev vs customer mode

| | **Dev (you)** | **Customer** |
|---|---------------|--------------|
| Launcher | `start-desktop-dev.bat` | `open.bat` |
| Env | `DOCKING_PRO_DEV=1` | unset |
| Compose | `docker-compose.yml` + `./src` mount | `docker-compose.customer.yml` |
| Code source | WSL repo live files | Prebuilt Docker image |

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| "Streamlit did not become ready" | Run `docker compose logs docking-pro`; ensure `src/docking_pro/ui/app.py` exists in the repo |
| Port 8501 or 8000 in use (before timeout) | `./stop-desktop.sh` or `docker compose down`; on Windows re-run `scripts/link-desktop-to-wsl.ps1` |
| "Docker is not installed" (desktop dialog) | Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and relaunch |
| "Docker is not running" (desktop dialog) | Open Docker Desktop, wait until Running, then relaunch |
| Fatal startup error | Desktop shows **Quit** and exits; fix the reported issue and relaunch |
| Shortcut opens wrong folder | Re-run `scripts/link-desktop-to-wsl.ps1` with `-WslProjectPath` |
| Linux: desktop binary missing | Run `./scripts/sync-desktop.sh` (needs Rust/cargo) or use `./start.sh --desktop` browser fallback |
| Containers left running after force-kill | `./stop-desktop.sh` |
| Changed the server URL in Settings but app still uses the old one | The URL only takes effect on the next launch (`EFFECTIVE_SERVER_URL` is resolved once at startup) — use the **Quit now** button in the Settings window, or quit and relaunch manually |

See also: [DUAL_TRACK.md](DUAL_TRACK.md), [UPDATES.md](UPDATES.md).

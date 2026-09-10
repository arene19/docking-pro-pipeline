# Live vendor desktop (`:8001`) — incident log and recovery

This is the **laptop / WSL vendor** path (Arene Docking Academic/Pro/Enterprise
shortcuts). Customer packs still use Docker on `:8000`.

## What broke (2026-09-04)

After UI/API updates, the Pro window could show either:

1. **“Cannot reach the local API at http://127.0.0.1:8001/health”**, or
2. An **old Ligands page** (no molecule drawings, no per-row Structure/Preview).

Both were the same class of leftover-port problem.

### Cause 1 — leftover `:8000`

Docker (often `pro-docking-pro-api-1` from `C:\Users\Admin\AreneDocking\Pro`)
or a WSL `wslrelay` kept `127.0.0.1:8000` alive. That SPA was an older bundle
(`index-BgQ_jNu2.js`) **without** ligand drawings. The current UI was on
`:8001` (`index-CUzYdH6N.js` at the time). WebView2 also restored `:8000`
from cache/history.

### Cause 2 — stale Windows `:8001` forward (the popup)

WSL is NAT + `localhostForwarding=true`. Cursor auto-forwards `:8001`. When the
WSL API died and was restarted:

- WSL `curl http://127.0.0.1:8001/health` returned **200**.
- Windows `http://127.0.0.1:8001/health` **timed out** because Cursor’s
  `NodeService` still **LISTENed** on `127.0.0.1:8001` (dead forward).
- Arene (a Windows `.exe`) therefore failed health and popped the error.

Fix that actually worked:

1. Stop leftover Docker on `:8000`.
2. If Windows `:8001` is a **dead `wslrelay`**, the repair script frees that
   listener only. It does **not** kill Cursor `NodeService` — that crash is
   the “shared background process terminated unexpectedly” popup, and Cursor
   re-grabs `:8001` within seconds.
3. Restart the WSL API on `:8001` (`--rebind`) so localhost forwarding
   re-registers a real `wslrelay`. If Cursor still occupies `:8001`, unforward
   **8000** and **8001** in Cursor’s Ports panel (or use a healthy `:8002`
   tunnel if that is forwarding to the live API).
4. Clear Arene WebView cache/history under
   `%LOCALAPPDATA%\com.dockingpro.desktop\EBWebView\Default`.
5. Stamp `%LOCALAPPDATA%\DockingProBuild\active-ui.txt` to
   `http://127.0.0.1:8001/app`.
6. Launch Pro with `DOCKING_PRO_DESKTOP_ATTACH_ONLY=1` and
   `DOCKING_PRO_DESKTOP_SERVER_URL=http://127.0.0.1:8001/app`.

## What now happens on every shortcut launch

`start-desktop-*-dev.vbs` (all three tiers):

1. If the newest UI is down in WSL **or `/app` is 404**, run `ensure-live-ui.sh` then
   `ensure-react-dev.sh` (a live `/health` JSON body is not “UI ready”).
2. Probe **Windows** `http://127.0.0.1:8001/health` with a short timeout.
3. On failure, run `scripts/ensure-windows-loopback.ps1`, which frees a stale
   `:8001` forward, stops leftover `:8000` Docker, rebinds the WSL API, and
   clears WebView history if `:8000` was involved.
4. Attach the `.exe` to the newest URL that actually serves the React `/app`
   shell, defaulting to `:8001` — never prefer leftover `:8000`.

`scripts/dev-up.sh` no longer starts Docker on a free `:8000` after killing
leftovers (that is how the old SPA came back). Set
`DOCKING_PRO_DEV_UP_DOCKER=1` only if you really want Docker on `:8000`.

## Manual recovery

From WSL repo root:

```bash
./scripts/ensure-live-ui.sh --rebind
```

From Windows PowerShell (WSL distro/path are read from
`%LOCALAPPDATA%\DockingProBuild\` if omitted):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\ensure-windows-loopback.ps1
```

Then double-click **Arene Docking (Pro)** (or Academic / Enterprise).

Confirm:

- `http://127.0.0.1:8001/health` is `{"status":"ok"}` **from Windows**.
- `http://127.0.0.1:8001/app/` returns HTML (not JSON `Not Found`).
- `http://127.0.0.1:8000/health` fails.
- Ligands → paste SMILES → Preview draws a molecule; table rows show Structure
  + Preview.

Do **not** kill Cursor’s `NodeService` from the shortcut (that is the
“shared background process” popup). Do **not** kill every `wslrelay`.
Do **not** launch Arene from Cursor’s file tree.

## What broke (2026-09-10)

The Windows **Arene Docking (Pro)** icon looked dead. Two leftovers stacked:

1. **Hybrid `.lnk`.** `link-desktop-to-wsl.ps1` retargeted a customer-pack
   shortcut to the AppData VBS but left silent host-switch arguments and
   minimized `WindowStyle`. Explorer ran `wscript.exe …vbs //B …\launch-silent.vbs`,
   so failures had no window and no `MsgBox`.
2. **Health-only “ready”.** `desktop_launch pick` treated `:8001/health` 200 as
   UI ready while `web/dist` was empty, so `/app` returned JSON 404. The VBS
   skipped `ensure-react-dev.sh` and the shell opened onto a missing SPA.

Fix:

- Shortcuts are always `wscript.exe //nologo "<vbs>"` with `WindowStyle=1`.
- `pick` / VBS `AppServesCurrent` require real `/app` HTML.
- `ensure-react-dev.sh` fail-closes if `vite build` leaves `web/dist` empty,
  then rebinds the API so FastAPI remounts `/app`.
- `sync-desktop.sh` re-runs the Windows linker so AppData copies cannot stay
  stale after a generate.

Click **Arene Docking (Pro)** on the Windows Desktop. Do not use
`Arene Docking.bat` (customer pack) or a generic `.exe` shortcut.

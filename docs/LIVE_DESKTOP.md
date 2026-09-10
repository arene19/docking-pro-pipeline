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
2. If Windows `:8001` is owned by Cursor `NodeService` (or a dead `wslrelay`),
   kill **that listener only** (not Cursor itself).
3. Restart the WSL API on `:8001` (`--rebind`) so localhost forwarding
   re-registers a real `wslrelay`.
4. Clear Arene WebView cache/history under
   `%LOCALAPPDATA%\com.dockingpro.desktop\EBWebView\Default`.
5. Stamp `%LOCALAPPDATA%\DockingProBuild\active-ui.txt` to
   `http://127.0.0.1:8001/app`.
6. Launch Pro with `DOCKING_PRO_DESKTOP_ATTACH_ONLY=1` and
   `DOCKING_PRO_DESKTOP_SERVER_URL=http://127.0.0.1:8001/app`.

## What now happens on every shortcut launch

`start-desktop-*-dev.vbs` (all three tiers):

1. If the newest UI is down in WSL, run `ensure-live-ui.sh` then
   `ensure-react-dev.sh`.
2. Probe **Windows** `http://127.0.0.1:8001/health` with a short timeout.
3. On failure, run `scripts/ensure-windows-loopback.ps1`, which frees a stale
   `:8001` forward, stops leftover `:8000` Docker, rebinds the WSL API, and
   clears WebView history if `:8000` was involved.
4. Attach the `.exe` to the newest healthy URL, defaulting to `:8001` — never
   prefer leftover `:8000`.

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
- `http://127.0.0.1:8000/health` fails.
- Ligands → paste SMILES → Preview draws a molecule; table rows show Structure
  + Preview.

Do **not** kill every `wslrelay` (that can drop `:8001` too). Do **not** kill
Cursor’s main process; only the stale `:8001` `NodeService` listener is safe
to drop, and the repair script does that when needed.

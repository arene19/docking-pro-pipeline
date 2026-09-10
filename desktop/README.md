# Arene Docking desktop folder

Run launchers from the **repo root** (`../`) or use the wrappers here.

The desktop shell (Tauri) loads the **newest live React** UI (usually
`http://127.0.0.1:8001/app`; leftover `http://127.0.0.1:8000/app` is never preferred).
See `docs/LIVE_DESKTOP.md`. License keys, Google/SSO, and tier features stay on the
API — unchanged.

## Tier shortcuts (v1.0.2)

| Tier | Desktop (WSL) | Browser |
|------|-----------------|---------|
| Academic | `./start-desktop-academic.sh` | `./start-academic.sh` |
| Pro | `./start-desktop-pro.sh` | `./start-pro.sh` |
| Enterprise | `./start-desktop-enterprise.sh` | `./start-enterprise.sh` |

From repo root:

```bash
cd ~/docking_pro_pipeline
./start-desktop-pro.sh          # desktop shell, Pro tier + React UI
docker compose down && ./start-pro.sh   # browser, Pro tier
```

Windows: double-click `start-desktop-pro.bat` on Desktop after running `scripts/link-desktop-to-wsl.ps1`.

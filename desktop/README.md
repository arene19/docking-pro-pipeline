# Arene Docking desktop folder

Run launchers from the **repo root** (`../`) or use the wrappers here.

The desktop shell (Tauri) loads the **React** UI at `http://127.0.0.1:8000/app`
when `DOCKING_PRO_UI=react` (default for tier launchers). License keys, Google/SSO,
and tier features stay on the Docker backend — unchanged.

## Bundled shell pages

`ui/` is the Tauri `frontendDist`: the static splash (`index.html`), Settings
window (`settings.html`) and quit prompt (`quit.html`) that get compiled into
the binary. There is no bundler and no generated `dist/` — the files in `ui/`
*are* the bundle, so `cargo build` and `npm run tauri build` work from a clean
clone with no staging step. Their colours and fonts come from `ui/tokens.css`,
which `scripts/apply-design.py` generates from `design/tokens.json`.

## Tier shortcuts (v1.0.4)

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

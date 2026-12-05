# React UI dual-run (ADR-002)

## Windows desktop (live code)

1. Keep **Docker Desktop** running.
2. Double-click **Arene Docking (Academic|Pro|Enterprise)** on your Windows Desktop.
3. Edit `web/src/**` or `src/**` in Cursor — React hot-reloads in the app window;
   Python API auto-reloads when `DOCKING_PRO_USE_PREBUILT=false`.

One-time setup (already done if you ran the agent):

```powershell
.\scripts\link-desktop-to-wsl.ps1
# After Rust/CSP changes:
.\build-desktop-windows.bat
```

Dev WebView URL: `http://127.0.0.1:8000/app` (static `web/dist`, refreshed by `vite build --watch`).

## React vs Streamlit (current)

| Area | React | Streamlit |
|------|-------|-----------|
| Log in / Log out (SSO desktop + API key) | ✓ | ✓ |
| Target / ligand Active + Run selection | ✓ | ✓ |
| Exhaustiveness, poses, GNINA, covalent, PLIP, tautomer, reprotonation, PAINS | ✓ Run tab | ✓ Sidebar |
| Live job log (survives tab switch) | ✓ | ✓ (subprocess keeps running) |
| Sticky sidebar (main scrolls independently) | ✓ | n/a |
| Pocket detect (fpocket / P2Rank), grid overrides, ensemble ZIP, redocking | ✓ Setup | ✓ |
| SDF/MOL2, screening presets, stereo/tautomer tools, cache clear / Start Fresh | ✓ Ligands | ✓ |
| Structure viewer / ADMET dash / PDF | ✓ Results / Export | ✓ |
| Batch CSV queue / resume + cloud (Slurm/AWS) | ✓ Run | ✓ |
| Enterprise Admin (SSO users, ELN, audit, retention) | ✓ Admin | ✓ |
| Multi-target one-click run | ✓ Run (multi-select) | ✓ all active |
| Pipeline log tail | ✓ Run live log | ✓ |
| Inline library edit + validation checklist | ✓ Setup/Ligands | ✓ |
| Ligand detail / rich PLIP + show-all hits | ✓ Results | ✓ |

### Suggested follow-up prompts

1. ~~**Prompt 2 — Setup / Ligands Pro**~~ — done.
2. ~~**Prompt 3 — Results / Export Pro**~~ — done.
3. ~~**Prompt 4 — Batch + Enterprise Admin**~~ — done.
4. ~~Optional polish + high-impact parity~~ — done.
5. ~~Final leftovers (multi-target, log tail, inline edit, checklist, ligand/PLIP detail, show-all)~~ — done.


## Env flags

```bash
DOCKING_PRO_UI=react
DOCKING_PRO_REACT_DEV=1
DOCKING_PRO_REACT_URL=http://127.0.0.1:5173   # live
# or after npm run build:
# DOCKING_PRO_REACT_URL=http://127.0.0.1:8000/app
```

`./start.sh` enables the API compose profile when `DOCKING_PRO_UI=react` (even on Academic).
Desktop resolves the WebView URL from `.env` (`desktop/.../server_config.rs`).

## Three Windows apps (same .exe, tier via .env)

| Shortcut | Features |
|----------|----------|
| Arene Docking (Academic) | Vina, fpocket; no license key |
| Arene Docking (Pro) | + GNINA, ADMET, API, license key |
| Arene Docking (Enterprise) | + SSO/RBAC, audit, ELN, team |

## Auth preserved

- **License keys** — server-side from `.env`
- **Pro API key** — loopback React gets `local_api_key` from `/ui/client-config`
- **Enterprise Google SSO** — Tauri OAuth + `/ui/desktop-exchange`

Rollback: `DOCKING_PRO_UI=streamlit` and restart.

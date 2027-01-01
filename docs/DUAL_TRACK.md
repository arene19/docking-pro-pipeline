# Arene Docking — Three Ways to Work

One Docker image powers three customer entry points. Pick the interface that matches your role.

| Persona | Interface | How to start | Tier |
|---------|-----------|--------------|------|
| Wet-lab researcher | **Desktop app** (Tauri WebView) | Windows: `open.bat`; Linux: `./start-desktop.sh` | Academic+ |
| ELN / LIMS integrator | **REST API** on port 8000 | `./start.sh` (or desktop app) + API key | All (React UI mode) |
| Comp chem / HPC | **CLI** via Docker | `scripts/docking-pro-run.sh` | All |

---

## Desktop track (recommended for bench scientists)

1. Install **Docker Desktop** once ([Windows](https://www.docker.com/products/docker-desktop/) / [Mac](https://www.docker.com/products/docker-desktop/)).
2. Load your vendor image: `docker load -i docking-pro-image.tar`
3. Use the shipped `.env` (already configured). Do **not** overwrite it with `.env.example`.
4. **Windows / Linux:** double-click `open.bat` (Windows) or run `./start-desktop.sh` (Linux/WSL).
   **Mac:** use `./start.sh` and open **http://127.0.0.1:8000/app** (no native `.dmg` yet).

The desktop app (Windows/Linux) starts Docker, waits for API health, and opens a native window at `http://127.0.0.1:8000/app` — no Chrome tab required. (Optional Streamlit rollback: `DOCKING_PRO_UI=streamlit` → `:8501`.)

**On quit:** choose **Stop services** — the app runs `docker compose -f docker-compose.customer.yml stop`, which stops the containers without deleting them — or **Leave running** for faster relaunch.

**Troubleshooting:** see [CUSTOMER_INSTALL.md](../CUSTOMER_INSTALL.md).

---

## REST API track (automation / ELN)

- Base URL: `http://localhost:8000`
- OpenAPI docs: `http://localhost:8000/docs` (when stack is running)
- Quick start: the **API quick start** page, included with the Pro and Enterprise packs

Requires `DOCKING_PRO_TIER=pro` (or Enterprise). Optional `X-API-Key` header when configured.

---

## CLI track (batch / HPC / scripting)

Run pipeline commands inside the container — no host Python:

```bash
./scripts/docking-pro-run.sh --config workspaces/my_station/config.yaml
```

See [CLI_QUICKSTART.md](CLI_QUICKSTART.md) for orchestrator, batch queue, and validation entry points.

---

## License and offline use

Set in `.env`:

```bash
DOCKING_PRO_LICENSE_KEY=your-vendor-key   # if provided
DOCKING_PRO_TIER=academic|pro|enterprise
# Legacy aliases: biotech and premium resolve to pro (same features and limits)
```

Downgrading from Pro/Enterprise to Academic requires removing `DOCKING_PRO_LICENSE_KEY` and restarting.  
If you need to keep the key in `.env` temporarily, set `DOCKING_PRO_FORCE_DOWNGRADE=1` to ignore the key and force tier resolution from `DOCKING_PRO_TIER`.

Air-gapped labs: load image tar once; all UI and API traffic stays on `localhost`. No CDN.

**Diagnostics:** use **Download diagnostics** in the React app sidebar (desktop or browser at `/app`) and email the file to support.

**Upgrades:** [UPDATES.md](UPDATES.md) — typically a new image tar only; desktop `.exe` rarely changes.

## What stays the same

| Change type | Customer receives |
|-------------|-------------------|
| Python UI, pipeline, API | New Docker image |
| Launcher (quit dialog, icons) | New desktop binary |
| Compose / docs | Updated zip files |

Scientific scope and score interpretation: [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md).

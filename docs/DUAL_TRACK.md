# Arene Docking — Three Ways to Work

One Docker image powers three customer entry points. Pick the interface that matches your role.

| Persona | Interface | How to start | Tier |
|---------|-----------|--------------|------|
| Wet-lab researcher | **Desktop app** (Tauri WebView) | Windows: `open.bat`; Linux: `./start-desktop.sh` | Academic+ |
| ELN / LIMS integrator | **REST API** on port 8000 | `./start.sh` (or desktop app) + API key | Pro+ |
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
- Quick start: [API_QUICKSTART.md](API_QUICKSTART.md)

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

---

## For maintainers: build-time vs runtime production distinction

There are two independent signals that decide whether an image enforces production licensing (`is_production_deploy()` in [license_manager.py](../src/docking_pro/licensing/license_manager.py)):

1. **Build-time image marker (authoritative for shipped images).** [scripts/publish-image.sh](../scripts/publish-image.sh) is the *only* place that builds with `--build-arg DOCKING_PRO_BUILD_MODE=customer`. The [Dockerfile](../Dockerfile) / [Dockerfile.gpu](../Dockerfile.gpu) bake that value into `/app/.docking_pro_build_mode` as an image layer. Once baked, this cannot be changed by editing files on the customer's disk (`docker-compose.customer.yml`, `.env`) — only by rebuilding the image.
2. **Runtime env vars (dev/CI only).** `DOCKING_PRO_DEPLOY=customer` and `DOCKING_PRO_USE_PREBUILT=true` are ordinary environment variables read at process start. They exist so local dev workflows and CI's tier test matrix can opt into production-style license enforcement *without* rebuilding an image, and they remain honored for that purpose.

`is_production_deploy()` returns `True` if **either** signal is present. This matters because `docker-compose.customer.yml` — which every customer has local read/write access to on disk — previously carried the *only* copy of `DOCKING_PRO_DEPLOY=customer`; a customer deleting that one line (or the whole file) could self-grant Pro/Enterprise tier via `DOCKING_PRO_TIER=enterprise` alone, with no license key (H-06). Any image built via `scripts/publish-image.sh` now enforces production licensing regardless of what the customer does to their compose file or `.env`, because the marker travels with the image, not the disk config.

**Do not** pass `DOCKING_PRO_BUILD_MODE=customer` anywhere except `scripts/publish-image.sh` — not in `docker-compose.yml`, not in CI, not in `switch-tier.sh`. Doing so would force production license enforcement onto dev/test builds and break the existing honor-system tier-switching workflow they rely on.

To verify a shipped image has the marker baked in:

```bash
docker run --rm <image> cat /app/.docking_pro_build_mode   # must print "customer"
```

---

## What stays the same

| Change type | Customer receives |
|-------------|-------------------|
| Python UI, pipeline, API | New Docker image |
| Launcher (quit dialog, icons) | New desktop binary |
| Compose / docs | Updated zip files |

Scientific scope and score interpretation: [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md).

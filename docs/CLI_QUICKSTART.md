# CLI Quick Start

Run Arene Docking pipeline commands **inside Docker** — no Python, RDKit, or Vina on the host.

---

## Wrapper scripts (recommended)

From the install root:

```bash
# Linux / macOS / WSL
./scripts/docking-pro-run.sh --config workspaces/my_station/config.yaml

# Windows
scripts\docking-pro-run.bat --config workspaces/my_station/config.yaml
```

These invoke:

```bash
docker compose -f "${COMPOSE_FILE}" run --rm docking-pro python -m docking_pro.pipeline.orchestrator "$@"
```

The wrapper resolves `COMPOSE_FILE` itself. **`-f` is not optional:** an installed
pack ships `docker-compose.customer.yml` and no `docker-compose.yml`, so a bare
`docker compose …` there answers `no configuration file provided: not found`. Use
`-f docker-compose.customer.yml` in a pack, `-f docker-compose.yml` (or no `-f`) in a
developer checkout — the table at the end of this page says which you have.

---

## Common commands

### Single pipeline run (YAML config)

```bash
./scripts/docking-pro-run.sh \
  --config workspaces/my_station/config.yaml \
  --plip
```

Config paths are relative to the container `/app` root (same layout as `workspaces/` on the host).

### Batch queue (checkpoint resume)

```bash
docker compose -f docker-compose.customer.yml run --rm docking-pro \
  python -m docking_pro.batch.queue_runner \
  --ligands-csv workspaces/my_station/batch.csv \
  --receptor-name TARGET
```

### Receptor validation

```bash
docker compose -f docker-compose.customer.yml run --rm docking-pro \
  python -m docking_pro.validation.receptor_validation \
  --config workspaces/my_station/config.yaml \
  --target TARGET_NAME
```

Replace `TARGET_NAME` with a receptor key from the station config (required).
---

## Prebuilt vs developer compose

| `.env` | Compose file used |
|--------|-------------------|
| `DOCKING_PRO_USE_PREBUILT=true` | `docker-compose.customer.yml` |
| default (dev) | `docker-compose.yml` |

Customer air-gap installs should set `DOCKING_PRO_USE_PREBUILT=true` after `docker load`.

---

## GPU runs

```bash
./start.sh --gpu          # start stack with GNINA CUDA image
./scripts/docking-pro-run.sh --config ...   # runs in CPU service container
```

For GPU docking inside a one-off container, use `docker compose -f docker-compose.gpu.yml run ...` per your vendor docs.

---

## Outputs

Results land under host volumes:

- `workspaces/{station}/results/`
- `runs/` — run manifests and checkpoints
- Logs: `workspaces/{station}/logs/docking_pro.log`

---

## When to use CLI vs UI vs API

| Use case | Interface |
|----------|-----------|
| Interactive exploration | Desktop app or browser UI |
| ELN / LIMS automation | REST API |
| HPC-style batch, cron, Slurm driver | CLI wrappers |

See [DUAL_TRACK.md](DUAL_TRACK.md).

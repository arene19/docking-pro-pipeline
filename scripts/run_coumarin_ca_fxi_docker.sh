#!/usr/bin/env bash
# High-accuracy Coumarin_CA_FXI campaign: native redock gate, then full GNINA screen.
set -euo pipefail
cd "$(dirname "$0")/.."

export DOCKING_PRO_IMAGE="${DOCKING_PRO_IMAGE:-docking-pro-gpu:1.0.3}"
export DOCKING_PRO_STATION=Coumarin_CA_FXI
export GNINA_GPU=0
export DOCKING_PRO_TIER="${DOCKING_PRO_TIER:-pro}"

exec docker compose -f docker-compose.yml run --rm --no-deps --no-TTY \
  -e DOCKING_PRO_STATION=Coumarin_CA_FXI \
  -e DOCKING_PRO_TIER=pro \
  -e GNINA_GPU=0 \
  -e DOCKING_PRO_ROOT=/app \
  -e PYTHONUNBUFFERED=1 \
  docking-pro-api \
  bash -lc "set -euo pipefail
    echo gnina=\$(command -v gnina)
    gnina --version
    python -m docking_pro.pipeline.orchestrator --config workspaces/Coumarin_CA_FXI/config.yaml --dry-run --no-flexible
    python scripts/campaign_coumarin_ca_fxi.py redock
    python scripts/campaign_coumarin_ca_fxi.py gate
    python -m docking_pro.pipeline.orchestrator --config workspaces/Coumarin_CA_FXI/config.yaml --plip --no-flexible
  "

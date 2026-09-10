#!/usr/bin/env bash
# Re-prep/redock/screen FXIIa only, with 6B77 IOD kept and CWV stripped from the pocket.
set -euo pipefail
cd "$(dirname "$0")/.."

export DOCKING_PRO_IMAGE="${DOCKING_PRO_IMAGE:-docking-pro-gpu:1.0.1}"
export DOCKING_PRO_STATION=Coumarin_CA_FXI
export GNINA_GPU=0
export DOCKING_PRO_TIER="${DOCKING_PRO_TIER:-pro}"

restore_targets() {
  PYTHONPATH=src DOCKING_PRO_ROOT="$(pwd)" DOCKING_PRO_STATION=Coumarin_CA_FXI \
    .venv/bin/python - <<'PY'
from docking_pro.paths import set_active_station
from docking_pro.pipeline.config_utils import load_master_config, save_master_config

set_active_station("Coumarin_CA_FXI")
cfg = load_master_config("Coumarin_CA_FXI")
for rec in (cfg.get("receptors") or {}).values():
    rec["active"] = True
save_master_config(cfg, "Coumarin_CA_FXI")
print("Restored all receptors active")
PY
}
trap restore_targets EXIT

docker compose -f docker-compose.yml run --rm --no-deps --no-TTY \
  -e DOCKING_PRO_STATION=Coumarin_CA_FXI \
  -e DOCKING_PRO_TIER=pro \
  -e GNINA_GPU=0 \
  -e DOCKING_PRO_ROOT=/app \
  -e PYTHONUNBUFFERED=1 \
  docking-pro-api \
  bash -lc "set -euo pipefail
    echo gnina=\$(command -v gnina)
    gnina --version
    python scripts/campaign_coumarin_ca_fxi.py setup
    python - <<'PY'
from docking_pro.paths import set_active_station
from docking_pro.pipeline.config_utils import load_master_config, save_master_config

set_active_station('Coumarin_CA_FXI')
cfg = load_master_config('Coumarin_CA_FXI')
for name, rec in (cfg.get('receptors') or {}).items():
    rec['active'] = name == 'FXIIa'
save_master_config(cfg, 'Coumarin_CA_FXI')
print('Active receptors:', [n for n, r in cfg['receptors'].items() if r.get('active')])
PY
    python -m docking_pro.pipeline.orchestrator --config workspaces/Coumarin_CA_FXI/config.yaml --dry-run --no-flexible
    python scripts/campaign_coumarin_ca_fxi.py redock
    python scripts/campaign_coumarin_ca_fxi.py gate
    python -m docking_pro.pipeline.orchestrator --config workspaces/Coumarin_CA_FXI/config.yaml --plip --no-flexible
  "

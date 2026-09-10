#!/usr/bin/env bash
# Launch Arene Docking desktop - enterprise tier (auto-generated; do not edit).
set -euo pipefail
cd "$(dirname "$0")"
./scripts/switch-tier.sh enterprise --no-restart
export DOCKING_PRO_DEV=1
export DOCKING_PRO_DESKTOP=1
exec ./start-desktop-dev.sh

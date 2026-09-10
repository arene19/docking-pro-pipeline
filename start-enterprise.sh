#!/usr/bin/env bash
# Launch Arene Docking in browser - enterprise tier (auto-generated).
set -euo pipefail
cd "$(dirname "$0")"
./scripts/switch-tier.sh enterprise
exec ./start.sh

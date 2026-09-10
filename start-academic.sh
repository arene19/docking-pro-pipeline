#!/usr/bin/env bash
# Launch Arene Docking in browser - academic tier (auto-generated).
set -euo pipefail
cd "$(dirname "$0")"
./scripts/switch-tier.sh academic
exec ./start.sh

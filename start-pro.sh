#!/usr/bin/env bash
# Launch Arene Docking in browser - pro tier (auto-generated).
set -euo pipefail
cd "$(dirname "$0")"
./scripts/switch-tier.sh pro
exec ./start.sh

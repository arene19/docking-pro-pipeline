#!/usr/bin/env bash
# Run Arene Docking pipeline CLI inside Docker (no host Python required).
set -euo pipefail
cd "$(dirname "$0")/.."

# shellcheck source=scripts/lib/compose-file.sh
source "$(dirname "$0")/lib/compose-file.sh"

COMPOSE_FILE="$(compose_file_resolve "$(pwd)" 0)"

exec docker compose -f "${COMPOSE_FILE}" run --rm docking-pro \
  python -m docking_pro.pipeline.orchestrator "$@"

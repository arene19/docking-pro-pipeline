#!/usr/bin/env bash
# Stop Arene Docking Docker services without launching the desktop app.
# Use after force-kill (Task Manager, kill -9) when the Tauri quit handler did not run.
set -euo pipefail
cd "$(dirname "$0")"

# shellcheck source=scripts/lib/compose-file.sh
source "$(dirname "$0")/scripts/lib/compose-file.sh"

COMPOSE_FILE="$(compose_file_resolve "$(pwd)" 0)"

COMPOSE_PROFILES=()
ui="$(printf '%s' "${DOCKING_PRO_UI:-}" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]')"
if [[ -z "${ui}" && -f .env ]]; then
  ui="$(grep -E '^DOCKING_PRO_UI=' .env 2>/dev/null | head -1 | cut -d= -f2- | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]' || true)"
fi
if [[ "${ui}" == "streamlit" ]]; then
  COMPOSE_PROFILES=(--profile streamlit)
fi

echo "[Arene Docking] Stopping services (${COMPOSE_FILE})..."
docker compose ${COMPOSE_PROFILES[@]+"${COMPOSE_PROFILES[@]}"} -f "${COMPOSE_FILE}" down
echo "[Arene Docking] Done."

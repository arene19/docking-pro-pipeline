#!/usr/bin/env bash
# Full restart — rebuilds containers so the React UI / API pick up code changes.
set -euo pipefail
cd "$(dirname "$0")"

docker_ok() { docker info &>/dev/null 2>&1; }

run_docker() {
  local cmd="docker"
  for arg in "$@"; do cmd+=" $(printf '%q' "$arg")"; done
  if docker_ok; then docker "$@";
  elif command -v sg &>/dev/null && sg docker -c "docker info" &>/dev/null 2>&1; then
    sg docker -c "$cmd"
  else
    echo "Docker not reachable. Try: ./run_local.sh"
    exit 1
  fi
}

echo "[Arene Docking] Stopping old container..."
run_docker compose down

echo "[Arene Docking] Starting fresh container with latest UI..."
export DOCKING_PRO_UID="${DOCKING_PRO_UID:-$(id -u)}"
export DOCKING_PRO_GID="${DOCKING_PRO_GID:-$(id -g)}"
export DOCKING_PRO_UI="${DOCKING_PRO_UI:-react}"
run_docker compose up -d --build --force-recreate

sleep 3
APP_URL="http://localhost:8000/app"
if [[ "${DOCKING_PRO_UI}" == "streamlit" ]]; then
  APP_URL="http://localhost:8501"
fi
echo ""
echo "============================================================"
echo "  Open in Chrome/Edge:  ${APP_URL}"
echo ""
echo "  IMPORTANT: Press Ctrl+Shift+R in the browser (hard refresh)"
echo ""
if [[ "${DOCKING_PRO_UI}" == "streamlit" ]]; then
  echo "  Streamlit rollback: you should see the Stations hero on the main page."
else
  echo "  React UI: Stations page at ${APP_URL}"
  echo "  API health: curl -sf http://localhost:8000/health"
fi
echo "============================================================"

if grep -qi microsoft /proc/version 2>/dev/null && command -v cmd.exe &>/dev/null; then
  cmd.exe /c start "${APP_URL}"
fi

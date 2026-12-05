#!/usr/bin/env bash
# Open Arene Docking in your default browser (WSL → Windows Chrome/Edge).
# Default UI is React on :8000/app. Streamlit rollback uses --profile streamlit (:8501).
set -euo pipefail
cd "$(dirname "$0")"

UI_MODE="${DOCKING_PRO_UI:-react}"
if [[ "${UI_MODE}" == "streamlit" ]]; then
  URL="http://localhost:8501"
  SERVICE="docking-pro"
else
  URL="http://localhost:8000/app"
  SERVICE="docking-pro-api"
fi

docker_ok() {
  docker info &>/dev/null 2>&1
}

run_docker() {
  local cmd="docker"
  for arg in "$@"; do
    cmd+=" $(printf '%q' "$arg")"
  done
  if docker_ok; then
    docker "$@"
  elif command -v sg &>/dev/null && sg docker -c "docker info" &>/dev/null 2>&1; then
    sg docker -c "$cmd"
  fi
}

# Restart the UI service so bind-mounted code / SPA is picked up.
if run_docker ps --filter "name=${SERVICE}" --format '{{.Names}}' 2>/dev/null | grep -q "${SERVICE}"; then
  echo "Restarting ${SERVICE} to load latest UI..."
  run_docker compose restart "${SERVICE}" 2>/dev/null || true
  sleep 2
fi

if grep -qi microsoft /proc/version 2>/dev/null && command -v cmd.exe &>/dev/null; then
  cmd.exe /c start "${URL}"
  echo "Opening ${URL} in your Windows browser..."
else
  echo "Open this URL in your browser:"
  echo "  ${URL}"
fi

echo ""
echo "Look for: Stations / Setup on the main page (React UI)."
if [[ "${UI_MODE}" == "streamlit" ]]; then
  echo "Streamlit rollback mode — sidebar shows Docking Stations."
fi

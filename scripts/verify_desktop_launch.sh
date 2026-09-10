#!/usr/bin/env bash
# Smoke test: compose up + API/React health poll (no GUI). For CI and vendor QA.
# Optional Streamlit rollback: DOCKING_PRO_UI=streamlit verifies :8501 instead.
set -euo pipefail
cd "$(dirname "$0")/.."

# shellcheck source=scripts/lib/compose-file.sh
source "$(dirname "$0")/lib/compose-file.sh"

RED='\033[0;31m'
GREEN='\033[0;32m'
NC='\033[0m'
info() { echo -e "${GREEN}[verify-desktop]${NC} $*"; }
error() { echo -e "${RED}[verify-desktop]${NC} $*" >&2; }

port_in_use() {
  local port="$1"
  if command -v ss &>/dev/null; then
    ss -tln 2>/dev/null | grep -qE ":${port}[[:space:]]"
    return $?
  fi
  if command -v netstat &>/dev/null; then
    netstat -tln 2>/dev/null | grep -qE ":${port}[[:space:]]"
    return $?
  fi
  if command -v python3 &>/dev/null; then
    python3 -c "import socket; s=socket.socket(); s.bind(('127.0.0.1', ${port})); s.close()" 2>/dev/null
    return $?
  fi
  return 1
}

if ! command -v docker &>/dev/null; then
  error "Docker is not installed or not on PATH."
  error "Install Docker Desktop: https://www.docker.com/products/docker-desktop/"
  exit 1
fi

if ! docker info &>/dev/null 2>&1; then
  error "Docker is installed but the daemon is not running."
  error "Open Docker Desktop and wait until it shows Running, then re-run this script."
  exit 1
fi

COMPOSE_FILE="$(compose_file_resolve "$(pwd)" 0)"
UI_MODE="${DOCKING_PRO_UI:-react}"
COMPOSE_PROFILES=()
PRIMARY_PORT=8000
HEALTH_URL="http://127.0.0.1:8000/health"
APP_CHECK_URL="http://127.0.0.1:8000/app"
SERVICE_NAME="docking-pro-api"

# Match start.sh so bind mounts are writable and React health is not 503.
export DOCKING_PRO_UID="${DOCKING_PRO_UID:-$(id -u)}"
export DOCKING_PRO_GID="${DOCKING_PRO_GID:-$(id -g)}"
export DOCKING_PRO_UI="${UI_MODE}"
mkdir -p results workspaces runs
if [[ -z "${DOCKING_PRO_API_KEY:-}" ]]; then
  DOCKING_PRO_API_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(16))' 2>/dev/null || openssl rand -hex 16)"
  export DOCKING_PRO_API_KEY
  info "Generated ephemeral DOCKING_PRO_API_KEY for React health smoke (not written to disk)."
fi

IMAGE="${DOCKING_PRO_IMAGE:-docking-pro:1.0.2}"
if [[ "${UI_MODE}" == "react" && ! -f web/dist/index.html ]]; then
  if docker image inspect "${IMAGE}" &>/dev/null; then
    mkdir -p web/dist
    info "Seeding web/dist from ${IMAGE} (host SPA missing; compose bind-mounts it)."
    docker run --rm --entrypoint tar "${IMAGE}" -C /app/web/dist -cf - . | tar -C web/dist -xf -
  else
    error "web/dist/index.html is missing and image ${IMAGE} is not built."
    error "Build first: docker compose build docking-pro-api"
    exit 1
  fi
fi

if [[ "${UI_MODE}" == "streamlit" ]]; then
  COMPOSE_PROFILES=(--profile streamlit)
  PRIMARY_PORT=8501
  HEALTH_URL="http://127.0.0.1:8501/_stcore/health"
  APP_CHECK_URL=""
  SERVICE_NAME="docking-pro"
fi

if port_in_use "${PRIMARY_PORT}"; then
  error "Port ${PRIMARY_PORT} is already in use."
  error "Run ./stop-desktop.sh or docker compose down before verify."
  exit 1
fi

cleanup() {
  docker compose ${COMPOSE_PROFILES[@]+"${COMPOSE_PROFILES[@]}"} -f "${COMPOSE_FILE}" down &>/dev/null || true
}
trap cleanup EXIT

info "Starting stack (${COMPOSE_FILE}, UI=${UI_MODE})..."
docker compose ${COMPOSE_PROFILES[@]+"${COMPOSE_PROFILES[@]}"} -f "${COMPOSE_FILE}" up -d

info "Polling ${HEALTH_URL} (up to 90s)..."
ready=0
for _ in $(seq 1 45); do
  if curl -sf "${HEALTH_URL}" >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 2
done

if [[ "${ready}" -ne 1 ]]; then
  error "Health check failed (${HEALTH_URL})."
  curl -sS "${HEALTH_URL}" || true
  if port_in_use "${PRIMARY_PORT}"; then
    error "Port ${PRIMARY_PORT} is in use but health did not become ready."
  fi
  docker compose ${COMPOSE_PROFILES[@]+"${COMPOSE_PROFILES[@]}"} -f "${COMPOSE_FILE}" logs "${SERVICE_NAME}" | tail -30
  exit 1
fi

if [[ -n "${APP_CHECK_URL}" ]]; then
  if ! curl -sf "${APP_CHECK_URL}" >/dev/null 2>&1 && ! curl -sf "${APP_CHECK_URL}/" >/dev/null 2>&1; then
    error "API is healthy but React UI is not reachable at ${APP_CHECK_URL}"
    docker compose -f "${COMPOSE_FILE}" logs docking-pro-api | tail -30
    exit 1
  fi
  info "API + React UI are healthy (${APP_CHECK_URL})."
else
  info "Streamlit rollback UI is healthy."
fi

info "Desktop launch smoke passed (compose + health only)."
info "Scope note (P9-011): this script does not exercise the Tauri binary, quit dialog,"
info "or the desktop 180s dev health timeout — those remain out of band for CI."

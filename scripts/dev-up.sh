#!/usr/bin/env bash
# Vendor live-reload on this machine. Default: local venv on :8001 (current UI).
# Docker on :8000 is leftover-prone and hides Ligands drawings — only start it
# when DOCKING_PRO_DEV_UP_DOCKER=1.
set -euo pipefail
cd "$(dirname "$0")/.."

URL_FILE="${LOCALAPPDATA:-/mnt/c/Users/Admin/AppData/Local}/DockingProBuild/dev-url.txt"
mkdir -p "$(dirname "$URL_FILE")" logs

export DOCKING_PRO_UID="${DOCKING_PRO_UID:-$(id -u)}"
export DOCKING_PRO_GID="${DOCKING_PRO_GID:-$(id -g)}"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

export DOCKING_PRO_USE_PREBUILT=false
export DOCKING_PRO_API_RELOAD=1
export DOCKING_PRO_DEPLOY="${DOCKING_PRO_DEPLOY:-}"
export PYTHONPATH="${PWD}/src"
export DOCKING_PRO_ROOT="${PWD}"

port_in_use() {
  ss -tln 2>/dev/null | grep -qE ":${1}[[:space:]]"
}

wait_health() {
  local url="$1"
  local n
  for n in $(seq 1 40); do
    if curl -sf --max-time 2 "${url}/health" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  return 1
}

write_url() {
  local app_url="$1"
  printf '%s\n' "${app_url}" >"${URL_FILE}"
  if [[ -x .venv/bin/python ]]; then
    PYTHONPATH="${PWD}/src" .venv/bin/python -m docking_pro.desktop_launch write "${app_url}" >/dev/null 2>&1 || true
  fi
  echo "[dev-up] Live UI: ${app_url}"
  echo "[dev-up] Python: save src/ (auto-reload). UI: save web/src, wait, then Ctrl+R."
  curl -sS --max-time 2 "${app_url}" | grep -oE 'index-[A-Za-z0-9_]+\.js' || true
}

link_pro_workspaces() {
  local src="${DOCKING_PRO_HOST_WORKSPACES:-}"
  if [[ -n "${src}" && -d "${src}" ]]; then
    if [[ ! -L workspaces || "$(readlink workspaces)" != "${src}" ]]; then
      if [[ -d workspaces && ! -L workspaces ]]; then
        echo "[dev-up] Using customer stations from ${src}"
      fi
      rm -rf workspaces
      ln -sfn "${src}" workspaces
    fi
  fi
}

stop_named_arene() {
  docker rm -f docking-pro-api docking-pro pro-docking-pro-api-1 \
    academic-docking-pro-api-1 enterprise-docking-pro-api-1 >/dev/null 2>&1 || true
  local port id
  for port in 8000 8501; do
    while IFS= read -r id; do
      [[ -z "${id}" ]] && continue
      docker rm -f "${id}" >/dev/null 2>&1 || true
    done < <(docker ps -aq --filter "publish=${port}" 2>/dev/null || true)
  done
}

start_local_api() {
  local port="${1:-8001}"
  if port_in_use "${port}" && wait_health "http://127.0.0.1:${port}"; then
    echo "[dev-up] Local API already healthy on :${port}"
    write_url "http://127.0.0.1:${port}/app"
    return 0
  fi
  if port_in_use "${port}"; then
    echo "[dev-up] ERROR: :${port} is already in use." >&2
    return 1
  fi
  if [[ ! -x .venv/bin/python ]]; then
    echo "[dev-up] ERROR: .venv is missing. Run ./run_local.sh once." >&2
    return 1
  fi
  if [[ -f .dev-api.pid ]] && kill -0 "$(cat .dev-api.pid)" 2>/dev/null; then
    echo "[dev-up] Local API already running (pid $(cat .dev-api.pid))"
  else
    export DOCKING_PRO_API_BIND=127.0.0.1
    export DOCKING_PRO_API_PORT="${port}"
    nohup .venv/bin/python -m docking_pro.api.server >logs/dev-api.log 2>&1 &
    echo $! >.dev-api.pid
    echo "[dev-up] Started local API pid $(cat .dev-api.pid) on :${port}"
  fi
  if wait_health "http://127.0.0.1:${port}"; then
    write_url "http://127.0.0.1:${port}/app"
    return 0
  fi
  echo "[dev-up] Local API failed. See logs/dev-api.log" >&2
  tail -40 logs/dev-api.log >&2 || true
  return 1
}

link_pro_workspaces
./scripts/ensure-react-dev.sh >/tmp/ensure-react-dev.log 2>&1 || true
stop_named_arene || true

# Live vendor desktop stays on :8001. Starting Docker on a free :8000 after
# killing leftovers is what hid Ligands drawings behind an old SPA.
if [[ "${DOCKING_PRO_DEV_UP_DOCKER:-}" == "1" ]] && ! port_in_use 8000; then
  echo "[dev-up] DOCKING_PRO_DEV_UP_DOCKER=1 and :8000 is free — starting Docker."
  if docker compose -f docker-compose.yml up -d \
    && wait_health "http://127.0.0.1:8000"; then
    write_url "http://127.0.0.1:8000/app"
    exit 0
  fi
  echo "[dev-up] Docker could not bind :8000. Falling back to local API on :8001."
  docker rm -f docking-pro-api >/dev/null 2>&1 || true
else
  echo "[dev-up] Using local API on :8001 (set DOCKING_PRO_DEV_UP_DOCKER=1 to start Docker on :8000)."
  docker rm -f docking-pro-api >/dev/null 2>&1 || true
fi

if port_in_use 8001 && wait_health "http://127.0.0.1:8001"; then
  write_url "http://127.0.0.1:8001/app"
  exit 0
fi

start_local_api 8001

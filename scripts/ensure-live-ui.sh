#!/usr/bin/env bash
# Keep the live vendor desktop on :8001 (current SPA). Never bring leftover :8000 back.
#
# Called by tier VBS launchers, ensure-react-dev.sh, and
# scripts/ensure-windows-loopback.ps1 after a Windows loopback repair.
#
#   ./scripts/ensure-live-ui.sh           # start :8001 if down; stamp active-ui
#   ./scripts/ensure-live-ui.sh --rebind  # restart :8001 so WSL localhostForwarding re-registers
set -euo pipefail
cd "$(dirname "$0")/.."

REBIND=0
for arg in "$@"; do
  case "$arg" in
    --rebind|-r) REBIND=1 ;;
  esac
done

mkdir -p logs
PID_FILE="${PWD}/.dev-api.pid"
LOG_FILE="${PWD}/logs/dev-api.log"

info() { echo "[ensure-live-ui] $*"; }

load_env() {
  if [[ ! -f .env ]]; then
    return 0
  fi
  set -a
  # Windows-saved .env files include CR and break `source` (`: command not found`).
  # shellcheck disable=SC1090
  source <(sed 's/\r$//' .env)
  set +a
}

port_in_use() {
  ss -tln 2>/dev/null | grep -qE ":${1}[[:space:]]"
}

http_up() {
  curl -sf --max-time 2 -o /dev/null "$1" 2>/dev/null
}

wait_health() {
  local n
  for n in $(seq 1 40); do
    if http_up "http://127.0.0.1:8001/health"; then
      return 0
    fi
    sleep 1
  done
  return 1
}

stamp_8001() {
  if [[ -x .venv/bin/python ]]; then
    PYTHONPATH="${PWD}/src" .venv/bin/python -m docking_pro.desktop_launch write \
      'http://127.0.0.1:8001/app' >/dev/null 2>&1 || true
  fi
}

stop_leftover_8000() {
  docker rm -f docking-pro-api docking-pro pro-docking-pro-api-1 \
    academic-docking-pro-api-1 enterprise-docking-pro-api-1 \
    zen_varahamihira >/dev/null 2>&1 || true
  local id
  while IFS= read -r id; do
    [[ -z "${id}" ]] && continue
    docker rm -f "${id}" >/dev/null 2>&1 || true
  done < <(docker ps -aq --filter "publish=8000" 2>/dev/null || true)
}

stop_local_api() {
  local pid child
  if [[ -f "${PID_FILE}" ]]; then
    pid="$(tr -d ' \n\r' <"${PID_FILE}" || true)"
    if [[ -n "${pid}" ]] && kill -0 "${pid}" 2>/dev/null; then
      for child in $(pgrep -P "${pid}" 2>/dev/null || true); do
        kill "${child}" 2>/dev/null || true
      done
      kill "${pid}" 2>/dev/null || true
      sleep 1
      if kill -0 "${pid}" 2>/dev/null; then
        kill -9 "${pid}" 2>/dev/null || true
      fi
    fi
    rm -f "${PID_FILE}"
  fi
  # Only kill a leftover listener on :8001 (not a generic python pattern —
  # that matches this script's own command line).
  if command -v fuser >/dev/null 2>&1 && port_in_use 8001; then
    fuser -k 8001/tcp >/dev/null 2>&1 || true
    sleep 1
  fi
}

start_local_api() {
  if [[ ! -x .venv/bin/python ]]; then
    info "ERROR: .venv is missing. Run ./run_local.sh once."
    return 1
  fi
  load_env
  export DOCKING_PRO_USE_PREBUILT=false
  export DOCKING_PRO_API_RELOAD="${DOCKING_PRO_API_RELOAD:-1}"
  export DOCKING_PRO_API_BIND=127.0.0.1
  export DOCKING_PRO_API_PORT=8001
  export PYTHONPATH="${PWD}/src"
  export DOCKING_PRO_ROOT="${PWD}"
  export DOCKING_PRO_UI="${DOCKING_PRO_UI:-react}"
  nohup .venv/bin/python -m docking_pro.api.server >"${LOG_FILE}" 2>&1 &
  echo $! >"${PID_FILE}"
  info "Started local API pid $(cat "${PID_FILE}") on :8001"
}

stop_leftover_8000 || true

if [[ "${REBIND}" -eq 1 ]]; then
  info "Rebinding :8001 so Windows localhost forwarding can attach"
  stop_local_api || true
fi

if http_up "http://127.0.0.1:8001/health"; then
  stamp_8001
  info "Live UI ready at http://127.0.0.1:8001/app"
  exit 0
fi

if port_in_use 8001 && [[ "${REBIND}" -eq 0 ]]; then
  info ":8001 is in use but /health is down — rebinding"
  stop_local_api || true
fi

start_local_api
if wait_health; then
  stamp_8001
  info "Live UI ready at http://127.0.0.1:8001/app"
  exit 0
fi
info "Local API failed. See ${LOG_FILE}"
tail -40 "${LOG_FILE}" >&2 || true
exit 1

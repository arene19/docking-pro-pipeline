#!/usr/bin/env bash
# Start the live API for the Windows desktop shortcuts.
# Called by start-desktop-*-dev.vbs. Does not launch Arene Docking.exe.
set -euo pipefail
cd "$(dirname "$0")/.."

REBIND=0
for arg in "$@"; do
  case "$arg" in
    --rebind) REBIND=1 ;;
    -h|--help)
      echo "Usage: ./scripts/ensure-live-ui.sh [--rebind]"
      exit 0
      ;;
    *)
      echo "[ensure-live-ui] Unknown argument: ${arg}" >&2
      exit 1
      ;;
  esac
done

URL_DIR="${LOCALAPPDATA:-/mnt/c/Users/Admin/AppData/Local}/DockingProBuild"
mkdir -p "${URL_DIR}" logs

export DOCKING_PRO_UID="${DOCKING_PRO_UID:-$(id -u)}"
export DOCKING_PRO_GID="${DOCKING_PRO_GID:-$(id -g)}"

if [[ -f .env ]]; then
  set -a
  # .env is the Windows checkout (CRLF). Strip CR in a temp copy; do not rewrite .env.
  # shellcheck disable=SC1091
  source <(sed 's/\r$//' .env)
  set +a
fi

export DOCKING_PRO_USE_PREBUILT=false
export DOCKING_PRO_API_RELOAD=1
export DOCKING_PRO_DEPLOY="${DOCKING_PRO_DEPLOY:-}"
export PYTHONPATH="${PWD}/src"
export DOCKING_PRO_ROOT="${PWD}"

# Keep this start on the repo tree. .env also names customer folders; those stay untouched.
export DOCKING_PRO_HOST_WORKSPACES="${PWD}/workspaces"
export DOCKING_PRO_HOST_RUNS="${PWD}/runs"
export DOCKING_PRO_HOST_RESULTS="${PWD}/results"

port_in_use() {
  ss -tln 2>/dev/null | grep -qE ":${1}[[:space:]]"
}

health_ok() {
  curl -sf --max-time 2 "http://127.0.0.1:${1}/health" >/dev/null 2>&1
}

write_url() {
  local app_url="$1"
  printf '%s\n' "${app_url}" >"${URL_DIR}/dev-url.txt"
  printf '%s\n' "${app_url}" >"${URL_DIR}/active-ui.txt"
  echo "[ensure-live-ui] Live UI: ${app_url}"
}

publish_healthy() {
  if health_ok 8001; then
    write_url "http://127.0.0.1:8001/app"
    return 0
  fi
  if health_ok 8000; then
    write_url "http://127.0.0.1:8000/app"
    return 0
  fi
  if health_ok 8002; then
    write_url "http://127.0.0.1:8002/app"
    return 0
  fi
  return 1
}

if [[ "${REBIND}" -eq 0 ]] && publish_healthy; then
  exit 0
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "[ensure-live-ui] Docker is not installed." >&2
  exit 1
fi

if port_in_use 8000 && ! health_ok 8000; then
  echo "[ensure-live-ui] :8000 is in use and is not this API." >&2
  exit 1
fi

echo "[ensure-live-ui] Starting API from ${PWD} without rebuilding the image."
if ! docker compose -f docker-compose.yml up -d --no-build; then
  echo "[ensure-live-ui] docker compose up failed." >&2
  exit 1
fi

for _ in $(seq 1 40); do
  if publish_healthy; then
    exit 0
  fi
  sleep 1
done

echo "[ensure-live-ui] API did not answer on :8001, :8000, or :8002." >&2
docker compose -f docker-compose.yml logs --tail 40 >&2 || true
exit 1

#!/usr/bin/env bash
# Start the live API for the Windows desktop shortcuts.
# Called by start-desktop-*-dev.vbs. Does not launch Arene Docking.exe.
#
# Only a server that proves it is THIS install counts as "up": /health must
# report app=arene-docking and the id in config/install-id. A foreign or stale
# server on a probed port is reported, never attached to and never killed.
# A missing / exited / crash-looping docking-pro-api container is diagnosed
# (logs/ensure-live-ui.log) and brought back with `docker compose up -d`.
set -euo pipefail
cd "$(dirname "$0")/.."

REBIND=0
for arg in "$@"; do
  case "$arg" in
    --rebind) REBIND=1 ;;
    -h|--help)
      echo "Usage: ./scripts/ensure-live-ui.sh [--rebind]"
      echo "  --rebind  ignore an already-published URL; (re)start the container and re-stamp active-ui.txt"
      exit 0
      ;;
    *)
      echo "[ensure-live-ui] Unknown argument: ${arg}" >&2
      exit 1
      ;;
  esac
done

URL_DIR="${LOCALAPPDATA:-/mnt/c/Users/Admin/AppData/Local}/DockingProBuild"
mkdir -p "${URL_DIR}" logs config
EVENT_LOG="logs/ensure-live-ui.log"
CONTAINER="docking-pro-api"

log_event() {
  printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >>"${EVENT_LOG}" 2>/dev/null || true
}

# ── Install identity ─────────────────────────────────────────────────────────
INSTALL_ID_FILE="config/install-id"
if [[ ! -s "${INSTALL_ID_FILE}" ]]; then
  if [[ -r /proc/sys/kernel/random/uuid ]]; then
    cat /proc/sys/kernel/random/uuid >"${INSTALL_ID_FILE}"
  else
    python3 -c 'import uuid; print(uuid.uuid4())' >"${INSTALL_ID_FILE}"
  fi
  log_event "created ${INSTALL_ID_FILE}"
fi
INSTALL_ID="$(tr -d ' \r\n' <"${INSTALL_ID_FILE}")"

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

health_body() {
  curl -s --max-time 2 "http://127.0.0.1:${1}/health" 2>/dev/null || true
}

# True only for THIS install's API (not merely "something answers").
health_ok() {
  local body
  body="$(health_body "$1")"
  [[ "${body}" == *'"app":"arene-docking"'* && "${body}" == *"\"install_id\":\"${INSTALL_ID}\""* ]]
}

describe_port() {
  local body
  body="$(health_body "$1")"
  if [[ -z "${body}" ]]; then
    echo "something is listening but does not answer /health (not Arene Docking?)"
  elif [[ "${body}" == *'"app":"arene-docking"'* ]]; then
    echo "an Arene Docking API from a different install/folder (install id differs)"
  elif [[ "${body}" == *'"status":"ok"'* ]]; then
    echo "an older Arene Docking API that does not report an install id (stale server?)"
  else
    echo "a program that is not Arene Docking"
  fi
}

write_url() {
  local app_url="$1"
  printf '%s\n' "${app_url}" >"${URL_DIR}/dev-url.txt"
  printf '%s\n' "${app_url}" >"${URL_DIR}/active-ui.txt"
  echo "[ensure-live-ui] Live UI: ${app_url}"
}

publish_healthy() {
  local port
  for port in 8001 8000 8002; do
    if health_ok "${port}"; then
      write_url "http://127.0.0.1:${port}/app"
      return 0
    fi
  done
  return 1
}

container_field() {
  docker inspect -f "$1" "${CONTAINER}" 2>/dev/null || true
}

if [[ "${REBIND}" -eq 0 ]] && publish_healthy; then
  exit 0
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "[ensure-live-ui] Docker is not installed." >&2
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "[ensure-live-ui] Docker is not running (start Docker Desktop, then retry)." >&2
  log_event "docker daemon unreachable"
  exit 1
fi

# ── Diagnose the container before (re)starting it ────────────────────────────
state="$(container_field '{{.State.Status}}')"
if [[ -z "${state}" ]]; then
  echo "[ensure-live-ui] Container ${CONTAINER} does not exist; it will be recreated."
  echo "[ensure-live-ui]   (It is removed by 'docker compose down', by the desktop app's old"
  echo "[ensure-live-ui]    'Stop services & quit', by scripts/dev-up.sh fallbacks, or by a Docker reset.)"
  log_event "container missing -> recreate"
else
  owner="$(container_field '{{index .Config.Labels "com.docker.compose.project.working_dir"}}')"
  if [[ -n "${owner}" && "${owner}" != "${PWD}" ]]; then
    echo "[ensure-live-ui] Container ${CONTAINER} belongs to another folder:" >&2
    echo "  ${owner}" >&2
    echo "  This install is ${PWD}. Not touching it." >&2
    echo "  If that folder is obsolete, remove it yourself:  docker rm -f ${CONTAINER}" >&2
    log_event "container owned by ${owner}; refused"
    exit 1
  fi
  case "${state}" in
    running) ;;
    restarting)
      echo "[ensure-live-ui] ${CONTAINER} is crash-looping (restart count $(container_field '{{.RestartCount}}')). Last log lines:" >&2
      docker logs --tail 30 "${CONTAINER}" >&2 || true
      log_event "container restarting (crash loop)"
      ;;
    *)
      echo "[ensure-live-ui] ${CONTAINER} was ${state}" \
        "(exit $(container_field '{{.State.ExitCode}}'), OOMKilled=$(container_field '{{.State.OOMKilled}}')," \
        "finished $(container_field '{{.State.FinishedAt}}')); starting it."
      log_event "container ${state} exit=$(container_field '{{.State.ExitCode}}') oom=$(container_field '{{.State.OOMKilled}}') -> start"
      ;;
  esac
fi

# A server on :8000 that is not this install would make compose fail on the
# port; say exactly what it is instead.
if port_in_use 8000 && ! health_ok 8000 && [[ "${state}" != "running" && "${state}" != "restarting" ]]; then
  echo "[ensure-live-ui] :8000 is in use by $(describe_port 8000)." >&2
  echo "  It is not this install, so the shortcut will not attach to it." >&2
  echo "  Stop it (for example a leftover test server), then retry." >&2
  log_event ":8000 held by foreign server: $(describe_port 8000)"
  exit 1
fi

echo "[ensure-live-ui] Starting API from ${PWD} without rebuilding the image."
if ! docker compose -f docker-compose.yml up -d --no-build; then
  echo "[ensure-live-ui] docker compose up failed." >&2
  log_event "compose up failed"
  exit 1
fi

for _ in $(seq 1 60); do
  if publish_healthy; then
    log_event "healthy (install ${INSTALL_ID})"
    exit 0
  fi
  sleep 1
done

echo "[ensure-live-ui] This install's API did not answer on :8001, :8000 or :8002." >&2
for port in 8001 8000 8002; do
  if port_in_use "${port}"; then
    echo "  :${port} -> $(describe_port "${port}")" >&2
  fi
done
echo "  ${CONTAINER}: state=$(container_field '{{.State.Status}}') health=$(container_field '{{if .State.Health}}{{.State.Health.Status}}{{end}}')" >&2
docker compose -f docker-compose.yml logs --tail 40 >&2 || true
log_event "not healthy after start"
exit 1

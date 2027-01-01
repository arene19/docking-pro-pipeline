#!/usr/bin/env bash
# Arene Docking — one-command launcher (Linux / macOS / WSL)
set -euo pipefail
cd "$(dirname "$0")"

# shellcheck source=scripts/lib/compose-file.sh
source "$(dirname "$0")/scripts/lib/compose-file.sh"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

info()  { echo -e "${GREEN}[Arene Docking]${NC} $*"; }
warn()  { echo -e "${YELLOW}[Arene Docking]${NC} $*"; }
error() { echo -e "${RED}[Arene Docking]${NC} $*" >&2; }

docker_ok() {
  docker info &>/dev/null 2>&1
}

# WSL: user is in the docker group but the current shell often is not.
# Retry the whole script under `sg docker` when that fixes socket access.
if [[ -z "${DOCKING_PRO_DOCKER_REEXEC:-}" ]] && command -v docker &>/dev/null; then
  if ! docker_ok; then
    if command -v sg &>/dev/null && sg docker -c "docker info" &>/dev/null 2>&1; then
      info "Applying WSL Docker permission fix..."
      export DOCKING_PRO_DOCKER_REEXEC=1
      exec sg docker -c "cd $(printf '%q' "$PWD") && DOCKING_PRO_DOCKER_REEXEC=1 $(printf '%q' "$0") $(printf '%q ' "$@")"
    fi
  fi
fi

if ! command -v docker &>/dev/null; then
  error "Docker is not installed."
  echo ""
  echo "  Install Docker Desktop, then run ./start.sh again."
  if [[ -f ./run_local.sh ]]; then
    echo "  Or run without Docker:  ./run_local.sh"
  fi
  echo ""
  exit 1
fi

if ! docker_ok; then
  error "Docker is installed but the daemon is not reachable."
  echo ""
  docker_err="$(docker info 2>&1 | tail -1 || true)"
  if [[ -n "${docker_err}" ]]; then
    echo "  Detail: ${docker_err}"
  fi
  echo ""
  echo "  Try these in order:"
  echo "    1. Open Docker Desktop on Windows → wait for Engine running"
  echo "    2. sg docker -c './start.sh'"
  echo "    3. newgrp docker    # then ./start.sh again in same terminal"
  if [[ -f ./run_local.sh ]]; then
    echo "    4. ./run_local.sh   # no Docker required"
  fi
  echo ""
  exit 1
fi

if [[ ! -f ".env" ]]; then
  warn ".env not found — creating template with DOCKING_PRO_TIER=academic"
  _APP_VERSION="$(tr -d ' \n\r' < VERSION 2>/dev/null || echo "1.0.4")"
  cat > .env <<EOF
DOCKING_PRO_TIER=academic
DOCKING_PRO_IMAGE=docking-pro:${_APP_VERSION}
DOCKING_PRO_USE_PREBUILT=false
EOF
fi

# .env holds the API key and license key: keep it owner-only on Linux.
# Best effort: drvfs (/mnt/c) and some mounts can't store modes, so never fatal.
chmod 600 .env 2>/dev/null || true

# Customer installs: point DOCKING_PRO_IMAGE in .env at this pack's VERSION
# before it is read (older docking-pro tags only; pins, custom images and newer
# tags are left alone, and a backup is kept). This heals manual upgrades where
# the new files were copied in but .env still names the old image. Dev
# checkouts (docker-compose.yml) keep their .env as is.
case "$(compose_file_resolve "$(pwd)" 0 2>/dev/null || true)" in
  docker-compose.customer.yml|docker-compose.customer.gpu.yml)
    if [[ -f scripts/set-env-image.sh ]]; then
      sh scripts/set-env-image.sh "$(pwd)" \
        || warn "Could not check DOCKING_PRO_IMAGE in .env (see above); using .env as is."
    fi
    ;;
esac

# Preserve shell/prefix overrides (e.g. DOCKING_PRO_UI=streamlit ./start.sh).
# `source .env` would otherwise overwrite them with the file value.
_UI_OVERRIDE="${DOCKING_PRO_UI-}"
_TIER_OVERRIDE="${DOCKING_PRO_TIER-}"
_IMAGE_OVERRIDE="${DOCKING_PRO_IMAGE-}"

# 16#8: .env is data, not shell. Sourcing it ran every value as code under
# `set -euo pipefail`: a secret containing `$` aborted the launcher with
# "unbound variable", a value with a space ran its tail as a command, and
# `set -a` exported the *expanded* value, which then silently overrode compose's
# own literal parsing of the very same file. Read only the handful of keys this
# launcher itself needs, literally, and let compose read .env for the rest.
read_env_key() {
  [[ -f .env ]] || return 1
  LC_ALL=C awk -v key="$1" '
    {
      line = $0
      sub(/\r$/, "", line)
      sub(/^[ \t]*/, "", line)
      if (line ~ /^#/) next
      sub(/^export[ \t]+/, "", line)
      eq = index(line, "=")
      if (eq == 0) next
      k = substr(line, 1, eq - 1)
      gsub(/[ \t]+$/, "", k)
      if (k != key) next
      v = substr(line, eq + 1)
      # Inline comment, as `source` and compose read it: a `#` after whitespace,
      # outside quotes. A `#` glued to the value (URL fragment, token) stays.
      if (v ~ /^[ \t]+#/) v = ""
      sub(/^[ \t]+/, "", v)
      if (match(v, /^"[^"]*"/) || match(v, /^\047[^\047]*\047/)) {
        if (substr(v, RLENGTH + 1) ~ /^[ \t]*(#.*)?$/) v = substr(v, 1, RLENGTH)
      } else sub(/[ \t]+#.*$/, "", v)
      if (v ~ /^".*"$/ || v ~ /^\047.*\047$/) v = substr(v, 2, length(v) - 2)
      else sub(/[ \t]+$/, "", v)
      last = v
      found = 1
    }
    END { if (found) { print last; exit 0 } exit 1 }
  ' .env
}

# Only these reach the launcher'"'"'s own logic; compose reads .env itself for
# everything else. .env wins over the ambient environment here, which is what
# `source .env` did; the three documented overrides are restored just below.
for _key in DOCKING_PRO_UI DOCKING_PRO_TIER DOCKING_PRO_IMAGE DOCKING_PRO_IMAGE_PIN \
            DOCKING_PRO_API_KEY DOCKING_PRO_API_REQUIRE_KEY DOCKING_PRO_DESKTOP \
            DOCKING_PRO_USE_PREBUILT COMPOSE_PROFILES; do
  if _val="$(read_env_key "${_key}")"; then
    export "${_key}=${_val}"
  fi
done
unset _key _val

if [[ -n "${_UI_OVERRIDE}" ]]; then
  export DOCKING_PRO_UI="${_UI_OVERRIDE}"
fi
if [[ -n "${_TIER_OVERRIDE}" ]]; then
  export DOCKING_PRO_TIER="${_TIER_OVERRIDE}"
fi
if [[ -n "${_IMAGE_OVERRIDE}" ]]; then
  export DOCKING_PRO_IMAGE="${_IMAGE_OVERRIDE}"
fi
unset _UI_OVERRIDE _TIER_OVERRIDE _IMAGE_OVERRIDE

APP_VERSION="$(tr -d ' \n\r' < VERSION 2>/dev/null || echo "1.0.4")"
DEFAULT_CPU_IMAGE="docking-pro:${APP_VERSION}"
DEFAULT_GPU_IMAGE="docking-pro-gpu:${APP_VERSION}"

# Three product tiers (academic/pro/enterprise); biotech and premium are pro aliases.
case "${DOCKING_PRO_TIER:-academic}" in
  academic|pro|biotech|premium|enterprise) ;;
  *)
    warn "Unknown DOCKING_PRO_TIER='${DOCKING_PRO_TIER}' — defaulting to academic behavior in the app."
    ;;
esac

if [[ "${DOCKING_PRO_USE_PREBUILT:-false}" == "true" ]] && [[ "${DOCKING_PRO_TIER:-academic}" =~ ^(pro|enterprise|biotech|premium)$ ]]; then
  if [[ -z "${DOCKING_PRO_API_KEY:-}" ]]; then
    warn "Pro/Enterprise tier without DOCKING_PRO_API_KEY — REST API port 8000 may be open without authentication."
  fi
fi

DETACH=(-d)
BUILD_FLAG=()
DESKTOP_MODE=0
COMPOSE_GPU=0
for arg in "$@"; do
  case "$arg" in
    --build)
      BUILD_FLAG=(--build)
      ;;
    --foreground|-f)
      DETACH=()
      ;;
    --gpu)
      COMPOSE_GPU=1
      export DOCKING_PRO_GPU=1
      # 16#5: the documented rollback (scripts/update-customer.sh) restores the
      # previous .env and adds DOCKING_PRO_IMAGE_PIN=1. This branch used to force
      # docking-pro-gpu:${APP_VERSION} regardless, so a GPU customer who rolled
      # back was put straight back onto the version that failed. Honour the pin,
      # and otherwise map a CPU tag to the GPU tag of the SAME version rather
      # than jumping to APP_VERSION.
      if [[ "${DOCKING_PRO_IMAGE_PIN:-}" == "1" && -n "${DOCKING_PRO_IMAGE:-}" ]]; then
        info "DOCKING_PRO_IMAGE_PIN=1 — keeping pinned image ${DOCKING_PRO_IMAGE}."
      elif [[ "${DOCKING_PRO_IMAGE:-}" != docking-pro-gpu:* ]]; then
        if [[ "${DOCKING_PRO_IMAGE:-}" == docking-pro:* ]]; then
          export DOCKING_PRO_IMAGE="docking-pro-gpu:${DOCKING_PRO_IMAGE#docking-pro:}"
        else
          export DOCKING_PRO_IMAGE="${DEFAULT_GPU_IMAGE}"
        fi
      fi
      ;;
    --desktop)
      DESKTOP_MODE=1
      export DOCKING_PRO_DESKTOP=1
      ;;
  esac
done

COMPOSE_FILE="$(compose_file_resolve "$(pwd)" "${COMPOSE_GPU}")"
if [[ "${COMPOSE_FILE}" == "docker-compose.customer.yml" || "${COMPOSE_FILE}" == "docker-compose.customer.gpu.yml" ]]; then
  info "Using pre-built image (no compile step)."
fi

IMAGE="${DOCKING_PRO_IMAGE:-${DEFAULT_CPU_IMAGE}}"
if [[ ${#BUILD_FLAG[@]} -eq 0 ]]; then
  if ! docker image inspect "${IMAGE}" &>/dev/null 2>&1; then
    if [[ "${COMPOSE_FILE}" == "docker-compose.customer.yml" || "${COMPOSE_FILE}" == "docker-compose.customer.gpu.yml" ]]; then
      error "Image ${IMAGE} not found locally."
      echo ""
      echo "  Customer installs use a pre-built image. Load it once:"
      if [[ "${COMPOSE_FILE}" == "docker-compose.customer.gpu.yml" ]]; then
        echo "    docker load -i docking-pro-gpu-image.tar"
      else
        echo "    docker load -i docking-pro-image.tar"
      fi
      echo ""
      echo "  Then run ./start.sh again."
      exit 1
    fi
    warn "Image ${IMAGE} not found — building once (use ./start.sh --build to rebuild later)."
    BUILD_FLAG=(--build)
  fi
fi

export DOCKING_PRO_UID="${DOCKING_PRO_UID:-$(id -u)}"
export DOCKING_PRO_GID="${DOCKING_PRO_GID:-$(id -g)}"
export DOCKING_PRO_UI="${DOCKING_PRO_UI:-react}"

if [[ "${DOCKING_PRO_TIER:-academic}" =~ ^(pro|enterprise|biotech|premium)$ ]]; then
  export DOCKING_PRO_API_REQUIRE_KEY="${DOCKING_PRO_API_REQUIRE_KEY:-1}"
fi
# Mirrors auth._api_key_required(): paid tiers, the React UI (default), or
# DOCKING_PRO_API_REQUIRE_KEY. Without the key the API answers 503 on every path
# (unless Enterprise SSO/RBAC supplies per-user keys).
_key_required=0
case "${DOCKING_PRO_TIER:-academic}" in pro|enterprise|biotech|premium) _key_required=1 ;; esac
[[ "${DOCKING_PRO_UI}" == "react" ]] && _key_required=1
case "${DOCKING_PRO_API_REQUIRE_KEY:-}" in 1|true|yes|TRUE|YES|True) _key_required=1 ;; esac
if [[ "${_key_required}" -eq 1 && -z "${DOCKING_PRO_API_KEY:-}" ]]; then
  warn "DOCKING_PRO_API_KEY is not set in .env — the REST API will answer 503 on every path (including /health and /app) unless Enterprise SSO is configured."
fi
unset _key_required

mkdir -p results workspaces runs data config

# Compose bind-mounts ./config and ./data over the image. Seed demo assets when
# the host dirs are empty (cold install / fresh unzip) so Load demo works.
seed_from_image() {
  local image="${DOCKING_PRO_IMAGE:-${DEFAULT_CPU_IMAGE}}"
  if ! docker image inspect "${image}" &>/dev/null; then
    return 0
  fi
  if [[ ! -f config/default.yaml ]]; then
    if docker run --rm --entrypoint cat "${image}" /app/config/default.yaml >config/default.yaml 2>/dev/null; then
      info "Seeded config/default.yaml from ${image}"
    else
      rm -f config/default.yaml
    fi
  fi
  # No sample_report_pack is seeded any more. It was deleted on purpose in
  # 9a1f451 ("Ship real aspirin in the demo") because it printed molecular
  # weights that did not match the SMILES beside them, and it is absent from
  # the tree, the image and every pack built since. Looking for it started one
  # container per launch that could only find nothing.
  # demo_loader.load_demo_project already handles its absence: the demo station
  # is configuration only, and the Results tab opens empty.
  mkdir -p data/examples
}
seed_from_image

API_URL="http://localhost:8000"
STREAMLIT_URL="http://localhost:8501"
STREAMLIT_HEALTH="${STREAMLIT_URL}/_stcore/health"
if [[ "${DOCKING_PRO_UI}" == "react" ]]; then
  APP_URL="${API_URL}/app"
else
  APP_URL="${STREAMLIT_URL}"
fi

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
  return 1
}

# Customer packs and leftover compose projects often hold :8000 after a crash.
# Take those Arene containers back so this stack can bind (same idea as the
# desktop launcher). Unrelated host processes are left alone.
# Only this install's own containers are reclaimed. `docker compose ps -aq`
# answers for the project rooted here; anything else holding the port is
# reported and left alone. The earlier version removed every container
# publishing 8000/8501 and then force-removed five fixed names unconditionally,
# so a second install -- or a docking-pro-api this script never created -- was
# deleted by a launcher that does not own it.
reclaim_arene_ports() {
  local port id name own
  own="$(docker compose -f "${COMPOSE_FILE}" ps -aq 2>/dev/null || true)"
  for port in 8000 8501; do
    while IFS= read -r id; do
      [[ -z "${id}" ]] && continue
      # `docker ps -aq` prints short ids and `compose ps -aq` full ones, so the
      # short id is matched as a prefix.
      if [[ -n "${own}" ]] && grep -q "^${id}" <<<"${own}"; then
        info "Stopping this install's leftover container on :${port} (${id:0:12})"
        docker rm -f "${id}" >/dev/null 2>&1 || true
      else
        name="$(docker inspect --format '{{.Name}}' "${id}" 2>/dev/null | sed 's|^/||')"
        warn "Port ${port} is held by ${name:-${id:0:12}}, which this install does not own - leaving it alone."
      fi
    done < <(docker ps -aq --filter "publish=${port}" 2>/dev/null || true)
  done
}

preflight_ports() {
  local blocked=0
  reclaim_arene_ports
  if port_in_use 8000; then
    warn "Port 8000 is in use by something other than this install (another program, or another Arene install)."
    echo "  Quit that program or install (this script will not stop it), then run ./start.sh again."
    blocked=1
  fi
  if [[ "${DOCKING_PRO_UI}" == "streamlit" ]] && port_in_use 8501; then
    warn "Port 8501 is already in use (Streamlit rollback UI)."
    echo "  Another Arene Docking stack or Streamlit may be running."
    echo "  Fix: docker compose --profile streamlit -f ${COMPOSE_FILE:-docker-compose.yml} down"
    blocked=1
  fi
  if [[ "${blocked}" -eq 1 ]]; then
    error "Port conflict — resolve before starting."
    exit 1
  fi
}

open_app_in_browser() {
  if grep -qi microsoft /proc/version 2>/dev/null && command -v cmd.exe &>/dev/null; then
    cmd.exe /c start "${APP_URL}" >/dev/null 2>&1 || true
  elif command -v xdg-open &>/dev/null; then
    xdg-open "${APP_URL}" >/dev/null 2>&1 || true
  elif command -v open &>/dev/null; then
    open "${APP_URL}" >/dev/null 2>&1 || true
  fi
}

# GET URL → sets PROBE_CODE (000 when unreachable) and PROBE_DETAIL (JSON "detail").
probe_url() {
  local body
  body="$(curl -s --max-time 3 -w $'\n%{http_code}' "$1" 2>/dev/null)" || true
  PROBE_CODE="${body##*$'\n'}"
  [[ "${PROBE_CODE}" =~ ^[0-9]{3}$ ]] || PROBE_CODE="000"
  body="${body%$'\n'*}"
  PROBE_DETAIL="$(printf '%s' "${body}" | sed -n 's/.*"detail"[[:space:]]*:[[:space:]]*"\(\([^"\\]\|\\.\)*\)".*/\1/p' | head -n 1)"
}

# Never attach to a stale container: the image tag on this install's API
# container is the version signal (/health reports none). Same image and
# healthy -> attach without restarting it. Different image -> compose recreates
# it below (an older version is still running).
ATTACH_RUNNING=0
if [[ ${#DETACH[@]} -gt 0 && ${#BUILD_FLAG[@]} -eq 0 && "${DOCKING_PRO_UI}" == "react" ]]; then
  OWN_API="$(docker compose -f "${COMPOSE_FILE}" ps -q docking-pro-api 2>/dev/null | head -n 1 || true)"
  if [[ -n "${OWN_API}" ]]; then
    OWN_IMAGE="$(docker inspect --format '{{.Config.Image}}' "${OWN_API}" 2>/dev/null || true)"
    if [[ "${OWN_IMAGE}" == "${IMAGE}" ]]; then
      probe_url "${API_URL}/health"
      if [[ "${PROBE_CODE}" =~ ^2 ]]; then
        info "Arene Docking (${IMAGE}) is already running and healthy; attaching."
        ATTACH_RUNNING=1
      else
        info "Arene Docking (${IMAGE}) is running but not healthy yet; compose will reconcile it."
      fi
    else
      warn "Running API container uses ${OWN_IMAGE:-an unknown image}, expected ${IMAGE}; recreating it with docker compose up -d."
    fi
  fi
fi

if [[ "${ATTACH_RUNNING}" -eq 0 ]]; then
  preflight_ports
fi

COMPOSE_PROFILES=()
# API is always the default compose service. Streamlit is optional rollback only.
if [[ "${DOCKING_PRO_UI}" == "streamlit" ]]; then
  COMPOSE_PROFILES=(--profile streamlit)
fi

info "Starting Arene Docking..."
if [[ "${COMPOSE_FILE}" == "docker-compose.gpu.yml" ]]; then
  info "GPU mode enabled (GNINA CUDA image). Requires NVIDIA Container Toolkit."
fi
if [[ ${#BUILD_FLAG[@]} -eq 0 ]]; then
  info "Reusing existing image (pass --build to rebuild)."
fi
info "Compose file: ${COMPOSE_FILE}"
if [[ ${#COMPOSE_PROFILES[@]} -gt 0 ]]; then
  info "Stop with: docker compose ${COMPOSE_PROFILES[*]} -f ${COMPOSE_FILE} down"
else
  info "Stop with: docker compose -f ${COMPOSE_FILE} down"
fi
echo ""

if [[ "${ATTACH_RUNNING}" -eq 0 ]]; then
  docker compose ${COMPOSE_PROFILES[@]+"${COMPOSE_PROFILES[@]}"} -f "${COMPOSE_FILE}" up "${DETACH[@]}" "${BUILD_FLAG[@]}"
fi

if [[ ${#DETACH[@]} -gt 0 ]]; then
  info "Waiting for REST API health (port 8000)..."
  api_ready=0
  api_fail_detail=""
  for _ in $(seq 1 30); do
    probe_url "${API_URL}/health"
    if [[ "${PROBE_CODE}" =~ ^2 ]]; then
      api_ready=1
      break
    fi
    if [[ "${PROBE_CODE}" == "503" && -n "${PROBE_DETAIL}" ]]; then
      # Misconfiguration (e.g. missing DOCKING_PRO_API_KEY) — waiting will not fix it.
      api_fail_detail="HTTP 503 from ${API_URL}/health: ${PROBE_DETAIL}"
      break
    fi
    sleep 2
  done
  if [[ "${api_ready}" -eq 1 ]]; then
    info "REST API is healthy at ${API_URL}/health"
    if [[ "${DOCKING_PRO_UI}" == "react" ]]; then
      # SPA mount may lag one tick behind uvicorn boot
      ui_ready_react=0
      for _ in $(seq 1 15); do
        probe_url "${APP_URL}/"
        if [[ "${PROBE_CODE}" =~ ^2 ]]; then
          ui_ready_react=1
          info "React UI is healthy at ${APP_URL}"
          break
        fi
        sleep 1
      done
      if [[ "${ui_ready_react}" -ne 1 ]]; then
        api_ready=0
        api_fail_detail="REST API is healthy, but ${APP_URL}/ returned HTTP ${PROBE_CODE}${PROBE_DETAIL:+: ${PROBE_DETAIL}}"$'\n'"  The React UI build (web/dist/index.html) is missing — run npm run build in web/ or reinstall the release pack."
      fi
    fi
  elif [[ -z "${api_fail_detail}" ]]; then
    warn "REST API did not respond within 60s — check: docker compose -f ${COMPOSE_FILE} logs docking-pro-api"
  fi

  if [[ "${DOCKING_PRO_UI}" == "streamlit" ]]; then
    info "Waiting for Streamlit health (port 8501)..."
    ui_ready=0
    for _ in $(seq 1 45); do
      if curl -sf "${STREAMLIT_HEALTH}" >/dev/null 2>&1; then
        ui_ready=1
        break
      fi
      sleep 2
    done
    if [[ "${ui_ready}" -eq 1 ]]; then
      info "Streamlit is healthy at ${STREAMLIT_URL}"
    else
      warn "Streamlit did not respond within 90s — check: docker compose --profile streamlit -f ${COMPOSE_FILE} logs docking-pro"
    fi
  else
    ui_ready=1
  fi

  if [[ "${api_ready}" -ne 1 ]]; then
    echo ""
    echo "============================================================"
    echo "  DOCKING PRO FAILED TO START"
    echo ""
    if [[ -n "${api_fail_detail}" ]]; then
      echo "  ${api_fail_detail}"
      if [[ "${api_fail_detail}" == *DOCKING_PRO_API_KEY* ]]; then
        echo "  Set DOCKING_PRO_API_KEY=<a long random string> in .env, then run ./start.sh again."
      fi
    else
      echo "  REST API health check did not succeed."
    fi
    echo "  Logs: docker compose -f ${COMPOSE_FILE} logs docking-pro-api --tail 100"
    echo "============================================================"
    echo ""
    exit 1
  fi

  echo ""
  echo "============================================================"
  echo "  DOCKING PRO IS RUNNING"
  echo ""
  echo "  Open this in your web browser (Chrome / Edge):"
  echo ""
  echo "    ${APP_URL}"
  echo ""
  if [[ "${DOCKING_PRO_UI}" == "react" ]]; then
    echo "  UI mode: react"
    echo ""
  fi
  echo "  REST API:"
  echo ""
  echo "    ${API_URL}/health"
  echo ""
  echo "  Tab title should read: Arene Docking"
  if [[ "${DOCKING_PRO_UI}" == "streamlit" ]]; then
    echo "  Left sidebar: Docking Station + Quick glossary"
  fi
  echo "============================================================"
  echo ""
  if [[ "${DESKTOP_MODE}" -eq 1 || "${DOCKING_PRO_DESKTOP:-0}" == "1" ]]; then
    info "Launching Arene Docking desktop app..."
    DESKTOP_BIN=""
    if [[ -x "desktop/src-tauri/target/release/docking-pro-desktop" ]]; then
      DESKTOP_BIN="desktop/src-tauri/target/release/docking-pro-desktop"
    elif [[ -x "bin/docking-pro-desktop" ]]; then
      DESKTOP_BIN="bin/docking-pro-desktop"
    elif command -v docking-pro-desktop &>/dev/null; then
      DESKTOP_BIN="docking-pro-desktop"
    fi
    if [[ -n "${DESKTOP_BIN}" ]]; then
      export DOCKING_PRO_ROOT="$(pwd)"
      exec "${DESKTOP_BIN}"
    else
      warn "Desktop binary not found — open ${APP_URL} in your browser or run ./start-desktop.sh after building."
    fi
  else
    open_app_in_browser
    info "If no browser opened, copy/paste the URL above into Chrome or Edge."
  fi
  info "View logs: docker compose -f ${COMPOSE_FILE} logs -f"
  info "Stop:      docker compose -f ${COMPOSE_FILE} down"
fi

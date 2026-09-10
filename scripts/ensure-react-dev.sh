#!/usr/bin/env bash
# Ensure React live-reload for Windows desktop → WSL.
# Called by start-desktop-*-dev.vbs before launching Arene Docking.exe.
#
# Prefer Vite HMR on :5173 (reachable from Windows via WSL localhost forward).
# Always keep a fresh web/dist for :8000/app fallback (Docker bind-mount).
set -euo pipefail
cd "$(dirname "$0")/.."

ROOT="$(pwd)"
WEB="${ROOT}/web"
PID_FILE="${ROOT}/.vite-dev.pid"
WATCH_PID_FILE="${ROOT}/.vite-watch.pid"
LOG_FILE="${ROOT}/logs/vite-dev.log"
WATCH_LOG="${ROOT}/logs/vite-watch.log"
PORT=5173

info() { echo "[ensure-react-dev] $*"; }

mkdir -p "${ROOT}/logs"

# wsl.exe from a Desktop .vbs is not a login shell — nvm is otherwise invisible.
export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"
if [[ -s "${NVM_DIR}/nvm.sh" ]]; then
  # shellcheck disable=SC1091
  . "${NVM_DIR}/nvm.sh" >/dev/null 2>&1 || true
fi

# Never pick up Windows npm/node from /mnt/c (breaks when launched via wsl.exe from .vbs).
clean_path="$(printf '%s' "${PATH}" | tr ':' '\n' | grep -v -E '^/mnt/[a-zA-Z]' | paste -sd: -)"
export PATH="/usr/local/bin:/usr/bin:${HOME}/.local/bin:${clean_path}"

NODE_BIN="$(command -v node || true)"
if [[ -z "${NODE_BIN}" ]]; then
  for cand in "${NVM_DIR}/versions/node/"*/bin/node /usr/local/bin/node "${HOME}/.local/bin/node"; do
    if [[ -x "${cand}" ]]; then
      NODE_BIN="${cand}"
      export PATH="$(dirname "${cand}"):${PATH}"
      break
    fi
  done
fi
if [[ -z "${NODE_BIN}" ]]; then
  info "node not found — skip Vite; desktop will attach to :8000/app"
  exit 0
fi
# Prefer invoking vite via node (avoids npm.cmd / UNC / cmd.exe).
VITE_JS="${WEB}/node_modules/vite/bin/vite.js"
NPM_BIN="$(command -v npm || true)"

http_up() {
  local url="$1"
  curl -fsS --max-time 2 -o /dev/null "$url" 2>/dev/null
}

app_html_up() {
  local url="$1"
  local body
  body="$(curl -sS --max-time 2 "$url" 2>/dev/null || true)"
  [[ -n "${body}" ]] || return 1
  grep -qiE '<!doctype|<html|index-[A-Za-z0-9_-]+\.js' <<<"${body}"
}

dist_ready() {
  [[ -f "${WEB}/dist/index.html" ]]
}

# Keep the live API on :8001. Leftover :8000 Docker is an older SPA with no
# ligand drawings — do not attach the desktop there after a UI rebuild.
if [[ -x "${ROOT}/scripts/ensure-live-ui.sh" ]]; then
  "${ROOT}/scripts/ensure-live-ui.sh" >/tmp/ensure-live-ui.log 2>&1 || true
fi

# Keep React on. Never pin the desktop to leftover :8000 when the live API
# already answers on :8001 (that leftover SPA has no ligand drawings).
if [[ -f .env ]]; then
  if grep -q '^DOCKING_PRO_UI=' .env; then
    sed -i 's/^DOCKING_PRO_UI=.*/DOCKING_PRO_UI=react/' .env
  else
    echo "DOCKING_PRO_UI=react" >> .env
  fi
  REACT_URL=""
  if PYTHONPATH="${ROOT}/src" python3 -m docking_pro.desktop_launch pick >/tmp/arene-newest-ui.txt 2>/dev/null; then
    REACT_URL="$(tr -d ' \n\r' </tmp/arene-newest-ui.txt)"
  fi
  if [[ -z "${REACT_URL}" ]]; then
    if app_html_up "http://127.0.0.1:8001/app/"; then
      REACT_URL="http://127.0.0.1:8001/app"
    elif app_html_up "http://127.0.0.1:5173/app/"; then
      REACT_URL="http://127.0.0.1:5173/app/"
    elif http_up "http://127.0.0.1:8001/health"; then
      REACT_URL="http://127.0.0.1:8001/app"
    else
      REACT_URL="http://127.0.0.1:8001/app"
    fi
  fi
  if grep -q '^DOCKING_PRO_REACT_URL=' .env; then
    sed -i "s|^DOCKING_PRO_REACT_URL=.*|DOCKING_PRO_REACT_URL=${REACT_URL}|" .env
  else
    echo "DOCKING_PRO_REACT_URL=${REACT_URL}" >> .env
  fi
  if grep -q '^DOCKING_PRO_USE_PREBUILT=' .env; then
    sed -i 's/^DOCKING_PRO_USE_PREBUILT=.*/DOCKING_PRO_USE_PREBUILT=false/' .env
  else
    echo "DOCKING_PRO_USE_PREBUILT=false" >> .env
  fi
fi

port_listening() {
  (echo >/dev/tcp/127.0.0.1/"${PORT}") >/dev/null 2>&1
}

ensure_node_modules() {
  if [[ ! -f "${VITE_JS}" ]]; then
    info "Installing web dependencies with ${NPM_BIN:-npm}..."
    if [[ -z "${NPM_BIN}" ]]; then
      info "ERROR: npm not found; cannot install web deps"
      return 1
    fi
    (cd "${WEB}" && "${NPM_BIN}" install --no-fund --no-audit)
  fi
}

resolve_api_origin() {
  if curl -sf --max-time 1 http://127.0.0.1:8001/health >/dev/null 2>&1; then
    echo "http://127.0.0.1:8001"
  else
    echo "http://127.0.0.1:8000"
  fi
}

stop_vite_hmr() {
  if [[ -f "${PID_FILE}" ]]; then
    local pid
    pid="$(cat "${PID_FILE}" 2>/dev/null || true)"
    if [[ -n "${pid}" ]]; then
      kill "${pid}" 2>/dev/null || true
    fi
    rm -f "${PID_FILE}"
  fi
  if command -v fuser >/dev/null 2>&1; then
    fuser -k "${PORT}/tcp" >/dev/null 2>&1 || true
  fi
}

start_vite_hmr() {
  ensure_node_modules || return 1
  local origin origin_file
  origin="$(resolve_api_origin)"
  origin_file="${ROOT}/.vite-api-origin"
  export DOCKING_PRO_API_ORIGIN="${origin}"

  if http_up "http://127.0.0.1:${PORT}/app/"; then
    if [[ -f "${origin_file}" ]] && [[ "$(cat "${origin_file}")" == "${origin}" ]]; then
      info "Vite HMR already up on :${PORT} (API ${origin})"
      return 0
    fi
    info "Restarting Vite so it proxies to ${origin}"
    stop_vite_hmr
    sleep 1
  elif port_listening; then
    info "Port ${PORT} busy but not serving /app — clearing..."
    stop_vite_hmr
    sleep 1
  fi

  info "Starting Vite for the desktop app (host=0.0.0.0:${PORT}, API ${origin})..."
  (
    cd "${WEB}"
    nohup env DOCKING_PRO_API_ORIGIN="${origin}" \
      "${NODE_BIN}" "${VITE_JS}" --host 0.0.0.0 --port "${PORT}" --strictPort \
      >"${LOG_FILE}" 2>&1 &
    echo $! >"${PID_FILE}"
  )
  echo "${origin}" >"${origin_file}"

  for _ in $(seq 1 20); do
    if http_up "http://127.0.0.1:${PORT}/app/"; then
      info "Vite ready for desktop WebView at http://127.0.0.1:${PORT}/app"
      return 0
    fi
    sleep 0.5
  done
  info "Vite did not become ready on :${PORT}"
  return 1
}

kill_dist_watch() {
  if [[ -f "${WATCH_PID_FILE}" ]]; then
    local pid
    pid="$(cat "${WATCH_PID_FILE}" 2>/dev/null || true)"
    if [[ -n "${pid}" ]]; then
      kill "${pid}" 2>/dev/null || true
    fi
    rm -f "${WATCH_PID_FILE}"
  fi
}

build_dist_once() {
  ensure_node_modules || return 1
  info "Building web/dist..."
  if ! (cd "${WEB}" && "${NODE_BIN}" "${VITE_JS}" build >>"${WATCH_LOG}" 2>&1); then
    info "ERROR: vite build failed. See ${WATCH_LOG}"
    return 1
  fi
  if ! dist_ready; then
    info "ERROR: vite build finished without web/dist/index.html"
    return 1
  fi
}

start_dist_watch() {
  ensure_node_modules || return 1
  if [[ -f "${WATCH_PID_FILE}" ]] && kill -0 "$(cat "${WATCH_PID_FILE}")" 2>/dev/null; then
    if dist_ready; then
      info "vite build --watch already running (live web/dist)"
      return 0
    fi
    info "vite watch is running but web/dist is empty — rebuilding"
    kill_dist_watch
  fi
  if ! dist_ready; then
    build_dist_once || return 1
  fi
  info "Starting vite build --watch → web/dist (edit web/src, then Ctrl+R in the app)..."
  (
    cd "${WEB}"
    nohup "${NODE_BIN}" "${VITE_JS}" build --watch >"${WATCH_LOG}" 2>&1 &
    echo $! >"${WATCH_PID_FILE}"
  )
}

# Keep web/dist fresh, and run Vite :5173 so the desktop .exe can attach (CSP allowlist).
start_dist_watch || exit 1
if ! dist_ready; then
  build_dist_once || exit 1
fi
if http_up "http://127.0.0.1:8001/health" && ! app_html_up "http://127.0.0.1:8001/app/" \
    && [[ -x "${ROOT}/scripts/ensure-live-ui.sh" ]]; then
  info "/health is up but /app is missing — remounting API after dist build"
  "${ROOT}/scripts/ensure-live-ui.sh" --rebind >/tmp/ensure-live-ui-rebind.log 2>&1 || true
fi
start_vite_hmr || true
exit 0

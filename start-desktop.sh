#!/usr/bin/env bash
# Launch Arene Docking in the native desktop shell (Tauri).
set -euo pipefail
cd "$(dirname "$0")"

# Packs ship Windows/Linux desktop binaries only — Mac = browser path.
if [[ "$(uname -s)" == "Darwin" ]]; then
  echo "[Arene Docking] Native desktop is not available on Mac yet (no .dmg)."
  echo "  Use ./start.sh, then open http://127.0.0.1:8000/app in your browser."
  echo "  Falling back to browser launcher..."
  exec ./start.sh "$@"
fi

export DOCKING_PRO_ROOT="$(pwd)"
export DOCKING_PRO_DESKTOP=1

# shellcheck source=scripts/lib/compose-file.sh
if [[ -f scripts/lib/compose-file.sh ]]; then
  source scripts/lib/compose-file.sh
fi
customer_compose() {
  local f
  declare -F compose_file_resolve >/dev/null || return 1
  f="$(compose_file_resolve "$(pwd)" "${1:-0}" 2>/dev/null)" || return 1
  case "${f}" in
    docker-compose.customer.yml|docker-compose.customer.gpu.yml) printf '%s' "${f}" ;;
    *) return 1 ;;
  esac
}

# The desktop binary runs compose itself (not through start.sh), so heal .env
# here too: point DOCKING_PRO_IMAGE at this pack's VERSION (older docking-pro
# tags only; pins, custom images and newer tags are left alone).
if customer_compose 0 >/dev/null && [[ -f scripts/set-env-image.sh ]]; then
  sh scripts/set-env-image.sh "$(pwd)" \
    || echo "[Arene Docking] Could not check DOCKING_PRO_IMAGE in .env (see above); using .env as is."
fi

# Parity with start.sh --gpu: select GPU compose via env (desktop has no --gpu argv).
APP_VERSION="$(tr -d ' \n\r' < VERSION 2>/dev/null || echo "1.0.4")"
DEFAULT_GPU_IMAGE="docking-pro-gpu:${APP_VERSION}"

for arg in "$@"; do
  case "$arg" in
    --gpu)
      export DOCKING_PRO_GPU=1
      # Force GPU image even when .env already sets a CPU DOCKING_PRO_IMAGE.
      if [[ -f .env ]]; then
        set -a
        # .env is the Windows checkout (CRLF). Strip CR in a temp copy; do not rewrite .env.
        # shellcheck disable=SC1091
        source <(sed 's/\r$//' .env)
        set +a
      fi
      if [[ "${DOCKING_PRO_IMAGE:-}" != docking-pro-gpu:* ]]; then
        export DOCKING_PRO_IMAGE="${DEFAULT_GPU_IMAGE}"
      fi
      ;;
    --help|-h)
      echo "Usage: $0 [--gpu]"
      echo "  --gpu   Use GPU customer/dev compose (sets DOCKING_PRO_GPU=1)"
      exit 0
      ;;
  esac
done

# Compose bind-mounts these; create as the current user so Docker does not
# invent root-owned dirs (API runs as UID 1000 → PermissionError on locks).
mkdir -p results workspaces runs data config

DESKTOP_BIN=""
if [[ -x "desktop/src-tauri/target/release/docking-pro-desktop" ]]; then
  DESKTOP_BIN="desktop/src-tauri/target/release/docking-pro-desktop"
elif [[ -x "bin/docking-pro-desktop" ]]; then
  DESKTOP_BIN="bin/docking-pro-desktop"
elif command -v docking-pro-desktop &>/dev/null; then
  DESKTOP_BIN="docking-pro-desktop"
fi

# The desktop app attaches to any healthy API on :8000 ("already running" fast
# path). If this install's API container still runs another image (an older
# version), recreate it first; the image tag is the version signal.
recreate_if_stale() {
  local compose gpu=0 expected id image
  command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1 || return 0
  [[ "${DOCKING_PRO_GPU:-0}" == "1" ]] && gpu=1
  compose="$(customer_compose "${gpu}")" || return 0
  expected="${DOCKING_PRO_IMAGE:-}"
  if [[ -z "${expected}" && -f .env ]]; then
    # Read only the DOCKING_PRO_IMAGE value; never print other .env values.
    expected="$(awk '/^[ \t]*DOCKING_PRO_IMAGE[ \t]*=/ { v = $0; sub(/^[^=]*=/, "", v); sub(/\r$/, "", v); img = v } END { print img }' .env)"
  fi
  expected="${expected:-docking-pro:${APP_VERSION}}"
  id="$(docker compose -f "${compose}" ps -q docking-pro-api 2>/dev/null | head -n 1 || true)"
  [[ -n "${id}" ]] || return 0
  image="$(docker inspect --format '{{.Config.Image}}' "${id}" 2>/dev/null || true)"
  [[ "${image}" == "${expected}" ]] && return 0
  echo "[Arene Docking] Running API container uses ${image:-an unknown image}, expected ${expected}; recreating it with docker compose up -d."
  export DOCKING_PRO_UID="${DOCKING_PRO_UID:-$(id -u)}"
  export DOCKING_PRO_GID="${DOCKING_PRO_GID:-$(id -g)}"
  docker compose -f "${compose}" up -d \
    || echo "[Arene Docking] WARNING: docker compose up -d failed; the desktop app will retry."
}

if [[ -z "${DESKTOP_BIN}" ]]; then
  echo "[Arene Docking] Desktop app not found."
  echo ""
  echo "  Build once (requires Node.js, Rust, and Tauri deps):"
  echo "    cd desktop && npm ci && npm run icons && npm run tauri build"
  echo ""
  echo "  Or copy the release binary to bin/docking-pro-desktop"
  echo ""
  echo "  Falling back to browser launcher..."
  exec ./start.sh "$@"
fi

recreate_if_stale
exec "${DESKTOP_BIN}"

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

exec "${DESKTOP_BIN}"

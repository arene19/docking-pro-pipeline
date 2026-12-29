#!/usr/bin/env bash
# Dev launcher: WSL repo with live src/ bind-mount (mirrors start-desktop-dev.bat).
set -euo pipefail
cd "$(dirname "$0")"

export DOCKING_PRO_ROOT="$(pwd)"
export DOCKING_PRO_DEV=1
export DOCKING_PRO_DESKTOP=1

# Linux/WSLg shortcuts used to exec the shell with no API. Start :8001 first.
if [[ -x ./scripts/ensure-live-ui.sh ]]; then
  ./scripts/ensure-live-ui.sh
fi

# WSLg / WebKitGTK (also set in Rust before WebKit init; export here for subprocesses).
export WEBKIT_DISABLE_DMABUF_RENDERER="${WEBKIT_DISABLE_DMABUF_RENDERER:-1}"
export WEBKIT_DISABLE_COMPOSITING_MODE="${WEBKIT_DISABLE_COMPOSITING_MODE:-1}"
export XCURSOR_SIZE="${XCURSOR_SIZE:-24}"

DESKTOP_BIN=""
if [[ -x "desktop/src-tauri/target/release/docking-pro-desktop" ]]; then
  DESKTOP_BIN="desktop/src-tauri/target/release/docking-pro-desktop"
elif [[ -x "bin/docking-pro-desktop" ]]; then
  DESKTOP_BIN="bin/docking-pro-desktop"
fi

if [[ -n "${DESKTOP_BIN}" ]]; then
  if [[ -f /proc/version ]] && grep -qi microsoft /proc/version; then
    echo "[Arene Docking] WSL note: Windows taskbar may show the Linux penguin for this dev binary."
    echo "  For native icon + smoother UI, rebuild Windows app after Rust changes:"
    echo "    build-desktop-windows.bat  (from Windows Explorer, not WSL bash)"
  fi
  echo "[Arene Docking] Using desktop shell: ${DESKTOP_BIN}"
  exec "${DESKTOP_BIN}"
fi

echo "[Arene Docking] Linux desktop binary not found; falling back to browser dev launcher."
exec ./start.sh --desktop "$@"

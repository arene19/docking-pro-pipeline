#!/usr/bin/env bash
# Launch Arene Docking desktop - enterprise tier (auto-generated; do not edit).
set -euo pipefail
cd "$(dirname "$0")"
# Windows Desktop is the supported WSL vendor path. Linux WebKitGTK often
# dies on WSLg (libEGL/libsoup) and looks like a dead icon.
if [[ -f /proc/version ]] && grep -qi microsoft /proc/version \
    && command -v cmd.exe >/dev/null 2>&1; then
  exec cmd.exe /c 'start "" wscript.exe //nologo "%LOCALAPPDATA%\DockingProBuild\repo\start-desktop-enterprise-dev.vbs"'
fi
./scripts/switch-tier.sh enterprise --no-restart
export DOCKING_PRO_DEV=1
export DOCKING_PRO_DESKTOP=1
exec ./start-desktop-dev.sh

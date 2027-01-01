#!/usr/bin/env bash
# Ship the Windows desktop shortcut only when the Windows desktop app is shipped.
#
# launch-silent.vbs is tracked at the repo root; bin/Arene Docking.exe is not --
# it is a Windows cargo build output (desktop/src-tauri/target/release) or a
# staged artefact. So a pack assembled from a clean checkout, or on the WSL
# release box where only Linux desktop binaries exist, got the launcher and no
# exe, and scripts/assert-customer-pack.sh refused it: "pack has
# launch-silent.vbs but no bin/Arene Docking.exe". That refusal is correct --
# the shortcut it describes targets the vbs, which stops with "desktop app is
# missing". Windows customers start with open.bat, which is browser mode
# (docs/reviews/FIRST-HOUR-2026-12-30.md: "open.bat is browser mode: it ends at
# start "" http://127.0.0.1:8000/app"), so a pack without the exe is shippable;
# it just must not claim a desktop shortcut it cannot honour.
#
# Usage: pack-windows-launcher.sh <pack-dir> [<source-tree>]
set -euo pipefail

PACK="${1:?usage: pack-windows-launcher.sh <pack-dir> [<source-tree>]}"
SRC="${2:-.}"

[[ -d "${PACK}" ]] || { echo "[pack-windows-launcher] ERROR: no such pack dir: ${PACK}" >&2; exit 1; }

if [[ -f "${PACK}/bin/Arene Docking.exe" ]]; then
  [[ -f "${SRC}/launch-silent.vbs" ]] && cp "${SRC}/launch-silent.vbs" "${PACK}/"
  if [[ -f "${SRC}/scripts/create-desktop-shortcuts.ps1" ]]; then
    mkdir -p "${PACK}/scripts"
    cp "${SRC}/scripts/create-desktop-shortcuts.ps1" "${PACK}/scripts/"
  fi
  echo "[pack-windows-launcher] desktop app present: shipping launch-silent.vbs and the shortcut script"
else
  # Idempotent: a release dir is reused across runs, so a launcher left by an
  # earlier build with the exe staged must not survive into a pack without it.
  rm -f "${PACK}/launch-silent.vbs" "${PACK}/scripts/create-desktop-shortcuts.ps1"
  echo "[pack-windows-launcher] no bin/Arene Docking.exe: browser-mode pack, Windows customers start with open.bat"
fi

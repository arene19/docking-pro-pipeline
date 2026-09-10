#!/usr/bin/env bash
# Sync launcher scripts + build Linux desktop binary so desktop matches WSL repo.
set -euo pipefail
cd "$(dirname "$0")/.."

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'
info() { echo -e "${GREEN}[sync-desktop]${NC} $*"; }
warn() { echo -e "${YELLOW}[sync-desktop]${NC} $*"; }

ROOT="$(pwd)"
BIN_DIR="${ROOT}/bin"
DESKTOP_DIR="${ROOT}/desktop"
DESKTOP_SRC="${DESKTOP_DIR}/src-tauri"
RELEASE_BIN="${DESKTOP_SRC}/target/release/docking-pro-desktop"

info "Arene Docking desktop sync"
echo ""

# ── Regenerate Academic / Pro / Enterprise launchers (always fresh) ───────────
./scripts/generate-tier-launchers.sh

# ── Ensure bin/ and launcher scripts are present ─────────────────────────────
mkdir -p "${BIN_DIR}"

DESKTOP_LAUNCHER_FILES=(
  start.sh
  start.bat
  start-desktop.sh
  start-desktop.bat
  start-desktop-dev.sh
  start-desktop-dev.bat
  start-desktop-dev.vbs
  start-desktop-academic.sh
  start-desktop-pro.sh
  start-desktop-enterprise.sh
  start-desktop-academic.bat
  start-desktop-pro.bat
  start-desktop-enterprise.bat
  start-desktop-academic-dev.vbs
  start-desktop-pro-dev.vbs
  start-desktop-enterprise-dev.vbs
  start-academic.sh
  start-pro.sh
  start-enterprise.sh
  stop-desktop.sh
  docker-compose.yml
  docker-compose.customer.yml
  docker-compose.gpu.yml
  .env.example
  scripts/resolve-compose-file.py
  scripts/lib/compose-file.sh
  scripts/verify-release.sh
  scripts/link-desktop-to-wsl.ps1
  scripts/build-desktop-windows.ps1
  scripts/refresh-desktop-icon.ps1
  scripts/run-build-windows.ps1
  build-desktop-windows.bat
)

for f in "${DESKTOP_LAUNCHER_FILES[@]}"; do
  if [[ ! -f "${f}" ]]; then
    warn "Missing expected file: ${f}"
  fi
done
info "Launcher file manifest OK (${#DESKTOP_LAUNCHER_FILES[@]} paths)"

# ── Refresh release bundle desktop files (customer desktop) ──────────────────
for bundle in release/docking-pro-*-v*/; do
  if [[ -d "${bundle}" ]]; then
    cp -f docker-compose.customer.yml "${bundle}/docker-compose.customer.yml"
    cp -f open.bat launch-silent.vbs "${bundle}/"
    mkdir -p "${bundle}/scripts"
    cp -f scripts/assert-customer-pack.sh "${bundle}/scripts/"
    info "Updated customer desktop files in ${bundle}"
  fi
done

# ── Apply latest compose to running desktop Docker stack ───────────────────────
if command -v docker &>/dev/null && docker info &>/dev/null; then
  # shellcheck source=scripts/lib/compose-file.sh
  source "${ROOT}/scripts/lib/compose-file.sh"
  COMPOSE_FILE="$(compose_file_resolve "${ROOT}" 0)"
  COMPOSE_PROFILES=()
  if [[ -f "${ROOT}/.env" ]]; then
    ui="$(grep -E '^DOCKING_PRO_UI=' "${ROOT}/.env" 2>/dev/null | head -1 | cut -d= -f2- | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]' || true)"
    if [[ "${ui}" == "streamlit" ]]; then
      COMPOSE_PROFILES=(--profile streamlit)
    fi
  fi
  export DOCKING_PRO_UID="${DOCKING_PRO_UID:-$(id -u)}"
  export DOCKING_PRO_GID="${DOCKING_PRO_GID:-$(id -g)}"
  info "Updating Docker stack (${COMPOSE_FILE})..."
  docker compose ${COMPOSE_PROFILES[@]+"${COMPOSE_PROFILES[@]}"} -f "${COMPOSE_FILE}" up -d
  info "Docker stack updated."
else
  warn "Docker not available — skipped compose up (launch desktop after Docker starts)."
fi

# ── Build Linux desktop binary (Tauri / Rust) ──────────────────────────────────
if ! command -v cargo &>/dev/null; then
  warn "cargo not found — skip Linux desktop build."
  warn "Install Rust (https://rustup.rs) or use Windows build-desktop-windows.bat"
else
  info "Building Linux desktop binary (cargo release)..."
  if [[ -f "${DESKTOP_DIR}/package.json" ]] && command -v npm &>/dev/null; then
    if [[ ! -x "${DESKTOP_DIR}/node_modules/.bin/tauri" ]] \
      || [[ "${DESKTOP_DIR}/package-lock.json" -nt "${DESKTOP_DIR}/node_modules/.package-lock.json" ]]; then
      (cd "${DESKTOP_DIR}" && npm install --no-audit --no-fund)
    else
      info "Desktop npm dependencies are already current."
    fi
  fi
  # This sync needs the runnable shell, not Linux installers. Building every
  # bundle makes AppImage/linuxdeploy failures block an otherwise valid binary.
  (cd "${DESKTOP_DIR}" && npm run tauri build -- --no-bundle)
  if [[ -x "${RELEASE_BIN}" ]]; then
    cp -f "${RELEASE_BIN}" "${BIN_DIR}/docking-pro-desktop"
    chmod +x "${BIN_DIR}/docking-pro-desktop"
    info "Installed ${BIN_DIR}/docking-pro-desktop"
    if [[ -f "${DESKTOP_DIR}/dist/index.html" ]]; then
      info "Splash screen: $(grep -o '<h1>[^<]*</h1>' "${DESKTOP_DIR}/dist/index.html" || true)"
    fi
  else
    warn "cargo build finished but ${RELEASE_BIN} not found"
  fi
fi

# ── Write dev-root hint for Windows (if WSL path detectable) ─────────────────
if grep -qi microsoft /proc/version 2>/dev/null; then
  WIN_ROOT=""
  if command -v wslpath >/dev/null 2>&1; then
    WIN_ROOT="$(wslpath -w "${ROOT}" 2>/dev/null || true)"
  fi
  if [[ -z "${WIN_ROOT}" ]]; then
    WSL_DISTRO="${WSL_DISTRO_NAME:-Ubuntu}"
    WSL_USER="${USER:-amar}"
    WIN_ROOT="\\\\wsl.localhost\\${WSL_DISTRO}\\home\\${WSL_USER}\\docking_pro_pipeline"
  fi
  info "WSL dev-root UNC (for link-desktop-to-wsl.ps1):"
  echo "  ${WIN_ROOT}"
  echo ""
  if command -v powershell.exe >/dev/null 2>&1; then
    info "Refreshing Windows Desktop shortcuts..."
    if powershell.exe -NoProfile -ExecutionPolicy Bypass -File "${WIN_ROOT}\\scripts\\link-desktop-to-wsl.ps1"; then
      info "Windows Desktop shortcuts refreshed."
    else
      warn "Could not refresh Windows shortcuts automatically. From PowerShell run:"
      echo "  powershell -ExecutionPolicy Bypass -File \"${WIN_ROOT}\\scripts\\link-desktop-to-wsl.ps1\""
    fi
  else
    info "On Windows PowerShell, run:"
    echo "  powershell -ExecutionPolicy Bypass -File \"${WIN_ROOT}\\scripts\\link-desktop-to-wsl.ps1\""
  fi
  echo "  .\\build-desktop-windows.bat"
fi

echo ""
info "Python/UI/API changes are live via Docker bind-mount — no desktop rebuild needed for src/."
info "Rebuild Windows .exe when desktop/src-tauri/ (Rust) or splash HTML changes:"
info "  powershell.exe -File scripts/build-desktop-windows.ps1"
info "  or double-click build-desktop-windows.bat on Windows"
echo ""
info "Done."

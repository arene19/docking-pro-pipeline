#!/usr/bin/env bash
# Build the Linux desktop installers (.deb + AppImage) from WSL / Linux.
#
# The repo usually lives on the Windows drive and is also built there by
# build-desktop-windows.ps1, so this script keeps every Linux build output
# off the shared tree:
#   - cargo output goes to DESKTOP_LINUX_TARGET_DIR (default
#     ~/.cache/docking-pro/desktop-target, on the WSL filesystem), not
#     desktop/src-tauri/target (the Windows build's)
#   - the Tauri CLI is installed into ~/.cache/docking-pro/tauri-cli, not
#     desktop/node_modules (which holds the Windows-native CLI)
#
# update-customer.sh looks in DESKTOP_LINUX_TARGET_DIR/release/bundle too, so
# packs pick these artifacts up with no copying.
#
# Prereqs (once): rustup, and
#   sudo apt-get install libwebkit2gtk-4.1-dev libgtk-3-dev libsoup-3.0-dev \
#     libjavascriptcoregtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev patchelf \
#     xdg-utils   # AppImage bundles /usr/bin/xdg-open (shell "open" plugin)
set -euo pipefail
cd "$(dirname "$0")/.."

info() { echo "[build-desktop-linux] $*"; }
die() { echo "[build-desktop-linux] ERROR: $*" >&2; exit 1; }

[[ "$(uname -s)" == "Linux" ]] || die "run this from WSL / Linux, not $(uname -s)."

# shellcheck disable=SC1091
[[ -f "${HOME}/.cargo/env" ]] && . "${HOME}/.cargo/env"
command -v cargo >/dev/null || die "cargo not found. Install Rust: https://rustup.rs"
command -v npm >/dev/null || die "npm not found. Install Node.js 22."
pkg-config --exists webkit2gtk-4.1 2>/dev/null \
  || die "webkit2gtk-4.1 dev files missing. Install the apt packages listed at the top of this script."
[[ -x /usr/bin/xdg-open ]] || die "/usr/bin/xdg-open missing (AppImage needs it): sudo apt-get install xdg-utils"

export CARGO_TARGET_DIR="${DESKTOP_LINUX_TARGET_DIR:-${HOME}/.cache/docking-pro/desktop-target}"
CLI_PREFIX="${HOME}/.cache/docking-pro/tauri-cli"
mkdir -p "${CARGO_TARGET_DIR}" "${CLI_PREFIX}"

# Same Tauri CLI version as desktop/package-lock.json, kept outside the repo.
CLI_VERSION="$(node -e 'const l=require(process.argv[1]);console.log(l.packages["node_modules/@tauri-apps/cli"].version)' "$(pwd)/desktop/package-lock.json")"
TAURI="${CLI_PREFIX}/node_modules/.bin/tauri"
if [[ ! -x "${TAURI}" ]] || [[ "$("${TAURI}" --version 2>/dev/null | awk '{print $2}')" != "${CLI_VERSION}" ]]; then
  info "Installing @tauri-apps/cli@${CLI_VERSION} into ${CLI_PREFIX}..."
  npm install --prefix "${CLI_PREFIX}" --no-audit --no-fund --no-save "@tauri-apps/cli@${CLI_VERSION}"
fi

# AppImage tooling under WSL: no FUSE, and linuxdeploy's bundled strip fails on
# newer distros' .relr.dyn sections.
export APPIMAGE_EXTRACT_AND_RUN="${APPIMAGE_EXTRACT_AND_RUN:-1}"
export NO_STRIP="${NO_STRIP:-true}"

# Cargo does not notice changed icons or desktop/ui pages (they are embedded by
# the app crate's build script / generate_context!), so clean just that crate.
info "Cleaning the app crate so icons and shell pages are re-embedded..."
cargo clean --release -p docking-pro-desktop --manifest-path desktop/src-tauri/Cargo.toml
info "Building .deb + AppImage (CARGO_TARGET_DIR=${CARGO_TARGET_DIR})..."
(cd desktop && "${TAURI}" build --bundles deb,appimage "$@")

bundle="${CARGO_TARGET_DIR}/release/bundle"
shopt -s nullglob
artifacts=("${bundle}"/deb/*.deb "${bundle}"/appimage/*.AppImage)
[[ ${#artifacts[@]} -gt 0 ]] || die "build finished but no .deb/AppImage under ${bundle}"
info "Artifacts:"
ls -lh "${artifacts[@]}"

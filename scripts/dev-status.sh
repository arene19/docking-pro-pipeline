#!/usr/bin/env bash
# Show whether the desktop shortcut is serving this repo's live tree.
#
# Python edit under src/: nothing. docker-compose.yml sets DOCKING_PRO_API_RELOAD=1,
# and this container runs uvicorn StatReload, so the next request to :8000 uses
# the saved file. Do not rebuild the image.
#
# React edit under web/src/: rebuild web/dist only (vite build, not docker build),
# then refresh the page. /app/ serves the new index-*.js from the bind mount.
# Do not start a second Vite server for the shortcut.
#   (cd web && node node_modules/vite/bin/vite.js build)
#
# Exit 0 only when http://127.0.0.1:8000/app/ serves this repo's web/dist bundle
# and /app/src is this repo's src bind mount. A mismatch is printed as MISMATCH.
# When those checks pass, stamp active-ui.txt to http://127.0.0.1:8000/app so the
# shortcut does not keep a leftover port.

set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONTAINER="${DOCKING_PRO_CONTAINER:-docking-pro-api}"
APP_URL="http://127.0.0.1:8000/app"
HEALTH_URL="http://127.0.0.1:8000/health"
STAMP_DIR="${LOCALAPPDATA:-/mnt/c/Users/Admin/AppData/Local}/DockingProBuild"

normalize_path() {
  local p="$1"
  p="${p//$'\r'/}"
  p="${p//\\//}"
  p="$(printf '%s' "$p" | tr '[:upper:]' '[:lower:]')"
  if [[ "$p" =~ ^([a-z]):/(.*)$ ]]; then
    p="/mnt/${BASH_REMATCH[1]}/${BASH_REMATCH[2]}"
  fi
  case "$p" in
    /run/desktop/mnt/host/c/*) p="/mnt/c/${p#/run/desktop/mnt/host/c/}" ;;
    /c/*) p="/mnt/c/${p#/c/}" ;;
  esac
  while [[ "$p" == */ && "$p" != "/" ]]; do
    p="${p%/}"
  done
  printf '%s' "$p"
}

index_js_from_text() {
  printf '%s' "$1" | grep -oE 'index-[A-Za-z0-9_-]+\.js' | head -n 1 || true
}

mount_field() {
  local dest="$1" field="$2"
  printf '%s\n' "$MOUNT_ROWS" | awk -F '\t' -v dest="$dest" -v field="$field" '
    $1 == dest {
      if (field == "type") print $2
      else if (field == "source") print $3
    }
  ' | head -n 1
}

reload_enabled() {
  local raw pre
  raw="$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]' | tr -d '\r')"
  pre="$(printf '%s' "$2" | tr '[:upper:]' '[:lower:]' | tr -d '\r')"
  case "$raw" in
    1|true|yes|on) return 0 ;;
  esac
  case "$pre" in
    0|false|no|off) return 0 ;;
  esac
  return 1
}

stamp_shortcut() {
  local bundle="$1"
  mkdir -p "$STAMP_DIR" 2>/dev/null || return 0
  printf '%s\n' "$APP_URL" >"${STAMP_DIR}/active-ui.txt" || return 0
  printf '%s\n' "$APP_URL" >"${STAMP_DIR}/dev-url.txt" || true
  printf '%s\n' \
    '{' \
    "  \"url\": \"${APP_URL}\"," \
    '  "port": 8000,' \
    "  \"spa_bundle\": \"${bundle}\"" \
    '}' \
    >"${STAMP_DIR}/active-ui.json" || true
}

CONTAINER_NAME="missing"
IMAGE="missing"
SRC_BIND="no"
DIST_BIND="no"
SRC_MOUNT="MISMATCH /app/src is not mounted from this repo"
DIST_MOUNT="MISMATCH /app/web/dist is not mounted from this repo"
HOST_JS="missing"
SERVED_JS="missing"
RELOAD="off"
BUNDLE_LINE="MISMATCH served bundle is not host web/dist"
EXIT_CODE=1
MOUNT_ROWS=""

if docker inspect "$CONTAINER" >/dev/null 2>&1; then
  CONTAINER_NAME="$(docker inspect "$CONTAINER" --format '{{.Name}}' | sed 's#^/##')"
  IMAGE="$(docker inspect "$CONTAINER" --format '{{.Config.Image}}')"
  MOUNT_ROWS="$(docker inspect "$CONTAINER" --format '{{range .Mounts}}{{.Destination}}{{"\t"}}{{.Type}}{{"\t"}}{{.Source}}{{"\n"}}{{end}}')"
  RELOAD_RAW="$(docker inspect "$CONTAINER" --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^DOCKING_PRO_API_RELOAD=//p' | head -n 1 || true)"
  PREBUILT_RAW="$(docker inspect "$CONTAINER" --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^DOCKING_PRO_USE_PREBUILT=//p' | head -n 1 || true)"
  if reload_enabled "$RELOAD_RAW" "$PREBUILT_RAW"; then
    RELOAD="on"
  fi

  EXPECT_SRC="$(normalize_path "${ROOT}/src")"
  EXPECT_DIST="$(normalize_path "${ROOT}/web/dist")"
  SRC_TYPE="$(mount_field /app/src type)"
  SRC_SOURCE="$(mount_field /app/src source)"
  DIST_TYPE="$(mount_field /app/web/dist type)"
  DIST_SOURCE="$(mount_field /app/web/dist source)"

  if [[ "$SRC_TYPE" == "bind" ]]; then
    SRC_BIND="yes"
    if [[ "$(normalize_path "$SRC_SOURCE")" == "$EXPECT_SRC" ]]; then
      SRC_MOUNT="repo"
    else
      SRC_MOUNT="MISMATCH source=${SRC_SOURCE} expected=${ROOT}/src"
    fi
  else
    SRC_BIND="no"
    SRC_MOUNT="MISMATCH /app/src is not a bind mount"
  fi

  if [[ "$DIST_TYPE" == "bind" ]]; then
    DIST_BIND="yes"
    if [[ "$(normalize_path "$DIST_SOURCE")" == "$EXPECT_DIST" ]]; then
      DIST_MOUNT="repo"
    else
      DIST_MOUNT="MISMATCH source=${DIST_SOURCE} expected=${ROOT}/web/dist"
    fi
  else
    DIST_BIND="no"
    DIST_MOUNT="MISMATCH /app/web/dist is not a bind mount"
  fi
fi

if [[ -f "${ROOT}/web/dist/index.html" ]]; then
  HOST_JS="$(index_js_from_text "$(cat "${ROOT}/web/dist/index.html")")"
  [[ -n "$HOST_JS" ]] || HOST_JS="missing"
fi

SERVED_HTML="$(curl -fsS --max-time 5 "${APP_URL}/" 2>/dev/null || curl -fsS --max-time 5 "${APP_URL}" 2>/dev/null || true)"
if [[ -n "$SERVED_HTML" ]]; then
  SERVED_JS="$(index_js_from_text "$SERVED_HTML")"
  [[ -n "$SERVED_JS" ]] || SERVED_JS="missing"
fi

if [[ "$HOST_JS" != "missing" && "$HOST_JS" == "$SERVED_JS" ]]; then
  BUNDLE_LINE="match"
else
  BUNDLE_LINE="MISMATCH host=${HOST_JS} served=${SERVED_JS}"
fi

printf 'container: %s\n' "$CONTAINER_NAME"
printf 'image: %s\n' "$IMAGE"
printf 'src_bind_mount: %s\n' "$SRC_BIND"
printf 'web_dist_bind_mount: %s\n' "$DIST_BIND"
printf 'host_index_js: %s\n' "$HOST_JS"
printf 'served_index_js: %s\n' "$SERVED_JS"
printf 'reload: %s\n' "$RELOAD"
printf 'shortcut_url: %s\n' "$APP_URL"
printf 'src_mount: %s\n' "$SRC_MOUNT"
printf 'web_dist_mount: %s\n' "$DIST_MOUNT"
printf 'bundle: %s\n' "$BUNDLE_LINE"

if [[ "$CONTAINER_NAME" == "$CONTAINER" \
  && "$SRC_MOUNT" == "repo" \
  && "$DIST_MOUNT" == "repo" \
  && "$BUNDLE_LINE" == "match" \
  && "$RELOAD" == "on" \
  && -n "$SERVED_HTML" ]]; then
  stamp_shortcut "$HOST_JS"
  EXIT_CODE=0
fi

exit "$EXIT_CODE"

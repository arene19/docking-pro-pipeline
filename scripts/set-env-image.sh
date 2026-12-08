#!/bin/sh
# Keep DOCKING_PRO_IMAGE in an install's .env in step with the install's VERSION.
#
# Usage: scripts/set-env-image.sh <install-dir> [--check]
#
# Rule (same table and wording as scripts/set-env-image.ps1):
#   missing / empty                     -> docking-pro:<VERSION> (line added)
#   docking-pro:<X>,     X < VERSION    -> docking-pro:<VERSION>
#   docking-pro-gpu:<X>, X < VERSION    -> docking-pro-gpu:<VERSION>
#   X == VERSION                        -> unchanged
#   X >  VERSION                        -> unchanged (never downgrade), warning
#   anything else (registry, latest,
#   digest, non-numeric tag)            -> unchanged, warning
#   DOCKING_PRO_IMAGE_PIN=1 in .env     -> unchanged (explicit pin, for rollback)
#
# When the value changes: .env is backed up to
# .env.pre-upgrade.<old tag>.<YYYYMMDD-HHMMSS>, then only the DOCKING_PRO_IMAGE
# line is replaced (or appended) through a temp file + rename in the same
# folder. Line endings (CRLF/LF) and every other byte are kept. No other .env
# value is ever printed: the file holds the API and license keys.
#
# --check prints what would change and writes nothing.
# Exit: 0 changed or unchanged; 2 on a real error (bad args, unreadable .env).
#
# POSIX sh + awk only (no bash features) so it runs on any Linux/macOS host.

set -u

TAG="[set-env-image]"
say() { printf '%s %s\n' "${TAG}" "$*"; }
die() { printf '%s ERROR: %s\n' "${TAG}" "$*" >&2; exit 2; }

DIR=""
CHECK=0
for arg in "$@"; do
  case "${arg}" in
    --check) CHECK=1 ;;
    -h|--help)
      sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    -*) die "unknown option: ${arg}" ;;
    *)
      [ -z "${DIR}" ] || die "only one install directory may be given"
      DIR="${arg}"
      ;;
  esac
done
[ -n "${DIR}" ] || die "usage: $0 <install-dir> [--check]"
[ -d "${DIR}" ] || die "install directory not found: ${DIR}"

ENV_FILE="${DIR%/}/.env"
VERSION_FILE="${DIR%/}/VERSION"

if [ ! -f "${VERSION_FILE}" ]; then
  say "WARNING: no VERSION file in ${DIR}; DOCKING_PRO_IMAGE left unchanged."
  exit 0
fi
APP_VERSION="$(tr -d ' \t\r\n' < "${VERSION_FILE}" 2>/dev/null)" \
  || die "cannot read ${VERSION_FILE}"
case "${APP_VERSION}" in
  ''|*[!0-9.]*|.*|*.|*..*)
    say "WARNING: VERSION '${APP_VERSION}' is not a numeric version; DOCKING_PRO_IMAGE left unchanged."
    exit 0
    ;;
esac

if [ ! -e "${ENV_FILE}" ]; then
  say "No .env in ${DIR}; nothing to update."
  exit 0
fi
[ -f "${ENV_FILE}" ] && [ -r "${ENV_FILE}" ] || die "cannot read ${ENV_FILE}"

# One pass over .env: line number of the effective (last) DOCKING_PRO_IMAGE
# line, its value, the pin flag, and whether the file uses CRLF. Only the image
# value is ever emitted.
SCAN="$(LC_ALL=C awk '
  function clean(v) {
    sub(/\r$/, "", v)
    sub(/[ \t]+#.*$/, "", v)
    gsub(/^[ \t]+|[ \t]+$/, "", v)
    if (v ~ /^".*"$/ || v ~ /^\047.*\047$/) v = substr(v, 2, length(v) - 2)
    return v
  }
  {
    line = $0
    if (NR == 1) { sub(/^\357\273\277/, "", line); crlf = ($0 ~ /\r$/) ? 1 : 0 }
    if (line ~ /^[ \t]*DOCKING_PRO_IMAGE[ \t]*=/) {
      v = line; sub(/^[^=]*=/, "", v)
      img_line = NR; img = clean(v)
    } else if (line ~ /^[ \t]*DOCKING_PRO_IMAGE_PIN[ \t]*=/) {
      v = line; sub(/^[^=]*=/, "", v); v = tolower(clean(v))
      pin = (v == "1" || v == "true" || v == "yes") ? 1 : 0
    }
  }
  END { printf "%d %d %d %s", img_line + 0, pin + 0, crlf + 0, img }
' "${ENV_FILE}")" || die "cannot read ${ENV_FILE}"

IMG_LINE="${SCAN%% *}"; SCAN="${SCAN#* }"
PIN="${SCAN%% *}"; SCAN="${SCAN#* }"
CRLF="${SCAN%% *}"
case "${SCAN}" in *" "*) OLD="${SCAN#* }" ;; *) OLD="" ;; esac

# Numeric dotted-version compare: prints -1, 0 or 1 (1.0.10 > 1.0.9).
vercmp() {
  awk -v a="$1" -v b="$2" 'BEGIN {
    na = split(a, x, "."); nb = split(b, y, ".")
    n = (na > nb) ? na : nb
    for (i = 1; i <= n; i++) {
      p = (i <= na) ? x[i] + 0 : 0; q = (i <= nb) ? y[i] + 0 : 0
      if (p < q) { print -1; exit }
      if (p > q) { print 1; exit }
    }
    print 0
  }'
}

if [ "${PIN}" = "1" ]; then
  say "DOCKING_PRO_IMAGE_PIN=1 in .env; leaving DOCKING_PRO_IMAGE=${OLD:-<unset>} unchanged."
  exit 0
fi

NEW=""
OLD_TAG="none"
if [ -z "${OLD}" ]; then
  NEW="docking-pro:${APP_VERSION}"
else
  REPO="${OLD%%:*}"
  X="${OLD#*:}"
  numeric=1
  case "${OLD}" in *:*) ;; *) numeric=0 ;; esac
  case "${X}" in ''|*[!0-9.]*|.*|*.|*..*) numeric=0 ;; esac
  case "${REPO}" in docking-pro|docking-pro-gpu) ;; *) numeric=0 ;; esac
  if [ "${numeric}" -ne 1 ]; then
    say "WARNING: DOCKING_PRO_IMAGE=${OLD} is not a docking-pro:<version> tag; left unchanged."
    exit 0
  fi
  case "$(vercmp "${X}" "${APP_VERSION}")" in
    0)
      say "DOCKING_PRO_IMAGE=${OLD} matches VERSION ${APP_VERSION}; unchanged."
      exit 0
      ;;
    1)
      say "WARNING: DOCKING_PRO_IMAGE=${OLD} is newer than VERSION ${APP_VERSION}; not downgrading."
      exit 0
      ;;
  esac
  NEW="${REPO}:${APP_VERSION}"
  OLD_TAG="${X}"
fi

if [ "${CHECK}" -eq 1 ]; then
  say "--check: would change DOCKING_PRO_IMAGE: ${OLD:-<unset>} -> ${NEW} (nothing written)."
  exit 0
fi

STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP_NAME=".env.pre-upgrade.${OLD_TAG}.${STAMP}"
BACKUP="${DIR%/}/${BACKUP_NAME}"
TMP="${DIR%/}/.env.set-env-image.$$"

# .env and its backup hold secrets: create both owner-only.
umask 077
trap 'rm -f "${TMP}"' EXIT
trap 'rm -f "${TMP}"; exit 2' HUP INT TERM

# Two upgrades in the same second: never overwrite an earlier backup.
n=1
while [ -e "${BACKUP}" ]; do
  BACKUP_NAME=".env.pre-upgrade.${OLD_TAG}.${STAMP}.${n}"
  BACKUP="${DIR%/}/${BACKUP_NAME}"
  n=$((n + 1))
done
cat "${ENV_FILE}" > "${BACKUP}" || die "could not write backup ${BACKUP_NAME}"

# Trailing newline? $(...) strips a final newline, so an empty result means the
# last byte is "\n" (or the file is empty).
LAST_BYTE="$(tail -c 1 "${ENV_FILE}" | od -An -c | tr -d ' ')"
HAS_NL=1
[ -n "${LAST_BYTE}" ] && [ "${LAST_BYTE}" != '\n' ] && HAS_NL=0

LC_ALL=C awk -v target="${IMG_LINE}" -v newline="DOCKING_PRO_IMAGE=${NEW}" \
  -v has_nl="${HAS_NL}" -v crlf="${CRLF}" '
  { lines[NR] = $0 }
  END {
    eol = crlf ? "\r\n" : "\n"
    for (i = 1; i <= NR; i++) {
      out = lines[i]
      if (i == target) out = newline ((lines[i] ~ /\r$/) ? "\r" : "")
      if (i < NR || has_nl) printf "%s\n", out
      else printf "%s", out
    }
    if (target == 0) {
      if (NR > 0 && !has_nl) printf "%s", eol
      printf "%s%s", newline, eol
    }
  }
' "${ENV_FILE}" > "${TMP}" || die "could not write ${TMP}"

chmod 600 "${TMP}" 2>/dev/null || true
mv -f "${TMP}" "${ENV_FILE}" || die "could not replace .env (backup kept: ${BACKUP_NAME})"
chmod 600 "${ENV_FILE}" "${BACKUP}" 2>/dev/null || true

if [ -z "${OLD}" ]; then
  say "DOCKING_PRO_IMAGE was not set; added ${NEW} (backup: ${BACKUP_NAME})"
else
  say "DOCKING_PRO_IMAGE: ${OLD} -> ${NEW} (backup: ${BACKUP_NAME})"
fi
exit 0

#!/usr/bin/env bash
# Start the Arene Docking API inside the WSL distro, with no Docker at all.
#
# Installed into the rootfs as /opt/arene/bin/serve (plan step 2, the `wsl`
# stage in Dockerfile.wsl). The desktop app launches it as
#
#   wsl.exe -d AreneDocking-<version> -u root --exec /opt/arene/bin/serve
#
# and polls /health, exactly as open.bat does on the Docker route. "Leave
# running" is the launcher's job: it wraps this in `setsid -f` (spike finding
# 3). This script never daemonises itself, so "Stop services" can end it by
# ending the child.
#
# WHY THIS FILE IS DULL ON PURPOSE
#
# docker-compose.customer.yml is the other way to start the same product. The
# two must agree on *which* environment variables reach the app, or a lab on
# WSL quietly behaves differently from a lab on Docker and nobody finds out
# until support does. So the compose `environment:` list is reproduced here in
# two machine-readable blocks, and tests/test_wsl_serve_parity.py fails loudly
# when either side gains or loses a name, a default, the memory cap or the run
# user. Edit compose, and that test tells you to edit this file.
#
#   * FIXED ENV    - what compose writes literally. Applied last, so neither
#                    the customer's .env nor the image's own ENV can change it.
#   * ALLOWLIST    - what compose takes from .env as `${NAME:-default}`. Only
#                    these names are read from .env, with compose's default
#                    when .env leaves one unset *or empty* (that is what `:-`
#                    means). Anything else in .env is logged and ignored, which
#                    is what compose does with it too.
#
# Three deliberate differences from compose, each tested:
#
#   1. DOCKING_PRO_API_BIND is 127.0.0.1 here, 0.0.0.0 in compose. Compose
#      needs 0.0.0.0 because Docker publishes the port from outside the
#      container; the host mapping is 127.0.0.1-only. There is no port
#      publishing in WSL -- Windows reaches a WSL 127.0.0.1 listener directly
#      in both NAT and mirrored mode (spike 4, 14) -- so binding 0.0.0.0 would
#      put the socket on interfaces the lab can see and leave only a firewall
#      default in front of it.
#   2. The environment serve inherits is NOT consulted. Compose substitution
#      would read the host shell's variables as well as .env; here the only
#      launcher is the desktop app, and honouring its environment would make
#      the app's settings depend on how it was started.
#   3. ARENE_* variables configure this script itself and never reach the app.
#
# Usage:
#   serve                 start the API (this is what the desktop runs)
#   serve --print-env     print the environment it would start the API with,
#                         and exit; the parity test runs this. It prints
#                         secrets from .env, so it is for support, not for a
#                         log that leaves the machine.
#   serve --status        exit 0 if the API started here is running, 3 if not
#   serve --stop          ask it to finish, as `docker compose stop` does:
#                         TERM, then KILL after 10 seconds
#   serve --log PATH      append stdout and stderr to PATH once started
#   serve --no-cgroup     skip the memory cap (debugging)
#   serve --help
#
# Error codes are the catalogue's (src/docking_pro/errors/catalogue.json); the
# desktop reads them back out of this script's output.

set -euo pipefail

# --- parity:fixed (docker-compose.customer.yml, service docking-pro-api) ------
# Compose writes these literally. DOCKING_PRO_API_BIND differs on purpose; see
# difference 1 in the header.
ARENE_FIXED_ENV='
DOCKING_PRO_ROOT=/app
MPLCONFIGDIR=/tmp/matplotlib
DOCKING_PRO_DEPLOY=customer
DOCKING_PRO_API_PORT=8000
DOCKING_PRO_API_BIND=127.0.0.1
'
# --- end parity:fixed ---------------------------------------------------------

# --- parity:allowlist ---------------------------------------------------------
# NAME=compose default. Read from .env, nowhere else.
ARENE_ALLOWLIST='
DOCKING_PRO_TIER=academic
DOCKING_PRO_UI=react
DOCKING_PRO_LICENSE_KEY=
DOCKING_PRO_AUDIT_HMAC_KEY=
DOCKING_PRO_API_KEY=
DOCKING_PRO_API_REQUIRE_KEY=1
DOCKING_PRO_HEALTH_SHOW_TIER=
DOCKING_PRO_UPDATE_CHECK=
DOCKING_PRO_UPDATE_MANIFEST_URL=
DOCKING_PRO_UPDATE_PUBLIC_KEY=
DOCKING_PRO_UPDATE_FOLLOW_MANIFEST_URL=
DOCKING_PRO_HELP_URL=
DOCKING_PRO_SUPPORT_EMAIL=
DOCKING_PRO_SUPPORT_URL=
DOCKING_PRO_CRASH_REPORT_URL=
DOCKING_PRO_REPORT_URL=
DOCKING_PRO_AUDIT_STRICT=
DOCKING_PRO_API_REDACT_JOBS=
DOCKING_PRO_STATION_ZIP_MAX_MB=
DOCKING_PRO_ESIGN_REAUTH_SECRET=
DOCKING_PRO_WEBHOOK_URL=
DOCKING_PRO_WEBHOOK_SECRET=
DOCKING_PRO_WEBHOOK_ALLOWLIST=
DOCKING_PRO_SCIM_TOKEN=
DOCKING_PRO_SCIM_PATH_PREFIX=
DOCKING_PRO_SCIM_DEFAULT_ROLE=
DOCKING_PRO_RETENTION_DAYS=
DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS=
DOCKING_PRO_ELN_ENABLED=
DOCKING_PRO_ELN_MAX_LIGANDS=
DOCKING_PRO_BENCHLING_BASE_URL=
DOCKING_PRO_BENCHLING_API_KEY=
DOCKING_PRO_BENCHLING_SCHEMA_ID=
DOCKING_PRO_BENCHLING_ASSAY_ID=
DOCKING_PRO_BENCHLING_PROJECT_ID=
DOCKING_PRO_DOTMATICS_BASE_URL=
DOCKING_PRO_DOTMATICS_API_TOKEN=
DOCKING_PRO_DOTMATICS_USER=
DOCKING_PRO_DOTMATICS_PASSWORD=
DOCKING_PRO_DOTMATICS_STUDY_ID=
DOCKING_PRO_DOTMATICS_PROJECT_ID=
DOCKING_PRO_DOTMATICS_ENDPOINT_PATH=
DOCKING_PRO_DOTMATICS_FIELD_MAP=
DOCKING_PRO_CDD_BASE_URL=
DOCKING_PRO_CDD_API_KEY=
DOCKING_PRO_CDD_VAULT_ID=
DOCKING_PRO_CDD_PROTOCOL_ID=
DOCKING_PRO_CDD_READOUT_DEFINITION=
DOCKING_PRO_LICENSE_SEATS=
DOCKING_PRO_LICENSE_JOBS_PER_MONTH=
DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON=
DOCKING_PRO_FORCE_DOWNGRADE=
DOCKING_PRO_SSO_ENABLED=
DOCKING_PRO_SSO_REDIRECT_URI=
DOCKING_PRO_SSO_BROWSER_REDIRECT_URI=
DOCKING_PRO_SSO_COOKIE_SECRET=
DOCKING_PRO_SSO_PROVIDER=
DOCKING_PRO_SSO_PROVIDERS=
DOCKING_PRO_SSO_BOOTSTRAP_ADMINS=
DOCKING_PRO_SSO_OKTA_CLIENT_ID=
DOCKING_PRO_SSO_OKTA_CLIENT_SECRET=
DOCKING_PRO_SSO_OKTA_SERVER_METADATA_URL=
DOCKING_PRO_SSO_GOOGLE_CLIENT_ID=
DOCKING_PRO_SSO_GOOGLE_CLIENT_SECRET=
DOCKING_PRO_SSO_GOOGLE_SERVER_METADATA_URL=
DOCKING_PRO_SSO_AZUREAD_CLIENT_ID=
DOCKING_PRO_SSO_AZUREAD_CLIENT_SECRET=
DOCKING_PRO_SSO_AZUREAD_SERVER_METADATA_URL=
GNINA_GPU=0
'
# --- end parity:allowlist -----------------------------------------------------

# --- parity:edition -----------------------------------------------------------
# The GPU edition is the same product from Dockerfile.gpu, started the same way.
# docker-compose.customer.gpu.yml differs from the CPU file in exactly these
# two places, so ARENE_EDITION=gpu does the same two things here.
ARENE_GPU_ALLOWLIST_OVERRIDES='
GNINA_GPU=1
'
ARENE_MEMORY_MAX_CPU=4G
ARENE_MEMORY_MAX_GPU=8G
# compose: user: "${DOCKING_PRO_UID:-1000}:${DOCKING_PRO_GID:-1000}"
ARENE_RUN_UID_DEFAULT=1000
ARENE_RUN_GID_DEFAULT=1000
# --- end parity:edition -------------------------------------------------------

# Catalogue codes this script can raise. Titles must match catalogue.json; a
# test holds them equal so the desktop and this script say the same thing.
ARENE_CODE_E1022='The Arene Docking runtime is not installed'
ARENE_CODE_E1023='The runtime failed to start'
ARENE_CODE_E1024='The data folder is not writable'

# Paths. Overridable so the tests can run this on a machine that is not a
# distro; the installed script uses the defaults.
ARENE_EDITION="${ARENE_EDITION:-cpu}"
ARENE_APP_ROOT="${ARENE_APP_ROOT:-/app}"
ARENE_DATA_ROOT="${ARENE_DATA_ROOT:-/var/lib/arene}"
ARENE_ENV_FILE="${ARENE_ENV_FILE:-${ARENE_DATA_ROOT}/.env}"
ARENE_IMAGE_ENV_FILE="${ARENE_IMAGE_ENV_FILE:-/etc/arene/env}"
ARENE_CGROUP_ROOT="${ARENE_CGROUP_ROOT:-/sys/fs/cgroup}"
ARENE_CGROUP_NAME="${ARENE_CGROUP_NAME:-arene-docking}"
ARENE_PYTHON="${ARENE_PYTHON:-python}"
ARENE_WSL_LIB="${ARENE_WSL_LIB:-/usr/lib/wsl/lib}"
ARENE_RUN_UID="${ARENE_RUN_UID:-${ARENE_RUN_UID_DEFAULT}}"
ARENE_RUN_GID="${ARENE_RUN_GID:-${ARENE_RUN_GID_DEFAULT}}"
# /run is a tmpfs, so a stale file never survives the distro being terminated.
ARENE_PID_FILE="${ARENE_PID_FILE:-/run/arene-serve.pid}"
ARENE_STOP_GRACE="${ARENE_STOP_GRACE:-10}"
# The data directories compose bind-mounts, plus the two the WSL route adds
# (.env lives beside them, and backups must survive a distro swap).
ARENE_DATA_DIRS="workspaces runs results config data backups"

print_env_only=0
no_cgroup=0
action=start
log_path="${ARENE_SERVE_LOG:-}"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --print-env) print_env_only=1 ;;
    --no-cgroup) no_cgroup=1 ;;
    --status) action=status ;;
    --stop) action=stop ;;
    --log) shift; log_path="${1:-}" ;;
    --log=*) log_path="${1#--log=}" ;;
    --help|-h)
      sed -n '2,60p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) echo "serve: unknown argument: $1" >&2; exit 2 ;;
  esac
  shift
done

say() { echo "[arene-serve] $*" >&2; }

die() {
  # die CODE detail...
  local code="$1"; shift
  local var="ARENE_CODE_${code}"
  local title="${!var:-}"
  if [ -z "${title}" ]; then
    say "${code}: ${*}"
  else
    say "${code}: ${title} | ${*}"
  fi
  exit 1
}

# ------------------------------------------------------- status and stop ----
# The desktop asks these before it starts or terminates anything. No ps or
# pgrep: the image has no procps, and a probe built on a missing tool reports
# "not running" for everything. /proc needs nothing installed.
serving_pid() {
  local pid
  [ -f "${ARENE_PID_FILE}" ] || return 1
  pid="$(cat "${ARENE_PID_FILE}" 2>/dev/null)"
  case "${pid}" in ''|*[!0-9]*) return 1 ;; esac
  # The pid may have been reused; both names are this script's, before and
  # after it execs the API.
  # 2>/dev/null comes first: a pid that has gone fails in the redirect itself.
  tr '\0' ' ' 2>/dev/null < "/proc/${pid}/cmdline" \
    | grep -qE 'docking_pro\.api\.server|/serve(\.sh)?( |$)' || return 1
  printf '%s' "${pid}"
}

if [ "${action}" = status ]; then
  if pid="$(serving_pid)"; then say "running, pid ${pid}"; exit 0; fi
  say "not running"
  exit 3
fi

if [ "${action}" = stop ]; then
  pid="$(serving_pid)" || { say "not running"; exit 0; }
  say "stopping pid ${pid}"
  kill -TERM "${pid}" 2>/dev/null || true
  waited=0
  while serving_pid >/dev/null; do
    if [ "${waited}" -ge "$(( ARENE_STOP_GRACE * 5 ))" ]; then
      say "still running after ${ARENE_STOP_GRACE}s; killing it"
      kill -KILL "${pid}" 2>/dev/null || true
      break
    fi
    sleep 0.2
    waited=$(( waited + 1 ))
  done
  rm -f "${ARENE_PID_FILE}"
  exit 0
fi

# Values are plain text in these blocks, so sed is enough and no eval of
# customer data happens anywhere in this script.
block() {
  # block NAME -> the NAME=VALUE lines of one parity block
  printf '%s\n' "$1" | sed '/^[[:space:]]*$/d'
}

names_of() { block "$1" | cut -d= -f1; }

value_of() {
  # value_of BLOCK NAME -> the block's value for NAME ("" when empty)
  printf '%s\n' "$1" | sed -n "s/^$2=//p" | head -n 1
}

# ---------------------------------------------------------------- image ENV --
# `docker export` drops the image's ENV (spike finding 1): without PATH,
# BABEL_LIBDIR, BABEL_DATADIR and P2RANK_HOME, Open Babel cannot find its
# plugins and P2Rank fails. CI writes them into /etc/arene/env from
# `docker image inspect` (scripts/wsl/write-image-env.sh).
if [ ! -f "${ARENE_IMAGE_ENV_FILE}" ]; then
  die E1022 "${ARENE_IMAGE_ENV_FILE} is missing; the rootfs was built or imported wrongly"
fi

image_env_names=""
while IFS= read -r line; do
  line="${line%$'\r'}"
  case "${line}" in ''|'#'*) continue ;; esac
  case "${line}" in *=*) ;; *) continue ;; esac
  key="${line%%=*}"
  case "${key}" in [A-Za-z_]*) ;; *) continue ;; esac
  export "${key}=${line#*=}"
  image_env_names="${image_env_names} ${key}"
done < "${ARENE_IMAGE_ENV_FILE}"

# ------------------------------------------------------------------- .env ----
# It is edited on Windows, so two things have to come off first: CRLF endings
# (spike finding 4) and the UTF-8 byte-order mark Notepad writes at the top of
# the file. A BOM makes the first variable's name read as
# "\xef\xbb\xbfDOCKING_PRO_..." and the line is then silently ignored, which
# on this route means a licence key that is in the file and not in the app.
env_file_lines() {
  [ -f "${ARENE_ENV_FILE}" ] || return 0
  sed -e '1s/^\xef\xbb\xbf//' -e 's/\r$//' "${ARENE_ENV_FILE}"
}

env_file_get() {
  # env_file_get NAME -> the .env value, or nothing when absent/empty
  env_file_lines \
    | sed -n "s/^[[:space:]]*\(export[[:space:]]\{1,\}\)\{0,1\}$1=//p" \
    | tail -n 1 \
    | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/"
}

env_file_names() {
  env_file_lines \
    | sed -n 's/^[[:space:]]*\(export[[:space:]]\{1,\}\)\{0,1\}\([A-Za-z_][A-Za-z0-9_]*\)=.*/\2/p'
}

allowlist="${ARENE_ALLOWLIST}"
memory_max="${ARENE_MEMORY_MAX_CPU}"
if [ "${ARENE_EDITION}" = "gpu" ]; then
  memory_max="${ARENE_MEMORY_MAX_GPU}"
  while IFS= read -r override; do
    [ -n "${override}" ] || continue
    okey="${override%%=*}"
    allowlist="$(printf '%s\n' "${allowlist}" | sed "s|^${okey}=.*|${override}|")"
  done <<EOF
$(block "${ARENE_GPU_ALLOWLIST_OVERRIDES}")
EOF
fi
memory_max="${ARENE_MEMORY_MAX:-${memory_max}}"

managed_names=""
set_managed() {
  export "$1=$2"
  managed_names="${managed_names} $1"
}

while IFS= read -r entry; do
  [ -n "${entry}" ] || continue
  key="${entry%%=*}"
  default="${entry#*=}"
  value="$(env_file_get "${key}")"
  # `${NAME:-default}`: unset *or empty* takes the default.
  [ -n "${value}" ] || value="${default}"
  set_managed "${key}" "${value}"
done <<EOF
$(block "${allowlist}")
EOF

# Last, so neither .env nor the image ENV can move them (the image sets
# DOCKING_PRO_API_BIND=0.0.0.0 itself).
while IFS= read -r entry; do
  [ -n "${entry}" ] || continue
  set_managed "${entry%%=*}" "${entry#*=}"
done <<EOF
$(block "${ARENE_FIXED_ENV}")
EOF

if [ "${ARENE_EDITION}" = "gpu" ]; then
  # Under WSL the Windows NVIDIA driver supplies libcuda at /usr/lib/wsl/lib;
  # there is no NVIDIA Container Toolkit to do it for us.
  case ":${LD_LIBRARY_PATH:-}:" in
    *":${ARENE_WSL_LIB}:"*) ;;
    *) export LD_LIBRARY_PATH="${ARENE_WSL_LIB}${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}" ;;
  esac
  managed_names="${managed_names} LD_LIBRARY_PATH"
fi

# Say what was ignored. Compose ignores these too -- it never passes a name
# that is not in its `environment:` list -- so this is a support aid, not a
# behaviour difference.
ignored=""
for name in $(env_file_names | sort -u); do
  case " $(names_of "${allowlist}" | tr '\n' ' ') " in
    *" ${name} "*) continue ;;
  esac
  case " $(names_of "${ARENE_FIXED_ENV}" | tr '\n' ' ') " in
    *" ${name} "*) ignored="${ignored} ${name}(fixed)" ; continue ;;
  esac
  ignored="${ignored} ${name}"
done
[ -z "${ignored}" ] || say "ignored, not passed to the API:${ignored}"

if [ "${print_env_only}" -eq 1 ]; then
  for name in ${managed_names}; do
    printf '%s=%s\n' "${name}" "${!name}"
  done | sort -u
  exit 0
fi

# --------------------------------------------------------------- pre-flight --
[ -d "${ARENE_APP_ROOT}" ] || die E1022 "${ARENE_APP_ROOT} is missing"
[ -d "${ARENE_DATA_ROOT}" ] \
  || die E1024 "${ARENE_DATA_ROOT} does not exist; the installer points it at the Windows data folder"
for dir in ${ARENE_DATA_DIRS}; do
  [ -d "${ARENE_DATA_ROOT}/${dir}" ] \
    || die E1024 "${ARENE_DATA_ROOT}/${dir} is missing"
  [ -w "${ARENE_DATA_ROOT}/${dir}" ] \
    || die E1024 "${ARENE_DATA_ROOT}/${dir} is not writable"
done

# ------------------------------------------------------------- memory cap ----
# compose: deploy.resources.limits.memory. No systemd and no compose here, so
# serve makes its own cgroup v2 group, caps it, and moves itself in before
# dropping privileges (spike result 10). Best effort: a PC where cgroup set-up
# fails still starts the API, uncapped and said so in the log.
to_bytes() {
  case "$1" in
    *G|*g) printf '%s' "$(( ${1%[Gg]} * 1024 * 1024 * 1024 ))" ;;
    *M|*m) printf '%s' "$(( ${1%[Mm]} * 1024 * 1024 ))" ;;
    *) printf '%s' "$1" ;;
  esac
}

apply_memory_cap() {
  local group="${ARENE_CGROUP_ROOT}/${ARENE_CGROUP_NAME}"
  [ -f "${ARENE_CGROUP_ROOT}/cgroup.controllers" ] || { say "no cgroup v2 at ${ARENE_CGROUP_ROOT}; memory cap not applied"; return 0; }
  grep -qw memory "${ARENE_CGROUP_ROOT}/cgroup.controllers" || { say "cgroup v2 has no memory controller; memory cap not applied"; return 0; }
  if ! grep -qw '+memory\|memory' "${ARENE_CGROUP_ROOT}/cgroup.subtree_control" 2>/dev/null; then
    echo '+memory' > "${ARENE_CGROUP_ROOT}/cgroup.subtree_control" 2>/dev/null \
      || { say "cannot enable the memory controller; memory cap not applied"; return 0; }
  fi
  mkdir -p "${group}" 2>/dev/null || { say "cannot create ${group}; memory cap not applied"; return 0; }
  echo "$(to_bytes "${memory_max}")" > "${group}/memory.max" 2>/dev/null \
    || { say "cannot write memory.max; memory cap not applied"; return 0; }
  echo "$$" > "${group}/cgroup.procs" 2>/dev/null \
    || { say "cannot join ${group}; memory cap not applied"; return 0; }
  say "memory capped at ${memory_max} (cgroup ${ARENE_CGROUP_NAME})"
}

if [ "${no_cgroup}" -eq 0 ] && [ "$(id -u)" = "0" ]; then
  apply_memory_cap
elif [ "${no_cgroup}" -eq 0 ]; then
  say "not root; memory cap not applied"
fi

# ------------------------------------------------------------------- start ---
if [ -n "${log_path}" ]; then
  mkdir -p "$(dirname "${log_path}")" 2>/dev/null || true
  exec >>"${log_path}" 2>&1
fi

cd "${ARENE_APP_ROOT}" || die E1023 "cannot enter ${ARENE_APP_ROOT}"
# exec keeps the pid, so this is the API's own.
echo "$$" > "${ARENE_PID_FILE}" 2>/dev/null || say "cannot write ${ARENE_PID_FILE}; --status and --stop will not see this run"
say "starting the API on ${DOCKING_PRO_API_BIND}:${DOCKING_PRO_API_PORT} (edition ${ARENE_EDITION}, $(cat VERSION 2>/dev/null || echo 'unknown version'))"

if [ "$(id -u)" = "0" ]; then
  command -v setpriv >/dev/null 2>&1 \
    || die E1023 "setpriv is missing from the rootfs; cannot drop to uid ${ARENE_RUN_UID}"
  exec setpriv --reuid "${ARENE_RUN_UID}" --regid "${ARENE_RUN_GID}" --clear-groups \
    "${ARENE_PYTHON}" -m docking_pro.api.server
fi

if [ "$(id -u)" != "${ARENE_RUN_UID}" ]; then
  say "running as uid $(id -u), not ${ARENE_RUN_UID}; files it writes may be owned by the wrong user"
fi
exec "${ARENE_PYTHON}" -m docking_pro.api.server

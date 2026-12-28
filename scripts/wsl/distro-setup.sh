#!/usr/bin/env bash
# Turn the customer runtime filesystem into the exportable WSL rootfs.
#
# This is the body of the `wsl` stage, Dockerfile.wsl (plan step 2), which
# runs it on top of the customer image; scripts/wsl/export-rootfs.sh
# --apply-setup builds that stage and exports it. It lives in a script rather
# than in RUN lines so that it can be read, reviewed and run on its own.
#
# It is idempotent: running it twice changes nothing.
#
# What it does, and why each part is needed:
#
#   user arene, uid/gid 1000   compose runs the API as "${DOCKING_PRO_UID:-1000}:
#                              ${DOCKING_PRO_GID:-1000}". The image has no such
#                              user, so Docker runs a bare numeric uid; WSL
#                              needs a real account to log in as.
#   /etc/wsl.conf              default user arene; systemd off (nothing here
#                              needs it, and it costs seconds of start-up);
#                              appendWindowsPath=false, which is the science
#                              parity one -- with Windows PATH appended, a
#                              lab's own obabel.exe or vina.exe can be found by
#                              shutil.which (the risk pipeline_utils.py already
#                              guards for docker exec).
#   /opt/arene/bin/serve       the launcher. See scripts/wsl/serve.sh.
#   /opt/arene/seed/{config,data}
#                              the Docker pack ships config/ and data/ and
#                              bind-mounts them over the image's own copies.
#                              There is no pack on this route, so the image's
#                              copies are kept aside and the installer seeds an
#                              empty data folder from them
#                              (scripts/wsl/init-data.sh).
#   /app/<dir> -> /var/lib/arene/<dir>
#                              the same five directories compose bind-mounts,
#                              plus backups. They point outside the distro
#                              because an upgrade swaps the whole distro:
#                              anything inside it is destroyed, which is
#                              FOLLOWUP-02 all over again.
#
# The symlinks dangle until the installer points /var/lib/arene at the Windows
# data folder. That is deliberate: this image is for exporting, not running.
#
# Dockerfile.wsl bind-mounts scripts/wsl and runs this with ARENE_SERVE_SRC and
# ARENE_INIT_SRC pointing into the mount, so no layer keeps a delivery copy.
# Its header says why the stage is a file of its own rather than
# `FROM runtime AS wsl` at the foot of the Dockerfile: there it would become
# the default build target and turn every Docker customer image into this one.

set -euo pipefail

ARENE_SERVE_SRC="${ARENE_SERVE_SRC:-}"
ARENE_INIT_SRC="${ARENE_INIT_SRC:-}"
ARENE_APP_ROOT="${ARENE_APP_ROOT:-/app}"
ARENE_DATA_ROOT="${ARENE_DATA_ROOT:-/var/lib/arene}"
ARENE_PREFIX="${ARENE_PREFIX:-/opt/arene}"
ARENE_USER="${ARENE_USER:-arene}"
ARENE_UID="${ARENE_UID:-1000}"
ARENE_GID="${ARENE_GID:-1000}"
# Must stay equal to the volumes in docker-compose.customer.yml, plus backups;
# tests/test_wsl_serve_parity.py holds them equal.
ARENE_DATA_DIRS="${ARENE_DATA_DIRS:-workspaces runs results config data backups}"
# Directories the image ships with content that the Docker pack shadows.
ARENE_SEED_DIRS="${ARENE_SEED_DIRS:-config data}"

say() { echo "[distro-setup] $*"; }

# -------------------------------------------------------------------- user --
if ! getent group "${ARENE_GID}" >/dev/null 2>&1; then
  groupadd -g "${ARENE_GID}" "${ARENE_USER}"
fi
if ! id -u "${ARENE_USER}" >/dev/null 2>&1; then
  useradd -u "${ARENE_UID}" -g "${ARENE_GID}" -m -s /bin/bash "${ARENE_USER}"
fi
say "user ${ARENE_USER} is $(id -u "${ARENE_USER}"):$(id -g "${ARENE_USER}")"

# ---------------------------------------------------------------- wsl.conf --
cat > /etc/wsl.conf <<'WSLCONF'
# Written by scripts/wsl/distro-setup.sh. Changing appendWindowsPath here
# changes which docking binaries the pipeline finds: leave it false.
[user]
default=arene

[boot]
systemd=false

[interop]
enabled=true
appendWindowsPath=false
WSLCONF
say "wrote /etc/wsl.conf (appendWindowsPath=false)"

# ------------------------------------------------------------------- serve --
mkdir -p "${ARENE_PREFIX}/bin" /etc/arene
[ -z "${ARENE_SERVE_SRC}" ] || install -m 0755 "${ARENE_SERVE_SRC}" "${ARENE_PREFIX}/bin/serve"
[ -z "${ARENE_INIT_SRC}" ] || install -m 0755 "${ARENE_INIT_SRC}" "${ARENE_PREFIX}/bin/init-data"
for tool in serve init-data; do
  [ -x "${ARENE_PREFIX}/bin/${tool}" ] \
    || { echo "[distro-setup] ${ARENE_PREFIX}/bin/${tool} is missing; pass ARENE_SERVE_SRC/ARENE_INIT_SRC or COPY them in" >&2; exit 1; }
done
say "serve and init-data installed under ${ARENE_PREFIX}/bin"

# -------------------------------------------------------------------- seed --
mkdir -p "${ARENE_PREFIX}/seed"
for dir in ${ARENE_SEED_DIRS}; do
  if [ -d "${ARENE_APP_ROOT}/${dir}" ] && [ ! -L "${ARENE_APP_ROOT}/${dir}" ] \
     && [ ! -d "${ARENE_PREFIX}/seed/${dir}" ]; then
    cp -a "${ARENE_APP_ROOT}/${dir}" "${ARENE_PREFIX}/seed/${dir}"
    say "kept ${dir}/ as a seed for first install"
  fi
done

# ---------------------------------------------------------------- symlinks --
for dir in ${ARENE_DATA_DIRS}; do
  target="${ARENE_APP_ROOT}/${dir}"
  if [ -L "${target}" ]; then
    continue
  fi
  if [ -e "${target}" ]; then
    rm -rf "${target}"
  fi
  ln -s "${ARENE_DATA_ROOT}/${dir}" "${target}"
done
say "linked ${ARENE_DATA_DIRS// /, } to ${ARENE_DATA_ROOT}"

# The app writes logs inside the distro, exactly as it does inside the
# container today; they are not customer data and an upgrade may lose them.
mkdir -p "${ARENE_APP_ROOT}/logs"
chown -R "${ARENE_UID}:${ARENE_GID}" "${ARENE_APP_ROOT}/logs" 2>/dev/null || true

say "done"

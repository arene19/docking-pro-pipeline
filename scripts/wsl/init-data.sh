#!/usr/bin/env bash
# Prepare the Windows data folder and point the distro at it. Run once, by the
# installer, inside the freshly imported distro as root:
#
#   wsl.exe -d AreneDocking-<version> -u root --exec \
#       /opt/arene/bin/init-data /mnt/c/Users/<user>/AppData/Local/AreneDocking/data
#
# Idempotent, so an upgrade that imports a new distro over the same data folder
# runs it again and keeps every run, result and workspace.
#
# The folder holds exactly what compose bind-mounts today, plus .env and
# backups. Nothing the customer owns lives inside the distro: an upgrade swaps
# the distro whole.

set -euo pipefail

data_dir="${1:-}"
if [ -z "${data_dir}" ]; then
  echo "Usage: $0 <path to the data folder, e.g. /mnt/c/Users/me/AppData/Local/AreneDocking/data>" >&2
  exit 2
fi

ARENE_DATA_ROOT="${ARENE_DATA_ROOT:-/var/lib/arene}"
ARENE_PREFIX="${ARENE_PREFIX:-/opt/arene}"
ARENE_UID="${ARENE_UID:-1000}"
ARENE_GID="${ARENE_GID:-1000}"
ARENE_DATA_DIRS="${ARENE_DATA_DIRS:-workspaces runs results config data backups}"
ARENE_SEED_DIRS="${ARENE_SEED_DIRS:-config data}"

say() { echo "[init-data] $*"; }

mkdir -p "${data_dir}"

for dir in ${ARENE_DATA_DIRS}; do
  mkdir -p "${data_dir}/${dir}"
done

# Seed the two directories the Docker pack ships, and only when empty: an
# upgrade must never write over a customer's edited config.
for dir in ${ARENE_SEED_DIRS}; do
  if [ -d "${ARENE_PREFIX}/seed/${dir}" ] && [ -z "$(ls -A "${data_dir}/${dir}" 2>/dev/null)" ]; then
    cp -a "${ARENE_PREFIX}/seed/${dir}/." "${data_dir}/${dir}/"
    say "seeded ${dir}/ from the image"
  fi
done

[ -f "${data_dir}/.env" ] || { : > "${data_dir}/.env"; chmod 600 "${data_dir}/.env" 2>/dev/null || true; }

# /var/lib/arene is a symlink to the Windows folder, so /app/<dir> -> it -> the
# folder. On /mnt/c chown is a no-op (no Unix metadata) and that is fine: the
# drvfs mount already gives the WSL user full access.
if [ -L "${ARENE_DATA_ROOT}" ]; then
  rm -f "${ARENE_DATA_ROOT}"
elif [ -d "${ARENE_DATA_ROOT}" ]; then
  rmdir "${ARENE_DATA_ROOT}" 2>/dev/null \
    || { echo "[init-data] ${ARENE_DATA_ROOT} exists and is not empty; refusing to replace it" >&2; exit 1; }
fi
ln -s "${data_dir}" "${ARENE_DATA_ROOT}"
say "${ARENE_DATA_ROOT} -> ${data_dir}"

case "${data_dir}" in
  /mnt/*) ;;  # a Windows folder: no Unix ownership to set
  *) chown -R "${ARENE_UID}:${ARENE_GID}" "${data_dir}" 2>/dev/null || true ;;
esac

for dir in ${ARENE_DATA_DIRS}; do
  [ -w "${ARENE_DATA_ROOT}/${dir}" ] || { echo "[init-data] E1024: The data folder is not writable | ${ARENE_DATA_ROOT}/${dir}" >&2; exit 1; }
done
say "done"

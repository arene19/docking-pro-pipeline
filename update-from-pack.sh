#!/usr/bin/env bash
# Arene Docking: update an install from a NEW release pack folder (Linux/macOS).
# Keeps .env (API key, license key, settings) and workspaces / runs / results /
# backups. config/ and data/ files you have are never overwritten (only new
# ones are added); config/ and .env are snapshotted to backups/ first. Loads
# the new image (and docking-pro-gpu-image.tar for GPU installs), then points
# DOCKING_PRO_IMAGE in .env at it (backup: .env.pre-upgrade.*), so
# ./start-desktop.sh runs the new version.
#
# Usage, from your install folder:
#   ./update-from-pack.sh /path/to/docking-pro-enterprise-v1.0.4
# Installs older than 1.0.4 have no ./update-from-pack.sh yet: run the new
# pack's copy from inside your install folder instead:
#   cd /path/to/your/install && /path/to/new-pack/update-from-pack.sh /path/to/new-pack
# An explicit install folder may be given as a second argument.
#
# Order matters: the image is loaded and checked BEFORE anything is stopped or
# copied, so a failed load leaves the current install running as before.
set -euo pipefail

# Everything runs inside main(): bash reads scripts while running them, and the
# copy step may overwrite this very file.
main() {
  local tag="[update-from-pack]"
  say() { printf '%s %s\n' "${tag}" "$*"; }
  die() { printf '%s ERROR: %s\n' "${tag}" "$*" >&2; exit 1; }

  if [[ $# -lt 1 || "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
    sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'
    [[ $# -ge 1 ]] && exit 0
    exit 1
  fi

  [[ -d "$1" ]] || die "pack folder not found: $1"
  local src self install
  src="$(cd "$1" && pwd -P)"
  self="$(cd "$(dirname "$0")" && pwd -P)"
  if [[ -n "${2:-}" ]]; then
    [[ -d "$2" ]] || die "install folder not found: $2"
    install="$(cd "$2" && pwd -P)"
  elif [[ "${self}" == "${src}" ]]; then
    # Running the new pack's own copy: the install is the current folder.
    install="$(pwd -P)"
  else
    install="${self}"
  fi

  local f
  for f in VERSION docker-compose.customer.yml docking-pro-image.tar; do
    [[ -f "${src}/${f}" ]] || die "not a valid pack folder: ${src} (missing ${f}). Nothing was changed."
  done
  [[ "${src}" != "${install}" ]] \
    || die "${src} is the install folder itself; pass the NEW pack folder. Nothing was changed."
  [[ -f "${install}/docker-compose.customer.yml" ]] \
    || die "${install} does not look like an Arene Docking install (no docker-compose.customer.yml). Run this from your install folder. Nothing was changed."

  local old_version new_version new_image new_gpu_image
  old_version="$(tr -d ' \t\r\n' < "${install}/VERSION" 2>/dev/null || true)"
  old_version="${old_version:-unknown}"
  new_version="$(tr -d ' \t\r\n' < "${src}/VERSION")"
  [[ -n "${new_version}" ]] || die "the pack's VERSION file is empty. Nothing was changed."
  new_image="docking-pro:${new_version}"
  new_gpu_image="docking-pro-gpu:${new_version}"

  cd "${install}"
  command -v docker >/dev/null 2>&1 || die "docker is not installed. Nothing was changed."
  docker info >/dev/null 2>&1 \
    || die "Docker is not reachable (start Docker, or try: sg docker -c '$0 $*'). Nothing was changed."

  say "Install: ${install}"
  say "Pack:    ${src} (${old_version} -> ${new_version})"

  # GPU installs run docking-pro-gpu:<VERSION>, which only the pack's
  # docking-pro-gpu-image.tar provides. set-env-image bumps a GPU tag to the new
  # VERSION, so load and check that image too, or stop before changing
  # anything. gpu_install: 2 = .env says GPU, 1 = a GPU image is loaded here
  # (./start.sh --gpu forces docking-pro-gpu:<VERSION>), 0 = CPU only.
  local env_image env_gpu gpu_install=0 gpu_reason="" gpu_tar="${src}/docking-pro-gpu-image.tar"
  env_image="$(env_value DOCKING_PRO_IMAGE)"
  env_gpu="$(env_value DOCKING_PRO_GPU)"
  if [[ "${env_image}" == docking-pro-gpu:* ]]; then
    gpu_install=2; gpu_reason=".env names ${env_image}"
  elif [[ "${env_gpu}" == "1" ]]; then
    gpu_install=2; gpu_reason=".env sets DOCKING_PRO_GPU=1"
  elif [[ -n "$(docker image ls -q docking-pro-gpu 2>/dev/null || true)" ]]; then
    gpu_install=1; gpu_reason="a docking-pro-gpu image is loaded on this computer"
  fi
  if [[ "${gpu_install}" -eq 2 && ! -f "${gpu_tar}" ]]; then
    die "this install runs the GPU image (${gpu_reason}), but the pack has no docking-pro-gpu-image.tar. After this update .env would name ${new_gpu_image}, which is not loaded, and the app would not start. Nothing was changed: this install still runs ${old_version}. Ask your vendor for the pack with docking-pro-gpu-image.tar."
  fi

  say "Loading ${new_image} (this can take a few minutes)..."
  if ! docker load -i "${src}/docking-pro-image.tar"; then
    die "docker load failed (see above). Nothing was changed: this install and its .env still run ${old_version}. Start it as usual with ./start-desktop.sh."
  fi
  if ! docker image inspect "${new_image}" >/dev/null 2>&1; then
    die "the pack's docking-pro-image.tar did not provide ${new_image}. Nothing was changed: this install still runs ${old_version}. Contact your vendor."
  fi
  if [[ "${gpu_install}" -ne 0 && -f "${gpu_tar}" ]]; then
    say "GPU install (${gpu_reason}): loading ${new_gpu_image} (this can take a few minutes)..."
    if ! docker load -i "${gpu_tar}"; then
      die "docker load of docking-pro-gpu-image.tar failed (see above). Nothing was changed: this install and its .env still run ${old_version}."
    fi
    if ! docker image inspect "${new_gpu_image}" >/dev/null 2>&1; then
      die "the pack's docking-pro-gpu-image.tar did not provide ${new_gpu_image}. Nothing was changed: this install still runs ${old_version}. Contact your vendor."
    fi
  fi

  # Snapshot what a customer may have edited before anything is stopped or
  # copied: config/ (bind-mounted as /app/config) and .env. Owner-only: .env
  # holds the API and license keys.
  local snap stamp
  stamp="$(date +%Y%m%d-%H%M%S)"
  snap="backups/pre-upgrade-${old_version}-${stamp}"
  while [[ -e "${snap}" ]]; do snap="${snap}-1"; done
  ( umask 077 && mkdir -p "${snap}" ) \
    || die "could not create ${snap} for a backup of config/ and .env. Nothing was changed."
  if [[ -d config ]]; then
    cp -pR config "${snap}/config" \
      || die "could not back up config/ to ${snap}. Nothing was changed."
  fi
  if [[ -f .env ]]; then
    ( umask 077 && cp .env "${snap}/.env" ) \
      || die "could not back up .env to ${snap}. Nothing was changed."
  fi

  say "Stopping services..."
  docker compose -f docker-compose.customer.yml down >/dev/null 2>&1 || true

  say "Copying app files (keeping .env, workspaces, runs, results, backups, and your config/ and data/ files)..."
  local excludes=(.env workspaces runs results backups .git)
  # config/ and data/ are bind-mounted into the container and may hold the
  # customer's edits: only files the install does not have yet are added.
  local merged=(config data)
  local copy_ok=1
  if command -v rsync >/dev/null 2>&1; then
    # --ignore-times: always copy; rsync's size+mtime quick check can skip a
    # same-size VERSION file stamped in the same second.
    local rs=(-a --ignore-times)
    for f in "${excludes[@]}"; do rs+=(--exclude "${f}"); done
    for f in "${merged[@]}"; do rs+=(--exclude "/${f}"); done
    rsync "${rs[@]}" "${src}/" "${install}/" || copy_ok=0
  else
    local entry name skip x
    shopt -s dotglob nullglob
    for entry in "${src}"/*; do
      name="$(basename "${entry}")"
      skip=0
      for x in "${excludes[@]}" "${merged[@]}"; do
        if [[ "${name}" == "${x}" ]]; then skip=1; fi
      done
      if [[ "${skip}" -eq 1 ]]; then continue; fi
      cp -a "${entry}" "${install}/" || copy_ok=0
    done
    shopt -u dotglob nullglob
  fi
  kept_files=()
  if [[ -d "${src}/config" ]]; then
    add_missing "${src}/config" config "pack-${new_version}" || copy_ok=0
  fi
  if [[ -d "${src}/data" ]]; then
    add_missing "${src}/data" data "" || copy_ok=0
  fi
  if [[ "${copy_ok}" -ne 1 ]]; then
    die "copying files failed. .env was not changed; some app files may already be new. Run this update again, or start the previous version with: docker compose -f docker-compose.customer.yml up -d"
  fi
  chmod +x start.sh start-desktop.sh stop-desktop.sh update-from-pack.sh \
    scripts/set-env-image.sh 2>/dev/null || true

  [[ -f scripts/set-env-image.sh ]] \
    || die "scripts/set-env-image.sh is missing from the pack, so .env was not updated. Set DOCKING_PRO_IMAGE=${new_image} in .env by hand."
  local sei_out
  if ! sei_out="$(sh scripts/set-env-image.sh "${install}" 2>&1)"; then
    printf '%s\n' "${sei_out}"
    die ".env could not be updated. Set DOCKING_PRO_IMAGE=${new_image} in .env by hand, then run ./start-desktop.sh."
  fi
  printf '%s\n' "${sei_out}"

  local backup cur_image
  backup="$(printf '%s\n' "${sei_out}" | sed -n 's/.*(backup: \(.*\))$/\1/p' | tail -n 1)"
  # Read only the DOCKING_PRO_IMAGE value; never print other .env values.
  cur_image="$(awk '/^[ \t]*DOCKING_PRO_IMAGE[ \t]*=/ { v = $0; sub(/^[^=]*=/, "", v); sub(/\r$/, "", v); img = v } END { print img }' .env 2>/dev/null || true)"
  cur_image="${cur_image:-(not set)}"

  echo ""
  if [[ -n "${backup}" ]]; then
    echo "Updated ${old_version} -> ${new_version}. Image: ${cur_image}. Your .env keys were kept (backup: ${backup})."
  else
    echo "Updated ${old_version} -> ${new_version}. Image: ${cur_image}. Your .env keys were kept."
  fi
  if [[ "${cur_image}" != "${new_image}" && "${cur_image}" != "${new_gpu_image}" ]]; then
    echo "Note: .env names ${cur_image}, not ${new_image} (see the message above)."
  fi
  echo "Proteins, ligands, and results were not overwritten."
  echo "Your config/ and data/ files were kept (snapshot of config/ and .env: ${snap})."
  for f in "${kept_files[@]+"${kept_files[@]}"}"; do
    echo "The new pack changes ${f}: yours was kept; the pack's copy is ${f}.pack-${new_version}."
  done
  if [[ "${gpu_install}" -eq 1 && ! -f "${gpu_tar}" ]]; then
    echo "Note: this pack has no docking-pro-gpu-image.tar, so ./start.sh --gpu needs ${new_gpu_image}, which is not loaded. Use ./start-desktop.sh or ./start.sh without --gpu, or ask your vendor for the GPU pack."
  fi
  # The image .env now names must be loaded, or the next launch fails.
  local cur_tar="docking-pro-image.tar"
  [[ "${cur_image}" == "${new_gpu_image}" ]] && cur_tar="docking-pro-gpu-image.tar"
  if [[ "${cur_image}" == "${new_image}" || "${cur_image}" == "${new_gpu_image}" ]] \
    && ! docker image inspect "${cur_image}" >/dev/null 2>&1; then
    die ".env names ${cur_image}, which is not loaded, so the app will not start. Load it with: docker load -i ${src}/${cur_tar}"
  fi
  echo "Now open the app: ./start-desktop.sh   (browser only / Mac: ./start.sh)"
}

# Last DOCKING_PRO_* value of key $1 in ./.env (quotes, CR and a trailing
# comment stripped). Prints only that value: .env holds the API and license keys.
env_value() {
  [[ -f .env ]] || return 0
  awk -v key="$1" '
    {
      line = $0; sub(/\r$/, "", line)
      if (line ~ "^[ \t]*" key "[ \t]*=") {
        v = line; sub(/^[^=]*=/, "", v); sub(/[ \t]+#.*$/, "", v)
        gsub(/^[ \t]+|[ \t]+$/, "", v)
        if (v ~ /^".*"$/ || v ~ /^\047.*\047$/) v = substr(v, 2, length(v) - 2)
        val = v
      }
    }
    END { print val }
  ' .env 2>/dev/null || true
}

# Copy into $2 every file under $1 that $2 does not have yet; never overwrite.
# With a suffix in $3, a file that exists in both and differs is kept, and the
# pack's copy is written next to it as <file>.<suffix> (listed in kept_files).
add_missing() {
  local s="$1" d="$2" suffix="$3" e n rc=0
  mkdir -p "${d}" || return 1
  shopt -s dotglob nullglob
  for e in "${s}"/*; do
    n="${e##*/}"
    if [[ -d "${e}" && ! -L "${e}" ]]; then
      add_missing "${e}" "${d}/${n}" "${suffix}" || rc=1
      shopt -s dotglob nullglob
    elif [[ ! -e "${d}/${n}" && ! -L "${d}/${n}" ]]; then
      cp -p "${e}" "${d}/${n}" || rc=1
    elif [[ -n "${suffix}" && -f "${d}/${n}" ]] && ! cmp -s "${e}" "${d}/${n}"; then
      cp -p "${e}" "${d}/${n}.${suffix}" || rc=1
      kept_files+=("${d}/${n}")
    fi
  done
  shopt -u dotglob nullglob
  return "${rc}"
}

main "$@"; exit $?

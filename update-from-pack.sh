#!/usr/bin/env bash
# Arene Docking: update an install from a NEW release pack folder (Linux/macOS).
# Keeps .env (API key, license key, settings) and workspaces / runs / results /
# backups. Loads the new image, then points DOCKING_PRO_IMAGE in .env at it
# (backup: .env.pre-upgrade.*), so ./start-desktop.sh runs the new version.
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
    sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'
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

  local old_version new_version new_image
  old_version="$(tr -d ' \t\r\n' < "${install}/VERSION" 2>/dev/null || true)"
  old_version="${old_version:-unknown}"
  new_version="$(tr -d ' \t\r\n' < "${src}/VERSION")"
  [[ -n "${new_version}" ]] || die "the pack's VERSION file is empty. Nothing was changed."
  new_image="docking-pro:${new_version}"

  cd "${install}"
  command -v docker >/dev/null 2>&1 || die "docker is not installed. Nothing was changed."
  docker info >/dev/null 2>&1 \
    || die "Docker is not reachable (start Docker, or try: sg docker -c '$0 $*'). Nothing was changed."

  say "Install: ${install}"
  say "Pack:    ${src} (${old_version} -> ${new_version})"
  say "Loading ${new_image} (this can take a few minutes)..."
  if ! docker load -i "${src}/docking-pro-image.tar"; then
    die "docker load failed (see above). Nothing was changed: this install and its .env still run ${old_version}. Start it as usual with ./start-desktop.sh."
  fi
  if ! docker image inspect "${new_image}" >/dev/null 2>&1; then
    die "the pack's docking-pro-image.tar did not provide ${new_image}. Nothing was changed: this install still runs ${old_version}. Contact your vendor."
  fi

  say "Stopping services..."
  docker compose -f docker-compose.customer.yml down >/dev/null 2>&1 || true

  say "Copying app files (keeping .env, workspaces, runs, results, backups)..."
  local excludes=(.env workspaces runs results backups .git)
  local copy_ok=1
  if command -v rsync >/dev/null 2>&1; then
    # --ignore-times: always copy; rsync's size+mtime quick check can skip a
    # same-size VERSION file stamped in the same second.
    local rs=(-a --ignore-times)
    for f in "${excludes[@]}"; do rs+=(--exclude "${f}"); done
    rsync "${rs[@]}" "${src}/" "${install}/" || copy_ok=0
  else
    local entry name skip x
    shopt -s dotglob nullglob
    for entry in "${src}"/*; do
      name="$(basename "${entry}")"
      skip=0
      for x in "${excludes[@]}"; do
        if [[ "${name}" == "${x}" ]]; then skip=1; fi
      done
      if [[ "${skip}" -eq 1 ]]; then continue; fi
      cp -a "${entry}" "${install}/" || copy_ok=0
    done
    shopt -u dotglob nullglob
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
  if [[ "${cur_image}" != "${new_image}" && "${cur_image}" != "docking-pro-gpu:${new_version}" ]]; then
    echo "Note: .env names ${cur_image}, not ${new_image} (see the message above)."
  fi
  echo "Proteins, ligands, and results were not overwritten."
  echo "Now open the app: ./start-desktop.sh   (browser only / Mac: ./start.sh)"
}

main "$@"; exit $?

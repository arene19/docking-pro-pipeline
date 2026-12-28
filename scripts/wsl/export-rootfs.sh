#!/usr/bin/env bash
# Export the WSL rootfs from the customer image (plan step 2).
#
#   scripts/wsl/export-rootfs.sh <image[:tag]> <output.tar.gz> [--apply-setup]
#
# `docker export` flattens a container, so the rootfs is built from a container
# of the image rather than from the image itself, and two things are added to
# that container before it is exported:
#
#   * /etc/arene/env -- the image's own ENV, which `docker export` drops
#     (spike finding 1). scripts/wsl/write-image-env.sh reads it back out of
#     `docker image inspect`.
#   * with --apply-setup, the `wsl` stage's own work
#     (scripts/wsl/distro-setup.sh): the arene user, /etc/wsl.conf, serve, the
#     seed and the data symlinks. Pass it when exporting from the plain
#     runtime image; leave it off once the Dockerfile's `wsl` stage has done
#     that at build time.
#
# Gzip -1 is what the installer ships: 3.35 GB of tar becomes about 1.34 GB,
# and `wsl --import` reads the .tar.gz directly on WSL 2.6.3 (spike result 2).
#
# The container is named arene-rootfs-export-$$ and removed on the way out,
# whatever happens.

set -euo pipefail

image="${1:-}"
out="${2:-}"
apply_setup=0
shift 2 2>/dev/null || true
for arg in "$@"; do
  case "${arg}" in
    --apply-setup) apply_setup=1 ;;
    *) echo "unknown argument: ${arg}" >&2; exit 2 ;;
  esac
done

if [ -z "${image}" ] || [ -z "${out}" ]; then
  echo "Usage: $0 <image[:tag]> <output.tar.gz> [--apply-setup]" >&2
  exit 2
fi

here="$(cd "$(dirname "$0")" && pwd)"
container="arene-rootfs-export-$$"
workdir="$(mktemp -d)"
cleanup() {
  docker rm -f "${container}" >/dev/null 2>&1 || true
  rm -rf "${workdir}"
}
trap cleanup EXIT INT TERM

say() { echo "[export-rootfs] $*"; }

# MSYS mangles container-side paths on Windows; these two keep docker cp and
# docker create honest from Git Bash.
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

# Those two switch the conversion off for EVERY argument, which is what the
# container side needs and what the host side must then do for itself: docker
# is a Windows program and cannot stat a path like /c/Users/... or /tmp/x. Pass
# host-side arguments through this and leave `container:/path` alone.
hostpath() {
  if command -v cygpath >/dev/null 2>&1; then cygpath -w "$1"; else printf '%s' "$1"; fi
}

bash "${here}/write-image-env.sh" "${image}" "${workdir}/arene-env"

if [ "${apply_setup}" -eq 1 ]; then
  # The container's own command does the set-up and then deletes the delivery
  # directory, so /tmp/arene never reaches the exported filesystem (serve lives
  # at /opt/arene/bin/serve, installed by distro-setup.sh).
  docker create --name "${container}" --entrypoint bash "${image}" \
    -c 'set -e; ARENE_SERVE_SRC=/tmp/arene/serve.sh ARENE_INIT_SRC=/tmp/arene/init-data.sh bash /tmp/arene/distro-setup.sh; rm -rf /tmp/arene' \
    >/dev/null
  docker cp "$(hostpath "${here}")" "${container}:/tmp/arene" >/dev/null
  say "running distro-setup.sh inside ${container}"
  docker start -a "${container}"
  [ "$(docker inspect -f '{{.State.ExitCode}}' "${container}")" = "0" ] \
    || { echo "[export-rootfs] distro-setup.sh failed inside ${container}" >&2; exit 1; }
else
  docker create --name "${container}" "${image}" >/dev/null
fi

docker cp "$(hostpath "${workdir}/arene-env")" "${container}:/etc/arene/env" >/dev/null
say "wrote /etc/arene/env into ${container}"

# `docker export` drops the image id as well as the ENV, and the release gate
# has to be able to prove that this rootfs and docking-pro-image.tar are the
# same build -- same binaries, same scores. So record it in the filesystem.
image_id="$(docker image inspect "${image}" --format '{{.Id}}')"
image_version="$(docker run --rm --entrypoint cat "${image}" /app/VERSION 2>/dev/null | tr -d '\r\n')"
image_build_mode="$(docker run --rm --entrypoint cat "${image}" /app/.docking_pro_build_mode 2>/dev/null | tr -d '\r\n')"
cat > "${workdir}/rootfs.json" <<JSON
{
  "image": "${image}",
  "image_id": "${image_id}",
  "version": "${image_version}",
  "build_mode": "${image_build_mode}",
  "exported_by": "scripts/wsl/export-rootfs.sh"
}
JSON
docker cp "$(hostpath "${workdir}/rootfs.json")" "${container}:/etc/arene/rootfs.json" >/dev/null
say "recorded ${image_id} in /etc/arene/rootfs.json"

mkdir -p "$(dirname "${out}")"
case "${out}" in
  *.gz) docker export "${container}" | gzip -1 > "${out}" ;;
  *)    docker export "${container}" > "${out}" ;;
esac

say "$(du -h "${out}" | cut -f1) -> ${out}"

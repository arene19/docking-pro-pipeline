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
#   * with --apply-setup, the `wsl` stage (Dockerfile.wsl), built on top of
#     <image> itself: the arene user, /etc/wsl.conf, serve, the seed and the
#     data symlinks (scripts/wsl/distro-setup.sh). Pass it when <image> is the
#     customer image you are releasing -- the normal case. Leave it off only to
#     export an image that is already a built `wsl` stage.
#
# Either way the rootfs records the id of <image>, the customer image, because
# that is what the release gate compares with docking-pro-image.tar. With
# --apply-setup the script refuses to export unless the built stage's layers
# begin with exactly <image>'s layers: proof that the stage sits on that image
# and not on another image that happened to carry its tag by build time.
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
repo="$(cd "${here}/../.." && pwd)"
container="arene-rootfs-export-$$"
stage_tag="arene-rootfs-stage:$$"
workdir="$(mktemp -d)"
cleanup() {
  docker rm -f "${container}" >/dev/null 2>&1 || true
  docker image rm "${stage_tag}" >/dev/null 2>&1 || true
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

# Pin the customer image by id before building anything on it.
base_id="$(docker image inspect "${image}" --format '{{.Id}}')"

if [ "${apply_setup}" -eq 1 ]; then
  say "building the wsl stage (Dockerfile.wsl) on ${image} (${base_id:0:19})"
  DOCKER_BUILDKIT=1 docker build -q \
    -f "$(hostpath "${repo}/Dockerfile.wsl")" \
    --build-arg "BASE_IMAGE=${image}" \
    -t "${stage_tag}" \
    "$(hostpath "${repo}")" >/dev/null
  # The stage must sit on exactly the image we pinned. Its layer list is that
  # image's list plus its own; anything else means the tag moved under us.
  base_layers="$(docker image inspect "${image}" --format '{{range .RootFS.Layers}}{{println .}}{{end}}')"
  stage_layers="$(docker image inspect "${stage_tag}" --format '{{range .RootFS.Layers}}{{println .}}{{end}}')"
  if [ "$(docker image inspect "${image}" --format '{{.Id}}')" != "${base_id}" ] \
     || [ "${stage_layers#"${base_layers}"}" = "${stage_layers}" ] \
     || [ "${stage_layers}" = "${base_layers}" ]; then
    echo "[export-rootfs] the wsl stage does not sit on ${image} (${base_id}); refusing to export" >&2
    exit 1
  fi
  say "the stage sits on ${image}: its first $(printf '%s' "${base_layers}" | grep -c .) layers are the image's own"
  docker create --name "${container}" "${stage_tag}" >/dev/null
else
  docker create --name "${container}" "${image}" >/dev/null
fi

docker cp "$(hostpath "${workdir}/arene-env")" "${container}:/etc/arene/env" >/dev/null
say "wrote /etc/arene/env into ${container}"

# `docker export` drops the image id as well as the ENV, and the release gate
# has to be able to prove that this rootfs and docking-pro-image.tar are the
# same build -- same binaries, same scores. So record it in the filesystem.
image_id="${base_id}"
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

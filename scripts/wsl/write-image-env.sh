#!/usr/bin/env bash
# Write the image's own ENV into the exportable rootfs as /etc/arene/env.
#
# `docker export` flattens a container's filesystem and drops the image's
# configuration with it (spike finding 1): PATH, BABEL_LIBDIR, BABEL_DATADIR,
# P2RANK_HOME, GNINA_GPU, PYTHONDONTWRITEBYTECODE, PYTHONUNBUFFERED,
# PYTEST_CACHE_DIR, DOCKING_PRO_ROOT, DOCKING_PRO_API_PORT and
# DOCKING_PRO_API_BIND are all in the image config, not in the rootfs. Without
# them Open Babel cannot find its plugins and P2Rank fails. So the release
# build reads them back out of `docker image inspect` and writes them to a file
# /opt/arene/bin/serve sources.
#
# Usage: scripts/wsl/write-image-env.sh <image[:tag]> <output-file>
#
# The file is written verbatim, one NAME=VALUE per line, in the image's own
# order. serve applies its fixed values *after* sourcing it, so the image's
# DOCKING_PRO_API_BIND=0.0.0.0 cannot reach the API on the WSL route.

set -euo pipefail

image="${1:-}"
out="${2:-}"
if [ -z "${image}" ] || [ -z "${out}" ]; then
  echo "Usage: $0 <image[:tag]> <output-file>" >&2
  exit 2
fi

command -v docker >/dev/null 2>&1 || { echo "docker is not installed" >&2; exit 2; }

mkdir -p "$(dirname "${out}")"
docker image inspect "${image}" --format '{{range .Config.Env}}{{println .}}{{end}}' \
  | sed -e 's/\r$//' -e '/^[[:space:]]*$/d' > "${out}"

[ -s "${out}" ] || { echo "image ${image} reported no Config.Env" >&2; exit 1; }

# The science tools break silently without these, so name them here rather
# than letting a changed Dockerfile ship a rootfs that cannot run Open Babel.
for required in PATH BABEL_LIBDIR BABEL_DATADIR P2RANK_HOME; do
  grep -q "^${required}=" "${out}" \
    || { echo "image ${image} has no ${required} in Config.Env" >&2; exit 1; }
done

echo "[write-image-env] $(wc -l < "${out}") variables from ${image} -> ${out}"

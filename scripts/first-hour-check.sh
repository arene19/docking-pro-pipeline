#!/usr/bin/env bash
# Boot the shipped image and walk the professor's first hour against it.
#   usage: scripts/first-hour-check.sh <image> [container-name]
# The driver (scripts/first_hour_check.py) runs INSIDE the container, so it
# talks to the API over the loopback the product itself uses and needs nothing
# installed on the host. Only that one file is mounted, read-only, at /tmp:
# nothing from this checkout's src/ reaches the image, which is the whole point
# of testing the thing that ships.
set -u
cd "$(dirname "${BASH_SOURCE[0]}")/.."
IMAGE="${1:?usage: $0 <image> [container-name]}"
NAME="${2:-first-hour-check-$$}"
docker image inspect "$IMAGE" >/dev/null 2>&1 || { echo "$IMAGE is not a local image" >&2; exit 2; }

KEY="fh-$$-${RANDOM}"
cid="$(docker run -d --name "$NAME" \
  -e DOCKING_PRO_DEPLOY=customer -e DOCKING_PRO_USE_PREBUILT=true \
  -e DOCKING_PRO_TIER="${FIRST_HOUR_TIER:-academic}" -e DOCKING_PRO_UI=react \
  -e DOCKING_PRO_API_KEY="$KEY" -e DOCKING_PRO_API_REQUIRE_KEY=1 \
  -e MPLCONFIGDIR=/tmp/matplotlib -e GNINA_GPU=0 \
  "$IMAGE")" || { echo "docker run failed" >&2; exit 2; }
trap 'docker rm -f "$cid" >/dev/null 2>&1 || true' EXIT INT TERM

echo "[first-hour] waiting for the API to answer /health ..."
healthy=0
for _ in $(seq 1 60); do
  if [ "$(docker inspect -f '{{.State.Running}}' "$cid" 2>/dev/null || echo false)" != "true" ]; then
    docker logs "$cid" 2>&1 | tail -n 30 >&2; echo "the container exited during boot" >&2; exit 2
  fi
  if docker exec "$cid" python -c "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3).status==200 else 1)" >/dev/null 2>&1; then
    healthy=1; break
  fi
  sleep 2
done
[ "$healthy" = 1 ] || { docker logs "$cid" 2>&1 | tail -n 30 >&2; echo "/health never answered 200" >&2; exit 2; }

# Git Bash rewrites a container-side /tmp/... path into a Windows path unless
# conversion is off, which is how the first real run of this script put the
# driver at "/app/C:/Users/.../first_hour_check.py" and failed to open it.
# With conversion off the HOST side must be a path Windows understands, so
# cygpath it; the container side is passed through untouched.
host_driver="$(cygpath -w scripts/first_hour_check.py 2>/dev/null || echo scripts/first_hour_check.py)"
MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' docker cp "$host_driver" "$cid:/tmp/first_hour_check.py" >/dev/null || exit 2
MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' docker exec \
  -e DOCKING_PRO_API_KEY="$KEY" \
  -e FIRST_HOUR_JOB_TIMEOUT_S="${FIRST_HOUR_JOB_TIMEOUT_S:-900}" \
  -e FIRST_HOUR_MAX_LIGANDS="${FIRST_HOUR_MAX_LIGANDS:-2}" \
  "$cid" python /tmp/first_hour_check.py
rc=$?
if [ "$rc" != 0 ]; then
  echo "[first-hour] container log, last 30 lines:" >&2
  docker logs "$cid" 2>&1 | tail -n 30 >&2
fi
exit "$rc"

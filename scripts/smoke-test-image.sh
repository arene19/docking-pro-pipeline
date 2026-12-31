#!/usr/bin/env bash
# Release gate: test the exact image that ships, before it is saved or pushed.
#
# Usage: scripts/smoke-test-image.sh <image> [container-name-prefix]
#
# Nothing from this checkout's src/ is mounted, so the image's own code, config,
# data and web/dist are what runs. Only tests/ is mounted (read-only); the
# image has none (.dockerignore). Three checks:
#   1. the image is a customer build of this checkout's VERSION, with web/dist;
#   2. a pytest smoke suite, run by the image's Python against the image's code;
#   3. the image's own CMD boots in the customer env and /health answers 200.
# Used by scripts/publish-image.sh (before docker save / push) and by CI on a
# customer-mode build. Exit 0 only when all three pass.
set -euo pipefail
cd "$(dirname "$0")/.."

# Every container below is named. The suite lock's first staleness condition is
# "no container carrying the holder's prefix", so an auto-named container makes a
# LIVE lock read STALE to a waiter -- which is how a second heavy leg lands in the
# middle of someone's gate. Callers pass their own prefix (merge-check.sh passes
# mc-<session tag>-smoke); $$ keeps a crashed run's leftover from colliding with
# the next one. Named at worst identifies a real holder; unnamed strands everyone.
CNAME="${2:-smoke-test-image}-$$"

TAG="[smoke-test-image]"
info() { printf '%s %s\n' "${TAG}" "$*"; }
fail() { printf '%s FAIL: %s\n' "${TAG}" "$*" >&2; exit 1; }

IMAGE="${1:-}"
[[ -n "${IMAGE}" ]] || fail "usage: $0 <image>"
docker image inspect "${IMAGE}" >/dev/null 2>&1 || fail "${IMAGE} is not a local image"
VERSION="$(tr -d ' \t\r\n' < VERSION)"

# Tests that exercise code the customer image runs and read nothing from the
# repo root (no launchers, docs or Dockerfiles), so they hold without a checkout.
SMOKE_TESTS=(
  tests/test_license_manager.py
  tests/test_tier_manager.py
  tests/test_customer_deploy_boot.py::test_production_academic_boots_without_signing_secret
  tests/test_customer_deploy_boot.py::test_production_rejects_license_secret
  tests/test_customer_deploy_boot.py::test_production_pro_without_license_key_starts_as_academic_and_says_why
  tests/test_customer_deploy_boot.py::test_production_pro_boots_with_valid_license
)

# ── 1. What the image is ─────────────────────────────────────────────────────
info "${IMAGE}: checking build mode, VERSION and web/dist..."
docker run --rm --network none --name "${CNAME}-mode" \
  -e EXPECT_VERSION="${VERSION}" "${IMAGE}" sh -c '
  mode="$(tr -d " \r\n" < /app/.docking_pro_build_mode 2>/dev/null || true)"
  [ "${mode}" = "customer" ] || { echo "build mode is \"${mode:-missing}\", not customer"; exit 1; }
  ver="$(tr -d " \t\r\n" < /app/VERSION 2>/dev/null || true)"
  [ "${ver}" = "${EXPECT_VERSION}" ] || { echo "/app/VERSION is \"${ver}\", this checkout is ${EXPECT_VERSION}"; exit 1; }
  [ -s /app/web/dist/index.html ] || { echo "/app/web/dist/index.html is missing or empty"; exit 1; }
  # The app itself, not just the file, must see the marker: with no deploy env
  # set, is_production_deploy() has to be True from the baked marker alone.
  python -c "import sys; from docking_pro.licensing.license_manager import is_production_deploy as p; sys.exit(0 if p() else 1)" \
    || { echo "the app does not detect its own customer build marker"; exit 1; }
' || fail "${IMAGE} is not a customer build of ${VERSION} with the React UI (see above)"

# ── 2. pytest smoke suite against the image's code ──────────────────────────
# tests/conftest.py puts /app/src (the image's code) first on sys.path.
# The image's baked marker is found at a fixed path whatever DOCKING_PRO_ROOT
# says (10#5), so the license and tier modules neutralise it in an autouse
# fixture and choose the deploy mode per test, as in the dev-image CI run; the
# real marker is covered by check 1 and the boot in check 3.
# DOCKING_PRO_TESTS_AGAINST_CUSTOMER_IMAGE=1 is the one opt-in past the
# tests/conftest.py session guard, which otherwise refuses to run the suite when
# is_production_deploy() is True (the usual cause: a tree mounted outside /app).
# Here production mode is the point, so only this docker run sets it.
info "${IMAGE}: running the pytest smoke suite inside the image (no source mounts)..."
# The host side of a -v must be a path the platform's Docker understands. From
# Git Bash a POSIX "$(pwd)" is mangled and the bind is DROPPED IN SILENCE: no
# mount, no host directory created, no error, docker run exits 0 and pytest
# then reports "file or directory not found: tests/test_license_manager.py",
# which reads exactly like the image lacking its tests. Verified 2026-12-29:
# /proc/self/mounts has no /app/tests line in that case, and cygpath'd it has
# 343 files. cygpath is absent on Linux and WSL, where "$(pwd)" is already right.
host_tests="$(cygpath -w "$(pwd)/tests" 2>/dev/null || echo "$(pwd)/tests")"
docker run --rm --network none --name "${CNAME}-pytest" \
  -v "${host_tests}:/app/tests:ro" \
  -e HOME=/tmp -e DOCKING_PRO_ROOT=/tmp/smoke-root -e PYTHONDONTWRITEBYTECODE=1 \
  -e DOCKING_PRO_TESTS_AGAINST_CUSTOMER_IMAGE=1 \
  "${IMAGE}" sh -c 'mkdir -p /tmp/smoke-root && cd /app && exec python -m pytest -q --tb=short -p no:cacheprovider "$@"' \
  smoke "${SMOKE_TESTS[@]}" \
  || fail "${IMAGE}: pytest smoke suite failed (see above)"

# ── 3. The image's own CMD boots in the customer env ────────────────────────
info "${IMAGE}: booting the API in the customer env..."
cid="$(docker run -d --name "${CNAME}-boot" \
  -e DOCKING_PRO_DEPLOY=customer -e DOCKING_PRO_USE_PREBUILT=true \
  -e DOCKING_PRO_TIER=academic -e DOCKING_PRO_UI=react \
  -e DOCKING_PRO_API_KEY="smoke-$$-${RANDOM}" -e DOCKING_PRO_API_REQUIRE_KEY=1 \
  -e MPLCONFIGDIR=/tmp/matplotlib -e GNINA_GPU=0 \
  "${IMAGE}")" || fail "${IMAGE}: docker run failed"
trap 'docker rm -f "${cid}" >/dev/null 2>&1 || true' EXIT
healthy=0
for _ in $(seq 1 60); do
  if [[ "$(docker inspect -f '{{.State.Running}}' "${cid}" 2>/dev/null || echo false)" != "true" ]]; then
    docker logs "${cid}" 2>&1 | tail -n 40 >&2 || true
    fail "${IMAGE}: the API container exited during boot (log above)"
  fi
  if docker exec "${cid}" python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).status == 200 else 1)" >/dev/null 2>&1; then
    healthy=1
    break
  fi
  sleep 2
done
if [[ "${healthy}" -ne 1 ]]; then
  docker logs "${cid}" 2>&1 | tail -n 40 >&2 || true
  fail "${IMAGE}: /health did not answer 200 within 120 s (log above)"
fi
info "PASS ${IMAGE}: customer build of ${VERSION}, smoke suite green, API boots in the customer env."

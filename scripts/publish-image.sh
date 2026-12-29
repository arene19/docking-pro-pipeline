#!/usr/bin/env bash
# Vendor script: build and optionally push the commercial Docker image.
set -euo pipefail
cd "$(dirname "$0")/.."

GPU_BUILD=0
PUSH="${1:-}"
BUNDLE_RELEASE=0
if [[ "${1:-}" == "--gpu" ]]; then
  GPU_BUILD=1
  PUSH="${2:-}"
  [[ "${3:-}" == "--bundle" ]] && BUNDLE_RELEASE=1
elif [[ "${1:-}" == "--bundle" ]]; then
  BUNDLE_RELEASE=1
  PUSH="${2:-}"
fi

VERSION="$(tr -d ' \n\r' < VERSION 2>/dev/null || echo "1.0.0")"

# DOCKING_PRO_BUILD_MODE=customer is baked into the image as a build-time
# marker (see Dockerfile/Dockerfile.gpu) so that is_production_deploy() can
# tell a genuine commercial build apart from a dev build even if a customer
# edits/deletes runtime env vars or compose file lines (H-06). This script is
# the *only* place that should ever pass customer as the build mode — never
# set it in docker-compose.yml, CI, or switch-tier.sh.
# Both Dockerfiles do `COPY web/dist ./web/dist` from the build context, and
# web/dist is gitignored (.gitignore: "dist/ web/dist"), so a fresh clone has
# nothing to copy: the GPU build fails outright, and a CPU build that finds a
# leftover dist from an earlier checkout bakes a stale UI into the image without
# saying so. The second case is the dangerous one, so build the bundle here
# rather than trusting whatever is on disk. Found while rebuilding the v1.0.4
# packs from a clean worktree on 2026-12-28, where the tree had no web/dist.
build_web_bundle() {
  if [[ "${SKIP_WEB_BUILD:-}" == "1" ]]; then
    if [[ ! -f web/dist/index.html ]]; then
      echo "[publish-image] ERROR: SKIP_WEB_BUILD=1 but web/dist/index.html does not exist." >&2
      echo "  There is no UI to copy into the image. Drop SKIP_WEB_BUILD and build it." >&2
      exit 1
    fi
    echo "[publish-image] WARN: SKIP_WEB_BUILD=1 — shipping web/dist as it stands, which may be stale" >&2
    return
  fi
  if ! command -v npm >/dev/null 2>&1 || ! command -v node >/dev/null 2>&1; then
    echo "[publish-image] ERROR: node and npm are required to build web/dist." >&2
    echo "  Install Node >= 22.19.0, or pass SKIP_WEB_BUILD=1 with a web/dist you trust." >&2
    exit 1
  fi
  # undici (a web dependency) requires Node >= 22.19.0. CI pins Node 24; a Node 20
  # box fails the web build with an engine error that reads like a network fault.
  local node_version node_floor="22.19.0"
  node_version="$(node --version 2>/dev/null | tr -d 'v \n\r')"
  if [[ -z "${node_version}" ]] || \
     [[ "$(printf '%s\n%s\n' "${node_floor}" "${node_version}" | sort -V | head -1)" != "${node_floor}" ]]; then
    echo "[publish-image] ERROR: Node ${node_version:-unknown} is too old; web/dist needs >= ${node_floor} (undici)." >&2
    exit 1
  fi
  echo "[publish-image] Building web/dist with Node ${node_version}..."
  ( cd web && npm ci && npm run build )
  if [[ ! -f web/dist/index.html ]]; then
    echo "[publish-image] ERROR: the web build finished but web/dist/index.html is missing." >&2
    echo "  Do not ship this image: it would serve no UI." >&2
    exit 1
  fi
}

build_web_bundle

if [[ "${GPU_BUILD}" -eq 1 ]]; then
  IMAGE="${DOCKING_PRO_IMAGE:-docking-pro-gpu:${VERSION}}"
  TAR_NAME="docking-pro-gpu-image.tar"
  echo "Building GPU image: ${IMAGE}"
  # Build and tag in one step. Do NOT retag from compose service name
  # `docking-pro` — that can overwrite a fresh GPU tag with an old CPU image.
  docker build -f Dockerfile.gpu --build-arg DOCKING_PRO_BUILD_MODE=customer -t "${IMAGE}" .
else
  IMAGE="${DOCKING_PRO_IMAGE:-docking-pro:${VERSION}}"
  TAR_NAME="docking-pro-image.tar"
  echo "Building CPU image: ${IMAGE}"
  # Compose warms the BuildKit cache; a direct `docker build -t` then ensures the
  # named tag actually points at the newly built image (BuildKit attestations can
  # leave an older docking-pro:TAG in place after compose-only builds).
  # 16#9: compose reads .env itself, so when .env pinned an older tag (say
  # DOCKING_PRO_IMAGE=docking-pro:1.0.2) this warm-up build tagged the NEW
  # customer-mode image with the OLD name, and a later rollback to that version
  # shipped the newer code. Build under the tag we are actually publishing.
  DOCKING_PRO_IMAGE="${IMAGE}" docker compose build --build-arg DOCKING_PRO_BUILD_MODE=customer
  docker build --build-arg DOCKING_PRO_BUILD_MODE=customer -t "${IMAGE}" .
fi

# Release gate: test THIS image (its own code, no source mounts) before it is
# saved or pushed. CI's pytest runs a dev-mode image with the checkout mounted
# over /app, so it never sees what ships.
if ! bash scripts/smoke-test-image.sh "${IMAGE}"; then
  echo "[publish-image] ERROR: ${IMAGE} failed scripts/smoke-test-image.sh; not saving or pushing it." >&2
  exit 1
fi

echo "Saving offline bundle: ${TAR_NAME}"
docker save "${IMAGE}" -o "${TAR_NAME}"
# Release gate: refuse to continue if the saved image carries a secret file or value.
python3 scripts/check_release_secrets.py "${TAR_NAME}" || {
  echo "[publish-image] ERROR: ${TAR_NAME} failed the secret check — do not ship it." >&2
  exit 1
}
# Fail loud if the tagged image is still an older build missing current features.
# Prefer `python` from PATH (venv); avoid `bash -lc` which drops Docker ENV PATH.
if ! docker run --rm "${IMAGE}" python -c "from docking_pro.licensing.tier_manager import Feature; assert hasattr(Feature, 'LIBRARY_PRESETS')"; then
  echo "[publish-image] ERROR: ${IMAGE} is missing Feature.LIBRARY_PRESETS — rebuild failed or tag is stale." >&2
  exit 1
fi
# Confirm production rejects signing private key (beta audit LIC-001).
if ! docker run --rm -e DOCKING_PRO_DEPLOY=customer -e DOCKING_PRO_TIER=academic \
  -e DOCKING_PRO_LICENSE_PRIVATE_KEY=should-fail \
  "${IMAGE}" python -c \
  "from docking_pro.licensing.license_manager import enforce_production_deploy, ProductionDeployError
try:
    enforce_production_deploy()
except ProductionDeployError as e:
    assert 'PRIVATE_KEY' in str(e)
else:
    raise SystemExit('expected ProductionDeployError for PRIVATE_KEY')"; then
  echo "[publish-image] ERROR: ${IMAGE} does not reject DOCKING_PRO_LICENSE_PRIVATE_KEY in production." >&2
  exit 1
fi
echo "Verified ${IMAGE} includes current feature set."
echo ""
echo "Customer setup:"
echo "  docker load -i ${TAR_NAME}"
echo "  # Use the shipped pack .env (do not cp .env.example over a licensed .env)"
echo "  DOCKING_PRO_USE_PREBUILT=true"
echo "  DOCKING_PRO_IMAGE=${IMAGE}"
echo "  DOCKING_PRO_TIER=pro   # Pro customers"
echo "  # Pro also requires (vendor generates):"
# Not piped into grep: the mint can refuse (no window, impossible date, past date),
# and a refusal inside a pipeline becomes an empty key with a zero exit rather than a
# visible error.
echo "  # DOCKING_PRO_LICENSE_KEY=\$(./scripts/generate-customer-license.sh pro 2027-12-31)"
echo "  ./start-desktop.sh     # recommended — native desktop window"
echo "  # or ./start.sh        # browser mode"

if [[ "${PUSH}" == "--push" && -n "${DOCKER_REGISTRY:-}" ]]; then
  REMOTE="${DOCKER_REGISTRY}/${IMAGE}"
  docker tag "${IMAGE}" "${REMOTE}"
  docker push "${REMOTE}"
  echo "Pushed to ${REMOTE}"
fi

if [[ "${BUNDLE_RELEASE}" -eq 1 ]]; then
  echo ""
  echo "Assembling customer release folder..."
  DOCKING_PRO_IMAGE="${IMAGE}" ./scripts/update-customer.sh "${VERSION}"
fi

echo "Done."

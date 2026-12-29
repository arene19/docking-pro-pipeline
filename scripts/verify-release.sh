#!/usr/bin/env bash
# One-command vendor release verification (pytest, compose resolver, desktop smoke).
set -euo pipefail
cd "$(dirname "$0")/.."

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'
pass() { echo -e "${GREEN}[verify-release] PASS${NC} $*"; }
fail() { echo -e "${RED}[verify-release] FAIL${NC} $*" >&2; exit 1; }
warn() { echo -e "${YELLOW}[verify-release] WARN${NC} $*"; }
info() { echo -e "${GREEN}[verify-release]${NC} $*"; }

ALLOW_SUBSET=0
for arg in "$@"; do
  case "${arg}" in
    --allow-subset) ALLOW_SUBSET=1 ;;
    -h|--help)
      echo "Usage: $0 [--allow-subset]"
      echo "  --allow-subset  accept the 4-file offline unit subset when neither Docker nor RDKit"
      echo "                  is available (otherwise that case fails: it is not a release check)"
      exit 0
      ;;
    *) fail "unknown option: ${arg}" ;;
  esac
done

info "Arene Docking release verification"
echo ""

VERSION="$(tr -d ' \n\r' < VERSION 2>/dev/null || echo "unknown")"
info "VERSION file: ${VERSION}"

# ── Compose resolver (DP-027) ────────────────────────────────────────────────
if [[ ! -f scripts/resolve-compose-file.py ]]; then
  fail "Missing scripts/resolve-compose-file.py"
fi
default_cf="$(python3 scripts/resolve-compose-file.py --root .)"
[[ "${default_cf}" == "docker-compose.yml" ]] || fail "Expected docker-compose.yml, got ${default_cf}"
pass "compose resolver default → ${default_cf}"

if [[ -f docker-compose.gpu.yml ]]; then
  gpu_cf="$(DOCKING_PRO_GPU=1 python3 scripts/resolve-compose-file.py --root .)"
  [[ "${gpu_cf}" == "docker-compose.gpu.yml" ]] || fail "GPU resolver returned ${gpu_cf}"
  pass "compose resolver GPU → ${gpu_cf}"
fi

# ── Required launch files ────────────────────────────────────────────────────
for f in start.sh start.bat docker-compose.yml docker-compose.customer.yml .env.example CUSTOMER_INSTALL.md; do
  [[ -f "${f}" ]] || fail "Missing required file: ${f}"
done
pass "customer launch files present"

# ── Desktop sync markers ─────────────────────────────────────────────────────
for f in desktop/src-tauri/src/lib.rs scripts/link-desktop-to-wsl.ps1 start-desktop-dev.vbs scripts/lib/compose-file.sh; do
  [[ -f "${f}" ]] || fail "Missing desktop/sync file: ${f}"
done
if grep -q 'resolve-compose-file.py' desktop/src-tauri/src/lib.rs; then
  pass "Tauri uses canonical compose resolver"
else
  warn "Tauri may be out of sync with compose resolver"
fi

# ── Unit tests ───────────────────────────────────────────────────────────────
# The full suite runs the way CI runs it: the dev image's docking-pro-api
# service with the whole checkout over /app (many tests read launchers, docs
# and Dockerfiles), so no running stack is needed. `docking-pro` is the
# Streamlit service behind profiles: ["streamlit"]; it never runs by default.
API_SERVICE="docking-pro-api"

_compose_service_cid() {
  local compose_file="$1"
  local service="${2:-${API_SERVICE}}"
  if [[ ! -f "${compose_file}" ]]; then
    return 1
  fi
  docker compose -f "${compose_file}" ps -q "${service}" 2>/dev/null | head -n1
}

_run_pytest_in_dev_image() {
  [[ -f docker-compose.yml ]] || return 1
  info "Running the full pytest suite in the dev image (docker-compose.yml ${API_SERVICE}, checkout over /app)..."
  mkdir -p workspaces runs results
  docker compose -f docker-compose.yml run --rm --no-deps \
    --user "$(id -u):$(id -g)" -v "$(pwd):/app" -e HOME=/tmp \
    "${API_SERVICE}" python -m pytest tests/ -q --tb=line -p no:cacheprovider \
    || fail "full pytest suite failed (docker dev image)"
  pass "full pytest suite (docker dev image)"
}

_run_subset_or_fail() {
  if [[ "${ALLOW_SUBSET}" -ne 1 ]]; then
    fail "$1, so the full pytest suite cannot run. Start Docker or install RDKit and run this again. (--allow-subset accepts the 4-file offline subset; that is not a release verification.)"
  fi
  warn "$1 — --allow-subset: running the offline unit subset only (NOT a full release verification)"
  ./scripts/verify-release-offline.sh
  warn "offline unit subset passed; the full suite did NOT run"
  SUBSET_ONLY=1
}

SUBSET_ONLY=0
if docker info &>/dev/null 2>&1 && [[ -f docker-compose.yml ]]; then
  _run_pytest_in_dev_image
elif command -v python3 &>/dev/null && python3 -c "from rdkit import Chem" 2>/dev/null; then
  info "Running pytest locally..."
  python3 -m pytest tests/ -q --tb=line -p no:cacheprovider || fail "full pytest suite failed (local)"
  pass "full pytest suite (local)"
else
  _run_subset_or_fail "Docker/RDKit unavailable"
fi

# ── Customer image (when a customer stack is up) ─────────────────────────────
# The image that ships is gated by scripts/publish-image.sh, which runs
# scripts/smoke-test-image.sh on it. A running customer stack gets the same.
if docker info &>/dev/null 2>&1; then
  cid="$(_compose_service_cid "docker-compose.customer.yml" "${API_SERVICE}" || true)"
  if [[ -n "${cid}" ]]; then
    deploy="$(docker exec "${cid}" printenv DOCKING_PRO_DEPLOY 2>/dev/null || true)"
    [[ "${deploy}" == "customer" ]] || fail "Customer container missing DOCKING_PRO_DEPLOY=customer (got: ${deploy:-<unset>})"
    image="$(docker inspect --format '{{.Config.Image}}' "${cid}")"
    info "Customer stack is up (${image}); testing that image..."
    bash scripts/smoke-test-image.sh "${image}" || fail "customer image ${image} failed scripts/smoke-test-image.sh"
    pass "customer stack verified (DOCKING_PRO_DEPLOY=customer, ${image} smoke-tested)"
  else
    warn "No docker-compose.customer.yml ${API_SERVICE} container running — customer image not checked here (publish-image.sh gates it)"
  fi
fi

# ── Desktop launch smoke (optional) ──────────────────────────────────────────
if docker info &>/dev/null 2>&1; then
  if [[ -x scripts/verify_desktop_launch.sh ]]; then
    info "Desktop compose + Streamlit health smoke..."
    ./scripts/verify_desktop_launch.sh
    pass "verify_desktop_launch.sh"
  else
    warn "verify_desktop_launch.sh missing or not executable — desktop smoke skipped"
  fi
else
  warn "Skipping desktop smoke — Docker not available"
fi

# ── Customer pack security asserts (when release/ present) ───────────────────
if [[ -x scripts/assert-customer-pack.sh ]]; then
  shopt -s nullglob
  packs=(release/docking-pro-*-v*/)
  shopt -u nullglob
  if ((${#packs[@]})); then
    for pack in "${packs[@]}"; do
      info "Asserting customer pack ${pack}..."
      ./scripts/assert-customer-pack.sh "${pack}"
    done
    pass "customer pack asserts"
  else
    warn "No release/docking-pro-*-v*/ packs — pack asserts skipped"
  fi
fi

echo ""
if [[ "${SUBSET_ONLY}" -eq 1 ]]; then
  warn "Release verification INCOMPLETE: only the offline unit subset ran (--allow-subset)."
  exit 0
fi
info "Release verification complete."

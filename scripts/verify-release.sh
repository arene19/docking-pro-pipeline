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
_compose_service_cid() {
  local compose_file="$1"
  local service="${2:-docking-pro}"
  if [[ ! -f "${compose_file}" ]]; then
    return 1
  fi
  docker compose -f "${compose_file}" ps -q "${service}" 2>/dev/null | head -n1
}

_run_pytest_in_compose() {
  local compose_file="$1"
  local label="$2"
  local cid
  cid="$(_compose_service_cid "${compose_file}" "docking-pro")"
  if [[ -z "${cid}" ]]; then
    return 1
  fi
  info "Running pytest inside ${label} container (${compose_file}, cid=${cid:0:12})..."
  docker exec "${cid}" python -m pytest tests/ -q --tb=line -p no:cacheprovider
  pass "full pytest suite (docker ${label})"
  return 0
}

if docker info &>/dev/null 2>&1; then
  if _run_pytest_in_compose "docker-compose.yml" "dev"; then
    :
  elif _run_pytest_in_compose "docker-compose.customer.yml" "customer"; then
    cid="$(_compose_service_cid "docker-compose.customer.yml" "docking-pro")"
    deploy="$(docker exec "${cid}" printenv DOCKING_PRO_DEPLOY 2>/dev/null || true)"
    [[ "${deploy}" == "customer" ]] || fail "Customer container missing DOCKING_PRO_DEPLOY=customer (got: ${deploy:-<unset>})"
    pass "customer stack verified (DOCKING_PRO_DEPLOY=customer)"
  elif command -v python3 &>/dev/null && python3 -c "from rdkit import Chem" 2>/dev/null; then
    info "Running pytest locally..."
    python3 -m pytest tests/ -q --tb=line -p no:cacheprovider
    pass "full pytest suite (local)"
  else
    warn "Docker stack not running — running offline unit subset"
    ./scripts/verify-release-offline.sh
    pass "offline unit subset"
  fi
elif command -v python3 &>/dev/null && python3 -c "from rdkit import Chem" 2>/dev/null; then
  info "Running pytest locally..."
  python3 -m pytest tests/ -q --tb=line -p no:cacheprovider
  pass "full pytest suite (local)"
else
  warn "Docker/RDKit unavailable — running offline unit subset"
  ./scripts/verify-release-offline.sh
  pass "offline unit subset"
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
info "Release verification complete."

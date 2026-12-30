#!/usr/bin/env bash
# Offline release verification when Docker is unavailable (unit tests only).
set -euo pipefail
cd "$(dirname "$0")/.."

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'
pass() { echo -e "${GREEN}[verify-release-offline] PASS${NC} $*"; }
warn() { echo -e "${YELLOW}[verify-release-offline] WARN${NC} $*"; }

warn "Docker not required — running fast unit tests only"

# Vendor-only. A customer pack ships this script but no tests/ directory, so a
# customer who runs it gets pytest's "file or directory not found" instead of an
# answer. Refuse loudly rather than exit 0: a vendor checkout that has lost
# tests/ must not read as a pass in the release path (scripts/release.sh ->
# verify-release.sh -> here).
if [[ ! -d tests ]]; then
  echo "[verify-release-offline] FAIL no tests/ directory here." >&2
  echo "  This is a vendor script: run it from a source checkout, not from an installed pack." >&2
  echo "  Nothing in an installed pack needs it; scripts/assert-customer-pack.sh is the pack's own check." >&2
  exit 2
fi

python3 -m pytest tests/test_compose_resolver.py tests/test_license_manager.py \
  tests/test_tier_manager.py tests/test_customer_deploy_boot.py -q --tb=line -p no:cacheprovider

pass "offline unit test subset"

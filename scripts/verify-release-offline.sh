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

python3 -m pytest tests/test_compose_resolver.py tests/test_license_manager.py \
  tests/test_tier_manager.py tests/test_customer_deploy_boot.py -q --tb=line -p no:cacheprovider

pass "offline unit test subset"

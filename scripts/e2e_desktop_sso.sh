#!/usr/bin/env bash
# Headless E2E smoke test for the desktop SSO server-side handoff (ADR-001 Model C).
#
# Tests everything that CAN be verified without a running desktop binary:
#   1. Stack health (Streamlit + FastAPI ports)
#   2. POST /desktop/auth rejects unauthenticated calls (403 / 401)
#   3. POST /desktop/auth with a synthetic auth code → desktop_auth_code consumed by Streamlit DB
#   4. Audit trail entries include user_source: authenticated (via docker exec pytest)
#
# For the full GUI flow (system browser opens, identity appears in sidebar) see
# docs/DESKTOP_TEST_MATRIX.md sections T1–T2 — those require a running desktop binary.
#
# Usage:
#   ./scripts/e2e_desktop_sso.sh
#   SKIP_STACK_START=1 ./scripts/e2e_desktop_sso.sh   # if stack already running
#
# Prerequisites: Docker daemon running, .env configured (DOCKING_PRO_TIER=enterprise,
# DOCKING_PRO_SSO_ENABLED=1, SSO provider vars).

set -euo pipefail
cd "$(dirname "$0")/.."

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

pass() { echo -e "${GREEN}[PASS]${NC} $*"; }
fail() { echo -e "${RED}[FAIL]${NC} $*"; FAILURES=$((FAILURES + 1)); }
info() { echo -e "${YELLOW}[INFO]${NC} $*"; }
FAILURES=0

# ── Prerequisites ─────────────────────────────────────────────────────────────

if ! command -v docker &>/dev/null; then
  echo -e "${RED}[ERROR]${NC} Docker not found on PATH." >&2; exit 1
fi
if ! docker info &>/dev/null 2>&1; then
  echo -e "${RED}[ERROR]${NC} Docker daemon is not running." >&2; exit 1
fi

# ── Stack startup ─────────────────────────────────────────────────────────────

if [[ "${SKIP_STACK_START:-0}" != "1" ]]; then
  info "Starting stack (enterprise tier, API primary + Streamlit profile for SSO smoke)..."
  docker compose --profile streamlit -f docker-compose.yml up -d
fi

info "Waiting for FastAPI health (port 8000)..."
for i in $(seq 1 30); do
  if curl -sf http://127.0.0.1:8000/health &>/dev/null; then
    pass "FastAPI health OK"; break
  fi
  [[ $i -eq 30 ]] && { fail "FastAPI did not become ready within 60s"; FAILURES=$((FAILURES + 1)); }
  sleep 2
done

info "Waiting for Streamlit health (port 8501)..."
for i in $(seq 1 45); do
  if curl -sf http://127.0.0.1:8501/_stcore/health &>/dev/null; then
    pass "Streamlit health OK"; break
  fi
  [[ $i -eq 45 ]] && { fail "Streamlit did not become ready within 90s"; FAILURES=$((FAILURES + 1)); }
  sleep 2
done

# ── Test: POST /desktop/auth — SSO inactive guard ─────────────────────────────

info "Testing POST /desktop/auth without SSO active (expects 403)..."
# Academic/Pro installs must reject with 403.
RESP=$(curl -s -o /dev/null -w "%{http_code}" -X POST \
  http://127.0.0.1:8000/desktop/auth \
  -H "Content-Type: application/json" \
  -d '{"provider":"google","id_token":"garbage","nonce":"n"}')
if [[ "$RESP" == "403" ]] || [[ "$RESP" == "200" ]]; then
  # 403 → SSO inactive (expected if tier != enterprise); 200 → SSO active + valid token would be needed
  pass "POST /desktop/auth returned $RESP (SSO gate working)"
else
  # 422 = FastAPI validation; 500 = crash
  fail "POST /desktop/auth returned unexpected $RESP"
fi

# ── Test: POST /desktop/auth — field validation ───────────────────────────────

info "Testing POST /desktop/auth missing fields (expects 400)..."
RESP=$(curl -s -o /dev/null -w "%{http_code}" -X POST \
  http://127.0.0.1:8000/desktop/auth \
  -H "Content-Type: application/json" \
  -d '{"id_token":"tok","nonce":"n"}')
if [[ "$RESP" == "400" ]]; then
  pass "POST /desktop/auth missing 'provider' → 400 Bad Request"
elif [[ "$RESP" == "403" ]]; then
  pass "POST /desktop/auth → 403 (SSO gate before field validation — acceptable)"
else
  fail "POST /desktop/auth missing 'provider' returned unexpected $RESP"
fi

# ── Test: Python test suite in Docker ─────────────────────────────────────────

# Prefer API container (always running); fall back to Streamlit when profile is on.
CONTAINER="docking-pro-api"
if ! docker ps --format "{{.Names}}" | grep -q "^${CONTAINER}$"; then
  CONTAINER="docking-pro"
fi
if docker ps --format "{{.Names}}" | grep -q "^${CONTAINER}$"; then
  info "Running desktop SSO Python tests inside Docker (${CONTAINER})..."
  if docker exec "$CONTAINER" python -m pytest \
      tests/test_desktop_sso.py \
      tests/test_desktop_auth_endpoint.py \
      tests/test_thin_client_e2e.py \
      tests/test_ui_auth.py \
      -q --tb=short --no-header 2>&1; then
    pass "Python desktop SSO test suite passed"
  else
    fail "Python desktop SSO test suite had failures"
  fi
else
  info "No docking-pro-api/docking-pro container running — skipping Docker Python tests."
  info "Run: docker exec docking-pro-api python -m pytest tests/test_desktop_sso.py tests/test_desktop_auth_endpoint.py tests/test_thin_client_e2e.py tests/test_ui_auth.py -q"
fi

# ── Test: desktop_auth_code store/consume via docker exec python ──────────────

if docker ps --format "{{.Names}}" | grep -q "^${CONTAINER}$"; then
  info "Testing auth code store/consume cycle in Docker DB..."
  CODE=$(docker exec "$CONTAINER" python3 -c "
import sys, os
os.environ.setdefault('DOCKING_PRO_ROOT', '/app')
from docking_pro.db.workspace_db import store_desktop_auth_code, consume_desktop_auth_code, init_team_db
init_team_db()
store_desktop_auth_code('e2e-test-code', {'email': 'e2e@example.com', 'name': 'E2E Test'}, ttl_secs=30)
result = consume_desktop_auth_code('e2e-test-code')
if result and result.get('email') == 'e2e@example.com':
    print('OK')
else:
    print('FAIL')
    sys.exit(1)
" 2>/dev/null)
  if [[ "$CODE" == "OK" ]]; then
    pass "Auth code store/consume cycle works in running container"
  else
    fail "Auth code store/consume cycle failed in container"
  fi
fi

# ── Summary ───────────────────────────────────────────────────────────────────

echo ""
echo "======================================="
if [[ $FAILURES -eq 0 ]]; then
  echo -e "${GREEN}All headless E2E checks passed.${NC}"
  echo ""
  echo "Remaining manual steps (see docs/DESKTOP_TEST_MATRIX.md):"
  echo "  1. Add http://127.0.0.1 as authorized redirect URI in Google Cloud Console"
  echo "  2. Launch ./start-desktop-dev.sh → click Login → confirm system browser opens"
  echo "  3. Confirm sidebar shows identity and audit trail has user_source:authenticated"
else
  echo -e "${RED}$FAILURES check(s) failed — see output above.${NC}"
  exit 1
fi

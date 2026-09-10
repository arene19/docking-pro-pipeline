#!/usr/bin/env bash
# Smoke test: dry-run validation inside Docker (requires running Docker daemon).
set -euo pipefail
cd "$(dirname "$0")/.."

docker_ok() { docker info &>/dev/null 2>&1; }
run_docker() {
  if docker_ok; then docker "$@";
  elif command -v sg &>/dev/null && sg docker -c "docker info" &>/dev/null 2>&1; then
    sg docker -c "docker $*"
  else
    echo "Docker not available — skip smoke test"
    exit 0
  fi
}

echo "[smoke] Running integration dry-run tests..."
run_docker compose run --rm --no-deps docking-pro \
  python -m pytest tests/test_integration_smoke.py tests/test_orchestrator_dry_run.py -q --tb=line -p no:cacheprovider

echo "[smoke] Running pipeline E2E verification..."
run_docker compose run --rm --no-deps \
  -e DOCKING_PRO_TIER=academic \
  -e MPLBACKEND=Agg \
  docking-pro \
  python /app/scripts/verify_pipeline_e2e.py

echo "[smoke] OK (full pytest suite runs in CI matrix job)"

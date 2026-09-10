#!/usr/bin/env bash
# Fix root-owned files created by Docker on WSL (run once if local mode fails).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
echo "Fixing ownership under ${ROOT} for user $(id -un)..."
sudo chown -R "$(id -u):$(id -g)" "${ROOT}/logs" "${ROOT}/workspaces" "${ROOT}/results" 2>/dev/null || true
echo "Done. Retry: ./run_local.sh or ./start.sh"

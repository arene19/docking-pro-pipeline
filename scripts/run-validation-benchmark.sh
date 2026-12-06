#!/usr/bin/env bash
# One command to reproduce the published redocking numbers in docs/VALIDATION.md.
#
#   ./scripts/run-validation-benchmark.sh                  # Vina + GNINA, 20 complexes
#   ./scripts/run-validation-benchmark.sh --limit 2        # quick smoke test
#   ./scripts/run-validation-benchmark.sh --engines vina   # Vina only
#
# Runs inside the docking-pro-api container because that is where every engine
# and prep tool is installed together (vina, gnina, Meeko, ADFR, PDBFixer,
# OpenBabel, fpocket). The WSL/host virtualenv has no GNINA, so a host run
# cannot produce the GNINA column.
#
# Artifacts land in workspaces/_validation_benchmark/benchmark/<set>/ on the
# host (the workspaces directory is bind-mounted), alongside results.json,
# results.csv and summary.md.
set -euo pipefail

CONTAINER="${DOCKING_PRO_CONTAINER:-docking-pro-api}"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ "${1:-}" == "--host" ]]; then
  shift
  echo "Running on the host virtualenv (no GNINA available there)."
  exec "${REPO_DIR}/.venv/bin/python" "${REPO_DIR}/scripts/run_validation_benchmark.py" "$@"
fi

if ! docker ps --format '{{.Names}}' | grep -qx "${CONTAINER}"; then
  echo "Container '${CONTAINER}' is not running." >&2
  echo "Start the app first (./start.sh or docker compose up -d), or pass --host to" >&2
  echo "run on the host virtualenv without GNINA." >&2
  exit 1
fi

ARGS=("$@")
if [[ ${#ARGS[@]} -eq 0 ]]; then
  ARGS=(--engines vina,gnina)
fi

# Always start from a clean benchmark workspace. Leftover state from a previous
# run has been observed to change a complex's RMSD at identical settings, so a
# published number must come from a clean workspace. This only clears the
# benchmark's own derived artifacts, never a user project.
ARGS=(--fresh "${ARGS[@]}")

# DOCKING_PRO_TIER=enterprise: GNINA is a licensed feature, and the benchmark
# has to be able to exercise every engine the product ships.
exec docker exec \
  -e DOCKING_PRO_TIER=enterprise \
  -e MPLCONFIGDIR=/tmp/matplotlib \
  "${CONTAINER}" \
  /opt/venv/bin/python /app/scripts/run_validation_benchmark.py \
  --workspace /app/workspaces/_validation_benchmark \
  "${ARGS[@]}"

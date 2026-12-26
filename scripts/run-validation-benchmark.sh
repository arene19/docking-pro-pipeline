#!/usr/bin/env bash
# One command to reproduce the published numbers in docs/VALIDATION.md.
#
# Two benchmarks live behind this script:
#
#   docking power   — can the app put a known ligand in the right place?
#                     Redocks co-crystal ligands and measures pose RMSD.
#   screening power — do known binders out-rank property-matched presumed
#                     non-binders? Measures ROC-AUC, EF@1%, EF@5% and BEDROC.
#
#   ./scripts/run-validation-benchmark.sh                   # docking power, 20 complexes;
#                                                           # Vina, plus GNINA when the
#                                                           # container is the GPU edition
#   ./scripts/run-validation-benchmark.sh --limit 2         # quick smoke test
#   ./scripts/run-validation-benchmark.sh --engines vina    # Vina only
#
#   ./scripts/run-validation-benchmark.sh --screening                  # screening power, full set
#   ./scripts/run-validation-benchmark.sh --screening --targets cdk2   # one target
#   ./scripts/run-validation-benchmark.sh --screening --limit 40       # cut-down; NOT publishable
#
# Everything after --screening is passed to scripts/run_screening_benchmark.py;
# everything else is passed to scripts/run_validation_benchmark.py. Both take
# --engines, so neither benchmark is tied to a particular scoring function.
#
# Runs inside the docking-pro-api container because that is where every engine
# and prep tool is installed together (vina, Meeko, ADFR, PDBFixer, OpenBabel,
# fpocket; gnina only in the GPU edition). The WSL/host virtualenv has no
# GNINA, so a host run cannot produce the GNINA column either.
#
# Artifacts land in workspaces/_validation_benchmark/ on the host (the
# workspaces directory is bind-mounted): benchmark/<set>/ for docking power,
# screening/<set>/ for screening power, each with results.json, results.csv
# and summary.md.
set -euo pipefail

CONTAINER="${DOCKING_PRO_CONTAINER:-docking-pro-api}"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

MODE="redocking"
RUNNER="scripts/run_validation_benchmark.py"
HOST_RUN=0
PASSTHROUGH=()

for arg in "$@"; do
  case "${arg}" in
    --screening)
      MODE="screening"
      RUNNER="scripts/run_screening_benchmark.py"
      ;;
    --host)
      HOST_RUN=1
      ;;
    *)
      PASSTHROUGH+=("${arg}")
      ;;
  esac
done

if [[ ${HOST_RUN} -eq 1 ]]; then
  echo "Running on the host virtualenv (no GNINA available there)."
  exec "${REPO_DIR}/.venv/bin/python" "${REPO_DIR}/${RUNNER}" "${PASSTHROUGH[@]+"${PASSTHROUGH[@]}"}"
fi

if ! docker ps --format '{{.Names}}' | grep -qx "${CONTAINER}"; then
  echo "Container '${CONTAINER}' is not running." >&2
  echo "Start the app first (./start.sh or docker compose up -d), or pass --host to" >&2
  echo "run on the host virtualenv without GNINA." >&2
  exit 1
fi

ARGS=("${PASSTHROUGH[@]+"${PASSTHROUGH[@]}"}")

# Default engine selection, for either benchmark. GNINA ships only in the GPU
# edition (GNINA_GPU=1); the CPU image has none, so asking for it there buys a
# column of load-time failures.
if ! printf '%s\n' "${ARGS[@]+"${ARGS[@]}"}" | grep -q -- '--engines'; then
  if [[ "$(docker exec "${CONTAINER}" printenv GNINA_GPU 2>/dev/null || true)" == "1" ]]; then
    ARGS+=(--engines vina,gnina)
  else
    ARGS+=(--engines vina)
  fi
fi

# Always start from a clean benchmark workspace. Leftover state from a previous
# run has been observed to change a complex's RMSD at identical settings, so a
# published number must come from a clean workspace. This only clears the
# benchmark's own derived artifacts, never a user project.
ARGS=(--fresh "${ARGS[@]}")

echo "Mode: ${MODE} (${RUNNER})"

# DOCKING_PRO_TIER=enterprise: GNINA is a licensed feature, the Benchmark pack
# that computes the enrichment metrics is Pro+, and the benchmark has to be
# able to exercise every engine the product ships.
exec docker exec \
  -e DOCKING_PRO_TIER=enterprise \
  -e MPLCONFIGDIR=/tmp/matplotlib \
  -e MPLBACKEND=Agg \
  "${CONTAINER}" \
  /opt/venv/bin/python "/app/${RUNNER}" \
  --workspace /app/workspaces/_validation_benchmark \
  "${ARGS[@]}"

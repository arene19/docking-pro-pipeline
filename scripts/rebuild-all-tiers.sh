#!/usr/bin/env bash
# Build one Docker image and assemble Academic, Pro, and Enterprise customer bundles.
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="$(tr -d ' \n\r' < VERSION 2>/dev/null || echo "1.0.4")"
BROWSER_ONLY=0
WITH_GPU=1
MAINTENANCE_END=""

for arg in "$@"; do
  case "$arg" in
    --browser-only) BROWSER_ONLY=1 ;;
    --no-gpu) WITH_GPU=0 ;;
    --with-gpu) WITH_GPU=1 ;;
    --maintenance-end=*) MAINTENANCE_END="${arg#--maintenance-end=}" ;;
    --help|-h)
      echo "Usage: $0 [--browser-only] [--no-gpu|--with-gpu] --maintenance-end=YYYY-MM-DD|+12m"
      echo ""
      echo "Builds docking-pro:${VERSION} once, then release/docking-pro-{academic,pro,enterprise}-v${VERSION}/"
      echo "GPU image tar is included by default (--with-gpu) for Pro/Enterprise; pass --no-gpu to skip."
      exit 0
      ;;
    *)
      VERSION="${arg}"
      ;;
  esac
done

extra=()
[[ "${BROWSER_ONLY}" -eq 1 ]] && extra+=(--browser-only)
[[ "${WITH_GPU}" -eq 1 ]] && extra+=(--with-gpu)
# Passed through only when set: update-customer.sh cuts the packs and owns the
# refusal, so an absent flag must reach it as an absent flag rather than as an
# empty value it would have to special-case.
[[ -n "${MAINTENANCE_END}" ]] && extra+=("--maintenance-end=${MAINTENANCE_END}")

./scripts/update-customer.sh "${VERSION}" --all-tiers "${extra[@]}"

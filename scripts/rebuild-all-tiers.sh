#!/usr/bin/env bash
# Build one Docker image and assemble Academic, Pro, and Enterprise customer bundles.
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="$(tr -d ' \n\r' < VERSION 2>/dev/null || echo "1.0.2")"
BROWSER_ONLY=0
WITH_GPU=1

for arg in "$@"; do
  case "$arg" in
    --browser-only) BROWSER_ONLY=1 ;;
    --no-gpu) WITH_GPU=0 ;;
    --with-gpu) WITH_GPU=1 ;;
    --help|-h)
      echo "Usage: $0 [--browser-only] [--no-gpu|--with-gpu]"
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

./scripts/update-customer.sh "${VERSION}" --all-tiers "${extra[@]}"

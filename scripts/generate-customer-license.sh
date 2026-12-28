#!/usr/bin/env bash
# Generate a signed DOCKING_PRO_LICENSE_KEY for customer Pro/Enterprise bundles.
# Vendor-only — do not ship this script in customer release packs.
set -euo pipefail
cd "$(dirname "$0")/.."

TIER="${1:-pro}"
EXPIRY="${2:-2099-12-31}"

case "${TIER}" in
  pro|enterprise) ;;
  *)
    echo "Usage: $0 [pro|enterprise] [maintenance-end-YYYY-MM-DD]" >&2
    exit 1
    ;;
esac

# The signing key lives in vendor.env only. There is no HMAC fallback any more:
# its default secret shipped inside src/, so HMAC keys were customer-mintable.
if [[ -f vendor.env ]]; then
  # shellcheck disable=SC1091
  set -a
  source vendor.env
  set +a
fi

if [[ -z "${DOCKING_PRO_LICENSE_PRIVATE_KEY:-}" ]]; then
  echo "Set DOCKING_PRO_LICENSE_PRIVATE_KEY in vendor.env (copy from vendor.env.example)." >&2
  exit 1
fi

export DOCKING_PRO_LICENSE_PRIVATE_KEY
KEY="$(PYTHONPATH=src python3 -c "
from docking_pro.licensing.license_manager import generate_license_key
from docking_pro.licensing.tier_manager import ProductTier
print(generate_license_key(ProductTier('${TIER}'), expiry='${EXPIRY}'))
")"

echo "DOCKING_PRO_TIER=${TIER}"
echo "DOCKING_PRO_LICENSE_KEY=${KEY}"
echo ""
echo "Add DOCKING_PRO_LICENSE_KEY to the customer .env only."
echo "Do NOT ship DOCKING_PRO_LICENSE_PRIVATE_KEY to customers."
echo "The tier is perpetual; ${EXPIRY} only ends the update (maintenance) window."

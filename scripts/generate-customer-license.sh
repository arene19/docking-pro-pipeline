#!/usr/bin/env bash
# Generate a signed DOCKING_PRO_LICENSE_KEY for customer Pro/Enterprise bundles.
# Vendor-only — do not ship this script in customer release packs.
set -euo pipefail
cd "$(dirname "$0")/.."

TIER="${1:-pro}"
# No default. This used to be "${2:-2099-12-31}", so every key minted without a
# second argument carried a 75-year maintenance window -- and because this script
# PASSES an expiry, making the Python parameter required would not have caught it.
# The window is a commercial decision and belongs to whoever cuts the key.
EXPIRY="${2:-}"

case "${TIER}" in
  pro|enterprise) ;;
  *)
    echo "Usage: $0 pro|enterprise MAINTENANCE_END_YYYY-MM-DD" >&2
    exit 1
    ;;
esac

if [[ -z "${EXPIRY}" ]]; then
  echo "[generate-customer-license] ERROR: the maintenance-window end date is required." >&2
  echo "  Usage: $0 ${TIER} YYYY-MM-DD" >&2
  echo "  It is the last date on which this customer may install a NEW release." >&2
  echo "  ${TIER^} features themselves never expire: the tier comes from the signature." >&2
  exit 2
fi
if [[ ! "${EXPIRY}" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
  echo "[generate-customer-license] ERROR: maintenance end must be YYYY-MM-DD, got '${EXPIRY}'" >&2
  exit 2
fi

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

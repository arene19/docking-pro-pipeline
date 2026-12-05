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
    echo "Usage: $0 [pro|enterprise] [expiry-YYYY-MM-DD]" >&2
    exit 1
    ;;
esac

# Prefer vendor.env (private key). Fall back to .env for legacy HMAC secret.
if [[ -f vendor.env ]]; then
  # shellcheck disable=SC1091
  set -a
  source vendor.env
  set +a
fi
if [[ -z "${DOCKING_PRO_LICENSE_PRIVATE_KEY:-}" && -z "${DOCKING_PRO_LICENSE_SECRET:-}" && -f .env ]]; then
  # .env is the Windows checkout (CRLF). Strip CR in a temp copy; do not rewrite .env.
  # shellcheck disable=SC1091
  set -a
  source <(sed 's/\r$//' .env)
  set +a
fi

if [[ -z "${DOCKING_PRO_LICENSE_PRIVATE_KEY:-}" ]]; then
  if [[ -z "${DOCKING_PRO_LICENSE_SECRET:-}" ]]; then
    echo "Set DOCKING_PRO_LICENSE_PRIVATE_KEY in vendor.env (copy from vendor.env.example)." >&2
    exit 1
  fi
  if [[ "${DOCKING_PRO_LICENSE_SECRET}" == "docking-pro-dev-secret" ]]; then
    echo "DOCKING_PRO_LICENSE_SECRET is still the hardcoded dev default." >&2
    echo "Prefer DOCKING_PRO_LICENSE_PRIVATE_KEY in vendor.env." >&2
    exit 1
  fi
  echo "[generate-customer-license] WARNING: using legacy HMAC DOCKING_PRO_LICENSE_SECRET." >&2
  echo "  Prefer Ed25519 via DOCKING_PRO_LICENSE_PRIVATE_KEY in vendor.env." >&2
fi

export DOCKING_PRO_LICENSE_PRIVATE_KEY="${DOCKING_PRO_LICENSE_PRIVATE_KEY:-}"
export DOCKING_PRO_LICENSE_SECRET="${DOCKING_PRO_LICENSE_SECRET:-}"
KEY="$(PYTHONPATH=src python3 -c "
from docking_pro.licensing.license_manager import generate_license_key
from docking_pro.licensing.tier_manager import ProductTier
print(generate_license_key(ProductTier('${TIER}'), expiry='${EXPIRY}'))
")"

echo "DOCKING_PRO_TIER=${TIER}"
echo "DOCKING_PRO_LICENSE_KEY=${KEY}"
echo ""
echo "Add DOCKING_PRO_LICENSE_KEY to the customer .env only."
echo "Do NOT ship DOCKING_PRO_LICENSE_PRIVATE_KEY or DOCKING_PRO_LICENSE_SECRET to customers."

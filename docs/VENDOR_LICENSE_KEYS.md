# Vendor-only — license key minting

**Do not ship this file in customer packs.** Customer support docs live in [BETA_SUPPORT.md](BETA_SUPPORT.md).

Generate a unique signed key for each Pro or Enterprise customer. Use `vendor.env` (never commit or ship):

```bash
# Copy vendor.env.example → vendor.env, then generate a fresh Ed25519 pair and
# set DOCKING_PRO_LICENSE_PRIVATE_KEY (leave vendor.env.example empty).
# Update _LICENSE_PUBLIC_KEY_B64 in src/docking_pro/licensing/license_manager.py
# to match, then rebuild customer images before shipping.
set -a && source vendor.env && set +a
./scripts/generate-customer-license.sh pro
./scripts/generate-customer-license.sh enterprise
```

The second argument is the end of the **update period** (default `2099-12-31`). Under the
perpetual-licence model the tier never expires: the date only decides which releases the
install may take. A release whose signed `released` date is after it is refused by the
updater (E5004) unless it is a security or data-loss patch release
(`docking_pro.updates.maintenance`). Set it per sale, e.g. one year out — the default means
updates for ever. There is no HMAC key path any more; only Ed25519 keys verify.

Deliver **only** `DOCKING_PRO_LICENSE_KEY` in the customer `.env`.  
Do **not** ship `DOCKING_PRO_LICENSE_PRIVATE_KEY`, `DOCKING_PRO_LICENSE_SECRET`, or `generate-customer-license.sh` in customer packs.

After rotating the signing keypair, rebuild/publish images so the embedded public key matches, then re-assemble packs (licenses are minted during `update-customer.sh` assemble).

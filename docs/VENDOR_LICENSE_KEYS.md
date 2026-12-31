# Vendor-only — license key minting

**Do not ship this file in customer packs.** Customer support docs live in [BETA_SUPPORT.md](BETA_SUPPORT.md).

Generate a unique signed key for each Pro or Enterprise customer. Use `vendor.env` (never commit or ship):

```bash
# Copy vendor.env.example → vendor.env, then generate a fresh Ed25519 pair and
# set DOCKING_PRO_LICENSE_PRIVATE_KEY (leave vendor.env.example empty).
# Update _LICENSE_PUBLIC_KEY_B64 in src/docking_pro/licensing/license_manager.py
# to match, then rebuild customer images before shipping.
set -a && source vendor.env && set +a
./scripts/generate-customer-license.sh pro 2027-12-31
./scripts/generate-customer-license.sh enterprise 2027-12-31
```

The second argument is the end of the **update period**, and it is **required** — there is
no default. It used to be `2099-12-31`, which meant every key this tooling had ever minted
entitled the install to updates for ever, and the paid-update model was enforced on no pack
these scripts produced. Pick the date per sale, e.g. one year out.

It must be a real calendar date. `2028-02-31` is the right shape and not a day: the mint
now refuses it, because a key signed with an unreadable date verifies as **no tier at all**,
so the pack would assemble, pass its asserts, and then run as Academic on the customer's
machine with a "license not accepted" notice on its first screen. A date already past is refused too.

Under the perpetual-licence model the tier never expires: the date only decides which
releases the install may take. A release whose signed `released` date is after it is refused
by the updater (E5004) unless it is a security or data-loss patch release
(`docking_pro.updates.maintenance`). There is no HMAC key path any more; only Ed25519 keys
verify.

Deliver **only** `DOCKING_PRO_LICENSE_KEY` in the customer `.env`.  
Do **not** ship `DOCKING_PRO_LICENSE_PRIVATE_KEY`, `DOCKING_PRO_LICENSE_SECRET`, or `generate-customer-license.sh` in customer packs.

After rotating the signing keypair, rebuild/publish images so the embedded public key matches, then re-assemble packs (licenses are minted during `update-customer.sh` assemble).

## If this file is lost

`vendor.env` holds `DOCKING_PRO_LICENSE_PRIVATE_KEY` and
`DOCKING_PRO_UPDATE_PRIVATE_KEY`. It is 330 bytes, untracked and gitignored, so it lives
only in the main checkout and no worktree can see it. **On 2026-12-29 the owner confirmed
there is no copy anywhere but this PC.**

**Losing it cannot be fixed in software.** Every pack already shipped verifies against the
public halves compiled into it — `_LICENSE_PUBLIC_KEY_B64` in
`src/docking_pro/licensing/license_manager.py`, and the updater's equivalent. With the
private halves gone:

- no licence key can be minted that an installed pack will accept;
- no update notice can be signed that an installed pack will accept.

The only remedy would be building a fresh pack against a new key pair and delivering it by
hand to every lab that already has one.

**Back it up off this disk, in at least two independent places, and restore from one of them
once** — a backup nobody has restored is a guess. A password-manager entry plus an encrypted
archive on separate media is the usual pair.

**Never commit it, never email it, never put it in a pack.**
`scripts/check_release_secrets.py` exists to keep these values out of customer packs, and its
own comment calls a leak of `DOCKING_PRO_UPDATE_PRIVATE_KEY` *the single worst thing that
could travel in a customer pack*. **That guard is about leaking. Nothing in this repository
guards against losing it, which is the failure this section is about** — and the two want
opposite things, since the safe answer to leaking is fewer copies and the safe answer to
losing is more.

# Vendor-only — release and build-mode reference

**Do not ship this file in customer packs.** It is not in any tier's `docs=()`
array in `scripts/update-customer.sh`, and `scripts/assert-customer-pack.sh`
checks that no shipped page links a file the pack does not hold — so a page that
names `scripts/publish-image.sh` or `scripts/generate-customer-license.sh`
cannot live in a customer pack without breaking that check.

Both sections below were shipped to customers until this page existed: the
release checklist came out of `docs/UPDATES.md` and the build-mode section out
of `docs/DUAL_TRACK.md`. Each named vendor-only scripts no pack contains, and
the build-mode section additionally explained to the customer which single
signal decides whether their own image enforces licensing.

Customer-facing equivalents: upgrades in `docs/UPDATES.md` ("For customers"),
the three interfaces in `docs/DUAL_TRACK.md`, support and diagnostics in
pack-root `CUSTOMER_INSTALL.md`. Key minting is in
[VENDOR_LICENSE_KEYS.md](VENDOR_LICENSE_KEYS.md).

---

## For maintainers: build-time vs runtime production distinction

There are two independent signals that decide whether an image enforces production licensing (`is_production_deploy()` in [license_manager.py](../src/docking_pro/licensing/license_manager.py)):

1. **Build-time image marker (authoritative for shipped images).** [scripts/publish-image.sh](../scripts/publish-image.sh) is the *only* place that builds with `--build-arg DOCKING_PRO_BUILD_MODE=customer`. The [Dockerfile](../Dockerfile) / [Dockerfile.gpu](../Dockerfile.gpu) bake that value into `/app/.docking_pro_build_mode` as an image layer. Once baked, this cannot be changed by editing files on the customer's disk (`docker-compose.customer.yml`, `.env`) — only by rebuilding the image.
2. **Runtime env vars (dev/CI only).** `DOCKING_PRO_DEPLOY=customer` and `DOCKING_PRO_USE_PREBUILT=true` are ordinary environment variables read at process start. They exist so local dev workflows and CI's tier test matrix can opt into production-style license enforcement *without* rebuilding an image, and they remain honored for that purpose.

`is_production_deploy()` returns `True` if **either** signal is present. This matters because `docker-compose.customer.yml` — which every customer has local read/write access to on disk — previously carried the *only* copy of `DOCKING_PRO_DEPLOY=customer`; a customer deleting that one line (or the whole file) could self-grant Pro/Enterprise tier via `DOCKING_PRO_TIER=enterprise` alone, with no license key (H-06). Any image built via `scripts/publish-image.sh` now enforces production licensing regardless of what the customer does to their compose file or `.env`, because the marker travels with the image, not the disk config.

**Do not** pass `DOCKING_PRO_BUILD_MODE=customer` anywhere except `scripts/publish-image.sh` — not in `docker-compose.yml`, not in CI, not in `switch-tier.sh`. Doing so would force production license enforcement onto dev/test builds and break the existing honor-system tier-switching workflow they rely on.

To verify a shipped image has the marker baked in:

```bash
docker run --rm <image> cat /app/.docking_pro_build_mode   # must print "customer"
```

---

---

## For vendors (release checklist)

1. Run full tests: `docker compose up -d docking-pro && docker exec docking-pro python -m pytest tests/ -q`
2. Run desktop smoke: `bash scripts/verify_desktop_launch.sh`
3. Build all tier bundles: `./scripts/rebuild-all-tiers.sh`
4. Verify Windows desktop binary exists in each `release/docking-pro-*-v<VERSION>/bin/`
5. Verify `.env.example` documents `DOCKING_PRO_API_KEY`, `DOCKING_PRO_LICENSE_SECRET`, `DOCKING_PRO_LICENSE_KEY`, and tier notes
6. Run `./scripts/generate-customer-license.sh pro 2027-12-31` when assembling Pro bundles (`./scripts/update-customer.sh VERSION --tier=pro --maintenance-end=2027-12-31`) — the update-window date is required, with no default, and must be a real future calendar date
7. Customer smoke (optional): `docker compose -f docker-compose.customer.yml up -d` then `curl -s http://localhost:8000/health`
8. Bump [`VERSION`](../VERSION), publish image, zip each `release/docking-pro-{tier}-v{VERSION}/`, ship to customer

`update-customer.sh` / `rebuild-all-tiers.sh` assemble per tier:

- `docking-pro-image.tar` (same image for all tiers)
- `docker-compose.customer.yml`, `.env`, `.env.example`, `CUSTOMER_INSTALL.md`
- `start-desktop.*`, `docs/`
- Optional `bin/` desktop artifacts if built locally

---

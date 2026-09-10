---
name: verify-customer-pack
description: Verifies an assembled Arene Docking customer pack for secrets, licensing, tier, image, launcher, and deployment safety. Use before shipping Academic, Pro, or Enterprise packs.
disable-model-invocation: true
---

# Verify a customer pack

Treat the pack as generated output. Do not edit it to make validation pass.

1. Confirm the requested pack path and infer its Academic, Pro, or Enterprise tier from the directory name.
2. Never print or read secret values. Check only file presence, permission bits, and variable names required by the existing validator.
3. Run the validator tests:
   `PYTHONPATH=src python -m pytest tests/test_customer_pack_asserts.py -q --tb=short`
4. If the assembled pack has its required image tar, run:
   `bash scripts/assert-customer-pack.sh <pack-dir>`
5. On failure, identify the canonical source or generator responsible. Typical sources are root launchers, customer compose files, Dockerfiles, and `scripts/update-customer.sh`.
6. Fix only canonical source, regenerate through the existing packaging script, and rerun both checks. Never copy secrets or hand-patch a release directory.
7. Report each blocker by tier and distinguish source defects from stale generated artifacts.

Do not declare a pack shippable if image-content, Windows launcher, licensing, secret-scrubbing, or tier-specific checks were skipped.

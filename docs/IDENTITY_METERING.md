# Identity & metering pack (Enterprise)

Enterprise add-on for **procurement-grade SAML path**, **SCIM provisioning**, and
**seat / job license quotas** on top of existing OIDC SSO and RBAC. Requires
`Feature.IDENTITY_METERING` (Enterprise license). Core SSO stays under
`DOCKING_PRO_SSO_*` + Enterprise tier — this pack does not replace it.

> Product law: Arene Docking is an **OIDC client**. “SAML SSO” means an IdP
> **SAML→OIDC bridge** (Option B). There is **no** native SAML Service Provider.
> See [SAML_SSO_OPTIONS.md](SAML_SSO_OPTIONS.md) Option B and
> [SSO_SETUP.md](SSO_SETUP.md) § [SAML federation via OIDC bridge](SSO_SETUP.md#saml-federation-via-oidc-bridge).

## What exists today (base Enterprise identity)

| Capability | Where |
| --- | --- |
| OIDC SSO (`st.login()` / Okta, Azure AD, Google) | `docs/SSO_SETUP.md`, UI auth |
| RBAC (Admin / Manager / Chemist / Pending) | `licensing/rbac.py`, workspace DB |
| Admin usage dashboard (runs / cloud queue) | `cloud/usage_stats.py` |
| HMAC license keys (tier + expiry) | `licensing/license_manager.py` |

## What this pack adds

| Capability | Module | Admin path |
| --- | --- | --- |
| SAML bridge readiness checklist (IdP-side; no native SP) | `identity_gov.saml_bridge` | **Admin → Identity & metering → SAML bridge readiness** |
| SCIM 2.0 user provision / deprovision into RBAC | `identity_gov.scim`, `api/scim_router` | **Admin → Identity & metering → SCIM** (+ REST `/scim/v2`) |
| Seat + monthly job entitlements + metering | `identity_gov.entitlements`, `metering` | **Admin → Identity & metering → License metering** |

Preferred imports:

```python
from docking_pro.identity_gov.saml_bridge import assess_saml_bridge_readiness
from docking_pro.identity_gov.scim import scim_base_path, scim_enabled
from docking_pro.identity_gov.entitlements import load_entitlements
from docking_pro.identity_gov.metering import metering_summary
```

## Admin UI

1. Select a Docking Station, open the **Admin** tab.
2. Scroll to **Identity & metering** (Enterprise + Manager/Admin).
3. **SAML bridge readiness:** Pass/Fail checklist from `assess_saml_bridge_readiness()`
   (OIDC provider, redirect URI `/oauth2callback`, cookie secret, bootstrap admins).
   Docs: [SAML_BRIDGES.md](SAML_BRIDGES.md), [SAML_SSO_OPTIONS.md](SAML_SSO_OPTIONS.md),
   [SSO_SETUP.md](SSO_SETUP.md).
4. **SCIM:** shows whether `DOCKING_PRO_SCIM_TOKEN` is configured (**yes/no only** —
   the token value is never displayed) and a base URL hint
   (`https://<api-host>:8000/scim/v2` or your path prefix). Full IdP setup:
   [SCIM_SETUP.md](SCIM_SETUP.md).
5. **License metering:** seats used/limit and jobs used/limit this UTC month, with a
   soft warning at ≥80%. Operational run charts remain under **Admin → Usage & cloud queue**.

## License entitlement contract

Entitlements are companion env (not embedded in HMAC license keys — keeps
existing `tier:expiry:sig` keys valid and unlimited). Enforce only when
`Feature.IDENTITY_METERING` is on (Enterprise) **and** a limit is set.

| Variable | Meaning |
| --- | --- |
| `DOCKING_PRO_LICENSE_SEATS` | Max billable users (`admin`/`manager`/`chemist`; `0` / unset = unlimited) |
| `DOCKING_PRO_LICENSE_JOBS_PER_MONTH` | Pipeline starts / UTC month (`0` / unset = unlimited) |
| `DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON` | Inline JSON **or path** to `{"seats": N, "jobs_per_month": M, "metering": true}` |
| `DOCKING_PRO_SCIM_TOKEN` | Bearer token enabling SCIM routes ([SCIM_SETUP.md](SCIM_SETUP.md)) |
| `DOCKING_PRO_SCIM_PATH_PREFIX` | Optional mount path (default `/scim/v2`) |
| `DOCKING_PRO_SCIM_DEFAULT_ROLE` | Optional default provisioned role (default `chemist`) |

**Enforcement call sites:** `set_user_role` / Admin approve (seats);
`assert_scim_can_add_seat` for SCIM POST User; `run_pipeline` entry before lock
(jobs; dry-run skipped). Counters: `metering_summary()` / Admin **Identity & metering**.

Example (25 seats, 500 jobs/month, SCIM enabled):

```bash
DOCKING_PRO_SCIM_TOKEN=<openssl rand -hex 32>
DOCKING_PRO_LICENSE_SEATS=25
DOCKING_PRO_LICENSE_JOBS_PER_MONTH=500
# optional instead of scalars:
# DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON={"seats":25,"jobs_per_month":500,"metering":true}
```

Source template: `.env.customer.enterprise.example` in the repo root (commented placeholders).

## Explicit non-goals

- **Not** a native SAML SP (`python3-saml`, custom ACS, parallel sessions).
- **Not** a full IGA / access-governance suite (no access reviews, role mining, or SoD workflows).
- **Not** a payment / billing portal.
- Does not change the OIDC login flow.

## Related docs

- [SCIM_SETUP.md](SCIM_SETUP.md) — IdP SCIM connector setup
- [SAML_BRIDGES.md](SAML_BRIDGES.md) — procurement FAQ (SAML checkbox)
- [SAML_SSO_OPTIONS.md](SAML_SSO_OPTIONS.md) — Option B is the recommended path
- [SSO_SETUP.md](SSO_SETUP.md) — OIDC setup + SAML federation via OIDC bridge
- [TIER_COMPARISON.md](TIER_COMPARISON.md) — Enterprise feature matrix
- [CUSTOMER_INSTALL.md](../CUSTOMER_INSTALL.md) — customer deploy env

# SCIM 2.0 user provisioning (Enterprise)

Arene Docking exposes a **minimal SCIM 2.0 Users API** so Okta or Microsoft Entra
can create, update, and deprovision users into the existing team DB + RBAC.
Requires **Enterprise** (`Feature.IDENTITY_METERING`) and a configured bearer token.
There is **no** SCIM Groups resource; use Admin → User Management or SSO bootstrap
for Admin assignment.

## Enable

```bash
DOCKING_PRO_TIER=enterprise          # or a valid Enterprise license
DOCKING_PRO_SCIM_TOKEN=<long-random-secret>
# optional:
# DOCKING_PRO_SCIM_PATH_PREFIX=/scim/v2
# DOCKING_PRO_SCIM_DEFAULT_ROLE=chemist   # manager|chemist|pending (never admin)
# DOCKING_PRO_SSO_BOOTSTRAP_ADMINS=it-admin@company.com
```

SCIM is mounted on the REST API process (same host/port as `/health`). Base URL:

`https://<api-host>:8000/scim/v2`  
(or your `DOCKING_PRO_SCIM_PATH_PREFIX`)

Auth header on every request: `Authorization: Bearer <DOCKING_PRO_SCIM_TOKEN>`

## IdP app settings (Okta / Entra generic SCIM)

| Setting | Value |
| --- | --- |
| SCIM connector base URL | `https://<api-host>:8000/scim/v2` |
| Unique identifier / external id | email (`userName` / `emails[0].value`) |
| Authentication | Bearer / OAuth token = `DOCKING_PRO_SCIM_TOKEN` |
| Supported resources | **Users** only |
| Provisioning actions | Create, Update, Deactivate |

Quick check:

```bash
curl -s -H "Authorization: Bearer $DOCKING_PRO_SCIM_TOKEN" \
  http://127.0.0.1:8000/scim/v2/ServiceProviderConfig
```

## Behaviour

| SCIM action | Effect |
| --- | --- |
| `POST /Users` | Upsert email → role from `roles` extension, else `DOCKING_PRO_SCIM_DEFAULT_ROLE`, else Admin only if email is in `DOCKING_PRO_SSO_BOOTSTRAP_ADMINS` |
| `PATCH` `active: false` / `DELETE` | Soft-deactivate: role **pending**, API keys + desktop sessions **revoked**; row kept |
| `PATCH` `active: true` | Reactivate using default/bootstrap role rules |
| `PATCH` name | Updates `display_name`; preserves existing role |

Admin is **never** granted from SCIM `roles: ["admin"]` alone — only via the bootstrap-admin email list (same cold-start path as SSO).

Seat limits: billable creates/reactivations call `assert_scim_can_add_seat()` when
metering quotas are configured (see Identity & metering pack).

## Related

- [IDENTITY_METERING.md](IDENTITY_METERING.md) — pack overview
- [SSO_SETUP.md](SSO_SETUP.md) — OIDC login (unchanged by SCIM)

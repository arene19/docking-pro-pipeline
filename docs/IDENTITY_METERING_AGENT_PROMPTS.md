# SAML + SCIM + Usage Metering — Agent Prompts (token-minimized)

Copy **one** block into a **new Agent chat**. Run in order **0 → 1 → 2 → 3 → 4**.  
Do **not** paste this whole file into one chat.

**Goal:** Enterprise **identity + licensing unlock** pack:
1. **SAML readiness** — procurement-grade SAML path via IdP **SAML→OIDC bridge** (not a second auth stack)
2. **SCIM 2.0** — IdP-driven user provisioning / deprovisioning into existing RBAC
3. **Usage metering + entitlements** — named seats and/or monthly job quotas enforced from the license

**Already exists — DO NOT rebuild:**
- OIDC SSO via Streamlit `st.login()` (`docs/SSO_SETUP.md`, `ui/auth.py`)
- RBAC roles Admin / Manager / Chemist / Pending (`licensing/rbac.py`, `db/workspace_db.py`)
- SAML positioning doc recommending bridge over custom SP (`docs/SAML_SSO_OPTIONS.md`)
- Admin usage dashboard for runs/cloud queue (`cloud/usage_stats.py`) — extend, don’t replace
- HMAC license keys (`licensing/license_manager.py`) — extend entitlements carefully

**Critical product decision (all chats):**
- **Do NOT implement a native SAML Service Provider** (`python3-saml`, custom ACS, parallel sessions). That is weeks of parallel auth and is explicitly out of scope per `docs/SAML_SSO_OPTIONS.md`.
- “SAML” in this pack means: **documented + testable IdP bridge**, metadata checklist, and Admin “SAML readiness” status — so IT checkboxes pass while runtime stays OIDC.
- If a future named deal requires a true SAML SP, that is a **separate project**, not these chats.

**Design rules (all chats):**
- Minimal diffs; secrets via env only; never log tokens/secrets.
- New capabilities gated on `Feature.IDENTITY_METERING` (Enterprise). Existing OIDC SSO stays under current Enterprise/SSO env gating.
- Focused unit tests with mocks; no live Okta/Azure calls.
- Do not implement ELN connectors, compliance pack changes, or docking science.
- Do not edit `AUDIT_BACKLOG.md` unless a chat says to.

**License entitlement contract** (Chat 0 defines JSON shape; Chat 3 enforces):

```text
# Optional claims embedded in verified license payload OR companion env
# (prefer extending license verify to return entitlements dict):
{
  "seats": 25,              # max Active users with role != pending (0 = unlimited)
  "jobs_per_month": 500,    # successful pipeline starts / UTC month (0 = unlimited)
  "metering": true
}
```

Fallback when key has no entitlements: env  
`DOCKING_PRO_LICENSE_SEATS`, `DOCKING_PRO_LICENSE_JOBS_PER_MONTH` (Enterprise + feature on).

---

## CHAT 0 — Feature gate + package scaffold + positioning (run first)

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Scaffold the Enterprise Identity & metering pack. Do NOT implement SCIM HTTP routes, seat enforcement, or deep SAML bridge runbooks yet — feature gate, package layout, docs skeleton, tier row.

## Read ONLY these files
- src/docking_pro/licensing/tier_manager.py
- src/docking_pro/licensing/license_manager.py  (verify_license / generate_license_key only)
- docs/SAML_SSO_OPTIONS.md  (first ~90 lines — Option B is law)
- docs/SSO_SETUP.md  (headers / SAML bridge section anchors only)
- docs/TIER_COMPARISON.md
- docs/ELN_CONNECTOR_AGENT_PROMPTS.md  (style only — do not edit)

## Implement
1. Add Feature.IDENTITY_METERING = "identity_metering" to Feature enum and _ENTERPRISE_FEATURES.
2. Create package:
   - src/docking_pro/identity_gov/__init__.py
   - src/docking_pro/identity_gov/saml_bridge.py   # stub: readiness helpers for Chat 1
   - src/docking_pro/identity_gov/scim.py          # stub: Chat 2
   - src/docking_pro/identity_gov/metering.py      # stub: Chat 3 entitlements + counters
   - src/docking_pro/identity_gov/entitlements.py  # parse seats/jobs from license or env
3. docs/IDENTITY_METERING.md (< ~90 lines):
   - What exists: OIDC SSO, RBAC, Admin usage dashboard
   - What this pack adds: SAML bridge readiness, SCIM, seat/job metering
   - Explicit non-goals: native SAML SP, full IGA suite
   - Point to SAML_SSO_OPTIONS.md Option B
4. docs/TIER_COMPARISON.md: one row —
   "Identity & metering (SAML bridge readiness, SCIM, seat/job quotas)" — Enterprise only
   Update Enterprise sales blurb one sentence (no Part 11 claims).
5. tests/test_identity_metering_feature.py — feature enterprise-only.

## Do NOT
- Add python3-saml or FastAPI SCIM routes yet
- Change OIDC login flow
- Enforce seats yet
- Touch Admin UI (Chat 4)

End with: Feature name, package paths, how Chats 1–3 should import.
```

---

## CHAT 1 — SAML readiness (OIDC bridge packaging)

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Make “SAML SSO” a clear, procurement-ready enterprise path **without** implementing a native SAML SP. Deepen IdP bridge docs + add an in-product readiness checklist.

## Prerequisites
Chat 0: Feature.IDENTITY_METERING + identity_gov package. If missing, STOP.

## Read ONLY
- docs/SAML_SSO_OPTIONS.md
- docs/SSO_SETUP.md  (especially any “SAML federation via OIDC bridge” section)
- src/docking_pro/identity_gov/saml_bridge.py
- src/docking_pro/ui/auth.py  (sso_active / env names — read only)
- .env.customer.enterprise  (SSO section)

## Implement
1. saml_bridge.py:
   - SamlBridgeStatus dataclass: oidc_configured, provider, redirect_uri_ok, cookie_secret_ok, bootstrap_admins_ok, notes: list[str]
   - assess_saml_bridge_readiness() -> SamlBridgeStatus using existing DOCKING_PRO_SSO_* env (no network)
   - checklist_markdown() for Admin/docs
   - Gate detailed status on Feature.IDENTITY_METERING (or allow read-only status whenever SSO env present — prefer feature gate for Admin export)
2. Expand docs (keep concise):
   - docs/SSO_SETUP.md: ensure a dedicated “SAML federation via OIDC bridge” subsection with Okta / Entra / ADFS bullet steps (IdP-side only)
   - docs/SAML_BRIDGES.md (< ~80 lines) OR expand SAML_SSO_OPTIONS with a customer-facing “How to answer the SAML checkbox” FAQ
   - Clarify: Arene Docking remains OIDC; SAML terminates at the IdP
3. .env.customer.enterprise: commented pointers to bridge docs (no fake SAML ACS URL vars that imply a native SP)
4. tests/test_saml_bridge_readiness.py — missing cookie secret / missing metadata URL → not ready; happy path with env fixtures.

## Do NOT
- Introduce python3-saml, pysaml2, or ACS routes
- Bypass or duplicate st.login()
- Implement SCIM or metering
- Claim “native SAML SP supported”

End with: readiness function name, docs paths, example env for Okta OIDC (SAML-backed).
```

---

## CHAT 2 — SCIM 2.0 provisioning API

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Add a minimal SCIM 2.0 Users API so Okta/Entra can provision/deprovision users into the existing team DB + RBAC. Bearer token auth. No full Groups resource unless trivial.

## Prerequisites
Chat 0 package. Existing users table + upsert_user / set role helpers in workspace_db.

## Read ONLY
- src/docking_pro/api/server.py  (auth patterns for API keys — first ~120 lines + how routes register)
- src/docking_pro/db/workspace_db.py  (upsert_user, list_users, set role, revoke helpers — grep then read)
- src/docking_pro/licensing/rbac.py
- src/docking_pro/identity_gov/scim.py
- src/docking_pro/compliance/audit_events.py  (record_audit_event only)
- docs/API_QUICKSTART.md  (style for a short SCIM section later — optional)

## Implement
1. Env:
   - DOCKING_PRO_SCIM_TOKEN  (required to enable SCIM)
   - Optional DOCKING_PRO_SCIM_PATH_PREFIX default /scim/v2
2. scim.py: helpers map SCIM User ↔ internal user (email, active, name.formatted → display_name)
   - Role mapping: optional enterprise extension `roles` or env DOCKING_PRO_SCIM_DEFAULT_ROLE=chemist; never auto-admin except bootstrap list
   - Deactivate → Pending or revoked flag (prefer role PENDING + revoke API keys); document choice
3. Mount FastAPI router (new module api/scim_router.py imported from server.py) gated by Feature.IDENTITY_METERING and non-empty SCIM token:
   - GET /Users, GET /Users/{id}
   - POST /Users
   - PATCH /Users/{id} (active false / name)
   - DELETE /Users/{id} (deactivate; soft-delete preferred)
   - GET /ServiceProviderConfig (minimal)
   Auth: Authorization: Bearer <DOCKING_PRO_SCIM_TOKEN> constant-time compare
4. record_audit_event for scim_user_created/updated/deactivated
5. tests/test_scim_api.py with TestClient + tmp team db; no live IdP
6. Short docs/SCIM_SETUP.md (< ~70 lines): Okta/Entra generic SCIM app settings

## Do NOT
- Implement SAML SP
- Build full SCIM Groups / bulk / ETags unless needed for basic Okta sync
- Change Streamlit login
- Enforce seat limits here (Chat 3); optional: call entitlements.can_add_seat() if already present, else skip

End with: routes list, token env, role mapping rules, tests.
```

---

## CHAT 3 — Usage metering + seat/job license enforcement

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Unlock seat-based and job-volume licensing: parse entitlements, count usage, enforce on SSO approve + pipeline start. Extend Admin metering signals (do not gut existing usage dashboard).

## Prerequisites
Chat 0 entitlements.py / metering.py stubs. Feature.IDENTITY_METERING.

## Read ONLY
- src/docking_pro/identity_gov/entitlements.py
- src/docking_pro/identity_gov/metering.py
- src/docking_pro/licensing/license_manager.py
- src/docking_pro/licensing/tier_manager.py
- src/docking_pro/pipeline/orchestrator.py  (run_pipeline entry only — where to refuse start)
- src/docking_pro/cloud/usage_stats.py
- src/docking_pro/db/workspace_db.py  (count users by role, team runs)
- src/docking_pro/ui/components/user_management.py  (approve/promote user — gate new seats)

## Implement
1. entitlements.py:
   - LicenseEntitlements dataclass: seats: int | None, jobs_per_month: int | None, metering_enabled: bool
   - load_entitlements() from:
     a) optional JSON file / env DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON
     b) else DOCKING_PRO_LICENSE_SEATS / DOCKING_PRO_LICENSE_JOBS_PER_MONTH
     c) else unlimited (None)
   - Only enforce when Feature.IDENTITY_METERING and Enterprise
2. Optionally extend generate_license_key / verify_license to carry seats/jobs in payload **without breaking existing keys** (old keys → unlimited). If too risky, env-only is OK — document clearly.
3. metering.py:
   - count_billable_seats() = users with role in {admin,manager,chemist}
   - count_jobs_this_utc_month() from team runs or manifests (successful starts)
   - assert_can_add_seat() / assert_can_start_job() raise PermissionError with clear message
   - record_job_start(run_id, user) best-effort counter (or rely on team runs table)
4. Enforce:
   - User promote/approve path: refuse if seats exceeded
   - SCIM POST User if Chat 2 landed: refuse if seats exceeded (soft import)
   - orchestrator run_pipeline (or UI/API single choke point): refuse if jobs_per_month exceeded — do not crash mid-run; fail before work
5. Extend build_usage_dashboard (or add metering_summary()) with seats_used/seats_limit, jobs_used/jobs_limit
6. tests/test_metering_entitlements.py — unlimited default; seat block; job block; feature off skips enforcement

## Do NOT
- Implement payment/billing portal
- Native SAML SP
- Rewrite usage_stats UI (Chat 4 wires Admin)

End with: env vars, enforcement call sites, how existing licenses behave.
```

---

## CHAT 4 — Admin UI, upgrade CTA, env templates, docs glue

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Wire Admin UX + customer docs for Identity & metering. Assume Chats 0–3 landed under identity_gov/ (+ scim router).

## Read ONLY
- src/docking_pro/ui/components/admin_tab.py
- src/docking_pro/ui/components/upgrade_panel.py
- src/docking_pro/licensing/tier_manager.py
- docs/TIER_COMPARISON.md
- docs/IDENTITY_METERING.md
- docs/SCIM_SETUP.md  (if present)
- docs/SAML_SSO_OPTIONS.md
- .env.customer.enterprise
- src/docking_pro/identity_gov/saml_bridge.py
- src/docking_pro/identity_gov/metering.py
- src/docking_pro/identity_gov/entitlements.py

## Implement
1. Admin section "Identity & metering" (Feature.IDENTITY_METERING), Manager/Admin:
   - SAML readiness checklist from assess_saml_bridge_readiness() (pass/fail list; link to docs)
   - SCIM: token configured? (boolean only — never show token); base URL hint; link docs/SCIM_SETUP.md
   - Metering: seats used/limit, jobs used/limit this month; soft warning when ≥80%
   - Keep existing usage dashboard; add caption tying it to license entitlements
2. upgrade_panel.py: add Identity & metering row for Enterprise
3. Update docs/IDENTITY_METERING.md with real env vars and Admin paths
4. .env.customer.enterprise commented:
   - DOCKING_PRO_SCIM_TOKEN
   - DOCKING_PRO_LICENSE_SEATS
   - DOCKING_PRO_LICENSE_JOBS_PER_MONTH
   - DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON (optional)
5. CUSTOMER_INSTALL.md one-liner → docs/IDENTITY_METERING.md
6. tests/test_identity_metering_admin_or_docs.py — string/feature asserts like other pack tests

## Do NOT
- Reimplement SCIM or metering logic
- Add native SAML ACS
- Soften “OIDC-only runtime” messaging

End with: Admin entry points, docs paths, example .env for 25 seats / 500 jobs + SCIM.
```

---

## Parallelism note

| Chat | Depends on | Can parallelize with |
| --- | --- | --- |
| 0 | — | alone |
| 1 | 0 | 2, 3 |
| 2 | 0 | 1, 3 |
| 3 | 0 | 1, 2 |
| 4 | 0 + ideally 1–3 | alone last |

Chat 2 may optionally call `assert_can_add_seat` if Chat 3 merged; otherwise skip seat checks in SCIM until Chat 4/follow-up.

---

## Suggested layout (Chat 0)

```text
src/docking_pro/identity_gov/
  __init__.py
  saml_bridge.py      # Chat 1
  scim.py             # Chat 2 helpers
  entitlements.py     # Chat 3
  metering.py         # Chat 3
src/docking_pro/api/scim_router.py   # Chat 2
docs/IDENTITY_METERING.md
docs/SCIM_SETUP.md                  # Chat 2
```

## Out of scope

- Native SAML SP / ADFS direct ACS  
- Full SCIM Groups, bulkops, enterprise IGA  
- Stripe/billing portal  
- ELN / Compliance pack changes  
- Docking science features  
```

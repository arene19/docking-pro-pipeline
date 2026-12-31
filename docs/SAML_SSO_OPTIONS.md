# SAML SSO Options for Arene Docking

**Audience:** sales engineering, solutions architects, and customer IT admins evaluating Enterprise SSO for Arene Docking.

**Status:** Arene Docking ships with **OIDC-only** authentication (Streamlit native `st.login()`). There is **no SAML Service Provider (SP) implementation** in the product today. This document explains why, compares the two viable paths, and recommends the lower-risk option for most enterprise prospects.

---

## Background: why SAML comes up

Many enterprise identity providers (IdPs) are historically SAML-first. IT teams sometimes mandate "SAML SSO" in procurement checklists even when the underlying need — centralized identity, MFA enforcement, group-based access — can be met through OIDC.

Arene Docking's Enterprise tier uses Streamlit's built-in OIDC support (`st.login()` / `st.logout()` / `st.user`), which requires:

- An OIDC discovery URL (`.well-known/openid-configuration`)
- OAuth 2.0 authorization-code flow
- An `email` claim in the identity token

Streamlit **1.58+** (pinned in this product) documents OIDC explicitly. A search of the installed Streamlit auth stack shows **no SAML endpoints, no SAML metadata parser, and no `st.login()` SAML code path** — OIDC is the only supported protocol.

---

## Option A — Custom SAML Service Provider (not recommended for v1)

### What it would require

A full SAML SP implementation **bypassing** `st.login()` entirely:

| Component | Effort |
|---|---|
| SAML SP library (e.g. `python3-saml` / `onelogin`) | New dependency + XML signature validation |
| IdP metadata ingestion (entity ID, SSO URL, certificates) | New env vars + rotation handling |
| ACS (Assertion Consumer Service) HTTP endpoint | New route outside Streamlit's OIDC callback (`/oauth2callback`) |
| Session cookie management | Reimplement what Streamlit OIDC already provides |
| Pending-approval / RBAC bootstrap | Wire SAML assertions into existing `users` table flow |
| Desktop thin-client handshake | Parallel auth path for `desktop_auth_code` / loopback OAuth |
| Test matrix | Per-IdP SAML quirks (Azure AD, Okta, ADFS, PingFederate, …) |

### Estimated scope

**Multi-session effort (weeks, not days).** This is not a configuration toggle — it is a second, parallel authentication subsystem that must stay in sync with every future OIDC/RBAC change.

### When to pursue

Only if a **concrete prospect** cannot use Option B (below) and explicitly refuses any IdP-side OIDC application — e.g. a policy that forbids creating OIDC apps even as a bridge, with no exception process. If that happens, scope Option A as its own dedicated project; do not start it speculatively.

---

## Option B — IdP SAML-to-OIDC bridge (recommended)

### The pattern

Most enterprise IdPs can expose a **SAML-backed identity source as an OIDC application** to downstream apps. Arene Docking connects to the **OIDC façade**; the IdP handles SAML federation internally.

```
User → Arene Docking (OIDC client)
         ↓
    IdP OIDC app  ←──(SAML federation)──  Corporate SAML IdP / AD FS
```

**Zero Arene Docking code changes.** Configuration is entirely on the customer IdP side plus the existing `DOCKING_PRO_SSO_*` env vars documented in [SSO_SETUP.md](SSO_SETUP.md).

### Why this usually satisfies the real requirement

| Stated requirement | What Option B delivers |
|---|---|
| "Our IdP is SAML-based" | Users still authenticate through the corporate SAML source; Arene Docking never sees SAML directly |
| "We need centralized identity + MFA" | Enforced at the IdP; OIDC tokens carry the verified `email` claim Arene Docking requires |
| "We need audit attribution by email" | Unchanged — SSO email flows into manifests, audit trail, and team DB |
| "We cannot run a second auth stack" | Single OIDC integration — no parallel SAML SP to maintain |

### IdP-specific bridge guides

Step-by-step OIDC-bridge configuration for Okta, Azure AD/Entra, and ADFS is in **[SSO_SETUP.md § SAML federation via OIDC bridge](SSO_SETUP.md#saml-federation-via-oidc-bridge)**.

---

## Decision matrix

| Criterion | Option A (custom SAML SP) | Option B (OIDC bridge) |
|---|---|---|
| Arene Docking code changes | Large (new auth subsystem) | None |
| Customer IT effort | Low (SAML app only) | Moderate (OIDC app + SAML link) |
| Time to production | Weeks | Days |
| Desktop thin-client support | Must be rebuilt | Works today (same OIDC flow) |
| Maintenance burden | High (two auth paths) | Low (one OIDC path) |
| Covers most enterprise prospects | Yes | **Yes (recommended default)** |

---

## Recommendation

**Default to Option B** for every sales conversation where the prospect says "we need SAML." Walk the customer's IT admin through creating an OIDC application on their IdP that federates to their SAML source, then configure Arene Docking with the standard `DOCKING_PRO_SSO_*` variables.

Escalate to Option A only when:

1. The prospect provides a written requirement that **explicitly prohibits** OIDC apps (including bridge apps), **and**
2. Their IdP team confirms no exception is available, **and**
3. The deal size justifies a multi-week auth engineering project.

Until those conditions are met, **do not start SAML SP development.**

---

## FAQ — answering the procurement “SAML SSO” checkbox

See the short customer-facing guide **[SAML_BRIDGES.md](SAML_BRIDGES.md)**. In brief:

| Checkbox language | What to say |
|---|---|
| “Supports SAML SSO” | Yes for end users via IdP **SAML→OIDC bridge**; Arene Docking speaks **OIDC only** |
| “Provide ACS URL / SP metadata” | Not applicable — there is **no** native SAML SP |
| “OIDC required?” | Yes — configure an OIDC app on the IdP (even if users authenticate via SAML upstream) |

---

## Related documentation

- [SAML_BRIDGES.md](SAML_BRIDGES.md) — procurement FAQ (how to answer the SAML checkbox)
- [SSO_SETUP.md](SSO_SETUP.md) — OIDC configuration (Okta, Azure AD, Google) + SAML bridge section
- the desktop-SSO architecture decision record in the vendor's repository — Desktop system-browser OAuth architecture
- [CUSTOMER_INSTALL.md](../CUSTOMER_INSTALL.md) — Enterprise tier installation

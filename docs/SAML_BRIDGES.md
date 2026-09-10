# SAML bridges for Arene Docking (procurement FAQ)

**Audience:** customer IT and procurement filling SSO / SAML checkboxes.

**Product law:** Arene Docking is an **OIDC client** (Streamlit `st.login()`).
There is **no** native SAML Service Provider, no ACS URL, and no
`python3-saml` / `pysaml2` integration. “SAML SSO” for this product means an
IdP-side **SAML→OIDC bridge** (Option B).

```
User → Arene Docking (OIDC) → IdP OIDC app ←(SAML federation)← Corporate SAML IdP
```

SAML terminates at the IdP. Arene Docking only ever sees OIDC tokens with an
`email` claim.

---

## How to answer the “SAML SSO” checkbox

| Question | Answer |
| --- | --- |
| Do you support SAML? | **Via IdP bridge:** yes for users who authenticate through a SAML-backed IdP. Arene Docking itself speaks **OIDC only**. |
| Native SAML SP / ACS? | **No.** Do not request an ACS URL or SP metadata from Arene Docking. |
| What do we configure on Arene Docking? | Standard `DOCKING_PRO_SSO_*` OIDC vars — see [SSO_SETUP.md](SSO_SETUP.md). |
| Where does SAML end? | At your IdP (Okta, Entra, AD FS, …). |
| MFA / conditional access? | Enforced by the IdP; unchanged for Arene Docking. |

---

## IdP-side steps (summary)

Configure an **OIDC application** that federates to your SAML identity source,
then point Arene Docking at that OIDC app. Full bullets:

- **Okta / Entra / AD FS:** [SSO_SETUP.md § SAML federation via OIDC bridge](SSO_SETUP.md#saml-federation-via-oidc-bridge)
- **Decision matrix / when custom SP might be justified:** [SAML_SSO_OPTIONS.md](SAML_SSO_OPTIONS.md)

---

## In-product readiness

Enterprise **Identity & metering** (`Feature.IDENTITY_METERING`) can export a
local env checklist via `assess_saml_bridge_readiness()` /
`checklist_markdown()` (no network calls). It verifies OIDC client credentials,
redirect URI, cookie secret, and bootstrap admins — not SAML ACS settings.

---

## Explicit non-goals

- Native SAML SP, ACS routes, or IdP metadata ingestion in Arene Docking
- Claiming “native SAML SP supported” on questionnaires

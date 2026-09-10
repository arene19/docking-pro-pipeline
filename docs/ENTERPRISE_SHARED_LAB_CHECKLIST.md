# Enterprise shared-lab checklist

IT / lab-admin path from a cold **Enterprise** customer pack to a quote-ready
shared-lab install. Prefer one central HTTPS server (thin-client) for multi-chemist
labs. Do **not** treat SSO-off Enterprise as multi-user security.

**Non-claims:** audit rows are **HMAC tamper-evident only**. This is **not**
21 CFR Part 11 WORM storage and must not be sold as such.

Related: [`SSO_SETUP.md`](SSO_SETUP.md) · [`CUSTOMER_INSTALL.md`](../CUSTOMER_INSTALL.md) ·
[`DESKTOP_TEST_MATRIX.md`](DESKTOP_TEST_MATRIX.md) · [`BETA_SUPPORT.md`](BETA_SUPPORT.md) ·
[`COMPLIANCE_PACK.md`](COMPLIANCE_PACK.md)

---

## 0. Preconditions

- [ ] Enterprise pack loaded (`docker load -i docking-pro-image.tar`; GPU optional)
- [ ] `DOCKING_PRO_TIER=enterprise` + valid `DOCKING_PRO_LICENSE_KEY` (no customer signing secret)
- [ ] Default UI is React at `https://<server>:8000/app` (or `http://127.0.0.1:8000/app` on loopback)
- [ ] Mac: Docker Desktop + `./start.sh` + browser only — **no native `.dmg`**
- [ ] Streamlit `:8501` is **optional rollback only** (`DOCKING_PRO_UI=streamlit` + compose profile)

---

## 1. Turn SSO on (required for shared lab)

In `.env` on the **central server** (IdP secrets stay here — not on every laptop):

```bash
DOCKING_PRO_SSO_ENABLED=1
DOCKING_PRO_SSO_COOKIE_SECRET=<openssl rand -hex 32>   # ≥32 chars; API refuses to start if missing
DOCKING_PRO_SSO_BOOTSTRAP_ADMINS=admin@your.org        # exact IdP email(s), comma-separated
DOCKING_PRO_SSO_PROVIDER=okta   # or azure / google
# plus DOCKING_PRO_SSO_<PROVIDER>_CLIENT_ID / _CLIENT_SECRET / _SERVER_METADATA_URL
```

- [ ] Cookie secret ≥32 characters
- [ ] Provider + CLIENT_ID / CLIENT_SECRET / SERVER_METADATA_URL set
- [ ] Bootstrap admin emails match IdP `email` claim exactly
- [ ] Restart stack after `.env` edits (`./start.sh` or compose)

API/startup **fail-closed** when Enterprise SSO is on but cookie/IdP is incomplete.

---

## 2. IdP redirect URIs

Register **all** that you will use:

| Client | Redirect URI |
|--------|----------------|
| React (default) | `https://<server-host>:8000/oauth/callback` (loopback: `http://127.0.0.1:8000/oauth/callback`) |
| Desktop loopback | `http://127.0.0.1:57892/callback` |
| Streamlit rollback (optional) | `https://<server-host>:8501/oauth2callback` |

Thin-client: use **HTTPS** hostnames for React redirect + desktop `DOCKING_PRO_DESKTOP_SERVER_URL=https://…:8000/app`.

---

## 3. Prefer thin-client central server

- [ ] One Docker host runs API + React (`:8000`); chemists use desktop/browser against it
- [ ] Laptops set `DOCKING_PRO_DESKTOP_SERVER_URL=https://arene.lab…:8000/app` (HTTPS required for remote)
- [ ] IdP client secret remains only on the server `.env`
- [ ] CSP on shipped desktop is loopback-oriented — remote HTTPS thin-client may need a desktop build with matching CSP (see `docs/DEV_DESKTOP.md`)

---

## 4. Per-user API keys (automation)

When SSO is on, the shared `DOCKING_PRO_API_KEY` is **rejected** (403).  
`/ui/client-config` does **not** hand out the shared key.

- [ ] Admins mint per-user keys in **Admin → API Keys / User Management**
- [ ] Pending users cannot run jobs or export until approved

---

## 5. Audit (HMAC, not Part 11)

- [ ] `DOCKING_PRO_AUDIT_HMAC_KEY` set (packs assemble via `update-customer.sh`)
- [ ] Prefer `DOCKING_PRO_AUDIT_STRICT=1` for shared labs
- [ ] Document to stakeholders: **tamper-evident HMAC only — not Part 11 WORM**

---

## 6. SQLite / `_team.db` (single writer)

- [ ] Keep `workspaces/_team.db` on local disk of the **one** API host
- [ ] Do **not** put `_team.db` on multi-host NFS/SMB with concurrent writers
- [ ] Thin-client desktops must not each run a writeable team DB against a shared network folder

---

## 7. Smoke before quote / demo

Run [`DESKTOP_TEST_MATRIX.md`](DESKTOP_TEST_MATRIX.md):

- [ ] T1–T4 desktop / SSO rows that apply to your topology
- [ ] IdP login → bootstrap admin lands as Admin
- [ ] Non-bootstrap user sees **Access pending admin approval**
- [ ] Approve → chemist can open station / run (or dry-run)
- [ ] Shared env API key rejected; per-user key works
- [ ] Export blocked for pending

---

## Quick “SSO off” reminder

SSO **off** (default even on Enterprise) = single-shared-user mode. Shared
`DOCKING_PRO_API_KEY` = full API. `DOCKING_PRO_USER` is a **display label**, not
auth. Do not sell or demo this as multi-chemist RBAC.

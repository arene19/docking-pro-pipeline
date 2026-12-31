# Arene Docking — SSO & User Management Setup

**Enterprise tier only.** SSO/RBAC is not available on Academic or Pro installs — if
you're on Pro, this document doesn't apply to your install; see `CUSTOMER_INSTALL.md`
instead. Setting `DOCKING_PRO_SSO_ENABLED=1` on an Academic or Pro install has **no
effect** (no login screen appears, nothing breaks) — it only activates when combined
with `DOCKING_PRO_TIER=enterprise` and a valid Enterprise `DOCKING_PRO_LICENSE_KEY`.

This guide is for the person administering the Docker/desktop install (sysadmin,
IT, or lab manager) — not a developer reference. It covers:

1. What SSO changes about who can use the app
2. Configuring one identity provider (Okta, Azure AD, or Google) end-to-end
3. The cold-start bootstrap-admin flow
4. Approving new sign-ins (`PENDING` → real role)
5. Adding a second provider
6. Troubleshooting

**Shared-lab sell / quote path (one page):** see
the Enterprise shared-lab checklist in the vendor's repository —
SSO on, IdP redirects, thin-client HTTPS, per-user API keys, audit HMAC
non-claims, and smoke matrix pointers.

---

## 1. What changes when SSO is enabled

With SSO **off** (the default, even on Enterprise), Arene Docking runs in
**single-shared-user mode**: no login screen, and every person who can reach the
UI or API shares one logical identity (`DOCKING_PRO_USER`, default `local`) for
audit trail and run history. That label is **not** authentication — anyone with
shell or `.env` access can change it. Do not treat audit trails or station RBAC
as authoritative until SSO is enabled.

**Shared-lab / multi-chemist Enterprise installs must set
`DOCKING_PRO_SSO_ENABLED=1`** (and configure an IdP below) before treating
audit or RBAC as per-user. Without SSO, the shared `DOCKING_PRO_API_KEY` grants
full API access to anyone who can read it. See also
`CUSTOMER_INSTALL.md` → *Enterprise without SSO*.

With SSO **on**:

- Every user must sign in with your organization's identity provider (IdP) before
  they can see the app at all.
- The **first time** anyone signs in, they're assigned a role:
  - Emails listed in `DOCKING_PRO_SSO_BOOTSTRAP_ADMINS` become **Admin** immediately.
  - Everyone else becomes **Pending approval** — they see a "waiting for admin
    approval" screen and cannot run jobs, view reports, or do anything else until
    an Admin promotes them.
- Only an **Admin** can promote a Pending user to a real role (Admin, Manager, or
  Chemist) via the **User Management** panel in the sidebar. There is no
  self-service sign-up — this is deliberate: a stray or misconfigured login can
  never silently grant real access to your data.
- Audit trail entries and run records are attributed to the signed-in email address
  instead of the spoofable `DOCKING_PRO_USER` env var.

### Roles at a glance

| Role | Can run jobs / view reports / export | Cloud batch & AWS credentials | Audit trail | Manage users |
| --- | :---: | :---: | :---: | :---: |
| **Admin** | ✓ | ✓ | ✓ | ✓ |
| **Manager** | ✓ | ✓ | ✓ | — |
| **Chemist** | ✓ | — | — | — |
| **Pending approval** | — | — | — | — |

---

## 2. Configure one identity provider

All SSO configuration is done through environment variables in your `.env` file
(the same file used for `DOCKING_PRO_TIER`, `DOCKING_PRO_LICENSE_KEY`, etc.) —
there is no `secrets.toml` to edit anywhere in this product.

### Step 1 — Register Arene Docking as an application with your IdP

Whichever provider you use, you'll register a new OIDC/OAuth application and get
back a **Client ID**, **Client Secret**, and a **Discovery URL** (also called
"issuer URL" or "well-known configuration URL"). You'll also need to tell the
provider your app's **redirect URI(s)**:

```
# React browser SSO (default)
http://<your-server-host>:8000/oauth/callback

# Streamlit rollback (optional)
http://<your-server-host>:8501/oauth2callback

# Desktop loopback (always register for desktop SSO)
http://127.0.0.1:57892/callback
```

For a browser-mode install on the same machine you're configuring, React uses
`http://127.0.0.1:8000/oauth/callback` (env `DOCKING_PRO_SSO_BROWSER_REDIRECT_URI`).
Streamlit rollback still uses `http://localhost:8501/oauth2callback`
(`DOCKING_PRO_SSO_REDIRECT_URI`). If Arene Docking is served from a
different host/port (reverse proxy, custom port), use that host/port instead —
it must exactly match the registered redirect URI.

<details>
<summary><strong>Okta</strong></summary>

1. In the Okta Admin Console: **Applications → Create App Integration → OIDC – OpenID
   Connect → Web Application**.
2. Sign-in redirect URI: `http://127.0.0.1:8000/oauth/callback` (also add `http://localhost:8501/oauth2callback` if you keep Streamlit rollback, and `http://127.0.0.1:57892/callback` for desktop)
3. Assign the application to the users/groups who should have access.
4. Copy the **Client ID** and **Client Secret** from the app's **General** tab.
5. Your discovery URL is `https://<your-okta-domain>/.well-known/openid-configuration`
   (e.g. `https://dev-12345.okta.com/.well-known/openid-configuration`).

</details>

<details>
<summary><strong>Azure AD (Microsoft Entra ID)</strong></summary>

1. In the Azure Portal: **Microsoft Entra ID → App registrations → New registration**.
2. Redirect URI (Web platform): `http://127.0.0.1:8000/oauth/callback` (also add Streamlit `http://localhost:8501/oauth2callback` and desktop `http://127.0.0.1:57892/callback` as needed)
3. Under **Certificates & secrets**, create a new client secret and copy its value
   immediately (it's only shown once).
4. Copy the **Application (client) ID** from the app's **Overview** page.
5. Your discovery URL is
   `https://login.microsoftonline.com/<tenant-id>/v2.0/.well-known/openid-configuration`.

</details>

<details>
<summary><strong>Google</strong></summary>

1. In Google Cloud Console: **APIs & Services → Credentials → Create Credentials →
   OAuth client ID → Web application**.
2. Authorized redirect URI: `http://127.0.0.1:8000/oauth/callback` (also add Streamlit `http://localhost:8501/oauth2callback` and desktop `http://127.0.0.1:57892/callback` as needed)
3. Copy the **Client ID** and **Client Secret**.
4. Discovery URL is always `https://accounts.google.com/.well-known/openid-configuration`.
5. Configure the **OAuth consent screen** with at least the `email` and `profile`
   scopes (Arene Docking requires the `email` claim to identify users).

</details>

### Step 2 — Add the env vars to your `.env`

```bash
# Enterprise tier + license key must already be set (see CUSTOMER_INSTALL.md)
DOCKING_PRO_TIER=enterprise
DOCKING_PRO_LICENSE_KEY=<your-enterprise-key>

# Turn SSO on (no-op if tier above isn't enterprise)
DOCKING_PRO_SSO_ENABLED=1

# React browser SSO redirect (must match IdP registration)
DOCKING_PRO_SSO_BROWSER_REDIRECT_URI=http://127.0.0.1:8000/oauth/callback
# Streamlit rollback only (optional):
# DOCKING_PRO_SSO_REDIRECT_URI=http://localhost:8501/oauth2callback

# Random long string used to sign the login session cookie — generate your own,
# e.g. `openssl rand -hex 32`. Treat this like a password; do not reuse across installs.
DOCKING_PRO_SSO_COOKIE_SECRET=<a-long-random-string>

# Which provider to show a login button for (lowercase, no spaces): okta, azuread, or google
DOCKING_PRO_SSO_PROVIDER=okta

# That provider's credentials (prefix matches DOCKING_PRO_SSO_PROVIDER, uppercased)
DOCKING_PRO_SSO_OKTA_CLIENT_ID=<client-id-from-your-idp>
DOCKING_PRO_SSO_OKTA_CLIENT_SECRET=<client-secret-from-your-idp>
DOCKING_PRO_SSO_OKTA_SERVER_METADATA_URL=https://dev-12345.okta.com/.well-known/openid-configuration

# Cold-start bootstrap: comma-separated emails that become Admin on first login.
# Set this to your own email (and any co-admins) before the first restart.
DOCKING_PRO_SSO_BOOTSTRAP_ADMINS=admin@yourcompany.com,it-lead@yourcompany.com
```

Restart Arene Docking (`Ctrl+C` then `./start.sh`, or restart the desktop app) after
editing `.env`.

### Step 3 — Sign in as the bootstrap admin

1. Open Arene Docking. You should see a **"Sign in to Arene Docking"** screen with a
   **"Log in with Okta"** (or your provider's name) button instead of the normal app.
2. Click it and complete your IdP's normal login flow.
3. If your email is in `DOCKING_PRO_SSO_BOOTSTRAP_ADMINS`, you land directly in the
   app with the **Admin** role (visible in the sidebar).
4. If it isn't, you'll see the **"Access pending admin approval"** screen instead —
   double check the email you signed in with matches exactly what you put in
   `DOCKING_PRO_SSO_BOOTSTRAP_ADMINS` (case-insensitive, but must otherwise match).

---

## 3. The cold-start bootstrap-admin flow, explained

`DOCKING_PRO_SSO_BOOTSTRAP_ADMINS` only matters for an email's **first ever** login.
Once a user has a row in the internal users table (i.e. they've logged in at least
once), their role is whatever an Admin last set it to — logging in again does not
re-check the bootstrap list. This means:

- You can remove an email from `DOCKING_PRO_SSO_BOOTSTRAP_ADMINS` after the first
  admin has logged in once; it won't demote them.
- There is intentionally **no** env var to change the default role a brand-new,
  non-bootstrap user gets — it is always **Pending approval**. This is a product
  decision, not a bug: it guarantees a misconfigured or unexpected login can never
  silently grant real access to your docking data.

---

## 4. Approving a Pending user

1. Sign in as an Admin.
2. If anyone is waiting, you'll see a sidebar notice: **"⏳ N users pending
   approval — see User Management."**
3. Open the **User Management (Admin)** panel (in the sidebar/main area).
4. Under **Pending approval**, pick a role (Admin, Manager, or Chemist) from the
   dropdown next to each waiting user and click **Approve**.
5. The user can now use the app the next time they reload the page (no need for
   them to log out/in again).

You can also change any existing user's role, or move someone back to **Pending**
to revoke their access, from the **All users** table further down the same panel.
Admins cannot demote their own account from this panel (to prevent accidentally
locking yourself out) — have another Admin change your role if needed.

---

## 5. Adding a second provider

Multi-provider login is supported out of the box — adding a second provider is
copy-paste env vars, not a code change:

```bash
# List every provider you want a login button for (order = button order)
DOCKING_PRO_SSO_PROVIDERS=okta,google

# Okta config (as above)
DOCKING_PRO_SSO_OKTA_CLIENT_ID=...
DOCKING_PRO_SSO_OKTA_CLIENT_SECRET=...
DOCKING_PRO_SSO_OKTA_SERVER_METADATA_URL=...

# Google config, same pattern
DOCKING_PRO_SSO_GOOGLE_CLIENT_ID=...
DOCKING_PRO_SSO_GOOGLE_CLIENT_SECRET=...
DOCKING_PRO_SSO_GOOGLE_SERVER_METADATA_URL=https://accounts.google.com/.well-known/openid-configuration
```

When `DOCKING_PRO_SSO_PROVIDERS` is set, it takes precedence over the singular
`DOCKING_PRO_SSO_PROVIDER` and the login screen shows one button per provider
listed.

---

## 6. Desktop app — system-browser SSO

The desktop app (**Windows + Linux**; packs ship those binaries only) supports
Enterprise SSO via a **system-browser OAuth** flow that avoids all
embedded-WebView restrictions (Google, Okta, and Azure AD all block sign-in
attempts from embedded WebViews as a phishing defense). See
the desktop-SSO architecture decision record in the vendor's repository for the full architecture decision.

**Mac:** there is no native desktop binary / `.dmg` in this release. On Mac use
Docker Desktop + `./start.sh`, then open **http://127.0.0.1:8000/app** in a
browser and complete SSO there. Do not use `./start-desktop.sh` on Mac.

### How it works

1. The user clicks **"Log in with \<Provider\>"** in the desktop window.
2. The desktop opens your **system browser** (Chrome, Edge, Safari, …) to your
   IdP's login page — no embedded WebView is involved.
3. The user completes their normal IdP login in the system browser.
4. The IdP redirects to a **loopback address** (`http://127.0.0.1:<random-port>/callback`)
   that the desktop is listening on — the system browser shows "Login successful,
   you may close this window."
5. The desktop verifies the identity token and establishes the session in the
   Arene Docking window.

### IdP redirect URI registration

In addition to the server redirect URI you registered in [Section 2](#2-configure-one-identity-provider),
register a second entry for desktop loopback. The desktop uses a random ephemeral
port so the IdP must accept the bare hostname:

| Provider | Platform entry type | Redirect URI to add |
|---|---|---|
| **Google** | Web application | `http://127.0.0.1` (any port, per RFC 8252) |
| **Okta** | Sign-in redirect URI (Native/SPA) | `http://localhost` |
| **Azure AD** | Mobile and desktop applications | `http://localhost` |

> Google allows any ephemeral port on `127.0.0.1` for installed apps. Okta and
> Azure accept `http://localhost` for native desktop clients. You do **not**
> need to register a specific port number.

### Central lab server mode (thin client)

When IT runs one shared Arene Docking server, point each desktop install at
it — either:

- **In-app (no `.env` editing required):** open the **Arene Docking → Server
  Settings…** menu (`Ctrl+,` / `Cmd+,`) in the desktop app, enter the central
  server's URL, click **Save**, and restart the app. This same screen also
  shows a read-only list of the SSO providers configured on that install
  (it doesn't let you pick one — sign-in provider selection is still the
  login screen described in [Section 5](#5-adding-a-second-provider)).
- **Via `.env`:** set this in `.env` on each desktop machine (or in the
  installer's pre-configured `.env`):

  ```bash
  DOCKING_PRO_DESKTOP_SERVER_URL=https://arene.lab.yourcompany.com:8000/app
  ```

Either way, the setting only takes effect on the **next launch** of the
desktop app (it's read once at startup) — restart after changing it.

With this set, the desktop skips local Docker entirely and acts as a thin
client. The IdP loopback redirect URI (`http://127.0.0.1` / `http://localhost`)
still lives on the desktop — there is no extra redirect URI to register for
the central server hostname beyond what browser-mode users already have.

The central server's API port (8000) must also be reachable from the desktop
machine (the desktop uses it for the identity-token handoff before opening the
WebView). On startup, the desktop probes:

- React UI / API health: `{DOCKING_PRO_DESKTOP_SERVER_URL}` (React at `/app`) and
  same host with path `/health` (e.g. `https://arene.lab.yourcompany.com:8000/health`)
- Optional Streamlit rollback: `{host}:8501/_stcore/health` when
  `DOCKING_PRO_UI=streamlit`

If either probe fails, the desktop shows a clear error instead of opening a
blank or half-working session. Common causes: API container not running on the
central server, reverse proxy not routing port 8000/`/app`, or a firewall blocking
port 8000 from desktop clients.

### Full IT checklist — redirect URIs

| Mode | Where to configure | Redirect URI |
|---|---|---|
| Browser React (default) | Server `.env`: `DOCKING_PRO_SSO_BROWSER_REDIRECT_URI` | `https://<server-host>:8000/oauth/callback` |
| Browser Streamlit (rollback) | Server `.env`: `DOCKING_PRO_SSO_REDIRECT_URI` | `https://<server-host>:8501/oauth2callback` |
| Desktop — loopback (new) | IdP OAuth app settings | `http://127.0.0.1` (Google) or `http://localhost` (Okta, Azure) |

Browser mode and desktop mode can share the **same** OAuth client application —
just add the loopback URI as a second allowed redirect URI in the IdP app.

---

## 7. SAML federation via OIDC bridge

Some enterprise IT teams mandate **SAML** for application SSO. Arene Docking's
built-in authentication is **OIDC-only** (Streamlit `st.login()` — there is no
SAML Service Provider in the product). **SAML terminates at the IdP**; Arene
Docking only ever receives OIDC tokens. In most cases you do **not** need SAML
support in Arene Docking itself: configure your identity provider to expose a
**SAML-backed identity source as an OIDC application**, then point Arene Docking
at that OIDC app using the same env vars as [Section 2](#2-configure-one-identity-provider).

- Procurement FAQ (“how do we answer the SAML checkbox?”): [SAML_BRIDGES.md](SAML_BRIDGES.md)
- Decision matrix / when a custom SP would be justified (rare): [SAML_SSO_OPTIONS.md](SAML_SSO_OPTIONS.md)

The subsections below are **IdP-side only** — Okta, Entra, and AD FS. Do not
configure (or expect) a SAML ACS URL on the Arene Docking server.

### Okta — SAML IdP behind an OIDC app

1. Ensure your corporate users authenticate through your existing **SAML 2.0
   IdP** (or Okta itself as SAML IdP).
2. In Okta Admin Console: **Applications → Create App Integration → OIDC – OpenID
   Connect → Web Application** (this is the app Arene Docking will use).
3. Sign-in redirect URI: `http://<your-server-host>:8000/oauth/callback` (same as
   [Section 2](#2-configure-one-identity-provider); also register Streamlit
   `:8501/oauth2callback` if you keep rollback).
4. Under **Assignments**, limit to the groups that should access Arene Docking.
5. If your users originate from an external SAML IdP, configure **Applications →
   Your SAML IdP → Sign On → Default Relay State** or use Okta's
   **Identity Provider routing rules** so the OIDC app's login flow still
   federates through SAML — users see their corporate login; Arene Docking
   receives a standard OIDC token with an `email` claim.
6. Copy the OIDC app's **Client ID**, **Client Secret**, and discovery URL
   (`https://<your-okta-domain>/.well-known/openid-configuration`) into your
   `.env` as `DOCKING_PRO_SSO_OKTA_*` variables.

### Azure AD (Microsoft Entra ID) — SAML federation with OIDC app

1. **Microsoft Entra ID → Enterprise applications** — confirm your primary
   corporate app uses SAML (or cloud-only Entra accounts).
2. **App registrations → New registration** — create a **Web** OIDC application
   for Arene Docking (this is separate from any existing SAML enterprise app).
3. Redirect URI (Web): `http://<your-server-host>:8000/oauth/callback`
   (plus Streamlit `:8501/oauth2callback` if needed).
4. **Certificates & secrets** → new client secret.
5. **Token configuration** → ensure `email` is emitted (openID optional claim or
   verified primary email).
6. If users must federate from an external SAML IdP, configure **Entra ID →
   External Identities / SAML federation** so the OIDC app's sign-in still
   routes through your SAML trust — Arene Docking only needs the Entra OIDC
   discovery URL:
   `https://login.microsoftonline.com/<tenant-id>/v2.0/.well-known/openid-configuration`.
7. Map the Entra **Application (client) ID** and secret to `DOCKING_PRO_SSO_AZUREAD_*`
   env vars (provider name `azuread`).

### Active Directory Federation Services (AD FS)

1. AD FS remains the SAML IdP for legacy applications.
2. Add a **Server application + Web API** (or **Web application**) in AD FS that
   exposes OIDC/OAuth2 endpoints to relying parties — AD FS 2019 supports OIDC
   RP registrations.
3. Register Arene Docking's redirect URI:
   `http://<your-server-host>:8000/oauth/callback`
   (plus Streamlit `:8501/oauth2callback` if needed).
4. Ensure the issued ID token includes a stable **email** claim (map from
   `http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress` or UPN).
5. Use the AD FS OIDC discovery document URL as
   `DOCKING_PRO_SSO_<PROVIDER>_SERVER_METADATA_URL` (provider key of your choice
   if you add a custom provider block — contact support if you need a non-Okta/Azure/Google
   provider label in the login button).

### Verification checklist

| Check | Pass criteria |
|---|---|
| OIDC discovery URL loads | JSON with `authorization_endpoint`, `token_endpoint` |
| Redirect URI | Byte-for-byte match between IdP app and `DOCKING_PRO_SSO_BROWSER_REDIRECT_URI` (React) or `DOCKING_PRO_SSO_REDIRECT_URI` (Streamlit) |
| Email claim | Login succeeds; sidebar shows SSO email, not `local` |
| SAML users | A SAML-only user can sign in through the OIDC bridge without a separate Arene Docking account |
| Desktop thin-client | Loopback redirect (`http://127.0.0.1` / `http://localhost`) still registered on the **same** OIDC app |

---

## 8. Troubleshooting

| Symptom | Cause / Fix |
| --- | --- |
| No login screen appears, app works as before | Expected if `DOCKING_PRO_TIER` isn't `enterprise`, or `DOCKING_PRO_SSO_ENABLED` isn't `1` — SSO is Enterprise-only and opt-in. |
| "`DOCKING_PRO_SSO_ENABLED=1` is set but no identity provider is configured" | Set `DOCKING_PRO_SSO_PROVIDER` (or `_PROVIDERS`) plus that provider's `CLIENT_ID`/`CLIENT_SECRET`/`SERVER_METADATA_URL` env vars. |
| Login redirects back to Arene Docking but you land back on the login screen | Usually a `redirect_uri` mismatch — `DOCKING_PRO_SSO_BROWSER_REDIRECT_URI` (React) or `DOCKING_PRO_SSO_REDIRECT_URI` (Streamlit) must be byte-for-byte identical to what's registered in your IdP app, including `http` vs `https` and trailing slashes. |
| "SSO identity token did not include an 'email' claim" error | Your IdP app registration isn't requesting/returning the `email` scope. Check the app's requested scopes include `email` (and `openid profile` are typically bundled by default). |
| Stuck on "Access pending admin approval" as the person who should be the first Admin | Check `DOCKING_PRO_SSO_BOOTSTRAP_ADMINS` contains the *exact* email your IdP returns (check for typos/aliases) and restart after editing `.env`. |
| Need to revoke someone's access | Sign in as Admin → **User Management** → set their role to **Pending approval** (or remove access at the IdP level too, for defense in depth). |
| REST API (port 8000) | With SSO enabled, use a per-user API key from **User Management**; the shared `DOCKING_PRO_API_KEY` is rejected (403). Each key inherits its user's role and station grants. See `API_QUICKSTART.md`. |
| Desktop login button opens a Google (or Okta/Azure) **block page** inside the app window saying "This browser or app may not be secure" | The embedded WebView is being used for OAuth instead of the system browser. This means the Tauri navigation interceptor is not running — check that you launched the **desktop** app (not `start.sh` in a browser), that `DOCKING_PRO_TIER=enterprise` and `DOCKING_PRO_SSO_ENABLED=1` are set, and that the desktop binary matches the current source (rebuild with `./start-desktop-dev.sh` if in doubt). The interceptor fires on `/_stcore/auth/login`; if you see this path in browser devtools but no system browser opens, file a bug with the desktop version. |
| Desktop: system browser opens but this window stays on "Opening your browser…" indefinitely | The loopback callback server timed out (default 5 minutes). Ensure your IdP redirect URI includes `http://127.0.0.1` (Google) or `http://localhost` (Okta/Azure) — see the table above. If the IdP rejected the redirect, it will show an error in the system browser. |
| Desktop: "Sign-in failed — No SSO credentials configured for provider 'google'" | The desktop `.env` (or the server `.env` in thin-client mode) is missing `DOCKING_PRO_SSO_GOOGLE_CLIENT_ID` / `_CLIENT_SECRET` / `_SERVER_METADATA_URL`. |

For general install/Docker issues unrelated to SSO, see `CUSTOMER_INSTALL.md`.

---

## 9. Station access grants (per-station RBAC)

Enterprise SSO adds a second layer of access control on top of global roles:

- **Admins** see every station — no explicit grant is required.
- **Managers and Chemists** only see stations listed in the `station_access` table.
  With no grant they see nothing, even on an install where nobody has been granted
  anything yet. This applies to the station list, opening a station, station ZIP
  export, and the REST API alike.
- **Pending** users see nothing.
- When a user **creates** a new station (sidebar or zip import), they are **auto-granted**
  access to that station only. Other team members do **not** gain visibility automatically.
- To let a colleague use an existing station, an **Admin** must grant access in
  **User Management → Station access** (or via the REST API for automation).

This default-deny model prevents a new login from inheriting another user's project
folders. It is intentional: team visibility always requires an explicit Admin grant.

> **Upgrading an install whose stations existed before SSO was enabled:** those
> stations have no `station_access` rows, so after this update Managers and
> Chemists see **no stations** until an Admin grants access in
> **User Management → Station access**. Admins still see everything. Earlier
> images (1.0.2 and 1.0.3) showed every station to approved users until the
> first grant existed; that exception has been removed.

---

## 10. Team database (`workspaces/_team.db`) — single writer

The Enterprise team index (`workspaces/_team.db`) stores run history, user rows,
per-station grants, audit events, and API-key hashes. It is a **single-writer**
SQLite database:

- Run **one** shared Arene Docking server process per install (or one container
  replica with a single attached volume).
- Do **not** place `_team.db` on SMB/NFS folders synced between laptops, or run
  multiple Streamlit instances against the same file from different hosts.
- Concurrent readers are supported (WAL mode), but only one process should write.

For multi-user teams, use the central lab server pattern in [Section 6](#6-desktop-app--system-browser-sso)
so every desktop thin-client talks to the same server — not separate copies of
`_team.db` on each machine.

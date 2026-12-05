# ADR-001: Desktop SSO Architecture — System-Browser OAuth + Central Lab Server

**Status:** Accepted (superseding UI note below)  
**Date:** 2026-07-07  
**Deciders:** Product (Arene Docking), Lab IT  
**Context:** Phase 1 of Enterprise desktop SSO + central-server UX polish

> **Current default (2026-07):** The ship path is **FastAPI + React** at
> `http://127.0.0.1:8000/app` (thin client: `DOCKING_PRO_DESKTOP_SERVER_URL=…:8000/app`).
> Browser React SSO uses `GET /oauth/login` + `/oauth/callback` on the API.
> Streamlit on `:8501` remains an optional rollback (`DOCKING_PRO_UI=streamlit`).
> Historical sections below still describe the Streamlit-era design that motivated
> system-browser OAuth; the desktop PKCE + `desktop_auth_code` handoff is unchanged.

---

## Context

The Arene Docking desktop app (Tauri + WebView2/WKWebView) embeds a WebView that
navigates to the application UI (`http://127.0.0.1:8000/app` for local Docker /
React, or a remote lab URL like `https://arene.lab.company.com:8000/app`).
At the time this ADR was written the embedded UI was Streamlit (`:8501`); the
OAuth constraints below still apply to any embedded WebView.

Streamlit's native OIDC support (`st.login()`) currently works in **browser mode**
only. Two blocking issues prevent it working in the desktop WebView:

1. **Google actively blocks OAuth in embedded WebViews** (phishing-detection
   heuristic). Okta and Azure AD have similar policies.
2. **Cookie persistence** between the embedded WebView and system browser is not
   shared. A session established in the WebView is lost on restart.

Additionally, the product owner wants the desktop to act as a **thin client** to a
**central lab server** run by IT — not just a local Docker silo.

---

## Three models evaluated

### Model A — Desktop always runs local Docker; central server = browser-only

- Desktop: starts Docker locally, Streamlit on `127.0.0.1:8501`.
- Central server: a separate `start.sh` browser deployment.
- OAuth: loopback works trivially for local Docker (system browser redirects to
  `http://127.0.0.1:8501/oauth2callback`, which is the same host/port as the
  WebView, making cookie injection straightforward).

**Rejected:** Violates "desktop as thin client." Requires IT to maintain two
separate installs per user (laptop + lab server), defeating the team-workspace
goal. Per-laptop Docker defeats the shared audit trail and team-run visibility.

---

### Model B — Desktop is thin client; OAuth redirect is on server hostname

- Desktop WebView points to `https://arene.lab.company.com:8501`.
- System browser does OAuth; redirect goes to
  `https://arene.lab.company.com:8501/oauth2callback`.
- Streamlit on the server processes the callback and sets a session cookie in
  the **system browser**.
- WebView needs that cookie injected from the system browser's cookie store.

**Problem:** WebView2 / WKWebView have isolated cookie stores from the system
browser. Cross-process cookie copying requires platform-specific unsafe FFI
(`ICoreWebView2CookieManager` on Windows, `WKHTTPCookieStore` on macOS). This is
complex, brittle across OS updates, and introduces memory-safety risk.

**Second problem:** A pure server-hostname redirect requires the IT-hosted
Streamlit server to have `redirect_uri=https://arene.lab.company.com:8501/oauth2callback`
in `.env`. That conflicts with the loopback preference and requires browser-mode
and desktop-mode users to share the same single redirect URI setting, meaning
browser users get a redirect_uri pointing to the server (fine) but desktop users
never get the code captured in the desktop process — they lose control of session
establishment.

**Rejected** as the primary path due to cookie injection complexity and the lack
of a clean session handoff mechanism.

---

### Model C (chosen) — Hybrid: Desktop PKCE + Server Session Verification

The desktop Tauri process acts as a **native OAuth client**:

1. User clicks "Log in" in the WebView.
2. Streamlit renders its normal login button. The WebView sends a navigation to
   an IdP URL. Tauri intercepts this navigation event and **stops** it.
3. Tauri generates a PKCE `code_verifier` / `code_challenge` pair and starts a
   loopback HTTP server on a random port (e.g. `http://127.0.0.1:59432`).
4. Tauri opens the **system browser** to the authorization URL, with
   `redirect_uri=http://127.0.0.1:<random_port>/callback`.
5. User authenticates in the system browser (no embedded WebView involved).
6. IdP redirects to `http://127.0.0.1:<random_port>/callback?code=...&state=...`.
7. Tauri's loopback server captures the code.
8. Tauri exchanges the authorization code for tokens at the IdP's token endpoint
   (using the same OAuth client credentials from `.env`, plus PKCE verifier). This
   yields an `id_token` (JWT with email + sub + iss claims).
9. Tauri calls the Streamlit server's new endpoint:
   `POST <server_url>/api/desktop/auth` with `{provider, id_token, nonce}`.
10. The server verifies the `id_token` signature against the IdP's JWKS endpoint
    (fetching and caching the public keys). It checks `iss`, `aud`, `exp`, `nonce`.
11. Server stores a short-lived `desktop_auth_code` (UUID, 60-second TTL, one-use)
    keyed to the verified identity claims.
12. Server responds with `{desktop_auth_code: "<uuid>"}`.
13. Tauri navigates the WebView to `<server_url>/?desktop_auth_code=<uuid>`.
14. Streamlit's `enforce_sso_gate()` detects `?desktop_auth_code=` in query params,
    looks it up in the store, calls `_resolve_and_persist_identity()` with the
    verified claims, clears the query param, and the WebView session is established.

**Result:** No cookie injection. No embedded WebView OAuth. Works for both local
Docker and remote lab server — only `<server_url>` differs.

---

## Consequences and trade-offs of Model C

| Property | Result |
|---|---|
| Google / Okta / Azure embedded WebView block | Not triggered — system browser handles auth |
| Cookie injection across browser/WebView | Not needed — WebView establishes its own session |
| Works for local Docker | ✅ (`server_url = http://127.0.0.1:8501`) |
| Works for remote central lab server | ✅ (`server_url = https://arene.lab.company.com:8501`) |
| Browser-mode SSO unchanged | ✅ (browser still uses `st.login()` + `/oauth2callback`) |
| Academic / Pro tier unchanged | ✅ (gate is still `sso_active()`) |
| IdP registration required | Desktop adds one loopback redirect URI per IdP app (Google/Okta/Azure all allow this per RFC 8252) |
| Offline / no-internet desktop | ❌ IdP must be reachable from desktop (same requirement as browser mode) |
| PKCE implementation | SHA-256 + Base64URL in Rust (`sha2`, `base64`, `rand` crates) — no secret distribution |

---

## Security properties

- **PKCE** (RFC 7636) eliminates the auth-code interception risk on loopback.
- `id_token` is verified server-side against the IdP's JWKS (signature, `iss`,
  `aud`, `exp`, `nonce`). The server never trusts a desktop-claimed identity without
  cryptographic verification from the IdP.
- `desktop_auth_code` is a one-use UUID with 60-second TTL. Replay and timing
  attacks are mitigated.
- Loopback port is random (ephemeral). Any port bound by another process causes
  Tauri to retry with a different port (up to 5 attempts).
- The shared secret used to sign `desktop_auth_code` lookups is the server's
  `DOCKING_PRO_SSO_COOKIE_SECRET` (already required for Enterprise SSO).

---

## IdP redirect URI checklist for IT admins

Register **two** redirect URIs for each IdP OAuth application (the existing server
URI plus the new loopback URI for desktop):

| Mode | Redirect URI to register |
|---|---|
| Browser (existing) | `https://<your-server-host>:<port>/oauth2callback` |
| Desktop (new) | `http://127.0.0.1` (Google: any loopback port) or `http://localhost` (Okta, Azure) |

**Google Cloud Console:** Under "Authorized redirect URIs", add
`http://127.0.0.1` as a separate entry. Google allows any ephemeral port on
`127.0.0.1` for installed-application clients per RFC 8252.

**Okta:** Add `http://localhost` under "Sign-in redirect URIs" for Native/SPA
apps. Okta also accepts loopback IPs for public clients.

**Azure AD (Microsoft Entra ID):** Under "Redirect URIs", add a "Mobile and
desktop applications" platform entry with `http://localhost`.

---

## Desktop server URL configuration

A new env var `DOCKING_PRO_DESKTOP_SERVER_URL` controls which UI server
the desktop connects to:

```
# .env (on the desktop machine / installer) — React (default)
DOCKING_PRO_DESKTOP_SERVER_URL=https://arene.lab.company.com:8000/app

# Streamlit rollback only:
# DOCKING_PRO_DESKTOP_SERVER_URL=https://arene.lab.company.com:8501
```

When **unset or empty**, the desktop defaults to local Docker
(`http://127.0.0.1:8000/app` when `DOCKING_PRO_UI=react`, or `:8501` for streamlit)
and starts the Docker stack as before. When **set**, the desktop skips Docker
startup entirely and navigates the WebView directly to the configured URL.
This makes the desktop a "thin client" — no local Docker required.

---

## Implementation order (Phase 1)

1. `docs/adr/ADR-001-desktop-sso.md` — this document ✅
2. `desktop/src-tauri/src/oauth_callback.rs` — loopback server + PKCE
3. `desktop/src-tauri/src/server_config.rs` — remote URL config, thin-client mode
4. `desktop/src-tauri/src/lib.rs` — wire OAuth flow + thin-client startup branch
5. `desktop/src-tauri/Cargo.toml` — add `sha2`, `base64`, `rand` deps
6. `src/docking_pro/ui/desktop_sso.py` — auth code store + JWKS id_token verifier
7. `src/docking_pro/ui/auth.py` — detect + consume `desktop_auth_code` query param
8. `src/docking_pro/ui/app.py` — register new `/api/desktop/auth` route in Streamlit
9. `.env.example`, `docs/SSO_SETUP.md` — desktop section + IT redirect URI checklist

---

## Open questions (post-Phase-1)

- **Multi-server desktop:** If a chemist switches between lab server and offline
  local Docker, should the desktop prompt to choose? Phase 2 UX decision.
- **Token refresh:** Long-lived sessions require refresh tokens. Currently Streamlit
  sessions persist across browser reloads via cookie. Desktop should do the same
  via WebView session persistence (WKWebView / WebView2 both persist cookies to disk
  by default). No additional work needed in Phase 1.
- **Offline mode:** When `DOCKING_PRO_DESKTOP_SERVER_URL` is set but the server is
  unreachable, should the desktop fall back to local Docker? Out of Phase 1 scope.

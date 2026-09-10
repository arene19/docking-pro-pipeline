# Desktop SSO — Manual Test Matrix

**Version:** 1.0  
**Last updated:** 2026-08-03  
**Applies to:** ADR-001 Model C (PKCE + loopback + system browser)

**Primary UI:** React at `http://127.0.0.1:8000/app` (desktop WebView). Streamlit on `:8501` is an optional `--profile streamlit` rollback only — do not treat Streamlit as the default beta path.

Run this matrix whenever you cut a desktop release or change any of:
- `desktop/src-tauri/src/oauth_callback.rs`
- `desktop/src-tauri/src/lib.rs` (navigation interceptor, native menu, Settings window)
- `desktop/src-tauri/src/server_config.rs` (`.env` read/write, thin-client mode resolution)
- `desktop/settings.html` / `desktop/dist/settings.html`
- `src/docking_pro/api/server.py` (`POST /desktop/auth`)
- `src/docking_pro/ui/desktop_sso.py`
- `src/docking_pro/ui/auth.py` (`enforce_sso_gate`)

---

## Prerequisites

1. **IdP redirect URI registered** — `http://127.0.0.1` (Google) or `http://localhost` (Okta/Azure).
2. **`.env` configured:**
   ```bash
   DOCKING_PRO_TIER=enterprise
   DOCKING_PRO_SSO_ENABLED=1
   DOCKING_PRO_SSO_PROVIDER=google          # or okta / azuread
   DOCKING_PRO_SSO_BOOTSTRAP_ADMINS=you@yourorg.com
   DOCKING_PRO_SSO_GOOGLE_CLIENT_ID=<id>
   DOCKING_PRO_SSO_GOOGLE_CLIENT_SECRET=<secret>
   DOCKING_PRO_SSO_GOOGLE_SERVER_METADATA_URL=https://accounts.google.com/.well-known/openid-configuration
   ```
3. **Desktop binary built** (`cargo tauri build` or AppImage from CI).
4. **Docker stack not already running** on ports 8000/8501 (desktop starts its own).

---

## Test Matrix

### T1 — Local Docker mode, happy path (core flow)

| Step | Action | Expected result | Pass? | Notes |
|------|--------|-----------------|-------|-------|
| T1.1 | Launch `start-desktop-dev.sh` | Window opens, shows loading screen | ☐ | |
| T1.2 | Wait for React UI at `/app` to load | Login / first-run page appears | ☐ | |
| T1.3 | Observe login page caption | Caption says "your system browser will open for sign-in" | ☐ | Desktop-specific caption |
| T1.4 | Click "Log in with Google" | Desktop window shows "Opening your browser for sign-in…" placeholder | ☐ | NOT embedded WebView OAuth |
| T1.5 | System browser opens | Browser navigates to `accounts.google.com` (not 127.0.0.1) | ☐ | Key test: system browser, not embedded |
| T1.6 | Complete Google sign-in | Browser shows "Login successful. You may close this window." | ☐ | Loopback callback page |
| T1.7 | Desktop window refreshes | Sidebar shows "Signed in as you@yourorg.com · Admin" | ☐ | Identity established |
| T1.8 | Run a docking job | Job completes normally | ☐ | |
| T1.9 | Check audit trail | `workspaces/*/runs/*/audit.jsonl` contains `"user_source":"authenticated"` | ☐ | |
| T1.10 | `curl http://127.0.0.1:8000/health` | Returns `{"status":"ok"}` or similar | ☐ | API must be up |

### T2 — Logout

| Step | Action | Expected result | Pass? | Notes |
|------|--------|-----------------|-------|-------|
| T2.1 | While logged in, click "Log out" in sidebar | Logout triggers without error | ☐ | |
| T2.2 | After logout | Login screen reappears (not embedded WebView login) | ☐ | |
| T2.3 | Click login again | Full system-browser SSO flow repeats (T1.4–T1.7) | ☐ | Interceptor still active |

> **Code note:** The `on_navigation` interceptor only intercepts `/_stcore/auth/login` paths.
> `/_stcore/auth/logout` passes through unchanged — this is intentional and tested in
> `tests/test_thin_client_e2e.py::test_logout_interceptor_passes_through_logout_path`.

### T3 — Thin-client mode (remote server)

| Step | Action | Expected result | Pass? | Notes |
|------|--------|-----------------|-------|-------|
| T3.1 | Set `DOCKING_PRO_DESKTOP_SERVER_URL=https://arene.lab.yourcompany.com:8000/app` in `.env` | | ☐ | |
| T3.2 | Launch desktop | Window opens; **no Docker compose up** (no spinner/startup delay) | ☐ | Skip-Docker confirmed |
| T3.3 | Login flow | Same system-browser PKCE flow as T1.4–T1.7 | ☐ | API POSTed to port 8000 on remote server |
| T3.4 | Sidebar identity | Shows remote server user identity | ☐ | |
| T3.5 | Unset `DOCKING_PRO_DESKTOP_SERVER_URL` | Back to local Docker mode | ☐ | |
| T3.6 | Quit the app while connected in thin-client mode | Quits immediately — **no** "Stop services?" dialog | ☐ | `is_local_docker` gate in `lib.rs` close handler |

### T3b — Settings window (in-app server URL config)

| Step | Action | Expected result | Pass? | Notes |
|------|--------|-----------------|-------|-------|
| T3b.1 | Launch desktop in local-Docker mode (no `DOCKING_PRO_DESKTOP_SERVER_URL` set) | App starts Docker and loads normally, unchanged | ☐ | Regression check — Settings feature must not affect default startup |
| T3b.2 | Open **Arene Docking → Server Settings…** menu (or `Ctrl+,` / `Cmd+,`) | Settings window opens; URL field is blank; providers line shows configured SSO providers or "No SSO providers configured." | ☐ | New window, label `settings` |
| T3b.3 | Enter an invalid value (e.g. `not a url`) and click **Save** | Inline error shown, `.env` is not modified | ☐ | `validate_desktop_server_url` rejection path |
| T3b.4 | Enter `https://arene.lab.yourcompany.com:8000/app` and click **Save** | Success message + "Quit now" / "Later" shown; `.env` now has `DOCKING_PRO_DESKTOP_SERVER_URL=...` | ☐ | `write_env_file_value` |
| T3b.5 | Enter `http://arene.lab.example.com:8000/app` (remote HTTP) and click **Save** | Inline error — remote URLs must be HTTPS | ☐ | `validate_desktop_server_url` HTTPS-only for non-loopback |
| T3b.5 | Click **Quit now**, relaunch the app | App starts in thin-client mode (T3.2–T3.4 behavior) | ☐ | Confirms the new value is picked up on next launch |
| T3b.6 | Reopen Settings, click **Use local Docker**, relaunch | Back to local-Docker mode; `.env` line is now empty (`DOCKING_PRO_DESKTOP_SERVER_URL=`) | ☐ | Clears via empty-string path |
| T3b.7 | Open Settings a second time without closing the first | Existing window is focused, not duplicated | ☐ | `open_or_focus_settings_window` |

### T4 — Error handling

| Step | Action | Expected result | Pass? | Notes |
|------|--------|-----------------|-------|-------|
| T4.1 | Cancel sign-in via **Cancel sign-in** link on waiting screen | Desktop returns to login immediately | ☐ | Preferred escape hatch |
| T4.1b | Close browser tab without completing login | After ~2 min, desktop shows "Sign-in failed" with "Return to login" | ☐ | Timeout is 120 s |
| T4.2 | Click "Return to login" after error | Login screen re-appears | ☐ | |
| T4.3 | New user (not in bootstrap list) logs in | "Access pending admin approval" screen | ☐ | |
| T4.4 | Admin approves new user in User Management | User can log in normally on next attempt | ☐ | |

### T5 — Platform matrix (run T1–T4 on each)

| Platform | Status | Tester | Date | Notes |
|----------|--------|--------|------|-------|
| Linux (Ubuntu 22.04) | ☐ | | | Primary dev platform |
| Linux (Ubuntu 24.04) | ☐ | | | |
| macOS 14 (Sonoma) | ☐ | | | Build with `cargo tauri build` on Mac |
| macOS 15 (Sequoia) | ☐ | | | |
| Windows 11 (native) | ☐ | | | Build with `cargo tauri build` on Windows |
| Windows 10 (native) | ☐ | | | |

> **macOS notes:**
> - Default browser used for system-browser OAuth. Confirm Safari/Chrome opens (not WKWebView).
> - Gatekeeper: first launch may require right-click → Open on unsigned builds.
> - Keychain prompt may appear on first loopback connection.
>
> **Windows notes:**
> - Loopback redirect URI is `http://localhost` (not `http://127.0.0.1`) for Okta/Azure.
>   For Google, `http://127.0.0.1` works on Windows 10+.
> - Windows Defender Firewall may prompt on first launch for port binding.
> - WSL builds: use `wsl.exe --distribution Ubuntu ./start-desktop-dev.sh`.

### T6 — IdP provider matrix

| Provider | Redirect URI to register | Status | Notes |
|----------|--------------------------|--------|-------|
| Google | `http://127.0.0.1` | ☐ | IdP configured in `.env` (`DOCKING_PRO_SSO_PROVIDER=google`). Linux + Windows Tauri binaries are built for **1.0.2** (`bin/docking-pro-desktop`, `bin/Arene Docking.exe`); T1–T4 still need a human click-through against the real IdP. Automated JWKS + auth-code chain covered by `tests/test_desktop_sso.py`. |
| Okta | `http://localhost` | ☐ | |
| Azure AD | `http://localhost` | ☐ | |
| Keycloak | `http://localhost` | ☐ | |

> **Google-specific:** Google blocks loopback redirect URIs that include a port number in the
> Cloud Console (add `http://127.0.0.1` not `http://127.0.0.1:12345`). The Tauri loopback
> server uses an ephemeral port; Google accepts this as long as the registered URI is
> `http://127.0.0.1` (port-agnostic for loopback per RFC 8252 §7.3).

### T7 — Thin-client mode & Settings window: real-binary status

| Item | Status | Notes |
|------|--------|-------|
| T3 (thin-client mode) on a real macOS/Windows binary | ☐ Pending interactive | **1.0.2** Windows `.exe` and Linux AppImage/`.deb` are built and shipped in customer packs. Automated coverage: `tests/test_thin_client_e2e.py` (53 tests with desktop SSO suite), Rust `server_config` tests. Full click-through (T3/T3b) still needs a human on the real binary against a live server. |
| T3b (Settings window) on a real macOS/Windows binary | ☐ Pending interactive | Same as T3 — binary available; native menu / Settings window / `invoke()` wiring not yet exercised in a running session this cycle. |
| CSP behavior for a real remote HTTPS thin-client host | ☐ Unverified (no known bug) | `tauri.conf.json`'s `security.csp` should allow the React UI origin (`http://127.0.0.1:8000` / remote `/app`). After `window.navigate()` to e.g. `https://arene.lab.example.com:8000/app`, `'self'` should resolve to that origin. Confirm empirically for thin-client HTTPS. |

---

## Automated test coverage (no manual steps needed)

These are covered by the automated test suite and do **not** need re-testing in this matrix:

| What | Location |
|------|---------|
| PKCE verifier/challenge/state/nonce generation | `desktop/src-tauri/src/oauth_callback.rs` `#[cfg(test)]` |
| Loopback TCP server, port binding | `oauth_callback.rs` tests |
| State mismatch (CSRF) detection | `oauth_callback.rs` tests |
| `parse_query` / `percent_decode` / `url_encode` | `oauth_callback.rs` tests |
| `build_auth_url` params | `oauth_callback.rs` tests |
| `server_config::api_url_from_server_url` | `server_config.rs` tests |
| `.env` parsing (quotes, comments, thin-client URL) | `server_config.rs` tests |
| `.env` writing (round-trip, overwrite-in-place, missing file, commented lines) | `server_config.rs::write_env_file_value_*` tests |
| Server URL validation (`http`/`https` required, empty clears, trims) | `server_config.rs::validate_desktop_server_url_*` tests |
| Provider config reading | `server_config.rs` tests |
| Navigation interceptor path logic | `server_config.rs::auth_login_path_is_intercepted_logout_is_not` |
| Multi-provider login screen renders one button per provider | `tests/test_ui_auth.py::test_render_login_screen_multi_provider_renders_button_per_provider` |
| JWKS id_token verification (all failure modes) | `tests/test_desktop_sso.py` |
| JWKS cache TTL | `tests/test_desktop_sso.py` |
| `handle_desktop_auth_request` happy path | `tests/test_desktop_sso.py` |
| Auth code TTL, one-use, purge | `tests/test_desktop_sso.py` |
| `POST /desktop/auth` — 200, 400, 401, 403 | `tests/test_desktop_auth_endpoint.py` (Docker) |
| Full auth-code → Streamlit session chain | `tests/test_desktop_auth_endpoint.py` (Docker) |
| `api_url_from_server_url` Python mirror | `tests/test_thin_client_e2e.py` |
| Full thin-client handoff + one-use | `tests/test_thin_client_e2e.py` (Docker) |
| Logout clears session state | `tests/test_thin_client_e2e.py` |
| UA detection (`_is_desktop_webview`) | `tests/test_ui_auth.py` |
| Desktop login caption | `tests/test_ui_auth.py` |

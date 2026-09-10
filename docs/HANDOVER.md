# Arene Docking — Handover Notes

Last updated: 2026-07-08

---

## Project overview

Arene Docking is a molecular docking pipeline with three tiers (Academic, Pro, Enterprise).
Stack: Docker + Streamlit 1.59 + FastAPI (port 8000) + Tauri desktop app.

Running the stack:
```bash
cd ~/docking_pro_pipeline
./start.sh                              # browser UI at http://localhost:8501
./scripts/switch-tier.sh enterprise    # switch tier and restart
docker compose down && ./start.sh      # clean restart
```

Always run from `~/docking_pro_pipeline`, never from `desktop/`.

---

## What has been built

### Phase 0 — SSO QA bug fixes

| Bug | Fix |
|-----|-----|
| Export tab crash | `export_audit_certificate_pdf_bytes()` returns `bytes(pdf.output())` in `compliance/audit_trail.py` |
| Stale User Management table | Versioned widget keys (`_user_mgmt_widget_rev`) in `ui/components/user_management.py` |
| Tab flicker / bleed | `@st.fragment` wrapper + per-tab fragment guards in `ui/app.py` |
| `MAIN_TAB_LABELS` ImportError on hard refresh | Tab labels moved to `ui/tab_nav.py` |

### Phase 0 — Admin tab

- New **6. Admin** tab (`ui/components/admin_tab.py`)
- Audit SHA-256 hashes hidden in collapsed expander
- Team runs heading has **?** popover explaining fields
- 5 tests in `tests/test_admin_tab.py`

### Phase 0 — Export performance

- Spinner while loading export dataframe
- PDF generated on button click only
- Station zip built on-demand (not eagerly on page load)

### Phase 0 — SSO / env troubleshooting

- `scripts/switch-tier.sh` was wiping SSO vars from `.env` on tier switch — fixed to preserve them
- Google SSO block restored in `.env`; containers recreated so vars reach Docker

### Phase 1 — Desktop Enterprise SSO (Model C)

Architecture: **system-browser PKCE + loopback → server verifies id_token → one-use
`desktop_auth_code` → WebView session**. No embedded WebView OAuth, no cookie injection.
Full decision record: `docs/adr/ADR-001-desktop-sso.md`.

**Rust (Tauri):**

| File | What it does |
|------|-------------|
| `desktop/src-tauri/src/oauth_callback.rs` | PKCE generation, loopback TCP server, OIDC token exchange |
| `desktop/src-tauri/src/server_config.rs` | Reads `DOCKING_PRO_DESKTOP_SERVER_URL`; resolves local-Docker vs thin-client mode |
| `desktop/src-tauri/src/lib.rs` | `run_native_desktop_sso()` helper; `on_navigation` interceptor cancels `/_stcore/auth/login` and runs system-browser OAuth instead; `desktop_sso_login` IPC command; thin-client startup branch |
| `desktop/src-tauri/tauri.conf.json` | Custom User-Agent `AreneDesktop/1.0 Tauri` for server-side detection |

**Python (server):**

| File | What it does |
|------|-------------|
| `src/docking_pro/ui/desktop_sso.py` | JWKS fetch + id_token verification; `desktop_auth_codes` store/consume |
| `src/docking_pro/db/workspace_db.py` | `desktop_auth_codes` SQLite table; `store_desktop_auth_code()` / `consume_desktop_auth_code()` |
| `src/docking_pro/api/server.py` | `POST /desktop/auth` — verifies id_token, returns one-use `desktop_auth_code` |
| `src/docking_pro/ui/auth.py` | `_is_desktop_webview()` UA detection; `_handle_desktop_auth_code()`; desktop login caption |

**Docs / config:**

- `.env.example` — `DOCKING_PRO_DESKTOP_SERVER_URL` entry
- `docs/SSO_SETUP.md` §6 — full desktop SSO guide; IT redirect URI table; thin-client setup
- `docs/SSO_SETUP.md` §7 — troubleshooting rows for embedded-WebView block, missing creds
- `docs/adr/ADR-001-desktop-sso.md` — full architecture spike

**Tests:** 45 passing in `tests/test_ui_auth.py` (auth-code consume path + UA detection + login captions).

### Phase 1.5 — Desktop SSO test completion

New automated tests added after Phase 1 handover:

| File | Tests | What it covers |
|------|-------|---------------|
| `tests/test_desktop_sso.py` | 18 | JWKS id_token verification (real RSA key pair + mocked requests), JWKS cache, `handle_desktop_auth_request`, auth-code TTL/one-use/purge |
| `tests/test_desktop_auth_endpoint.py` | 13 (Docker) | `POST /desktop/auth` — 200/400/401/403 paths, full auth-code → Streamlit session chain |
| `tests/test_thin_client_e2e.py` | 11 (7 Docker) | Thin-client `api_url_from_server_url` mapping, full remote-server handoff, logout interceptor |
| `desktop/src-tauri/src/oauth_callback.rs` | 28 Rust | PKCE generation/challenge, loopback binding, `parse_query`, `percent_decode`, `url_encode`, `build_auth_url`, `handle_callback_stream` (state mismatch, IdP error, valid code), `OAuthError` display |
| `desktop/src-tauri/src/server_config.rs` | 25 Rust | `api_url_from_server_url`, `.env` file reading (quotes, comments, first-match), `resolve_desktop_mode` (env var priority), `read_sso_provider_config`, `read_sso_providers`, navigation interceptor path logic (logout passes through) |

**Total new tests:** 53 Rust + 18 Python host + 20 Python Docker = **91 new tests**.

**Rust changes for testability:**
- `Cargo.toml`: added `features = ["unstable"]` to tauri (required for `on_navigation`), `[dev-dependencies] tempfile = "3"`
- `lib.rs`: wrapped `window.on_navigation(...)` in `#[cfg(not(test))]` block (the `desktop` cfg flag required by that API is only set during a full Tauri build, not during `cargo test --lib`)
- `oauth_callback.rs`: `parse_query`, `percent_decode`, `url_encode` promoted from `fn` to `pub(crate) fn` for test access

**Manual test matrix:** `docs/DESKTOP_TEST_MATRIX.md` — covers T1 (happy path), T2 (logout), T3 (thin-client), T4 (error handling), T5 (platform matrix: Linux/macOS/Windows), T6 (IdP provider matrix).

**Full flow (desktop):**
```
Click "Log in with Google"
  → st.login("google")
  → Streamlit navigates WebView to /_stcore/auth/login?provider=google
  → Tauri on_navigation fires → cancelled
  → "Opening your browser…" placeholder shown
  → System browser opens → user authenticates → IdP redirects to loopback
  → Tauri: token exchange → POST :8000/desktop/auth → desktop_auth_code
  → WebView navigates to /?desktop_auth_code=<uuid>
  → enforce_sso_gate() → session established
```

Browser mode (`./start.sh` → `http://localhost:8501`) is completely unchanged.

---

## What remains

### Must do before desktop SSO is confirmed working

1. **IdP console** — add loopback redirect URI (**pending manual step in Google Cloud Console**):
   - Google: `http://127.0.0.1` — navigate to https://console.cloud.google.com/apis/credentials,
     open client `147384097211-7rv4sj49ht8lcqfcj1jg7m5roektuc4d.apps.googleusercontent.com`,
     add `http://127.0.0.1` under "Authorized redirect URIs".
   - Okta / Azure AD: `http://localhost`

2. **Manual E2E smoke test** — follow `docs/DESKTOP_TEST_MATRIX.md` sections T1–T2:
   - `.env` is already configured for enterprise + Google SSO (see "Key env vars" below)
   - Run `./start-desktop-dev.sh`
   - Click login → confirm system browser opens (not embedded WebView) → confirm sidebar identity
   - Check `workspaces/*/runs/*/audit.jsonl` for `"user_source":"authenticated"`
   - `curl http://127.0.0.1:8000/health`

3. **Logout** — confirmed correct from code review and automated test
   (`tests/test_thin_client_e2e.py::test_logout_interceptor_passes_through_logout_path`):
   the `on_navigation` interceptor only intercepts `/_stcore/auth/login`; logout passes through.
   Manual confirmation: click "Log out" in sidebar → login screen re-appears.

### Phase 2 (out of current scope — ADR §open-questions)

- Multi-server picker (lab server vs local Docker)
- Offline fallback when `DOCKING_PRO_DESKTOP_SERVER_URL` is set but unreachable
- Token refresh / long-session handling beyond WebView cookie persistence

---

## Key paths

| What | Path |
|------|------|
| UI entry | `src/docking_pro/ui/app.py` |
| Tab nav | `src/docking_pro/ui/tab_nav.py` |
| Admin tab | `src/docking_pro/ui/components/admin_tab.py` |
| SSO gate | `src/docking_pro/ui/auth.py` |
| Desktop PKCE | `desktop/src-tauri/src/oauth_callback.rs` |
| Desktop IPC + interceptor | `desktop/src-tauri/src/lib.rs` |
| SSO docs | `docs/SSO_SETUP.md` |
| ADR | `docs/adr/ADR-001-desktop-sso.md` |
| Start script | `~/docking_pro_pipeline/start.sh` |

## Key env vars (Enterprise SSO)

```bash
DOCKING_PRO_TIER=enterprise
DOCKING_PRO_SSO_ENABLED=1
DOCKING_PRO_SSO_PROVIDER=google
DOCKING_PRO_SSO_BOOTSTRAP_ADMINS=you@yourorg.com
DOCKING_PRO_SSO_CLIENT_ID=...
DOCKING_PRO_SSO_CLIENT_SECRET=...
DOCKING_PRO_SSO_SERVER_METADATA_URL=https://accounts.google.com/.well-known/openid-configuration
DOCKING_PRO_SSO_REDIRECT_URI=http://localhost:8501/oauth2callback

# Thin-client (optional — unset = local Docker)
DOCKING_PRO_DESKTOP_SERVER_URL=https://arene.lab.yourcompany.com:8501
```

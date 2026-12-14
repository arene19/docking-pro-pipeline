# Review 12 — Desktop app (Tauri / Rust)

Files reviewed: desktop/src-tauri/src/{lib.rs, server_config.rs, oauth_callback.rs, session_store.rs, main.rs}, desktop/src-tauri/tauri.conf.json, desktop/src-tauri/capabilities/*.json, desktop/src-tauri/permissions/*.toml, src/docking_pro/desktop_launch.py

## Progress
- [x] reviewed desktop/src-tauri/src/lib.rs
- [x] reviewed desktop/src-tauri/src/server_config.rs
- [x] reviewed desktop/src-tauri/src/oauth_callback.rs
- [x] reviewed desktop/src-tauri/src/session_store.rs
- [x] reviewed desktop/src-tauri/src/main.rs (nothing)
- [x] reviewed desktop/src-tauri/tauri.conf.json (no standalone finding; see #2)
- [x] reviewed desktop/src-tauri/capabilities/*.json (see #2)
- [x] reviewed desktop/src-tauri/permissions/*.toml (see #2)
- [x] reviewed src/docking_pro/desktop_launch.py (nothing major)

Known-issue check: AUDIT_BACKLOG Phase 9 (P9-001..014). No regression found for P9-004 or P9-008. Finding #3 is a side effect of the P9-002 fix, but it is a new bug, not a reopening of P9-002.

## Findings

### 1. The SSO and saved-session IPC commands are synchronous, so they freeze the whole app on the main thread
- Where: desktop/src-tauri/src/lib.rs:419-422 (desktop_sso_login), 402 (rx.recv), 884-891 (restore_desktop_session), 852-872 (retry loop); called from web/src/desktop.ts:24
- Severity: high
- Trigger:
  - In Tauri v2, a `#[tauri::command]` that is not `async` runs on the main (UI) thread.
  - `desktop_sso_login` blocks in `rx.recv()` until the user finishes signing in in the external browser, which can take up to the 120s OAuth timeout. During that time the window does not repaint and the in-app "Cancel sign-in" control cannot be clicked.
  - `restore_desktop_session` runs up to 8 blocking `ureq::post` attempts with 750ms sleeps and no `.timeout()` (ureq 2 has no default timeout), so a slow or hung server freezes the app too.
- Evidence:
  - `419 #[tauri::command]`
  - `420 fn desktop_sso_login(app: AppHandle, provider: String, remember_login: Option<bool>) -> Result<String, String> {`
  - `402 let result = rx.recv().map_err(|e| e.to_string())?;`
  - `885 fn restore_desktop_session() -> Option<String> {`
  - `856 let response = match ureq::post(&endpoint)` (no timeout)
- Confidence: confirmed. Sync commands running on the main thread is documented Tauri v2 behaviour, and the blocking calls are in the code.
- Fix idea: mark the commands `async` (or `#[tauri::command(async)]`) and add `.timeout(...)` to every ureq call.

### 2. Whatever answers health checks on 127.0.0.1:8001 is chosen as the app server, receives the saved login token, and gets IPC
- Where: desktop/src-tauri/src/server_config.rs:186-243 (newest_loopback_app_url / pick_ready_app_url); lib.rs:2063-2075; lib.rs:845-891; capabilities/default.json `remote.urls`
- Severity: high
- Trigger: a process on `127.0.0.1:8001` (a leftover second install or test server, or another user's process on a shared machine) answers `/health` with `{"status":"ok"}` and `/app/` with 2xx.
  - That URL is tried before the requested `:8000` and becomes `EFFECTIVE_SERVER_URL`. The same applies to any loopback URL in `%LOCALAPPDATA%\DockingProBuild\active-ui.txt`.
  - Startup then calls `try_silent_desktop_login(&app_url)`, which POSTs the long-lived `desktop_session_token` to that server's `/desktop/session`.
  - If that server answers 401/403 (for example a different install), the saved login is deleted locally.
  - The main window loads that origin, and `remote.urls` (`http://127.0.0.1:*/*`) gives any loopback page IPC. Its scripts can call `restore_desktop_session` (which returns a fresh login code with no origin check), `desktop_sso_login` and `clear_desktop_session`.
  - Unlike `desktop_launch.url_is_healthy`, the Rust side does not check the install-id or the app name.
- Evidence:
  - `let mut urls: Vec<String> = vec!["http://127.0.0.1:8001/app".to_string()];`
  - `if react_ui_readiness(&candidate) == UiReadiness::Ready { return candidate; }`
  - `2063 local_url = server_config::newest_loopback_app_url(&local_url);`
  - `2075 let silent = try_silent_desktop_login(&app_url);`
  - `.send_json(serde_json::json!({ "desktop_session_token": token }))`
- Confidence: confirmed in the code. Not proven: whether a non-installed process on :8001 occurs in practice.
- Fix idea: require `/health` to report this install's id (the same rule as `desktop_launch.url_is_healthy`), limit `remote.urls` to the exact chosen origin, and check the calling webview's URL in the session commands.

### 3. Closing the window during startup and then choosing Cancel leaves the app stuck on the splash
- Where: desktop/src-tauri/src/lib.rs:985-1006, 1030-1040, 2071-2073
- Severity: medium
- Trigger: the user clicks X while startup is still waiting for Docker or health checks, then picks Cancel in the quit dialog.
  - The close handler sets `shutdown=true` and joins the startup thread. Startup returns "Startup cancelled", and the error is suppressed because `shutdown` is true.
  - Cancel resets `shutdown=false` and shows the main window, but nothing restarts startup.
  - The window stays on the splash with no navigation and no error, and the only way out is to quit and relaunch.
- Evidence:
  - `987 LIFECYCLE.shutdown.store(true, Ordering::SeqCst);`
  - `990 join_startup_thread();`
  - `1001 LIFECYCLE.shutdown.store(false, Ordering::SeqCst);` (no restart of startup)
  - `1037 if !LIFECYCLE.shutdown.load(Ordering::SeqCst) {` (error dialog skipped)
- Confidence: confirmed.
- Fix idea: ask before cancelling startup (join only after the user confirms quit), or restart `startup_sequence` on Cancel.

### 4. The OAuth loopback listener ends sign-in on the first connection it accepts, whatever it is, and an idle connection can hang it
- Where: desktop/src-tauri/src/oauth_callback.rs:162-163, 176-187; lib.rs:402
- Severity: medium
- Trigger: during sign-in, any page in the user's browser runs `fetch('http://127.0.0.1:<port>/x')`, or a browser preconnect opens a socket and sends nothing.
  - In the first case the handler parses that request (the path is never checked to be `/callback`) and returns "no code". The listener is then dropped, so the real IdP redirect gets "connection refused" and sign-in fails.
  - In the second case (Unix), the accepted stream is blocking with no read timeout, so `read_line` waits forever. The cancel flag and the deadline are never checked again, and `rx.recv()` in `lib.rs:402` hangs the IPC call.
  - The `state` check still prevents token theft, so this is a denial of service, not a takeover.
- Evidence:
  - `162: match listener.accept() {`
  - `163:     Ok((stream, _)) => return handle_callback_stream(stream, expected_state),`
  - `176: let mut reader = BufReader::new(stream.try_clone().unwrap());`
  - `178: reader.read_line(&mut request_line)`
- Confidence: confirmed for "first connection wins" and for the hang on Unix. Not proven: on Windows the accepted socket inherits non-blocking mode from the listener, so `read_line` could instead fail with WouldBlock when the request bytes arrive late.
- Fix idea: set the stream to blocking with a read timeout, accept only `GET /callback` with a matching `state`, and keep looping on anything else until the deadline.

### 5. Thin-client server URLs from `.env` or the environment skip the "https unless loopback" rule, and the loopback test falls back to a substring match
- Where: desktop/src-tauri/src/server_config.rs:321-339 (resolve_desktop_mode), 311-315 (is_loopback_server_url); the token is posted at lib.rs:406
- Severity: medium
- Trigger: `DOCKING_PRO_DESKTOP_SERVER_URL=http://lab-server:8000/app` set in `.env` or in the environment.
  - The value is never passed through `validate_desktop_server_url`, so the app runs in RemoteServer mode over plain http.
  - `post_id_token_to_server(&server_url, …)` then sends the IdP `id_token` and the session cookies in cleartext.
  - Separately, `http://localhost.attacker.com/app` is classified as loopback because of the `contains("://localhost")` fallback, and is accepted as a loopback candidate in `newest_loopback_app_url`.
- Evidence:
  - `323: let url = val.trim().to_string();`
  - `328: return DesktopMode::RemoteServer { url };`
  - `312: lower.contains("://127.0.0.1")`
  - `313: || lower.contains("://localhost")`
- Confidence: confirmed (neither path validates the URL). The exposure depends on who writes `.env` (an admin or a deployment script).
- Fix idea: run `validate_desktop_server_url` inside `resolve_desktop_mode` and fail closed; decide loopback from the parsed host only.

### 6. The saved login token is always written to a plaintext file, and that file is read before the OS keyring
- Where: desktop/src-tauri/src/session_store.rs:98-109, 46-58, 72-76
- Severity: medium
- Trigger: any "remember me" login.
  - `save_session_token` always writes `desktop-session.token` in plaintext, and `load_session_token` prefers that file, so the keyring adds no protection.
  - On Unix the file is created with the umask and then chmod'ed to 0600, with the chmod error ignored.
  - `clear_fallback` ignores a failed delete and still returns Ok, so logout can report success while the token stays on disk.
- Evidence:
  - `99: store_fallback(token)?;`
  - `105: if let Some(token) = load_fallback() {`
  - `55: let _ = fs::set_permissions(&path, fs::Permissions::from_mode(0o600));`
  - `75: let _ = fs::remove_file(path);`
- Confidence: confirmed.
- Fix idea: use the keyring first and the file only when the keyring fails (protected with DPAPI on Windows, created 0600 on Unix), and report a failed delete.


Dropped during verification: 3
- Newline injection into `.env` through `set_desktop_server_url`: real in the code (rust-url strips LF and the raw input is stored), but only the bundled Settings window can call that command.
- Second quit dialog losing its sender to the first dialog's `Destroyed` event: plausible, but recovers on the next close attempt, so not major.
- `desktop_launch.py main(["write"])` crashing with ValueError on a non-integer `DOCKING_PRO_API_PORT`: minor CLI crash.

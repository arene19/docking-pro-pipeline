# Review 01: Auth, SSO, RBAC, identity

Area: `01-auth-rbac`. Review only, no code changed. Reviewed 2026-12-13 against `main` @ 8de9b88.

Files reviewed:
- src/docking_pro/api/auth.py
- src/docking_pro/api/admin_routes.py
- src/docking_pro/api/scim_router.py
- src/docking_pro/api/oauth_browser.py
- src/docking_pro/shared/sso.py
- src/docking_pro/shared/desktop_sso.py
- src/docking_pro/identity_gov/ (`__init__`, entitlements, metering, saml_bridge, scim)
- src/docking_pro/licensing/rbac.py
- src/docking_pro/identity.py
- src/docking_pro/install_identity.py

Call sites read only to trace triggers: `paths.py` (station context), `compliance/audit_trail.py` (`_audit_jsonl_path`), `db/workspace_db.py` (`upsert_user`, `set_user_role`), `api/server.py` (`/desktop/auth`), `desktop/src-tauri/src/oauth_callback.rs` (nonce origin).

AUDIT_BACKLOG check: area items N-001, N-002, N-006, N-007, N-010 and N-018 are tagged FIXED. Finding 2 below reaches the N-006 outcome (zero Admins) through a new path, SCIM, that the N-006 fix doesn't cover. Nothing else here repeats a closed item.

Checked and found sound:
- API keys are compared by hash or with `compare_digest`, and the shared key is refused under SSO.
- RBAC denies by default, and a Pending user has no permissions.
- The SCIM bearer token is compared with `hmac.compare_digest` through a router-level dependency.
- Browser OAuth binds `state` and nonce to an HMAC-signed cookie that expires, and the redirect target is fixed.
- id_token checks cover the JWKS signature, `iss`, `aud` and `exp`.
- Desktop one-time codes are consumed atomically and expire after 60 s.
- The SAML bridge only runs an environment-readiness checklist and handles no assertions.

---

### 1. `active_station_context` scopes requests through a process-wide env var, so concurrent admin requests read another station's data and the env var can stay stuck
- Where: src/docking_pro/paths.py:47-75. Reached from src/docking_pro/api/admin_routes.py:281-287 (`GET /admin/runs/history`) and :303-310 (`GET /admin/audit/runs/{run_id}`).
- Severity: high
- Trigger: The admin handlers are sync `def`, so FastAPI runs them in parallel worker threads.
  1. R1 (`station_id=A`) sets `os.environ["DOCKING_PRO_STATION"]=A`.
  2. R2 (`station_id=B`) saves prev=A and sets B.
  3. R1's `list_run_history()` resolves `rel("runs")` through `get_active_station()`, which reads the env var **before** the ContextVar. R1 therefore returns station B's run history, which may be a station R1's caller has no grant for.
  4. R1 exits and pops the env var. R2 exits and restores A, so the env var stays at A for good.
  5. From then on, every unscoped `rel()` user in the process (unscoped history and audit views, and anything else that calls `rel()`) reads and writes station A.
- Evidence:
  ```
  paths.py:49    env_station = os.environ.get("DOCKING_PRO_STATION")
  paths.py:50    if env_station:
  paths.py:51        return env_station
  paths.py:66    prev_env = os.environ.get("DOCKING_PRO_STATION")
  paths.py:67    os.environ["DOCKING_PRO_STATION"] = station_id
  ```
- Confidence: confirmed by tracing the code. The interleaving was not reproduced at runtime.
- Fix idea: In request paths, scope only through the ContextVar, or pass explicit `station_root(station)` paths, and never touch `os.environ` per request. Alternatively, have `get_active_station` prefer the ContextVar.

### 2. A SCIM role PATCH bypasses the last-Admin guard and silently demotes Admins to the default role
- Where: src/docking_pro/api/scim_router.py:233-239, :140; src/docking_pro/identity_gov/scim.py:152-154, :183-185; src/docking_pro/db/workspace_db.py:357-363
- Severity: high
- Trigger: The IdP sends `PATCH /Users/<admin>` with `roles` set to `[{"value":"admin"}]` or `[{"value":"chemist"}]`. Our own GET emits `"roles":[{"value":"admin"}]` (scim.py:214), so an IdP that echoes it back triggers this.
  1. `_role_from_scim_roles_field` skips the `admin` value.
  2. `resolve_provision_role` falls back to `DOCKING_PRO_SCIM_DEFAULT_ROLE` (chemist) for any Admin not in the bootstrap list.
  3. `_update_user` writes the new role through `upsert_user`, a raw `UPDATE users SET role = ?` that has none of `set_user_role`'s guards.

  Result: UI-promoted Admins are demoted on every sync. Demoting the sole Admin leaves zero Admins, the lockout N-006 was meant to prevent.
- Evidence:
  ```
  scim.py:152        if value == Role.ADMIN.value:
  scim.py:154            continue
  scim.py:185    return scim_default_role()
  scim_router.py:235  role = resolve_provision_role(email, {"roles": merged.get("roles")})
  scim_router.py:140  upsert_user(email=email, role=role, display_name=display_name, touch_login=False)
  ```
- Confidence: confirmed for the code path. Whether a given IdP sends `roles` depends on its attribute mapping. Reopens the N-006 outcome through SCIM.
- Fix idea: Route SCIM role changes through `set_user_role`, so the last-Admin, seat and revocation logic applies. If the user is currently Admin and the IdP sends only `admin` or unknown values, keep the existing role.

### 3. Station-restricted Managers can read audit trails and certificates, and e-sign runs, by omitting `station_id`, which skips the station check
- Where: src/docking_pro/api/admin_routes.py:302-310 (audit view), :326-335 (`_certificate_response`), :433-449 (`POST /admin/audit/esign`)
- Severity: medium
- Trigger: A Manager with grants for only some stations calls `GET /admin/audit/runs/<run_id>` with no `station_id`.
  1. `_checked_station` returns None, so `assert_station_access` never runs.
  2. `_audit_jsonl_path` falls back to `rel("runs", run_id)`: the install's default runs folder, or whatever station finding 1 left in the env var.

  The same happens for `certificate.pdf`/`.txt` and for e-signing a run's certificate. `run_history` blocks exactly this case (lines 276-279), but these three routes do not.
- Evidence:
  ```
  admin_routes.py:276    if station is None and _station_scope(caller) is not None:
  admin_routes.py:279        raise HTTPException(status_code=400, detail="station_id is required")
  admin_routes.py:302    station = _checked_station(caller, station_id)
  audit_trail.py:121     safe_id = validate_run_id(run_id)
  audit_trail.py:122     return rel("runs", safe_id) / _AUDIT_JSONL
  ```
- Confidence: confirmed
- Fix idea: Add the same `station is None and _station_scope(caller) is not None → 400` guard to `audit_trail_view`, `_certificate_response` and `audit_esign`.

### 4. SCIM deactivate or DELETE of the last Admin returns 500 and leaves the departed user with Admin access
- Where: src/docking_pro/api/scim_router.py:94-96 (reached from PATCH `active:false` at :224-225 and DELETE at :247); src/docking_pro/db/workspace_db.py:393-400
- Severity: medium
- Trigger: The IdP deprovisions the sole Admin. `set_user_role(email, "pending")` raises `ValueError("Cannot demote the last Admin…")`, and `_deactivate_user` doesn't catch it, so FastAPI returns 500. The IdP keeps retrying, and the deprovisioned user keeps the Admin role, API keys and desktop sessions. Nothing reports the cause back to the IdP.
- Evidence:
  ```
  scim_router.py:94      if current_role != Role.PENDING.value:
  scim_router.py:96          set_user_role(email, Role.PENDING.value)
  workspace_db.py:397    if int(admin_count["c"] if admin_count else 0) <= 1:
  workspace_db.py:398        raise ValueError(
  ```
- Confidence: confirmed
- Fix idea: Catch `ValueError` and return a SCIM 409 with a clear message. Also decide whether to at least revoke the user's credentials and log an alert.

### 5. `/desktop/auth` checks the id_token nonce against a value the caller supplies, so any valid id_token can be replayed into a 30-day remember-me session
- Where: src/docking_pro/api/server.py:1523-1538; src/docking_pro/shared/desktop_sso.py:361-365, :400-401
- Severity: medium
- Trigger: The endpoint is unauthenticated apart from a rate limit. The nonce is generated client-side (`oauth_callback.rs:62`) and the server has no record of it. Anyone holding a still-valid id_token for this `client_id` posts `{provider, id_token, nonce: <the token's own nonce claim>, remember_me: true}`. They get a one-time desktop auth code and a remember-me token that lasts 30 days, well beyond the id_token's own lifetime of about 1 h. The token could come from logs, a proxy, or the web SSO flow if it shares the client. The "possible replay attack" check can never fire for this caller.
- Evidence:
  ```
  server.py:1523         nonce = str(body.get("nonce", "") or "").strip()
  desktop_sso.py:362     if not token_nonce or token_nonce != nonce:
  desktop_sso.py:401     session_token = issue_desktop_session_token(provider, claims) if remember_me else None
  ```
- Confidence: plausible. The code path is confirmed; how an attacker obtains a victim's live id_token is not proven.
- Fix idea: Have the server issue the nonce as a short-lived, single-use record before the desktop starts the OAuth flow. Or keep a store of used `jti`/nonce values until the token expires.

### 6. `expires_days` on API key minting is accepted and silently ignored, so every minted key is permanent
- Where: src/docking_pro/api/admin_routes.py:161-163, :903-907; src/docking_pro/db/workspace_db.py:591 (`lookup_user_api_key`)
- Severity: medium
- Trigger: An Admin automation calls `POST /admin/users/x/api-keys` with `{"expires_days": 30}` and gets a 200 with a key. The value is never passed to `mint_user_api_key` or stored, and lookups filter only on `revoked_at IS NULL`, so the key authenticates forever. The web UI doesn't send the field, so only API and SDK callers hit this.
- Evidence:
  ```
  admin_routes.py:163    expires_days: int | None = None
  admin_routes.py:903        plaintext = mint_user_api_key(
  admin_routes.py:904            email,
  admin_routes.py:905            label=body.label,
  workspace_db.py:591    WHERE key_hash = ? AND revoked_at IS NULL
  ```
- Confidence: confirmed
- Fix idea: Store `expires_at` and check it in `lookup_user_api_key`. Until then, reject requests that set `expires_days` with a 400.

### 7. Concurrent SCIM provisioning can exceed the licensed seat count
- Where: src/docking_pro/api/scim_router.py:113-118 (`_create_user`), :133-140 (`_update_user`)
- Severity: medium
- Trigger: Okta and Entra provision in parallel. N concurrent `POST /Users` (or pending→active PATCH) requests arrive when the install is at limit-1. Each runs `assert_scim_can_add_seat()`, which counts seats on its own connection, and then `upsert_user` writes in a separate transaction. All N pass the check, so the seat entitlement is exceeded.
- Evidence:
  ```
  scim_router.py:113    if role_is_billable(role):
  scim_router.py:115            assert_scim_can_add_seat()
  scim_router.py:118    upsert_user(email=email, role=role, display_name=display_name, touch_login=False)
  ```
- Confidence: plausible. The check-then-write gap is clear from the code; concurrent requests were not run.
- Fix idea: Do the seat count and the insert or update in one `BEGIN IMMEDIATE` transaction, as `set_user_role` does for its seat check.

---

Dropped during verification: 3
- Managers can set and clear legal holds with `VIEW_AUDIT_TRAIL`: intended. The AdminPage shows hold management to Manager+, and the retention purge itself stays Admin-only.
- Install-wide `/admin/audit/events/export` and `evidence.zip` for Managers: documented as the central SIEM export, and an intent to scope it by station was not shown.
- Hard-coded fallback cookie secret in `oauth_browser._cookie_secret`: unreachable, because `sso_misconfiguration_error` blocks startup without a secret of at least 32 characters.

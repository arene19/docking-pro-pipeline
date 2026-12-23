# Review 13 — React web app: core, auth and admin pages

Area: 13-web-core. Rules: "Shared rules" in docs/REVIEW_PROMPTS.md.
AUDIT_BACKLOG.md: no entries match any file in this area.

## Progress

- [x] reviewed web/src/api.ts
- [x] reviewed web/src/state.tsx
- [x] reviewed web/src/main.tsx (no major findings)
- [x] reviewed web/src/Layout.tsx (no major findings)
- [x] reviewed web/src/runConfig.ts (no major findings)
- [x] reviewed web/src/pages/LoginPage.tsx
- [x] reviewed web/src/pages/AdminPage.tsx
- [x] reviewed web/src/pages/StationsPage.tsx
- [x] reviewed web/src/pages/SettingsPage.tsx
- [x] reviewed web/src/pages/FirstRunPage.tsx

Method: 3 subagents (A = api.ts, LoginPage; B = state.tsx, Layout, StationsPage, SettingsPage; C = AdminPage, FirstRunPage); main.tsx and runConfig.ts read directly. Every finding below was re-checked against the cited lines.

## Findings

### 1. Detected pockets are never reset, so the wizard can apply protein X's pocket box to a different target or station
- Where: web/src/pages/FirstRunPage.tsx:246-247, 283-285, 676-690, 1283-1316; server src/docking_pro/api/setup_ligands_routes.py:519-524
- Severity: high
- Trigger: Step 2 "Find the binding area" on target X → go back and load another structure (or switch station). `pockets` (only ever set at :660) still holds X's list; "Use this pocket" is enabled because the new target's `appliedPocketId` is null. Clicking it PATCHes X's pockets onto the new receptor; the server copies their center/size into `force_center`/`force_size`, so docking searches the wrong region and results look normal.
- Evidence: `useEffect(() => { setGuidedTarget(null); }, [stationId]);` (only reset) · `api.patchGrid(stationId!, primaryTarget, { selected_pocket: chosen.pocket_id, ..., detected_pockets: pockets,` · `disabled={busy || pockets[0].pocket_id === appliedPocketId}`
- Confidence: confirmed
- Fix idea: Tag `pockets` with the station+target they were detected for and clear them when either changes.

### 2. A tracked job survives logout / auth loss: polling continues and the next user sees the previous user's job logs
- Where: web/src/state.tsx:549-560 (`endSession`), 633-643 (`signOut`), 403-412 (poll effect)
- Severity: high
- Trigger: User A starts a job, then logs out (or the key is revoked). `endSession` clears key, identity and station but not `jobRun`, so the 2 s poll keeps calling `getJob(jobId)` — first with no key (401 → AUTH_LOST fired again on every tick, overwriting the login card), then with user B's key after B signs in. A's `jobRun.logs`/progress stay in app state and on screen for B.
- Evidence: `const endSession = useCallback(() => { localStorage.setItem(USER_LOGGED_OUT_KEY, "1"); clearApiKey(); ... setStationId(null);` (no `setJobRun(null)`) · `if (!jobRun?.jobId || !jobRun.busy) return;` · `const status = await api.getJob(jobRun.jobId);`
- Confidence: confirmed client-side (poll continues, logs persist). The server half is now SETTLED (2026-12-23): B's key CANNOT read A's job. `_assert_job_owner` guards every job route and fails closed, so once B's key is in play the poll gets 404 rather than A's status. The leak is therefore bounded to logs/progress ALREADY FETCHED AND RENDERED while A was authenticated, which is still real and still worth the fix below, but the server serves B nothing further. Exception by design: an ADMIN/MANAGER caller may read it. Pinned by tests/test_api_server.py::test_sse_events_of_another_users_job_are_not_readable for the stream this poll rides on — note that file is in the plain-mode error floor, so the evidence is from the stubbed suite only. See 00-summary.md section 3c.
- Fix idea: Call `setJobRun(null)` and reset poll refs in `endSession`.

### 3. Wizard `refresh()` has no staleness check, so a late response from the previous station can make "Dock now" submit station A's ligands/receptor/params under station B
- Where: web/src/pages/FirstRunPage.tsx:287-299, 339-367, 852-939
- Severity: high
- Trigger: Switch station A → B while A's `firstRunStatus`/`getConfig` are in flight; if A's answer lands last, `setMaster(A)` sticks while `stationId` = B. `runFastDock` builds the job from `master` with `station_id: stationId` and `putConfig`s A's docking/workflow params into B.
- Evidence: `const [st, cfg] = await Promise.all([api.firstRunStatus(stationId), api.getConfig(stationId)]); setStatus(st); setMaster(cfg.master);` · `await refresh(); if (cancelled) return;` (check runs after state is already set)
- Confidence: plausible (needs out-of-order responses across a station switch; not reproduced)
- Fix idea: Capture the station id in `refresh()` and drop the result if it no longer matches; clear `master`/`status` on station change.

### 4. StationsPage `loadActiveMeta` has no cancellation: the previous station's meta, delete blockers and onboarding card show for the new station
- Where: web/src/pages/StationsPage.tsx:90-135
- Severity: medium
- Trigger: Select station A then quickly B; if A's `getStation`/`firstRunStatus` answers last, B shows A's description, `deleteBlockers` and `wizardPending`. If A had the onboarding wizard pending, the "choose how to start" card appears for B and "Load demo project" loads demo data into B.
- Evidence: `const detail = await api.getStation(id); setActiveMeta(detail.meta || {}); setDeleteBlockers(detail.delete_blockers || []);` · `useEffect(() => { void loadActiveMeta(stationId); }, [stationId, isProPlus]);` (no cleanup)
- Confidence: confirmed (code path; needs two quick clicks)
- Fix idea: Add a cancelled flag / compare `id` to the current station before setting state.

### 5. Admin "Mint API key" result can appear under a different user, so the admin hands out or revokes the wrong user's key
- Where: web/src/pages/AdminPage.tsx:1137-1141, 1186-1192, 1260-1270
- Severity: medium
- Trigger: Select user A, click Mint; while in flight click "Select" on user B (not disabled while busy). `openManagedUser(B)` clears `mintedKey`, then A's response sets it: A's plaintext key shows under B with "copy it now". The follow-up `listUserApiKeys(selectedUser)` uses the stale closure, listing A's keys under B; Revoke (also not busy-guarded) then revokes A's key.
- Evidence: `const res = await api.mintUserApiKey(selectedUser); setMintedKey(res.api_key);` · `const keys = await api.listUserApiKeys(selectedUser);` · `onClick={() => openManagedUser(email, ...)}` (no `disabled`)
- Confidence: confirmed (code path; needs a click during the request)
- Fix idea: Capture `userDetailGen.current` before awaiting and drop results if it changed; disable Select/Revoke while busy.

### 6. Changing the API key (Settings/Stations "Save key", API-key login) keeps the previous user's identity, station and tracked job
- Where: web/src/pages/SettingsPage.tsx:105-110; web/src/pages/StationsPage.tsx:703-721; web/src/pages/LoginPage.tsx:36-43, 77-82
- Severity: medium
- Trigger: User A signed in on station X pastes user B's key and saves (Stations saves on blur). `setApiKey` writes it directly; sidebar still shows A, `stationId` stays A's, and `jobRun` keeps polling A's job with B's key. `finishLocalLogin` without an email hint also keeps a stale `arene_identity_email` ("Signed in as alice" while requests run as Bob; a later demotion then marks the wrong email pending). Related: `onApiKeyLogin` stores the candidate key before probing, so a mistyped key on the optional login card triggers AUTH_LOST and logs out a still-valid session.
- Evidence: `if (el?.value) setApiKey(el.value);` · `onBlur={(e) => { if (e.target.value.trim()) setApiKey(e.target.value); }}` · `} else if (!localStorage.getItem("arene_identity_email")) {` · `setApiKey(key, remember); await api.listStations();`
- Confidence: confirmed (UI state). What B may read server-side is now SETTLED (2026-12-23): nothing of A's. Ownership is checked on every job route and fails closed, and B cannot cancel A's job either — a foreign key gets 404 on `/jobs/{id}/cancel` while the owner of the same finished job gets 409, which is what shows the refusal is ownership rather than job state. `/jobs/active` likewise hands a station peer no job at all. Pinned by test_cancelling_another_users_job_is_refused_before_its_state_is_considered and test_active_job_lookup_does_not_hand_a_station_peer_the_owners_job (stubbed suite only; that file is in the plain-mode error floor). The UI-state fix below still stands.
- Fix idea: Route all key changes through one AppProvider action that probes the key first, then resets identity, station and `jobRun`.

### 7. Settings "Clear" API key looks done but the session stays, and the key is re-injected on reload
- Where: web/src/pages/SettingsPage.tsx:114; web/src/state.tsx:703-705
- Severity: medium
- Trigger: Click Clear to drop credentials (e.g. on a shared PC). Only `clearApiKey()` runs: identity/“Log out” stay in the sidebar, `USER_LOGGED_OUT_KEY` is not set, so next load bootstrap calls `setApiKey(cfg.local_api_key, true)` and silently signs in again.
- Evidence: `onClick={() => clearApiKey()}` · `if (!userLoggedOut && cfg.local_api_key) { setApiKey(cfg.local_api_key, true);`
- Confidence: confirmed
- Fix idea: Make Clear call `signOut()`.

### 8. Previous station's lists and results stay on Admin and wizard step 5 after a station switch
- Where: web/src/pages/AdminPage.tsx:132-136; web/src/pages/FirstRunPage.tsx:259-264, 1011-1019
- Severity: medium
- Trigger: Load history / holds / team runs on station A in Admin, switch to B: A's rows remain under B's label, so an admin may clear a hold on B based on A's data. In the wizard, `hitRows`/`pubFiles` from A stay; "Download" calls `fetchResultsAsset(B, "publication", <A's filename>)` (fails or returns B's same-named file) and A's hits show under B's project.
- Evidence: `useEffect(() => { setRetentionCandidates([]); setRetentionPreviewed(null); }, [stationId]);` (only station reset in AdminPage) · `const url = await api.fetchResultsAsset(stationId!, "publication", filename);`
- Confidence: confirmed (code path)
- Fix idea: Clear history/holds/teamRuns/elnPreview and hitRows/pubFiles/figurePlan/savedRuns on `stationId` change.

### 9. Wizard re-runs job-completion handling on every visit: jumps to step 5 and re-POSTs publication-figure generation
- Where: web/src/pages/FirstRunPage.tsx:381-428
- Severity: medium
- Trigger: After a guided job completes on station S, any later navigation to New docking (index route remounts) re-fires the effect because `jobRun.status` is still "completed" in app state: it forces step 5, overwrites the message and, on Pro+, calls `generatePublicationFigures` again; errors are swallowed.
- Evidence: `if (!SUCCESS_STATUSES.has(jobRun.status)) return;` · `await refresh(); setStep(5); if (isProPlus) { ... await api.generatePublicationFigures(stationId);` · `} catch { /* keep current step */ }`
- Confidence: confirmed
- Fix idea: Remember the handled `jobId` (ref or app state) and run the completion block once per job.

### 10. Long-lived API keys are stored in localStorage by default
- Where: web/src/api.ts:19-28; web/src/pages/LoginPage.tsx:28; web/src/state.tsx:704
- Severity: medium
- Trigger: `remember` defaults to true and the auto-injected `local_api_key` always uses it, so a non-expiring per-user key sits in `localStorage.arene_api_key`, surviving browser close on shared lab PCs and readable by any script on the origin. (No XSS vector found; no `dangerouslySetInnerHTML` in this area.)
- Evidence: `const [remember, setRemember] = useState(true);` · `if (remember) { localStorage.setItem(API_KEY_LS, trimmed); }`
- Confidence: confirmed (design choice)
- Fix idea: Default to sessionStorage in the browser; use the desktop shell's secure store or an HttpOnly cookie for persistence.

Checked and OK: `request()` and `downloadBlob` throw on non-2xx; SSO `desktop_auth_code`/`sso_error` are stripped from the URL before exchange; no open redirect (fixed `/oauth/login`); station id is in each path (no stale station header); e-sign PIN sent in POST body; Layout timers/listeners cleaned up; no `dangerouslySetInnerHTML` in area files.

Dropped during verification: 2 (job live-log offset never advancing — progress-inflation part unproven, rest is cost only; `resultsAssetUrl` puts `api_key` in a URL but has no callers and the server ignores that param).

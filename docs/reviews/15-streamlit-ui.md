# Review 15 — Legacy Streamlit UI

Area: legacy Streamlit UI (`src/docking_pro/ui/`).

## Ships to customers?

Yes, as an opt-in rollback. Evidence:
- `Dockerfile:174,198`: the image copies `.streamlit/` and keeps Streamlit on port 8501 "for optional `--profile streamlit`".
- `requirements-docker.txt:33`: `streamlit>=1.58,<1.60` is installed in the shipped image.
- `docker-compose.customer.yml:70-110`: the `docking-pro` service (`profiles: ["streamlit"]`) runs `streamlit run src/docking_pro/ui/app.py`, bound to `127.0.0.1:8501`.
- `CUSTOMER_INSTALL.md:80-83,109,251,302`: documents `DOCKING_PRO_UI=streamlit` as a customer rollback, including Enterprise SSO on `:8501/oauth2callback`.

Because of this, the area was reviewed.

## Progress

- [x] reviewed src/docking_pro/ui/auth.py
- [x] reviewed src/docking_pro/ui/components/admin_tab.py
- [x] reviewed src/docking_pro/ui/components/user_management.py
- [x] reviewed src/docking_pro/ui/components/station_selector.py
- [x] reviewed src/docking_pro/ui/components/batch_run.py
- [x] reviewed src/docking_pro/ui/app.py

Checked and found sound: the SSO/login gate runs before any tab renders; per-station access is re-checked on every rerun in station_selector / `_load_station_into_session`; the role is re-read from the DB each rerun (`refresh_identity_from_db`); last-Admin demotion is refused (single-actor case); every `unsafe_allow_html` use renders static text or a tier enum; P5-001/P5-002 widget keys are still per station.

## Findings

### 1. A Chemist can bypass the N-017 "archive results" gate via Results handling = Fresh/Replace, and can wipe all results with "Clear selected cache"; neither has a permission check
- Where: src/docking_pro/ui/app.py:3435-3446 (policy radio), 3047-3067 (cache clear); src/docking_pro/workflow/results_policy.py:38-47
- Severity: high
- Trigger: A Chemist (RUN_JOBS only) sets "Results handling" to "Fresh" and starts a run. `archive_previous_results()` runs, which is the exact action `_render_archive_expander` limits to Manager/Admin. "Replace" deletes run-scoped poses and CSV rows. "Clear selected cache" with All ligands + Docked poses + CSV rows hard-deletes every result in the station, with no `can()` check.
- Evidence:
  - app.py:3096-3098 `# N-017: destructive archive is Manager+ ... Chemists may view the expander but cannot archive.` / `if not (can(Permission.DELETE_STATIONS) or can(Permission.VIEW_AUDIT_TRAIL)):`
  - app.py:3435 `results_policy = st.radio(` … `"fresh": "Fresh — archive all results, then dock",` (no `can()`)
  - results_policy.py:38-39 `if policy == "fresh":` / `archive_name, archive_dir, manifest = archive_previous_results()`
  - app.py:3047 `if st.button("Clear selected cache", type="primary", key=sk("cache_clear_btn")):` (no permission check in the branch)
- Confidence: confirmed (code paths traced; the only `can()` checks near these are at 1249/1327, which test RUN_JOBS)
- Fix idea: Apply the N-017 Manager/Admin check to the fresh/replace_run policies (in the UI and again before `apply_results_policy_before_run`) and to the cache-clear button. Reopens N-017 for these entry points.

### 2. Run lock is re-entrant per process: two Streamlit batch queues on one station both "hold" it, and the first to finish releases it under the other
- Where: src/docking_pro/pipeline/run_lock.py:231-237; src/docking_pro/pipeline/orchestrator.py:598, 621; src/docking_pro/ui/components/batch_run.py:216; src/docking_pro/batch/queue_runner.py:349
- Severity: high
- Trigger: Two users or tabs on the same station click "Run batch queue". Each starts a thread that calls `run_pipeline` in-process (queue_runner.py:349), which calls `acquire_lock(os.getpid(), ...)`. The pid is the shared Streamlit server pid, so the second acquire counts as an "idempotent re-acquire" and returns. Both write the same results CSVs and poses at once. When the first finishes, `release_lock(os.getpid())` removes the lock while the second is still docking, so a third run can also start. This defeats the P3-001 exclusivity fix.
- Evidence:
  - run_lock.py:231 `if current and int(current.get("pid", -1)) == int(pid) and _is_lock_owner_alive(current):`
  - run_lock.py:232/237 `# Idempotent re-acquire by the same process (e.g. UI parent + subprocess).` … `return`
  - orchestrator.py:598 `acquire_lock(os.getpid(), station_id, user=lock_user)` / 621 `release_lock(os.getpid())`
- Confidence: confirmed from the lock logic (no concurrent run executed). This confirms the lead that 06-pipeline-orchestration.md left unverified. Station resolution in the thread also depends on the process env; see P3-019.
- Fix idea: Put a per-run owner token (uuid) in the lock payload, re-acquire only when the token matches, and release only by that token.

### 3. Station Access panel (Admin tab) silently revokes grants added after the admin's widget was created
- Where: src/docking_pro/ui/components/user_management.py:303-331
- Severity: high
- Trigger: Admin A has the Admin tab open, so chemist X's multiselect holds `[s1]`. X then gets grant `s2` some other way: another admin, the REST API, or the auto-grant when X creates a station (station_selector.py:53). On A's next rerun (any click), the fresh `granted={s1,s2}` is compared with the stale widget value `[s1]`. `s2` is revoked with no button press, an audit event `station_access_revoked` is logged under A's name, and "Updated station access" is shown. X loses the station they just created.
- Evidence:
  - `granted = sorted(list_granted_station_ids(email))` (303)
  - `selected = cols[1].multiselect(..., default=granted, key=_user_mgmt_widget_key("_station_access", email), ...)` (306-311)
  - `if set(selected) != set(granted):` … `revoke_station_access(email, station_id)` (313, 324)
  - Installed Streamlit 1.58.0 multiselect.py:601-604 uses `key_as_main_identity`, so a changed `default` does not reset a keyed widget. The rev-bump in `_refresh_user_management_widgets` (88-90) runs only after this session's own edits.
- Confidence: confirmed (code path and widget-identity behaviour traced; not run live)
- Fix idea: Apply changes only on an explicit Save button, and diff against a grant snapshot stored when the widget was created, not against a fresh DB read.

### 4. A target name is used unchecked as a file name: the receptor upload writes `<name>.pdb` outside `proteins/custom/`, including into another station
- Where: src/docking_pro/ui/components/library_tables.py:357-367 (Quick add target: only a non-empty check); src/docking_pro/ui/components/receptor_input.py:95; src/docking_pro/pipeline/protein_prep.py:885-889
- Severity: high
- Trigger: A user with setup rights adds a target named `../../<other_station>/proteins/custom/T`, then uploads a receptor PDB for it. The file is written to `<other_station>/proteins/custom/T.pdb`, which gets around per-station RBAC and can overwrite that station's receptor.
- Evidence:
  - library_tables.py:357 `if not name.strip():` … 367 `receptors[name.strip()] = {`
  - protein_prep.py:886 `target = custom_dir / f"{target_name}.pdb"` / 889 `target.write_bytes(upload_bytes)`
  - No name validator exists outside `paths.py:15 _SAFE_STATION_ID_RE` and `audit_trail.py:22`.
- Confidence: confirmed for the write sink; it is reached from receptor_input.py:95 with the selected target name
- Fix idea: Validate target (and ligand) names with a `^[A-Za-z0-9_\-]+$` rule everywhere a name is added or renamed, and resolve-and-contain the path in `save_uploaded_receptor`.
- Related (already reported, Streamlit entry points only): an unvalidated ligand name in "Clear cache" (app.py:2871 → cache_manager.py:102 glob, so `*` deletes all poses) is 04-setup-ligands-batch #2/#3; the station-transfer variant is 05-workspace-db #1.

### 5. A receptor PDB upload overwrites the existing custom PDB before it is validated
- Where: src/docking_pro/ui/components/receptor_input.py:94-98
- Severity: medium
- Trigger: A target already has a working `proteins/custom/<target>.pdb`. The user drops in a truncated or wrong file. `save_uploaded_receptor` overwrites the good file, and only then does `validate_pdb_file` show an error. The config still points at that path, so the next run docks against the bad file and the original is gone. The write also repeats on every rerun while the uploader holds the file.
- Evidence:
  - 94 `if uploaded:`
  - 95 `saved = save_uploaded_receptor(uploaded.getvalue(), uploaded.name, target_name=target_name)`
  - 96-98 `validation = validate_pdb_file(saved)` / `if not validation.ok:` / `st.error(validation.message)`
- Confidence: confirmed
- Fix idea: Validate a temp file and atomically replace the target only on success; process each upload `file_id` once.

### 6. Two admins demoting each other at the same time can leave zero Admins (check-then-act race)
- Where: src/docking_pro/db/workspace_db.py:386-407 (called from user_management.py:207, 234)
- Severity: medium
- Trigger: There are exactly 2 Admins. A demotes B while B demotes A, nearly simultaneously (UI or API). Each `COUNT(*)` runs before any write lock is taken (default deferred sqlite3 transaction), so both see 2 and both UPDATEs commit. No Admin is left, and User Management is unreachable without editing the DB or using bootstrap env vars.
- Evidence:
  - `conn = sqlite3.connect(path)` (39), with no `BEGIN IMMEDIATE`
  - `admin_count = conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = ?", ("admin",)).fetchone()` / `if int(...) <= 1:` (394-397)
  - `cursor = conn.execute("UPDATE users SET role = ?, updated_at = ? WHERE email = ?", ...)` (404-405)
- Confidence: plausible (narrow timing window, not reproduced)
- Fix idea: Use `BEGIN IMMEDIATE` before the count, or a single conditional UPDATE guarded on the admin count, and check `rowcount`.

### 7. Start Docking still launches when the settings save is blocked, so the run uses the stale on-disk config, not what was validated
- Where: src/docking_pro/ui/app.py:253-260 (`_save_master_safe`), 1237-1243 (`_persist_run_config`), 1345-1349, 1390
- Severity: medium
- Trigger: `config_master.yaml` becomes unloadable or save-blocked mid-session (`_master_config_save_allowed` is false, or `MasterConfigSaveBlockedError` is raised). On Start Docking, `_save_master_safe` shows an error and returns without raising. The preflight then validates the in-memory config, and the subprocess runs `rel("config.yaml")` from disk with the old ligands, targets and params. The results don't match the settings on screen.
- Evidence:
  - 254-255 `if not _master_config_save_allowed(station_id):` / `return`
  - 257-259 `except MasterConfigSaveBlockedError as exc:` / `st.error(str(exc))` / `return`
  - 1241-1243 `_save_master_safe(active_station, synced)` / `return rel("config.yaml")`
- Confidence: plausible. Unproven: how often a realistic workflow blocks the save mid-session. The code path itself is confirmed.
- Fix idea: Have `_save_master_safe` return success and abort the run (and dry-run) when it fails.

### Cross-references (not counted)
- Batch cancel is process-wide: one user's "Cancel batch" (batch_run.py:267-268 → cancel.py:36/139) aborts other stations' batches. Already 04-setup-ligands-batch #4.
- Admin-tab legal hold / e-sign / certificate pick runs through `list_run_history()`, which follows the process-wide station env (see P3-019).

Dropped during verification: 0 (two subagent candidates were merged into existing findings from reviews 04/05 instead of being reported again)

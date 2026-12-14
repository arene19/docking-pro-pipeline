# Code review prompts: one area per session

Use these to look for **major** bugs without overloading one session. Each area is
about 2.5k–5k lines of code.

## How to use

1. Open a **new chat** for each area, or run `/clear` between areas.
2. Paste that area's prompt. Each prompt refers back to the **Shared rules** below, so you don't need to paste them.
3. Findings go to `docs/reviews/<NN>-<area>.md`. Fixing is a separate step. In a new chat, say:
   `Fix findings 1–3 in docs/reviews/01-auth-rbac.md. Re-read the code first, add a test for each, run the tests.`
4. When every area is done, run the **Final roll-up** prompt at the bottom.

Areas are listed from highest to lowest risk. If you're short on time, do 1–7 first.

---

## Shared rules (every review prompt points here)

**Scope**
- Read only the files listed for your area. Open another file only to check how a function you're tracing gets called, and read just the part you need.
- Don't read `tests/` to look for bugs. Open a test only to check whether a suspected bug is already covered.

**What counts as major**
- Report only: wrong results, crashes or unhandled errors on realistic input, data loss or corruption, security holes (authn/authz bypass, injection, path traversal, secret leaks, SSRF), race conditions, and resource leaks that build up in a long-running server.
- **Skip** style, naming, refactors, missing docstrings, missing tests, "could be cleaner", and purely theoretical problems with no reachable trigger.

**Already-known issues**
- `AUDIT_BACKLOG.md` covers past audits. Don't read the whole file. Use Grep to search it for the file names in your area.
- If a finding matches an item tagged `[FIXED]`, `[ALREADY OK]` or `[WONTFIX]`, report it only if you can show the bug in the **current** code (regression evidence). If you do, say which ID it reopens.

**Method**
- Split the file list between 2–3 `general-purpose` subagents, grouping files that call each other. Tell each one to read its files fully and return **findings only** (no file dumps) in the format below.
- **Verify before reporting.** For each finding a subagent returns, re-open the cited lines yourself and trace the trigger path. Drop anything you can't confirm from the code.
- Don't edit any source files. This is review only.

**Findings format** (at most 10, most severe first)

```
### N. <one-line claim>
- Where: path/to/file.py:123 (plus any other relevant lines)
- Severity: critical | high | medium
- Trigger: concrete input or state → what goes wrong (observable effect)
- Evidence: 2–5 lines quoted from the code that show it
- Confidence: confirmed (traced end to end) | plausible (one step not proven; say which)
- Fix idea: one sentence
```

**Output**
- Write `docs/reviews/<NN>-<area>.md`: a header with the area and files reviewed, then the findings, then a line `Dropped during verification: <count>`.
- If you find nothing major, say so in the file. That's a valid result; don't pad it.
- In chat, reply with only the file path and a one-line summary per finding.

---

## 1. Auth, SSO, RBAC, identity

```
Code review — area 01-auth-rbac. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
src/docking_pro/api/auth.py
src/docking_pro/api/admin_routes.py
src/docking_pro/api/scim_router.py
src/docking_pro/api/oauth_browser.py
src/docking_pro/shared/sso.py
src/docking_pro/shared/desktop_sso.py
src/docking_pro/identity_gov/   (all .py)
src/docking_pro/licensing/rbac.py
src/docking_pro/identity.py
src/docking_pro/install_identity.py

Focus: routes reachable without auth or with the wrong role; per-station access checks that can be bypassed (e.g. station id taken from the body vs the path); token/session validation (expiry, signature, constant-time compare); OAuth state/PKCE/redirect validation; SCIM endpoints that change users without admin rights; secrets in logs or responses.
```

## 2. API server core, jobs, uploads, backups, SDK

```
Code review — area 02-api-core. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
src/docking_pro/api/server.py
src/docking_pro/api/job_store.py
src/docking_pro/api/upload_limits.py
src/docking_pro/api/react_static.py
src/docking_pro/api/product_routes.py
src/docking_pro/api/backup_routes.py
src/docking_pro/paths.py
sdk/python/src/arene/   (all .py)

Focus: route registration that skips auth middleware; job store concurrency (two requests updating the same job, lost updates, unbounded growth); upload size and file-type limits that can be bypassed; path traversal in static serving, backup or restore; backup/restore that can overwrite or lose data; error handlers that leak stack traces or paths; SDK retry or polling bugs that hang or hide failures.
```

## 3. Results and export

```
Code review — area 03-results-export. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
src/docking_pro/api/results_export_routes.py
src/docking_pro/export/   (all .py)

Focus: path traversal or cross-station/workspace access when building export file paths; exports that pull in the wrong run or ligand (id mix-ups, stale cache); wrong numbers in reports (unit, sort order, best-pose selection); crashes on empty or partial runs; large exports built fully in memory; temp files never cleaned up.
```

## 4. Setup, ligands, batch, ELN station routes

```
Code review — area 04-setup-ligands-batch. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
src/docking_pro/api/setup_ligands_routes.py
src/docking_pro/api/batch_routes.py
src/docking_pro/api/eln_station_routes.py
src/docking_pro/batch/   (all .py)

Focus: unvalidated SMILES/SDF/PDB input reaching parsers or the filesystem; uploads that write outside the workspace; batch queue bugs (jobs run twice, never run, or lost on restart; cancel not honored); per-station access checks on every route; ELN credentials returned to the client or logged.
```

## 5. Workspace and database

```
Code review — area 05-workspace-db. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
src/docking_pro/api/workspace_routes.py
src/docking_pro/workspace/   (all .py)
src/docking_pro/db/workspace_db.py

Focus: SQL injection (string-built queries); missing transactions where a multi-step write can fail halfway; SQLite locking and concurrency under parallel requests; workspace transfer/import that can overwrite other workspaces or extract archives outside the target (zip-slip); delete operations that remove more than intended; schema migrations that lose data on upgrade.
```

## 6. Pipeline orchestration and run control

```
Code review — area 06-pipeline-orchestration. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
src/docking_pro/pipeline/orchestrator.py
src/docking_pro/pipeline/run_lock.py
src/docking_pro/pipeline/cancel.py
src/docking_pro/pipeline/dry_run.py
src/docking_pro/pipeline/config_utils.py
src/docking_pro/pipeline/run_defaults.py
src/docking_pro/pipeline/pipeline_utils.py
src/docking_pro/pipeline/receptor_paths.py

Focus: stale or leaked run locks (crash leaves the lock held; two runs acquire it at once); cancel that leaves subprocesses running or marks a run done; one failed ligand aborting or corrupting the whole run; config defaults that silently override user input; dry-run estimates that differ from what a real run does; subprocess calls built from user-controlled strings.
```

## 7. Docking engines and structure prep

```
Code review — area 07-engines-prep. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
src/docking_pro/pipeline/docking_engine.py
src/docking_pro/pipeline/gnina_engine.py
src/docking_pro/pipeline/covalent_engine.py
src/docking_pro/pipeline/covalent_prep.py
src/docking_pro/pipeline/protein_prep.py
src/docking_pro/pipeline/ligand_prep.py
src/docking_pro/pipeline/prep_policy.py
src/docking_pro/pipeline/grid_box.py
src/docking_pro/pipeline/pocket_detection.py
src/docking_pro/pipeline/pdb_quality.py

Focus: wrong scientific results that look plausible (box center/size units, coordinate frames, chain or altloc handling, dropped waters/ions/cofactors not matching the stated policy, wrong protonation); parsing engine output (wrong pose or score picked, failing silently on unexpected output); subprocess timeouts and exit codes ignored; GPU/CPU fallback that misreports which engine ran.
```

## 8. Analysis, chemistry, benchmark

```
Code review — area 08-analysis-chemistry. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
src/docking_pro/pipeline/analysis.py
src/docking_pro/pipeline/plip_backfill.py
src/docking_pro/chemistry/   (all .py; skip sa_score/*.pkl.gz)
src/docking_pro/benchmark/   (all .py)

Focus: wrong math (RMSD without matching atom order or symmetry, enrichment/VS metrics off by one or dividing by zero, ranking direction for scores where lower is better); RDKit calls that return None and aren't checked; tautomer/enantiomer/protonation enumeration that drops or duplicates molecules; network caches (CCD) with no timeout or poisoned cache entries.
```

## 9. Validation and visualization

```
Code review — area 09-validation-viz. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
src/docking_pro/validation/   (all .py)
src/docking_pro/viz/   (all .py)

Focus: validators that accept bad input or reject valid input (multi-model PDBs, insertion codes, HETATM, empty files, huge files); redocking benchmark that compares the wrong reference pose; interaction detection with wrong distance/angle cutoffs or units; ChimeraX export scripts built from unescaped names (script injection).
```

## 10. Licensing, compliance, cloud

```
Code review — area 10-licensing-compliance. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
src/docking_pro/licensing/license_manager.py
src/docking_pro/licensing/tier.py
src/docking_pro/licensing/tier_manager.py
src/docking_pro/compliance/   (all .py, including pack/)
src/docking_pro/cloud/   (all .py)

Focus: license or tier checks that can be bypassed or fail open (missing file, clock change, malformed key); audit trail entries that can be skipped, edited or lost (non-atomic writes, missing events on failure paths); e-signature records not bound to the content signed; retention jobs that delete too much or too early; cloud submission leaking credentials, or usage/metering counts that are wrong.
```

## 11. Integrations and workflow

```
Code review — area 11-integrations-workflow. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
src/docking_pro/integrations/   (all .py, including eln/)
src/docking_pro/workflow/   (all .py)
src/docking_pro/library_presets/   (all .py)

Focus: SSRF via webhooks, PubChem or ELN URLs (check url_safety.py is applied on every outbound call, including redirects); outbound calls without timeouts; ELN pushes that send to the wrong record or duplicate on retry; cache fingerprints missing inputs, so stale results get reused; duplicate-ligand and pre-dock filters dropping valid molecules; station file I/O that isn't atomic.
```

## 12. Desktop app (Tauri / Rust)

```
Code review — area 12-desktop. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
desktop/src-tauri/src/lib.rs
desktop/src-tauri/src/server_config.rs
desktop/src-tauri/src/oauth_callback.rs
desktop/src-tauri/src/session_store.rs
desktop/src-tauri/src/main.rs
desktop/src-tauri/tauri.conf.json
desktop/src-tauri/capabilities/*.json
desktop/src-tauri/permissions/*.toml
src/docking_pro/desktop_launch.py

Focus: OAuth loopback callback (state check, binding only to 127.0.0.1, port races, accepting more than one callback); session tokens stored in plaintext or with weak file permissions; Tauri capabilities/allowlist too broad (shell/fs access from the webview); server URL config that can be pointed at an attacker host; unwrap()/expect() panics on realistic input; child processes not cleaned up on exit.
```

## 13. React web app: core, auth and admin pages

```
Code review — area 13-web-core. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
web/src/api.ts
web/src/state.tsx
web/src/main.tsx
web/src/Layout.tsx
web/src/runConfig.ts
web/src/pages/LoginPage.tsx
web/src/pages/AdminPage.tsx
web/src/pages/StationsPage.tsx
web/src/pages/SettingsPage.tsx
web/src/pages/FirstRunPage.tsx

Focus: tokens kept in localStorage or leaked in URLs; API errors swallowed so the UI shows success; stale state after switching station or user (showing another station's data); race conditions in effects (out-of-order responses overwriting newer ones, missing cleanup); dangerouslySetInnerHTML or unescaped HTML; admin-only UI shown or actions allowed for non-admins. (Remember the server is the real authz boundary, so only flag UI issues that cause wrong data or a real leak.)
```

## 14. React web app: workflow and results pages

```
Code review — area 14-web-workflow. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
web/src/pages/SetupPage.tsx
web/src/pages/LigandsPage.tsx
web/src/pages/RunPage.tsx
web/src/pages/ResultsPage.tsx
web/src/pages/ExportPage.tsx
web/src/components/   (all .tsx)

Focus: run configuration sent to the server that differs from what the user sees; polling loops that never stop or pile up; results tables sorting or filtering numbers as strings; the wrong pose or ligand shown in the viewer or detail drawer; huge lists rendered without limits that freeze the page; uploads that ignore server errors.
```

## 15. Legacy Streamlit UI

```
Code review — area 15-streamlit-ui. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
src/docking_pro/ui/app.py
src/docking_pro/ui/auth.py
src/docking_pro/ui/components/admin_tab.py
src/docking_pro/ui/components/user_management.py
src/docking_pro/ui/components/batch_run.py
src/docking_pro/ui/components/station_selector.py

Focus: auth checks missing on admin or user-management actions; session_state shared or leaking between users; actions repeated on rerun (double submits, double runs); unsafe_allow_html with user-provided data. Only review if the Streamlit UI still ships to customers; if it doesn't, write that in the output file and stop.
```

## 16. Release, upgrade, launchers, Docker, CI

```
Code review — area 16-release-upgrade. Follow the "Shared rules" section of docs/REVIEW_PROMPTS.md exactly.

Files:
update-from-pack.bat, update-from-pack.sh, open.bat, open.sh, start.bat, start.sh, start-windows.bat
backup-projects.bat, backup-projects.sh
Dockerfile, Dockerfile.gpu, docker-compose*.yml, .dockerignore, .env.example
src/docking_pro/shared/upgrade.py
scripts/update-customer.sh, scripts/publish-image.sh, scripts/set-env-image.sh, scripts/set-env-image.ps1,
scripts/resolve-compose-file.py, scripts/check_release_secrets.py, scripts/assert-customer-pack.sh,
scripts/verify-release.sh, scripts/verify-release-offline.sh, scripts/generate-customer-license.sh
.github/workflows/ci.yml, .github/actions/build-image/action.yml

Focus: upgrades that lose customer data (volumes recreated, data dir not mounted, backup skipped or not checked before upgrade); rollback/pinning that ends up running a different image than intended; unquoted paths breaking on spaces (Windows user names); scripts that continue after a failed step (missing set -e / errorlevel checks); secrets baked into images or committed .env; containers running as root with writable host mounts; CI that can publish an unverified image.
```

---

## Final roll-up (after all areas)

```
Read every file in docs/reviews/. Don't re-review code. Produce docs/reviews/00-summary.md:
1. A single table of all findings across areas: ID (area-N), severity, one-line claim, file:line, confidence.
2. Merge duplicates that appear in more than one area.
3. Flag any "plausible" finding that needs a test or repro to confirm, and say what that repro would be.
4. A suggested fix order: critical/high confirmed first, grouped so each group can be one PR.
Reply in chat with only the path and the top 5 items.
```

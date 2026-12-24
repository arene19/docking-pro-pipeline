# Review roll-up: all 16 areas

Rolled up 2026-12-14 from the 16 area files in this folder. No code was read for this
pass and no finding was re-verified here: severities, locations and confidence are as
each area recorded them.

- **159 full findings** (7 critical, 70 high, 82 medium), plus below-cap items noted in
  areas 03, 07, 09, 11, 14 and 16.
- **Dropped during verification across all areas: 41.**
- Every file in scope is now `[x]`. Files that an API safety filter blocked on the first
  pass (all of area 08, five files in 06, `covalent_prep.py`, `receptor_validation.py`,
  `pose_interactions.py`, `workflow/`, `library_presets/`, and four web pages) were
  re-reviewed on Opus 5 and are included below.

Area files: [01](01-auth-rbac.md) · [02](02-api-core.md) · [03](03-results-export.md) ·
[04](04-setup-ligands-batch.md) · [05](05-workspace-db.md) ·
[06](06-pipeline-orchestration.md) · [07](07-engines-prep.md) ·
[08](08-analysis-chemistry.md) · [09](09-validation-viz.md) ·
[10](10-licensing-compliance.md) · [11](11-integrations-workflow.md) ·
[12](12-desktop.md) · [13](13-web-core.md) · [14](14-web-workflow.md) ·
[15](15-streamlit-ui.md) · [16](16-release-upgrade.md)

---

## 1. Merged duplicates

Nine clusters where separate areas found the same defect or the same defect class. Fix
each cluster once, at the location named.

| Cluster | Reported by | One fix, here |
|---|---|---|
| **D1. Station isolation via process-wide env var** (reopens P3-019) | 01#1, 02#1, 03#1, 04#1, 05#2; referenced by 09#2, 11#7, 15#2 | `paths.py:47-55` — `get_active_station` reads `os.environ["DOCKING_PRO_STATION"]` before the per-request ContextVar, and `active_station_context` writes that global per request. Fix in `paths.py`; the other seven entries disappear with it. Landed in `2d8e6e7`, which reversed the precedence and stopped the context manager touching `os.environ`. The project's own regression test `tests/test_paths_station_isolation.py` carries no `xfail` and no `skipif`: `2d8e6e7` dropped the marker that `7e0cf4e` had added, and all 5 of its cases pass. Mutation-checked on 2026-12-24: reverse-patching just that commit's `paths.py` hunks fails exactly three of the five, as its message claims, and each of the three guards fails only its own cases — precedence (case 4), the per-request env write (cases 2 and 3) and the worker hand-over (case 5). The concurrency case falls only to the first two together, since cross-contamination needs the other thread's station in the environment *and* the environment read first. |
| **D2. GNINA score direction inverted** (higher is better, sorted ascending) | 08#1, 08#2, 03#6, 03#8; adjacent: 07#6 | Four variant-collapse helpers, the summary report, the affinity plot, run comparison and the results overview each sort `best_cnn_affinity` the wrong way. One shared "which direction wins for this engine" helper, then call it everywhere. |
| **D3. Ligand / target / receptor names used as file paths unchecked** | 04#2, 04#3, 06#6, 11#6, 15#4, 05#1; below-cap in 07 | A sanitizer exists at `setup_ligands_routes.py:43-52` and is called at exactly one of the many sinks. Centralise it and add a containment check inside `rel()` (`paths.py:117-122`), which today is a plain `joinpath`. |
| **D4. Process-global cancel flag** | 02#4, 04#4, 04#8, 06#11 | `pipeline/cancel.py` keeps one module-level `threading.Event` and one `_active_proc` for the whole process. 04#8 and 06#11 are the same bug seen from two areas. |
| **D5. Run-lock defects** | 06#7, 06#8, 06#9, 06#10, 15#2 | `run_lock.py` — 06#7 and 15#2 are one bug (same-pid re-acquire succeeds), confirmed independently from the orchestrator side and the Streamlit batch side. Reopens P3-001. |
| **D6. Ensemble ZIP deletes before validating** | 04#5, 11#10 | `workflow/ensemble_io.py:45-62`. One bug, two areas. |
| **D7. `ensemble_members` paths not confined to the station** | 04#9, 11#11 | `workflow/ensemble_io.py:85-101`, written unvalidated at `setup_ligands_routes.py:562-563`. One bug. |
| **D8. Pose download matches by name prefix, returns another ligand's pose** | 03#5, 14#6 | `results_export_routes.py:1377-1402`. One bug; 14#6 adds that the drawer also sends no `run_id`. |
| **D9. Zero-Admin lockout** (reopens the N-006 outcome) | 01#2, 01#4, 05#5, 15#6 | 05#5 and 15#6 are one bug (`workspace_db.py:386-409` check-then-act). 01#2 and 01#4 reach the same outcome through SCIM, which the N-006 fix does not cover. |

**Counted once each below**, under the lowest area number that reported them.

---

## 2. All findings

`Conf` = confirmed / plausible, as the area recorded it. Paths are relative to
`src/docking_pro/` unless shown otherwise.

### Critical (7)

| ID | Claim | Where | Conf |
|---|---|---|---|
| 03#1 | Concurrent requests resolve another station's paths (**D1**) | `paths.py:47-55, 66-75` | confirmed |
| 04#1 | Same, from the setup/batch routes (**D1**) | `paths.py:47-55, 59-75` | confirmed |
| 07#1 | Batch Vina worker deadlocks on a full stdout pipe; the finished batch is discarded as a timeout after `dock_timeout × ligand_count` | `pipeline/docking_engine.py:54-74, 1027-1037` | confirmed |
| 07#11 | Covalent prep passes `-o` without `.pdbqt`; first run aborts, later runs re-bless and dock the **previous** ligand's conjugate | `pipeline/covalent_prep.py:145-146, 154, 194, 217` | confirmed |
| 08#1 | With GNINA, every variant collapse keeps the **worst** protomer / tautomer / stereoisomer / frame (**D2**) | `chemistry/ensemble_tools.py:99-124`, `protonation.py:230-237`, `tautomer_tools.py:108-114`, `enantiomer_tools.py:370-378` | confirmed |
| 08#2 | Summary report and affinity plot name the worst ligand "Best binder" (**D2**) | `pipeline/analysis.py:902-906, 937, 1060, 1075-1080` | confirmed |
| 10#1 | Audit purge archives at most 10,000 rows but deletes every matching row — the rest is gone for good | `compliance/pack/retention_policy.py:336-385` | confirmed |

### High (70)

| ID | Claim | Where | Conf |
|---|---|---|---|
| 01#1 | Station env var, admin routes (**D1**) | `paths.py:47-75` | confirmed |
| 01#2 | SCIM role PATCH bypasses the last-Admin guard and demotes Admins to the default role (**D9**) | `api/scim_router.py:233-239`, `identity_gov/scim.py:152-154`, `db/workspace_db.py:357-363` | confirmed |
| 02#1 | Station env var, worker + request threads (**D1**) | `paths.py:47-55, 58-75` | confirmed |
| 02#2 | Upload caps run only after the whole body is spooled, and before auth — an unauthenticated caller can fill the disk | `api/upload_limits.py:51-103` | confirmed |
| 02#3 | Each open SSE `/jobs/{id}/events` holds a threadpool thread for up to an hour; ~40 freeze all sync routes | `api/server.py:1222-1251` | confirmed |
| 02#4 | Cancel acts on a stale status snapshot and a process-global flag (**D4**) | `api/server.py:1356-1396`, `pipeline/cancel.py:35, 120-126` | confirmed (traced 2026-12-23) |
| 03#2 | Both med-chem pack endpoints always return HTTP 500 (positional arg to keyword-only wrappers) | `export/medchem_pack.py:524-529`, called at `api/results_export_routes.py:2043, 2094` | confirmed |
| 03#3 | Unsanitised `run_id` / `selected_run_id` reads another station's manifest and config snapshot | `api/results_export_routes.py:2115-2129, 1865, 764-766` | confirmed |
| 03#4 | Spreadsheet formula-injection escaping is skipped for every text column under pandas 3 (`dtype == object` is never true) | `export/report_export.py:254-260` | confirmed |
| 03#5 | Pose download returns another ligand's pose by prefix (**D8**) | `api/results_export_routes.py:1392-1402` | confirmed |
| 03#6 | Run comparison takes the **min** of CNN affinity and labels it kcal/mol (**D2**) | `api/results_export_routes.py:462-466, 1825-1845` | confirmed |
| 04#2 | Ligand cache clear: traversal deletes outside the station, `*` deletes every docked pose (**D3**) | `api/setup_ligands_routes.py:1388-1401` → `workflow/cache_manager.py:91-103, 140-151` | confirmed |
| 04#3 | Ligand names stored and docked without sanitisation; the orchestrator unlinks and writes at those paths (**D3**) | `api/setup_ligands_routes.py:924, 988, 1232-1236`; `pipeline/orchestrator.py:866-875` | confirmed (repro'd 2026-12-23) |
| 04#4 | Batch cancel is process-wide: cancelling station A's batch kills station B's (**D4**) | `pipeline/cancel.py:36-39, 136-147` | confirmed |
| 04#5 | Ensemble ZIP upload deletes the existing ensemble before validating (**D6**) | `workflow/ensemble_io.py:45-62` | confirmed |
| 04#6 | Resuming a batch keeps old failed rows: duplicate output rows, outcome "failed", checkpoint never cleared | `batch/queue_runner.py:260-261, 464-465` | confirmed |
| 05#1 | Station transfer writes `.pdb` into stations the caller has no access to, and copies any readable file in (**D3**) | `workspace/transfer.py:148-166, 187-210` | confirmed |
| 05#2 | Station env var, workspace routes (**D1**) | `paths.py:47-55, 65-75` | confirmed |
| 05#3 | `onboarding/resolve` with `mode=demo` wipes a populated station's whole library and its summary report | `api/workspace_routes.py:937-945`, `workspace/demo_loader.py:33-49`, `web/src/pages/FirstRunPage.tsx:1190-1209` | confirmed |
| 06#1 | A cooperative cancel is swallowed as a per-target failure; the run continues and never ends "cancelled" | `pipeline/orchestrator.py:1253-1257, 1375` | confirmed |
| 06#2 | Starting any new run marks a live run older than 15 min on the same station as failed, before the lock check | `pipeline/orchestrator.py:541-558, 588` | confirmed |
| 06#3 | Redocking RMSD validation never runs: `NameError` on an undefined `receptor_info`, caught and logged | `pipeline/orchestrator.py:1282` | confirmed |
| 06#4 | Uploaded custom receptors have no `pdb_id`, so the run hard-fails on them | `pipeline/orchestrator.py:989, 1262`, `pipeline/dry_run.py:256-259` | confirmed (traced 2026-12-23) |
| 06#6 | Ligand names reach unlink and write calls unchecked (**D3**) | `pipeline/orchestrator.py:866-875, 941` | confirmed (traced 2026-12-23) |
| 06#7 | Two runs in one process both hold the station lock; the first to finish releases it for the other (**D5**) | `pipeline/run_lock.py:229-237`, `orchestrator.py:598, 621` | confirmed |
| 06#8 | `update_lock_run_id` truncates the lock file in place, so a concurrent start reads it as empty and steals a live lock (**D5**) | `pipeline/run_lock.py:264-268, 229-246` | confirmed |
| 06#11 | A redock-validation request clears a running job's cancel flag and detaches its subprocess (**D4**) | `pipeline/cancel.py:68-82`, `api/setup_ligands_routes.py:752-758` | confirmed |
| 07#2 | Modified polymer residues (MSE, SEP, HYP…) classified "cofactor" and deleted from the chain, leaving backbone gaps | `pipeline/protein_prep.py:255-267`, `prep_policy.py:84-99` | confirmed |
| 07#3 | Meeko's `write_string` success flag discarded: a failed prep writes an empty PDBQT, caches it, reports `tool="meeko"` | `pipeline/ligand_prep.py:226-229, 266-274` | confirmed (traced 2026-12-23) |
| 07#4 | Stale Meeko output promoted into a different cache key — wrong flexible side-chains docked, still labelled FLEX | `pipeline/docking_engine.py:472-484, 511-522` | confirmed |
| 07#5 | fpocket scores never read: the reported pocket "score" is an atom count, and ranking follows it | `pipeline/pocket_detection.py:107-118, 139, 150` | confirmed |
| 07#6 | GNINA pose-table regex matches across line breaks; fewer than 5 numeric columns misparses and the CSV sorts worst-first | `pipeline/gnina_engine.py:54-57, 210-213, 635-636` | plausible |
| 07#7 | Covalent docking runs in-process with no timeout and no cancel check | `pipeline/covalent_engine.py:141, 193-234` | confirmed |
| 07#12 | Custom tether SMARTS/indices are not in the cache key, so a corrected tether reuses the old conjugate | `pipeline/covalent_prep.py:190-196, 206` | confirmed |
| 08#3 | PLIP backfill falls back to an arbitrary receptor PDB, writing another protein's interactions under the target's name with `PLIP_Status=ok` | `pipeline/plip_backfill.py:45-54` | confirmed |
| 08#4 | PLIP subprocess pipes never drained until exit: a chatty run stalls the full 600 s and loses the result | `pipeline/analysis.py:596-625` | confirmed (traced 2026-12-23) |
| 08#5 | `_analyze_plip_complex` takes an arbitrary interaction set, so a cofactor's contacts can be reported as the ligand's | `pipeline/analysis.py:293-330` | confirmed (traced 2026-12-23) |
| 09#3 | Setup checklist's re-dock RMSD compares an arbitrary library ligand's pose against the crystal native ligand, failing a correctly configured receptor | `validation/receptor_validation.py:1163-1193, 1383-1396` | confirmed |
| 10#2 | Retention purge deletes the e-signature records (`esign.jsonl` is not on the keep list) | `compliance/retention.py:28, 220-244` | confirmed |
| 10#3 | Legal hold fails open: an unreadable or corrupt hold file, or any error in the check, lets held runs be purged | `compliance/pack/retention_policy.py:121-132` | confirmed |
| 10#4 | AWS Batch results are never uploaded, so a successful job reports failed or imports stale local results | `cloud/aws_batch.py:196-224`, `batch/queue_runner.py:497-513` | confirmed (traced 2026-12-23) |
| 10#5 | Customer-build licensing marker found through the customer-controlled `DOCKING_PRO_ROOT` (reopens H-06 / P4-001) | `licensing/license_manager.py:75-97, 338-345` | confirmed |
| 10#6 | "Refresh all cloud jobs" re-syncs completed jobs over the station's newer results | `cloud/job_submitter.py:381-405` | confirmed |
| 10#7 | The tenant's license key is sent in plaintext in AWS Batch container overrides | `cloud/aws_batch.py:39-66, 126` | confirmed |
| 11#1 | Webhook POST follows redirects with no url_safety recheck (SSRF to internal / metadata addresses) | `integrations/webhooks.py:290-298` | confirmed |
| 11#2 | ELN pushes follow redirects; CDD forwards its `X-CDD-Token` to the redirect host | `integrations/eln/cdd.py:292-301`, `benchling.py:156, 212`, `dotmatics.py:184` | confirmed |
| 11#6 | Cache clear: ligand name never sanitised (**D3**) | `workflow/cache_manager.py:68-125, 128-170` | confirmed |
| 11#7 | `ARCHIVE_ROOT` bound at import while `rel()` is live, so "fresh start" archives into the project root or another station | `workflow/cache_manager.py:17, 46-65` | confirmed |
| 11#8 | Chain-qualified required residue is satisfied by **any** contact on that chain; the filter keeps ligands lacking the required H-bond | `workflow/pharmacophore_filter.py:101-109` | confirmed |
| 11#12 | API shutdown marks **other processes'** running docks failed (audit + webhook) and deletes their Vina maps | `workflow/run_manager.py:533-586`, `api/server.py:771-774` | confirmed |
| 12#1 | SSO and saved-session IPC commands are synchronous on the main thread: the window freezes up to 120 s and Cancel can't be clicked | `desktop/src-tauri/src/lib.rs:419-422, 884-891` | confirmed |
| 12#2 | Whatever answers health checks on `127.0.0.1:8001` becomes the app server, receives the saved login token and gets IPC | `desktop/src-tauri/src/server_config.rs:186-243`, `capabilities/default.json` | confirmed |
| 13#1 | Detected pockets never reset: the wizard applies protein X's pocket box to a different target or station, and the results look normal | `web/src/pages/FirstRunPage.tsx:246-247, 676-690, 1283-1316` | confirmed |
| 13#2 | A tracked job survives logout / auth loss; polling continues and the next user sees the previous user's job logs | `web/src/state.tsx:549-560, 633-643, 403-412` | confirmed |
| 13#3 | Wizard `refresh()` has no staleness check, so "Dock now" can submit station A's ligands and params under station B | `web/src/pages/FirstRunPage.tsx:287-299, 852-939` | confirmed (traced 2026-12-23) |
| 14#1 | A job can be submitted with the previous station's receptors and ligands under the new station's id | `web/src/pages/RunPage.tsx:71-96, 241-274` | confirmed |
| 14#2 | Setup page can write the previous station's receptor map over the new station's | `web/src/pages/SetupPage.tsx:105-129, 284-326` | confirmed |
| 14#3 | Batch screening runs the last **saved** parameters, not the form on screen — except PLIP, which follows the unsaved form | `web/src/components/BatchPanel.tsx:316-335`, `api/batch_routes.py:356-369` | confirmed |
| 14#4 | Before (or without) a tier answer the Run tab silently downgrades a Pro station's saved run config | `web/src/pages/RunPage.tsx:52, 79-83, 312-328` | confirmed |
| 14#5 | A selected pocket hijacks manual grid edits; unchecking "Use forced grid" leaves `force_center` in place, which the pipeline keys on | `web/src/pages/SetupPage.tsx:366-400`, `api/setup_ligands_routes.py:508-530` | confirmed |
| 14#6 | Drawer pose download ignores the row's run and matches by prefix (**D8**) | `web/src/components/LigandDetailDrawer.tsx:85-87` | confirmed |
| 14#7 | Hits filters keep the previous run's and station's targets, so new results are silently hidden | `web/src/pages/ResultsPage.tsx:506-531` | confirmed |
| 15#1 | A Chemist bypasses the N-017 archive gate via Results handling = Fresh/Replace, and can wipe all results with "Clear selected cache" | `ui/app.py:3435-3446, 3047-3067` | confirmed |
| 15#2 | Run lock re-entrant per process, from the Streamlit batch side (**D5**) | `pipeline/run_lock.py:231-237`, `ui/components/batch_run.py:216` | confirmed |
| 15#3 | Station Access panel silently revokes grants added after the admin's page loaded, and logs the revoke under the admin's name | `ui/components/user_management.py:303-331` | confirmed |
| 15#4 | Target name used unchecked as a file name: receptor upload writes `<name>.pdb` outside `proteins/custom/`, including into another station (**D3**) | `ui/components/library_tables.py:357-367`, `receptor_input.py:95` | confirmed |
| 16#1 | One-step upgrade overwrites the customer's live `config/default.yaml` and pack files under `data/`, with no backup first | `update-from-pack.bat:98`, `update-from-pack.sh:80-99` | confirmed |
| 16#2 | GPU installs stop starting after an upgrade: only the CPU tar is loaded, but `.env` is bumped to `docking-pro-gpu:<VERSION>` | `update-from-pack.sh:59, 69-74, 128`, `scripts/set-env-image.sh:9` | confirmed |
| 16#3 | The image shipped to customers is never the image that was tested | `scripts/publish-image.sh:32, 40-45`, `.github/workflows/ci.yml` | confirmed |
| 16#4 | `verify-release.sh` checks a container that doesn't run by default, then passes on a 4-file test subset | `scripts/verify-release.sh:54, 65, 88-99` | confirmed |

### Medium (82)

| ID | Claim | Where | Conf |
|---|---|---|---|
| 01#3 | Station-restricted Managers read audit trails and certificates, and e-sign runs, by omitting `station_id` | `api/admin_routes.py:302-310, 326-335, 433-449` | confirmed |
| 01#4 | SCIM deactivate/DELETE of the last Admin returns 500 and leaves the departed user Admin (**D9**) | `api/scim_router.py:94-96`, `db/workspace_db.py:393-400` | confirmed |
| 01#5 | `/desktop/auth` checks the id_token nonce against a caller-supplied value: a live id_token becomes a 30-day session | `api/server.py:1523-1538`, `shared/desktop_sso.py:361-365` | confirmed (traced 2026-12-23) |
| 01#6 | `expires_days` on API-key minting is accepted and ignored, so every minted key is permanent | `api/admin_routes.py:161-163, 903-907` | confirmed |
| 01#7 | Concurrent SCIM provisioning can exceed the licensed seat count | `api/scim_router.py:113-118, 133-140` | confirmed (traced 2026-12-23) |
| 02#5 | Backup filenames have one-second resolution: concurrent backups write the same zip, and a station-scoped caller can get the install-wide one | `api/backup_routes.py:162-165, 201-215` | confirmed |
| 02#6 | Failed or partial backup zips stay on disk, report as the latest good backup, and are never pruned | `api/backup_routes.py:56-72, 165-177` | confirmed |
| 02#7 | One job-store write error in the worker's error path kills the worker thread; all queued jobs stall | `api/server.py:679-687, 799-808` | confirmed (traced 2026-12-23) |
| 02#8 | The in-memory `_jobs` dict is never pruned: memory and lock hold time grow without bound | `api/server.py:80, 477-484` | confirmed |
| 02#9 | `GET /jobs/{id}/results` returns the raw job error in `warning`, bypassing the N-009 redaction | `api/server.py:1483-1484` | confirmed |
| 02#10 | Job-store exception handlers return absolute server paths and OS error text to callers | `api/server.py:1143-1149`, `job_store.py:41-44` | confirmed |
| 03#7 | The main PDF report crashes when the project name has a character outside Latin-1 | `export/pdf_export.py:464` | confirmed (traced 2026-12-23) |
| 03#8 | Overview affinity series keeps an arbitrary row per ligand and sorts GNINA worst-first (**D2**) | `api/results_export_routes.py:738-755` | confirmed |
| 03#9 | Pose SDF export has no size cap and builds the whole file in memory | `api/results_export_routes.py:1634-1666` | confirmed |
| 03#10 | Every export download writes a permanent copy into `results/exports`, and nothing deletes them | `api/results_export_routes.py:1909`, `export/export_paths.py:43-48` | confirmed |
| 04#7 | Two quick `batch/start` calls both launch; the first batch is untracked and can't be cancelled | `api/batch_routes.py:353-355, 480-482` | confirmed |
| 04#8 | Redocking validation clears the process-global docking cancel state (**D4**) | `api/setup_ligands_routes.py:752-758` | confirmed |
| 04#9 | PATCH grid accepts any `ensemble_members` path, including absolute paths into other stations (**D7**) | `api/setup_ligands_routes.py:562-563` | confirmed (traced 2026-12-23) |
| 04#10 | ELN push audit event records the server identity instead of the API caller, and stores the raw vendor error | `api/eln_station_routes.py:321`, `integrations/eln/dispatch.py:198-207` | confirmed |
| 05#4 | `exports/screening.csv` silently keeps only the first 2,000 rows | `api/workspace_routes.py:550, 564` | confirmed |
| 05#5 | The last-Admin guard is not atomic: two concurrent demotions leave zero Admins (**D9**) | `db/workspace_db.py:386-409` | confirmed (traced 2026-12-23) |
| 06#5 | In covalent mode, one ligand whose prep fails aborts the entire target | `pipeline/orchestrator.py:1086-1101` | confirmed |
| 06#9 | Stale-lock reclaim deletes whatever file is present, so two reclaimers both hold the lock (**D5**) | `pipeline/run_lock.py:229-246` | confirmed |
| 06#10 | `clear_stale_lock` releases without a pid, deleting a lock acquired since the check (**D5**) | `pipeline/run_lock.py:337-342`, `ui/app.py:502-503` | confirmed |
| 06#12 | A malformed PDB makes dry-run raise instead of reporting an error — HTTP 500 on validate/submit | `pipeline/dry_run.py:95-96, 150-151, 315, 443` | confirmed (traced 2026-12-23) |
| 06#13 | Concurrent station-config writes lose each other's edits (unlocked read-modify-write) | `pipeline/config_utils.py:242-271` | confirmed |
| 07#8 | `--pH` is not an Open Babel option: the protonation fallback ignores the requested pH while the manifest claims it applied | `pipeline/protein_prep.py:688, 707` | confirmed (traced 2026-12-23) |
| 07#9 | Box centre is the centroid while size is the bounding-box extent, so the box sits off-centre | `pipeline/grid_box.py:170-174`, `pocket_detection.py:56-59` | confirmed |
| 07#10 | P2Rank size from lining residues applied around P2Rank's centre; fallback pads a finished edge (reopens P1-010) | `pipeline/pocket_detection.py:273-290` | confirmed |
| 07#13 | Chain ID upper-cased for Meeko but matched case-sensitively when validating | `pipeline/covalent_prep.py:79, 58-61, 23` | confirmed |
| 07#14 | `detect_residue_type` matches on the residue number alone, ignoring hetero flag and insertion code | `pipeline/covalent_prep.py:60-63` | confirmed |
| 07#15 | `MMFFOptimizeMolecule`'s return code discarded: un-optimized geometry ships with none of the promised warning | `pipeline/covalent_prep.py:104-112` | confirmed |
| 08#6 | Ligands named `…_R` / `…_S` / `…_isoN` collide after stereo expansion; one compound is silently dropped | `chemistry/enantiomer_tools.py:98-101, 254, 307-357` | confirmed |
| 08#7 | `merge_mode="replace"` is byte-identical to `"additive"`, so the latest-run-only policy keeps older PLIP rows | `pipeline/analysis.py:487-498` | confirmed |
| 08#8 | PLIP temp files shared between ligands with a common prefix; the cleanup glob deletes another analysis's pose files | `pipeline/analysis.py:429-433, 525-532` | confirmed (traced 2026-12-23) |
| 08#9 | `generate_summary_report` raises `TypeError` instead of reporting a failed ligand | `pipeline/analysis.py:1056-1065` | confirmed (traced 2026-12-23) |
| 08#10 | Failed CCD fetches are cached but never honoured, so every lookup retries the network (8 s per residue) | `chemistry/ccd_cache.py:164-177` | confirmed |
| 09#1 | Native-ligand residue name written unescaped into the portable ChimeraX script (script injection) | `viz/chimerax_export.py:290-300` | confirmed |
| 09#2 | Publication figures use pyplot's process-global current figure from concurrent request threads | `viz/publication_plots.py:221-249 et al.` | confirmed (traced 2026-12-23) |
| 09#4 | Pocket residues measured to the ligand **centroid** but reported and thresholded as nearest-atom distance | `validation/receptor_validation.py:191-246` | confirmed |
| 09#5 | Native-ligand extraction and pose conversion write fixed-name temp files in the shared station dir; `save_redocking_result` is an unlocked read-modify-write | `validation/receptor_validation.py:442-462, 376-388` | confirmed (traced 2026-12-23) |
| 09#6 | A failed redock is rendered `[PASS]` with `passed: true` | `validation/receptor_validation.py:1136-1158` | confirmed |
| 09#7 | Halogen bonds detected on distance alone, with every protein N counted as an acceptor | `viz/pose_interactions.py:579-592` | confirmed |
| 09#8 | Every protein nitrogen treated as an H-bond donor, including proline backbone N (which has no H) | `viz/pose_interactions.py:465, 489-495` | confirmed |
| 09#9 | Hydrophobic whitelist and non-zero-charge salt bridges diverge from the PLIP defaults the module claims to mirror | `viz/pose_interactions.py:95, 496-519, 558-578` | confirmed |
| 09#10 | `ligand_2d` assumes `RemoveHs` strips every hydrogen; the unguarded bond loop mislabels atom ids or raises `IndexError` | `viz/pose_interactions.py:751-785` | confirmed (traced 2026-12-23) |
| 10#8 | The e-signature digest covers a PDF that is never delivered | `compliance/pack/esign.py:378-419` | confirmed (traced 2026-12-23) |
| 10#9 | Audit-trail verification checks only the last line and doesn't bind the record to the run requested | `compliance/audit_trail.py:221-252` | confirmed |
| 10#10 | Cloud job IDs have one-second resolution, so concurrent submissions overwrite each other's inputs and S3 folder | `cloud/job_submitter.py:36-42, 208-209` | confirmed |
| 11#3 | url_safety blocklist misses IPv4-mapped IPv6 (`[::ffff:10.0.0.5]`), `::`, NAT64 | `integrations/url_safety.py:10-22, 30-31` | confirmed |
| 11#4 | Webhook URLs carrying a secret (Slack/Teams) are written to logs in full on failure | `integrations/webhooks.py:298, 318-331` | confirmed |
| 11#5 | An ELN push for a run with no archived CSVs sends the live `results/` hits under that run's ID | `integrations/eln/payload.py:251-262` | confirmed (traced 2026-12-23) |
| 11#9 | Post-dock H-bond filter reads the cumulative station-wide PLIP profile with no run scoping, and takes `iloc[-1]` | `workflow/pharmacophore_filter.py:122-126, 148` | confirmed (settled 2026-12-23) |
| 11#10 | Ensemble ZIP deleted before validation (**D6**) | `workflow/ensemble_io.py:45-62` | confirmed |
| 11#11 | `ensemble_members` never confined to the station (**D7**) | `workflow/ensemble_io.py:85-101` | confirmed |
| 11#13 | `archive_run_outputs` copies the whole cumulative results tree into each run folder | `workflow/run_manager.py:589-641` | confirmed |
| 11#14 | `replace_run`'s prefix glob deletes poses of unrelated ligands (`lig_analog` for `lig`) | `workflow/results_policy.py:105-114` | confirmed |
| 11#15 | Station export builds the entire station in memory; one request can OOM the API process that runs docking jobs | `workflow/station_io.py:163-180` | confirmed |
| 11#16 | "Comparable" results scope silently falls back to every run when the selected run has no rows | `workflow/results_view.py:83-98` | confirmed |
| 12#3 | Closing the window during startup then choosing Cancel leaves the app stuck on the splash | `desktop/src-tauri/src/lib.rs:985-1006, 1030-1040` | confirmed |
| 12#4 | The OAuth loopback listener ends sign-in on the first connection it accepts, whatever its path; an idle connection can hang it | `desktop/src-tauri/src/oauth_callback.rs:162-187` | confirmed |
| 12#5 | Server URLs from `.env`/environment skip the "https unless loopback" rule, and the loopback test is a substring match (`localhost.attacker.com`) | `desktop/src-tauri/src/server_config.rs:311-339` | confirmed |
| 12#6 | The saved login token is always written to a plaintext file, read before the OS keyring; a failed delete reports success | `desktop/src-tauri/src/session_store.rs:46-58, 98-109` | confirmed |
| 13#4 | StationsPage `loadActiveMeta` has no cancellation: the previous station's meta, delete blockers and onboarding card show for the new one | `web/src/pages/StationsPage.tsx:90-135` | confirmed |
| 13#5 | Admin "Mint API key" result can appear under a different user, and Revoke there acts on the first user's keys | `web/src/pages/AdminPage.tsx:1137-1141, 1186-1192` | confirmed |
| 13#6 | Changing the API key keeps the previous user's identity, station and tracked job; a mistyped key logs out a valid session | `web/src/pages/SettingsPage.tsx:105-110`, `LoginPage.tsx:36-43` | confirmed |
| 13#7 | Settings "Clear" looks done but the session stays, and the key is re-injected on reload | `web/src/pages/SettingsPage.tsx:114`, `state.tsx:703-705` | confirmed |
| 13#8 | Previous station's lists and results stay on Admin and wizard step 5 after a switch | `web/src/pages/AdminPage.tsx:132-136`, `FirstRunPage.tsx:259-264` | confirmed |
| 13#9 | Wizard re-runs job-completion handling on every visit: jumps to step 5 and re-POSTs figure generation | `web/src/pages/FirstRunPage.tsx:381-428` | confirmed |
| 13#10 | Long-lived API keys stored in localStorage by default (shared lab PCs) | `web/src/api.ts:19-28` | confirmed |
| 14#8 | A failed CSV parse leaves the previous CSV's ligands armed behind the error message | `web/src/components/BatchPanel.tsx:291-314` | confirmed |
| 14#9 | Results page keeps the previous station's compare, interaction and analysis state after a switch | `web/src/pages/ResultsPage.tsx:305-310, 177-205` | confirmed |
| 14#10 | Inline ligand edits bypass SMILES validation and drop stored provenance | `web/src/pages/LigandsPage.tsx:268-310` | confirmed |
| 15#5 | A receptor PDB upload overwrites the existing custom PDB before it is validated | `ui/components/receptor_input.py:94-98` | confirmed |
| 15#6 | Two admins demoting each other can leave zero Admins (**D9**) | `db/workspace_db.py:386-407` | confirmed (traced 2026-12-23) |
| 15#7 | Start Docking still launches when the settings save is blocked, so the run uses the stale on-disk config | `ui/app.py:253-260, 1237-1243` | confirmed (traced 2026-12-23) |
| 16#5 | A pinned rollback still runs the new image when started with `--gpu` | `start.sh:141-147` | confirmed |
| 16#6 | `assert-customer-pack.sh`'s React UI check passes on a string in app source, so an image with no `web/dist` passes | `scripts/assert-customer-pack.sh:172, 194` | confirmed |
| 16#7 | Tag-triggered `desktop-build` has no `needs:`, so it uploads release artifacts even when tests fail | `.github/workflows/ci.yml:181-226` | confirmed |
| 16#8 | `start.sh` runs `.env` as shell code under `set -euo pipefail`: secrets with `$`, spaces or backticks abort the launcher or arrive mangled | `start.sh:3, 94-98` | confirmed |
| 16#9 | `publish-image.sh` retags whatever image `.env` names with the new build, so a later rollback ships new code | `scripts/publish-image.sh:34, 40-41` | confirmed |
| 16#10 | With GPU on, the compose resolver picks the customer GPU file even in the dev tree | `scripts/resolve-compose-file.py:117-122` | confirmed |

---

## 3. Plausible findings that need a repro

**1 finding is still marked plausible in §2: 07#6, which needs a machine with GNINA.**
Every group is otherwise empty — (a) and (c) were emptied on 2026-12-23, (b) on the same day
once the tools were installed, and (d) below.

**10#4 was not settled by learning a fact; the fact stopped mattering.** It was held for five
owner chats on whether the deployed Batch job role holds `s3:PutObject`. That question is
retired, and nobody needs to answer it: the repository **ships no IAM at all** — there is no
Terraform, no CloudFormation, no role definition anywhere in the tree — so no shipped install
could ever guarantee the permission, which is exactly why PR #55 made the upload *fail-safe*
instead of waiting. See (d) below for what was measured.

**Before planning work on either, grep `tests/` for its id first — in a worktree at
`origin/main`, not in the main checkout**, which sits on a feature branch and will tell you
there is no such test. All four groups turned out to have landed fixes and cited tests
already, and "plausible" in the confidence column has consistently meant *nobody
re-checked*, not *not fixed*.

This line read "29", then "22", during 2026-12-23. The arithmetic of both corrections:
13#2 and 13#6 were already **confirmed** in §2 when #56 settled their sub-question (so the
29 was stale by two before that day); 04#3, 06#6, 11#9, 04#9 and 06#4 were settled and moved
to confirmed (29 − 2 − 5 = 22); then group (a)'s nine — 01#7, 02#4, 02#7, 05#5, 08#8, 09#2,
09#5, 13#3, 15#6 — were traced and moved as well, 22 − 9 = 13; then group (b)'s 03#7,
10#8 and 07#8 were settled once the tools were installed (and, for fpdf2, once someone
noticed it had been installed for nine days), 13 − 3 = 10; and then group (d)'s eight —
08#4, 08#5, 01#5, 06#12, 08#9, 09#10, 11#5, 15#7 — were mutation-checked and moved,
10 − 8 = 2; and then 10#4, whose hold turned out to have been lifted by design three chats
earlier, 2 − 1 = 1.
158 confirmed + 1 plausible = 159, which is what §2's confidence column now holds
(131 plain `confirmed`, 25 `traced`, 1 `repro'd`, 1 `settled`).
Counted from the column each time, never carried forward from this sentence.

**a. Needs a concurrency repro — EMPTIED 2026-12-23, and the group's own premise was
wrong.** 01#7, 02#4, 02#7, 05#5, 08#8, 09#2, 09#5, 13#3, 15#6 are now confirmed in §2.

The heading used to say "the code path is traced; only the interleaving is unproven", and
the plan was "one integration test per cluster, driving two overlapping requests against a
live app". Nobody needed to write one. **Every one of the nine already had a landed fix and
a cited test**; what was missing was not a repro but anyone re-reading the tests that were
already there. The nine were traced by mutating each guard and running its own cited test,
which is what the table below records. No product code changed.

The table's first column is written `(a) <id>` on purpose: a bare `| <id> |` is the shape of
a §2 finding row, and a recount that greps for that shape would count these seven as findings
and report 164 where there are 159.

| group (a) finding | how it was settled, and what the check examined |
|---|---|
| (a) 01#7 | Removing `provision_user_checking_seats`'s `BEGIN IMMEDIATE` makes `test_concurrent_provisioning_cannot_exceed_the_seat_limit` fail `assert 6 <= 3` — eight threads racing for one seat really do over-provision. |
| (a) 05#5 / 15#6 | A genuine two-thread demotion, instrumented: with the fix, one commits and the other then reads **count=1** and is refused, leaving **1 Admin**; with both halves of the fix removed, both read **count=2**, both commit, and the install is left with **0 Admins** — total lockout. |
| (a) 09#5 | Replacing the per-call `TemporaryDirectory` with one shared fixed-name file under the station's `validation/` dir makes `test_two_concurrent_requests_both_extract_the_native_ligand` fail `assert False` — the reported symptom, a valid co-crystal ligand coming back unparseable. |
| (a) 08#8 | Restoring the `results/temp_<prefix>_*` naming **and** the matching destructive glob fails 2 of the 4 cited cases (`..._sharing_a_prefix_get_different_scratch_paths`, `..._directory_is_removed_afterwards`). The case named for the concurrency harm did **not** fire: the mutation writes under the process CWD while the test's victim file sits under `tmp_path`, and reproducing the original's path resolution exactly needs the pre-fix code. The two that fire are structural and are enough to catch a reversion. |
| (a) 09#2 | Checked by reading rather than running: `plt.figure/subplots/gca/gcf` appear **0** times in the whole of `viz/`, against **6** explicit `Figure()` constructions, so the claim that pyplot never registers these figures holds. `_STYLE_LOCK` then covers the genuinely process-global part, the rcParams. |
| (a) 02#4 / 02#7 | Their cited tests skip on a plain Windows leg for want of `fcntl` and so were being read as uncovered. Under the `fcntl` stub the three files carrying them close **46 passed, 0 skipped** — the coverage is live, it is simply invisible off POSIX. Not mutated individually. |
| (a) 13#3 | Pinned only as **source-text assertions**: `test_web_station_staleness_pr12.py` reads `FirstRunPage.tsx` and asserts exact substrings. That is the strongest available — `web/package.json` declares scripts `dev`, `build`, `preview` and **no** vitest, jest, jsdom or testing-library, so there is no runner in which a behavioural test could execute. Closing this properly means adding a JS test runner, which is its own change. |

**b. Needs a tool that isn't installed in this checkout — THREE SETTLED 2026-12-23, and
one of them was never blocked at all.** 07#3 and 07#6 remain.

*** 03#7 AND 10#8 ONLY NEEDED fpdf2, AND fpdf2 HAD BEEN INSTALLED SINCE 2026-12-14. *** The
dist-info directory is stamped nine days before this group was last reviewed. Nobody
re-probed, so two findings sat here unanswerable-in-principle while the tool to answer them
was already on the machine. Check the import before trusting this heading.

The other tools were installed on 2026-12-23 at the versions `requirements.txt` pins —
meeko 0.7.1, openbabel-wheel 3.1.1.23 (which also supplies the `obabel` binary), openpyxl,
plus scipy as meeko's dependency. See `work/ENVIRONMENT.md`: that changed the suite's floor,
so no row from before it is comparable with one after.

| group (b) finding | settled? | what was measured |
|---|---|---|
| (b) 03#7 | **yes** | `α` and `β` really do raise `FPDFUnicodeEncodingException` on core Helvetica (fpdf2 2.9.0); `_pdf_safe` degrades them to `?`. Checked wider than the finding asked: the report was regenerated with non-Latin-1 in the project name, the ligand id, the target, the heuristic band, the PLIP string, and all five at once — **every case produced a valid `%PDF`**. The comment's claim that every other user string already reaches `_pdf_safe` holds, some directly and some via `_fit_text`, which calls it internally. |
| (b) 10#8 | **yes** | Two builds from byte-identical input differ in `/CreationDate` *and* `/ID`. I first read that as a second, independent cause the comment omits — **wrong**: pinning the creation date makes the `/ID` identical and the bytes reproducible, so the `/ID` is derived from the timestamp. The comment is exactly right as written, and hashing the canonical text rather than the PDF is the correct fix. |
| (b) 07#8 | **yes** | All three claims confirmed on Open Babel 3.1.0. `--pH 2.0` and `--pH 12.0` give output byte-identical to passing no pH option at all, with `rc=0` and no complaint. `-p 2.0` → `CC(=O)O`, `-p 12.0` → `CC(=O)[O-]`, so `-p` genuinely changes protonation. And `-h` with `-p` emits *"Both -p and -h options are set. All implicit hydrogens (-h) will be added without considering pH"* and returns the **neutral** form — the pH model really is discarded. |
| (b) 07#3 | **yes** | Both halves measured on the installed meeko 0.7.1. Structure: `PDBQTWriterLegacy.write_string` has **four** `return` statements and **zero** `raise` statements; three of the four are failure paths and each sets `pdbqt_string = ""` before returning, so a caller that ignores the flag gets an empty string and no exception. Behaviour: a setup whose atom charges are NaN returns `is_ok=False`, **0 bytes**, and *"atom number 0 has non finite charge"* — it returns, it does not raise. So `ligand_prep.py:230`'s comment and its guard are both right. Mutating the guard to ignore the flag fails `test_meeko_empty_output_is_not_a_success` and `test_meeko_failure_flag_falls_back_to_openbabel`. |
| (b) 07#6 | **not here** | GNINA is a CUDA binary with no pip distribution. `vina==1.2.7` is also unavailable: the build fails with *"Boost library location was not found!"* and there is no Windows wheel. These two are genuinely blocked on this machine. |

→ What remains: nothing here. 07#6 needs a machine with GNINA.

**c. Needs a reachability trace rather than a run.** *This group is now empty.*
→ It was the cheapest group: each was one more grep-and-read, no environment needed, and
worth doing before sizing the D3 fix, since it decided whether traversal is reachable end
to end or only stored.
→ **SETTLED and removed from this group:** 13#2 and 13#6 (2026-12-23, see below); 04#3,
06#6 and 11#9 (2026-12-23, see below); 04#9 and 11#11 (2026-12-23, see below); 05#1 and
06#4 (2026-12-23, see below). Each finding's own entry in its area file carries
the detail; the one-line answers are below so a reader of this file alone is not left
believing the questions are open.

**04#3 / 06#6 — settled 2026-12-23.** Yes, end to end, and measured over the real
functions rather than read off the source. `../../../Victim/results/ligands/victim` is not
dropped by `filter_ligands_pre_dock`; `expand_ligands_with_stereoisomers` makes it two keys
and `expand_ligands_with_tautomers` six; `dedupe_ligands_by_canonical_smiles` keeps all six;
every one is still refused by `is_safe_path_component`. Every expander names its variants
`f"{base_name}_…"`, so a traversal parent produces traversal children by construction. The
write sink is real too: `ligand_prep.py:182` is `target_dir / f"{mol_name}.sdf"`, and a run
of `generate_3d_conformers(mol, "../escaped", …)` lands `escaped.sdf` in the parent of the
output directory. So the orchestrator's guard is at the right place — the name is still
unsafe when it gets there, and nothing downstream would make it safe. Repros:
`tests/test_path_containment.py::test_unsafe_ligand_name_survives_real_filtering_and_expansion`
and `::test_ligand_prep_writes_at_the_raw_name`. One caveat kept deliberately: protomer
expansion is exercised through a stubbed `apply_dimorphite`, because Dimorphite-DL is not
installed in this checkout and that stage is otherwise a pass-through that would prove
nothing about its naming.

**04#9 / 11#11 — settled 2026-12-23. No, a planted member does not reach an output file.**
The two halves point opposite ways and both matter. *Stored, unconfined:* the API routes
validate members, so the live route is a hand-edited `config_master.yaml`, and nothing on
the write side checks it — `save_master_config`'s `_check_library_names` covers ligand and
receptor *names* only, and `build_active_config` copies the receptor entry verbatim, so a
later unrelated edit of the station syncs the planted path straight into the `config.yaml`
a run reads. (Verified by running it: load-then-save, which is what every API route does.
A save *without* a prior load takes a different branch — with no snapshot `_merge_with_disk`
writes the caller's document as given and discards the hand edit wholesale.) *Refused on
read:* every consumer that turns members into paths goes through
`list_configured_ensemble_members` → `ensemble_member_path`, which raises before the file
is opened; the three other readers take only `len(members)`. So the exposure is a failed
run, not a leak.

Two things found while tracing that look like holes and are not, recorded so the next
reader does not re-open them: `member_frame_label` is
`sanitize_station_id(member_path.stem) or member_path.stem`, and that `or` fallback is
**dead code** — `sanitize_station_id` ends in `cleaned or "Station"` and never returns a
falsy value; measured over hostile stems (`..`, `.`, `...`, `" "`) every label comes back
`Station`. It would become a real hole if that function were changed to return `""`. And a
refused run still creates `results/docked_poses/<target>` (named from the guarded target
name) at `orchestrator.py:1030`, before the ensemble block at :1043 — so "no output file"
means no member is read and nothing is written from the planted path, not that no directory
is left behind.

**A caveat on how firmly the repro pins this, because the mutation check says something
precise.** `ensemble_member_path` has two guards: `ensure_within`, and an
exists-and-escapes check. Removing *either one alone* leaves the new test passing — the
other still refuses an existing absolute path into another station. Only removing **both**
fails it, and it then fails alongside the two pre-existing containment tests. So the pair
is defence in depth for this route and no single-guard mutation can show which is
load-bearing; the new test is no weaker than the tests already there, but it does not pin
`ensure_within` on its own, and nothing in this group's tests does.

A near-miss worth keeping, since it is this programme's recurring error in miniature: all
three mutation runs also reported
`tests/test_ensemble_io.py::test_extract_ensemble_zip_writes_members` failing, and that was
first written up here as independent evidence that `ensure_within` is load-bearing. It is
not evidence of anything — that test is a **pre-existing failure** on unmodified main,
sitting in both current baselines (plain line 123, stub line 16) and in both of the
previous pair. It fails whether the guard is present or absent. Check a mutation's
collateral against the baseline before reading it as signal.

**06#4 — settled 2026-12-23. No: one start path does not validate, and it is the REST
API.** Enumerated over every caller of `run_pipeline` and every call site of
`validate_pipeline_config`, then measured. Seven paths validate unconditionally: the
Streamlit UI (`ui/app.py:1400`, which blocks the run on failure and whose only start call
sits in the pass branch at :1441), the CLI `main()` (`orchestrator.py:1573`, unless
`--dry-run` was asked for — and that CLI is what the UI spawns, so the UI validates twice),
and the batch queue, the API batch routes and the AWS Batch container, which all funnel
through `_run_batch_queue_scoped` and validate each chunk at `queue_runner.py:337`.
**`POST /jobs` is the exception:** it validates only `if payload.run_validation`
(`server.py:1461`). The field defaults to `True` and both web clients pass it explicitly
(`FirstRunPage.tsx:1017`, `RunPage.tsx:389`), but it is client-settable under two names,
and `_run_pipeline_locked` validates only on its `dry_run` branch, returning there — so for
a caller that opts out, **nothing validates at all**. Measured rather than read: a payload
whose config validation rejects with "Receptor T1: needs a pdb_id or an uploaded PDB"
returns 400 by default, and returns `200 {"status":"queued"}` with `run_validation: false`
and again with the legacy alias `validate: false`.

What that costs is bounded, and it is why 06#4 itself is closed either way: the landed fix
handles the pdb_id-less receptor on **both** routes, so the opt-out no longer selects
between "dry-run block" and "`KeyError` crash" as the finding supposed. The dry run accepts
`custom_pdb_path` (`dry_run.py:297-300`) and the orchestrator raises a per-target
`ValueError` *inside* the try (`orchestrator.py:1026-1028`), already pinned by
`test_a_receptor_without_a_pdb_id_does_not_fail_the_other_targets`. An unvalidated run
therefore loses that one target with a run warning, not the run. Repros:
`tests/test_start_path_validation.py` (4 cases; it needs `fcntl`, so in plain mode they
skip rather than run). The stale comment this corrected is at `orchestrator.py:1573`, which
said "UI/API already validate before invoke" — true of the UI, conditional for the API.
Also checked and **not** a gate: `.dry_run_passed` is written by both the UI and
`POST /jobs/dry-run` but is only ever *read* for display (`ui/app.py:1129`,
`components/onboarding.py:49`, `workspace_routes.py:819`). Nothing refuses a run on it.

**05#1 — settled 2026-12-23. Two routes hand the file back, and the guard that stops them
is on the read side.** The route is
`GET /stations/{station_id}/poses/{target}/{stem}/pdb` with `include_receptor`: it returns
the receptor file's **whole text** as `receptor_pdb` and its absolute server path as
`receptor_path` (`results_export_routes.py:1388`, returned at :1413-1414). It reaches the
file through `_receptor_for_target` → `resolve_protonated_receptor`, whose documented
tie-break **step 2** is the configured `custom_pdb_path` — which is exactly the key transfer
writes. `GET /stations/{station_id}/exports/pymol.pml` is the second route: it hands the
same text to `viz.pose_interactions.pymol_script`, which embeds it in a
`cmd.read_pdbstr(...)` line (":1081"; "Receptor and poses are embedded", per its own
docstring). The third caller of `_receptor_for_target`, `…/interactions` at :1475, consumes
the text to compute contacts and does **not** return it — but it does return
`receptor_path` (:1519), so the absolute server path leaks from that route too, just not the
bytes. Three callers, three verdicts; stated that way rather than as one.

Measured both ways inside one `tmp_path`: with a canary PDB at
`proteins/custom/T1.pdb` and the master config naming it, the `/pdb` route came back 200
with the canary in `receptor_pdb` (188 bytes) and the absolute path in `receptor_path`;
with `custom_pdb_path` repointed at a file **outside** the station and the in-station
fallback removed, the same route came back 200 with `receptor_pdb` and `receptor_path` both
`null` and a log line "custom_pdb_path is outside the active station; ignored". So the read
side is closed by two independent guards, not one: transfer's `_source_inside` refuses to
copy an out-of-station source at all, and `resolve_custom_receptor_pdb` →
`_custom_path_allowed` refuses an out-of-station `custom_pdb_path` whenever a station is
active — which every API route is, since they all run inside `active_station_context`.
Worth stating plainly because the finding's own "read side" worry was about exfiltration:
the exfiltration route is real and it is named above; what makes it safe is the containment
check, so this pair of repros is what would go red if either guard were removed. Repros:
`tests/test_path_containment.py::test_pose_pdb_route_hands_an_in_station_custom_receptor_back_to_the_caller`
and `::test_pose_pdb_route_refuses_a_custom_receptor_outside_the_station`.

**11#9 — settled 2026-12-23, and the question as posed had a false premise.** "Is a
current-run row always appended after the stale one?" cannot be asked: neither CSV ever
holds two rows for one (receptor, ligand). The profile writer drops the pair's older row
before concatenating, `drop_old_rows_sharing_parent` does the same for screening results,
and `docking_engine` then re-sorts those by `best_affinity` — so row position carries no
run information. The real window is the opposite of the one described: when this run writes
**no** row for a pose, the earlier run's row is the only row, and `iloc[-1]` returned it.
The tracing also found that the landed fix was **conditional on a column one writer never
wrote**: `plip_backfill` called `run_plip_analysis` with no `run_id`, so a profile it
created (or any profile predating the fix) had no `run_id` column and the scoping was
skipped entirely — straight back to `iloc[-1]`. Closed here: the reader fails closed when a
run id is requested and there is no column to match, the backfill stamps each row with the
run that produced the pose (read from the pose's own screening row), and an earlier run's
`ok` row no longer suppresses a backfill this run needs. Repros:
`tests/test_analysis_filters_pr17.py::test_profile_without_a_run_id_column_is_not_trusted`
and the four `run_id` tests in `tests/test_plip_backfill.py`.

**13#2 / 13#6 — settled 2026-12-23.** The server does check job ownership, on every
job route, and it fails closed. `_assert_job_owner` (`api/server.py:415`) delegates to
`assert_job_readable` (`api/auth.py:362`): with RBAC off it compares the presented key's
SHA-256 against the job's stored `submitted_api_key`; with RBAC on it checks station
access, allows ADMIN/MANAGER, then the submitter's email, then falls back to the same key
check. An ownerless job is **not** readable by a keyed caller — `not owner and not
presented` is the only open branch, which is the no-auth-configured case where there are
no distinct users to leak between. So B's key cannot read A's job, and the exposure in
13#2 and 13#6 is bounded to what the browser had **already fetched and rendered** while A
was authenticated; the server serves B nothing further about A's job. Both findings
remain confirmed as UI-state bugs; the data-exposure half is answered, not open. The one
legitimate exception is an ADMIN or MANAGER caller, by design.
Pinned by tests: `test_key_a_cannot_read_job_submitted_by_key_b` already covered
`/jobs/{id}`, `/jobs/{id}/results` and `/jobs/{id}/results/screening`; three more now
cover `/jobs/{id}/events`, `/jobs/{id}/cancel` and `/jobs/active`, which had the check in
code and no test behind it. **Caveat that must not be dropped: every one of those tests
lives in `tests/test_api_server.py`, which errors at collection in plain mode — all 46 of
its entries sit in the plain failure floor per-test — so this whole answer rests on the
stubbed suite leg and the plain leg says nothing about it.**

**d. Needs a realistic input or deployment fact — EMPTIED 2026-12-23, and the group's premise
was wrong in the same way (a)'s was.** 08#4, 08#5, 01#5, 06#12, 08#9, 09#10, 11#5, 15#7 and
10#4 are now confirmed in §2. The group also used to name 09#4, 09#9, 11#2, 12#2,
12#4, 16#1, 16#2 and 16#8, all of which were already **confirmed** in §2 and did not belong
in a list of plausible findings at all.

The heading said "answer from deployment knowledge, not from code", and that was the error:
**every one of the eight already had a landed fix and a cited test naming it by id.** What was
missing was not deployment knowledge but anyone re-running the tests that were already there.
Each was settled by removing what its fix installed and running its own cited test — 15
mutations in all, counting 07#3's, every one load-bearing. No product code changed.

The method matters as much as the result, so it is written down: a **clean pre-mutation run
of the six cited files first** (72 passed, 0 failed, 0 skipped at main `4996b07`), which is
what makes any later failure attributable; the expected fallout **pre-registered before the
harness ran**; each mutation restored from a `cp -p` copy and never `git checkout`; the
anchor asserted to occur **exactly once** in the file; and, after writing, the file re-read
and the intended function's line range found with `ast` so the replacement is proved to sit
inside the function meant — `ast` rather than `inspect.getsource` on purpose, so no product
module is imported and no import side effect can hide a miss.

The first column is written `(d) <id>` on purpose: a bare `| <id> |` is the shape of a §2
finding row, and a recount grepping for that shape would report more findings than there are.

| group (d) finding | the belief the test pins, and what the check examined |
|---|---|
| (d) 08#4 | *That the PLIP child's output goes to a real file, not to a pipe nobody drains.* Putting `subprocess.PIPE` back on `stdout`/`stderr` fails `test_plip_subprocess_streams_are_not_undrained_pipes` — the test asserts on the handle itself, which is the only thing a deadlock test can assert without actually deadlocking the suite. |
| (d) 08#5 | *That the interaction set reported is the docked pose's, never a cofactor's.* Early-returning the first set PLIP reported fails both cited cases: the cofactor case and `test_unidentifiable_pose_reports_no_interactions`, so the fail-closed half is guarded too, not just the matching half. |
| (d) 08#9 | *That a frame with no numeric score column prints one `[FAIL]` line instead of aborting the report.* Removing the single `pd.to_numeric` coercion fails **6** cases — wider than predicted, including `test_a_numeric_string_score_is_still_read_as_a_score` and `test_the_whole_report_still_lands_on_disk`. Both of the shapes the comment names (a missing column, and a non-numeric cell such as `"n/a"`) are covered. |
| (d) 01#5 | *That one id_token can be exchanged exactly once.* **The fix has two halves and so does its coverage.** Removing the refusal in `_spend_id_token_once` fails only `test_handle_desktop_auth_request_rejects_a_replayed_token`; `test_an_id_token_can_only_be_spent_once` exercises the DB primitive `claim_desktop_id_token` directly, so it takes a second mutation — removing the already-spent row check — and then both fall. A single mutation here would have under-reported the coverage. |
| (d) 06#12 | *That an unparseable receptor PDB is reported as a validation error, not raised out of dry-run.* All **three** `except Exception  # 06#12` sites mutated separately to stop catching: flex-residue validation fails 2 cases, required-H-bond validation 2, and the metal-ion report 4 — including `test_metal_parse_failure_is_not_reported_as_no_metals`, so the dangerous shape (a metalloprotein passing as holding no ions) is guarded, not just the error wording. |
| (d) 09#10 | *That an id names the atom it claims, even when `RemoveHs` keeps a hydrogen.* Two mutations, both from the pre-fix code: the guarded **atom-loop** mapping (silently wrong ids) and the unguarded **bond-loop** `heavy_ids[a]` (the reported `IndexError`). Each fails 5 of the 10 cases — the two deuterium tests and the two deuterated SMILES. The three non-deuterium SMILES stay green, which is what scopes the fallout to the mechanism rather than to the file. |
| (d) 11#5 | *That an ELN push for a run with no archived CSVs sends nothing, never the station's live hits under that run's id.* Restoring the pre-fix fallback to `rel("results", ...)` fails `test_an_eln_push_for_a_run_with_no_csvs_sends_nothing`, while `test_an_eln_push_still_sends_the_run_s_own_hits` stays green — so the guard is not simply refusing everything. |
| (d) 10#4 | *That a job role without `s3:PutObject` leaves the job exactly where it was, and that a prefix the worker never uploaded to fails the import rather than falling back to stale local results.* **Two halves, two mutations.** Forcing the worker's upload failure to be fatal fails `test_worker_still_succeeds_when_the_job_role_cannot_put_objects`, which also asserts the diagnostic names the bucket, the prefix, `s3:PutObject` **and** the opt-in variable — all four measured. (`test_worker_fails_the_job_on_a_failed_upload_only_when_the_site_opts_in` is unaffected by that mutation, correctly: it sets the variable and asserts exit 1, which a forced failure still produces.) Removing the staged `batch_results.csv` check in `import_results_from_s3` fails both `test_import_results_from_s3_rejects_prefix_without_results` and `test_poll_aws_batch_job_succeeded_without_uploaded_results_is_failed`. |
| (d) 15#7 | *That a blocked settings save stops the run instead of docking the config still on disk.* **Three** mutations, because the handler is inline in a large Streamlit render function and two of its tests are therefore source-ordering assertions rather than behavioural ones (the same category as (a) 13#3, and the strongest available for inline Streamlit code, not a weak one). Making `_save_master_safe` return `None` either way fails `test_save_master_safe_reports_a_blocked_save`; replacing the call site's `st.stop()` with `pass` fails the Start-Docking ordering test; and marking the dry run passed before the save fails the dry-run ordering test. |

**Two mutations broke nothing on the first attempt and both were the mutation, not the test.**
09#10's first attempt made `_orig_idx` return its argument — and `_origIdx == position` measures
equal for all four fixtures, so it was a provable no-op. 11#5's first attempt wrote the
fallback as `Path("results")`, which resolves against the process CWD while the test plants
its live tree under `tmp_path`. Both were fixed in one step by taking the pre-fix body
**verbatim out of git** (`git log -S"<text>" -- <path>`, then `git show <commit>^:<path>`)
instead of writing from memory of what the old shape must have been. Do that first next time;
it removes the whole class of error.

**10#4's paper trail was wrong in both directions, which is why it stayed open for five
chats.** Every brief said its fix "is the reverted commit `a02411c` (which reverted
`c1ef09e`)". The direction is backwards — `c1ef09e` reverted `a02411c` — and both are
ancestors of `main`, so neither tells you what is running. The live code is `a9812da` (PR
#55), which re-landed the upload *fail-safe*: the upload is attempted, a refusal is logged
with the bucket, prefix and missing permission, the run's own exit code stands, and
`DOCKING_PRO_REQUIRE_RESULTS_UPLOAD=1` is the opt-in for a site that wants it fatal. **A
commit being reverted does not mean the work is absent** — check what is on `main`, by name,
not what a handover says about a SHA.

→ What remains in this group: nothing.

→ **07#6 is the only plausible finding left in the whole summary**, and it needs a machine
with GNINA — a CUDA binary with no pip distribution. `vina==1.2.7` is unavailable on the same
machine for an unrelated reason (the build wants Boost and there is no Windows wheel).

---

## 4. Suggested fix order

Grouped so each group can be one PR. Within a group the items share a root cause or a
file, so they are cheaper together than apart.

### Wave 1 — confirmed critical and high, data loss or silently wrong results

| PR | Contents | Why first |
|---|---|---|
| **PR 1. Station isolation** | D1: `paths.py:47-55` prefer the ContextVar, drop the per-request `os.environ` write; re-enable `tests/test_paths_station_isolation.py` | Landed in `2d8e6e7`: `paths.py` and `pipeline_utils.py`, plus the re-enabled regression test. The plan here called it one file; the worker hand-over needed a second. It closed the five D1 ids (01#1, 02#1, 03#1, 04#1, 05#2), two of them critical, and underpinned the station-bleed symptoms elsewhere — the three further entries the §1 row lists are referenced by D1, not closed by it, and 15#2 is D5's, which landed with PR 7. All five read `confirmed` in §2, and §1 carries the mutation evidence: the regression test's 5 cases are load-bearing, three of them failing against the pre-fix `paths.py` exactly as the fix commit claims. |
| **PR 2. GNINA score direction** | D2: 08#1, 08#2, 03#6, 03#8 — one engine-aware "better" helper; 07#6 regex fix alongside | Two criticals. Silently reports the worst compound as the best, in reports, exports and variant selection. No crash, so nothing surfaces it. |
| **PR 3. Compliance data loss** | 10#1, 10#2, 10#3 | One critical plus two highs, all unrecoverable deletion, all in the retention path. |
| **PR 4. Docking hangs and stale conjugates** | 07#1, 07#11, 07#7, 07#3, 07#4, 07#12 | Two criticals. 07#1 discards finished work; 07#11 docks the previous conjugate while labelling it covalent. |
| **PR 5. Upgrade safety** | 16#1, 16#2, 16#3, 16#4 | Hits customers directly on the next release, and 16#3 means none of the other fixes are verified in what ships. Nothing is owed first: all four read `confirmed` in §2, and the two deployment questions this row used to defer to §3d are gone — §3d is empty, 10#4's question is retired (§3), and 16#2 never belonged there, as §3d itself now says. |

### Wave 2 — confirmed high, security and isolation

| PR | Contents | Why |
|---|---|---|
| **PR 6. Path containment** | D3: 04#2, 04#3, 06#6, 11#6, 15#4, 05#1, plus D7 (04#9, 11#11) — central sanitiser, containment check in `rel()` | Landed. 04#3 and 06#6 were traced end to end on 2026-12-23 (§3c) and are confirmed: the name is still unsafe after filtering and expansion, and prep writes at the raw name. 05#1, 04#9 and 11#11 are `confirmed` in §2 as well, and §3c lists all three as settled, not as open questions. |
| **PR 7. Run lock and cancel** | D5 (06#7, 06#8, 06#9, 06#10, 15#2) and D4 (02#4, 04#4, 04#8, 06#11) | Landed in `5c812ba`. Same two modules, and it reopened P3-001: before that commit two runs on one station corrupted each other's results. All nine ids read `confirmed` in §2, and the guards were mutation-checked on 2026-12-24. Reverting the commit's product files to their pre-fix bodies fails all 19 cases of `tests/test_run_lock_cancel_d4_d5.py`, as the commit message claims. Of fourteen single-guard mutations, twelve are load-bearing — eight failing exactly one case each, and none with fallout outside these two clusters' own cited tests: the per-run lock owner token (06#7, 15#2), the atomic rewrite and the busy-not-stale read (06#8), the payload-compared stale reclaim (06#9), `clear_stale_lock` and the no-arg `release_lock` no-op (06#10), the re-read under `_jobs_lock` and per-job cancel (02#4), the per-station batch scope (04#4), and the redock's own cancel scope and `_bind_scope` (04#8, 06#11). The other two broke nothing for reasons that were measured, not argued: re-adding the pre-fix `clear_cancel()` to `run_batch_queue` now clears only that batch's own scope (a bare `raise` at the same line does fail both 04#4 cases, so it is reached), and 15#2's Streamlit call site is reached by no cited test at all — its run-lock guard is 06#7's. No guard was found weak and no live bug was found. |
| **PR 8. SSRF and credential forwarding** | 11#1, 11#2, 11#3, 11#4 | One rule — recheck the target on every redirect, never forward auth across hosts — in four call sites. |
| **PR 9. Export correctness** | 03#2, 03#3, 03#4, D8 (03#5, 14#6) | 03#2 is a dead endpoint pair; 03#4 means formula injection ships in every CSV and Excel export under pandas 3. |
| **PR 10. Auth and SCIM** | 01#2, 01#4, D9 (05#5, 15#6), 01#3, 01#6 | All reach a lockout or a missing permission check. 01#6 means revocation is the only way to retire a key. |
| **PR 11. Desktop trust** | 12#1, 12#2, 12#5, 12#6 | 12#2 hands the login token to any local listener; 12#1 is the most visible bug in the product. |

### Wave 3 — confirmed high, wrong-run and wrong-station behaviour

| PR | Contents |
|---|---|
| **PR 12. Web station-switch staleness** | 13#1, 13#3, 13#4, 13#8, 14#1, 14#2, 14#9 — one sequence-guard-and-reset pattern, applied per page. 13#1 and 14#1/#2 are the ones that produce wrong science. |
| **PR 13. Web run-config mismatch** | 14#3, 14#4, 14#5, 14#10 — what the user sees is not what is submitted. |
| **PR 14. Session and key handling in the UI** | 13#2, 13#6, 13#7, 13#10, 13#5. |
| **PR 15. Run lifecycle** | 06#1, 06#2, 06#3, 06#4, 06#5, 11#12 — cancel never lands, a live run is marked failed, RMSD validation never runs, shutdown kills other processes' runs. |
| **PR 16. Streamlit permissions** | 15#1, 15#3, 15#5 — only if the Streamlit rollback path stays supported (area 15 confirmed it still ships as `--profile streamlit`). |
| **PR 17. Analysis and filters** | 08#3, 08#4, 08#5, 08#6, 08#7, 11#8, 11#9, 11#13, 11#14, 11#16. |
| **PR 18. Validation and interaction reporting** | 09#3, 09#4, 09#6, 09#7, 09#8, 09#9 — 09#3 fails a correctly configured receptor, which users will hit first. |

### Wave 4 — resource exhaustion and the remaining mediums

| PR | Contents |
|---|---|
| **PR 19. Resource limits** | 02#2, 02#3, 02#8, 03#9, 11#15, 03#10, 02#5, 02#6. |
| **PR 20. Error handling and disclosure** | 02#9, 02#10, 06#12, 08#9, 09#1, 09#10, 04#10, 10#9. |
| **PR 21. Geometry and prep** | 07#2, 07#5, 07#9, 07#10, 07#13, 07#14, 07#15, 08#10. |
| **PR 22. Cloud and licensing** | 10#5, 10#6, 10#7, 10#10, 10#8, 04#6, 04#7. |
| **PR 23. Release tooling** | 16#5, 16#6, 16#7, 16#8, 16#9, 16#10. |
| **PR 24. Remainder** | 05#3, 05#4, 06#13, 11#5, 11#7, 11#10, 12#3, 12#4, 13#9, 14#7, 14#8, 15#7, 01#5, 01#7, 03#7. 05#3 (demo wipes a populated station) is low-frequency but destructive — consider promoting it into PR 3. |

### Notes for whoever picks this up

- **PR 1 and PR 2 before anything else.** Both are small, both clear several findings at
  once, and both currently produce wrong output that nothing in the product surfaces.
- **Each PR wants a regression test**, since much of this was reported as "the test hides
  it": `tests/test_paths_station_isolation.py` was marked expected-to-fail until `2d8e6e7` fixed D1 and dropped the
  marker (§1; mutation-checked 2026-12-24, all 5 cases load-bearing), the Vina batch
  test patches out the function that deadlocks, the covalent-prep test writes the output
  file itself so the real `-o` is never exercised, the formula-escaping test covers only
  the single-value helper, and the pocket-detection test encodes the same wrong fpocket
  layout the code assumes. Each sentence here is still true of the test it names. Three of
  the defects behind them are nonetheless closed and guarded: 07#1 and 07#11 in `88c84fa`
  and 03#4 in `7d2cc48`, each mutation-checked on 2026-12-24 against tests that drive the
  real subprocess, the real `-o` argument and both pandas dtypes — so read those three as
  history, not as work outstanding. **The fpocket claim is the exception and is not
  settled**: `fpocket` is not installed here, and both the old and the new pocket tests
  author their own `_info.txt`, so the parser agrees with the fixture by construction and
  no mutation can show whether either layout is what fpocket emits. It stays as written,
  unverified for want of the tool, like 07#6.
- **Reopened backlog items**, flagged against `AUDIT_BACKLOG.md` entries tagged FIXED or
  ALREADY OK, with evidence in the area files: P3-019 (D1), P3-001 (D5), N-006 (D9),
  N-017 (15#1), N-009 (02#9), N-015 (10#4), H-06 / P4-001 (10#5), P1-010 (07#10).
  Update those rows when the fixes land, rather than adding new ones.

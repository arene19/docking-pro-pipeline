# Review 14 — React web app: workflow and results pages

Area: 14-web-workflow (see `docs/REVIEW_PROMPTS.md`). Review only; no source edits.
AUDIT_BACKLOG.md: no entries mention these files.
SetupPage / LigandsPage / RunPage / BatchPanel were re-reviewed on Opus 5 after a safety filter blocked the first pass's write-up for them.

## Progress

- [x] reviewed web/src/pages/SetupPage.tsx
- [x] reviewed web/src/pages/LigandsPage.tsx
- [x] reviewed web/src/pages/RunPage.tsx
- [x] reviewed web/src/pages/ResultsPage.tsx
- [x] reviewed web/src/pages/ExportPage.tsx
- [x] reviewed web/src/components/BatchPanel.tsx
- [x] reviewed web/src/components/InteractionDiagram.tsx
- [x] reviewed web/src/components/LegalDocuments.tsx
- [x] reviewed web/src/components/LigandDetailDrawer.tsx
- [x] reviewed web/src/components/NoStationNotice.tsx (nothing major)
- [x] reviewed web/src/components/OnboardingChecklist.tsx (nothing major)
- [x] reviewed web/src/components/PlipDetailCard.tsx
- [x] reviewed web/src/components/ProductSettings.tsx
- [x] reviewed web/src/components/ResultsAnalyticsPanel.tsx
- [x] reviewed web/src/components/ResultsOverviewPanel.tsx
- [x] reviewed web/src/components/RunNotesPanel.tsx
- [x] reviewed web/src/components/StructurePreviewCard.tsx
- [x] reviewed web/src/components/StructureViewer.tsx

## Findings

### 1. A job can be submitted with the previous station's receptors and ligands under the new station's id
- Where: web/src/pages/RunPage.tsx:71-96 (`load`, no seq guard, `master` never cleared), 241-274 (`buildPayload`), 312-328 (`saveSettingsSilent`), 330-366 (`startJob`); src/docking_pro/api/server.py:487-503, 518
- Severity: high
- Trigger: Switch station and press Start docking (or Dry-run) before `/config` resolves, or on a station whose `/config` call failed — the catch only sets `error`, `master` keeps the previous station's data and the target/ligand checklists still show it. `buildPayload` inlines `master.receptors[name]` (grid override, `custom_pdb_path`, prep policy) and `ligandSmilesMap(master, …)` into the payload with `station_id: stationId` (the *new* station), and the server uses the client's map verbatim (`_resolve_job_receptors` just copies `payload.receptors`). The run executes in station Y against station X's receptor configuration and ligand set, and `saveSettingsSilent` has already written X's `docking_params`/`workflow` into Y's config. Nothing in the UI shows the mismatch.
- Evidence: `useEffect(() => { void load(); }, [stationId]);` with `catch (e) { setError(...) }` / `receptors[name] = { ...(info as Record<string, unknown>), active: true };` / `return { station_id: stationId, ligands, receptor_name: primary, receptor_info: receptors[primary], receptors, ... }` / server `if payload.receptors: for name, info in payload.receptors.items(): …` → `"receptors": _resolve_job_receptors(payload)`
- Confidence: confirmed
- Fix idea: Clear `master` (and the selections) when `stationId` changes, block submit while it is null, and add a sequence guard in `load()`; the server should re-read the receptor entry from the named station rather than trusting the payload.

### 2. Setup page keeps the previous station's receptor map and can write it over the new station's
- Where: web/src/pages/SetupPage.tsx:105-129 (no seq guard, `master` never cleared), 284-295 (`setActive`), 297-310 (`removeTarget`), 312-326 (`updateTargetFields`); src/docking_pro/api/workspace_routes.py:493-494
- Severity: high
- Trigger: Switch station while `load()` is in flight, or switch to a station whose `/config` call fails (the catch only sets `error`; `master` keeps the old station's receptors and the table still lists them). Tick/untick "Active", edit a Chain/PDB/Padding cell, or Remove a row → `putConfig(stationId, { receptors })` is sent with the *previous* station's receptor map, and the server replaces the target station's receptors wholesale (`master["receptors"] = body.receptors`). The new station's receptor configuration — grids, pockets, prep policy — is gone.
- Evidence: `useEffect(() => { void load(); }, [stationId]);` with `catch (e) { setError(...) }` and no `setMaster(null)` / `const receptors = { ...(master.receptors || {}) }; receptors[name] = { ...prev, active }; const updated = await api.putConfig(stationId, { receptors });` / server `if body.receptors is not None: master["receptors"] = body.receptors`
- Confidence: confirmed
- Fix idea: Clear `master`/`caps` at the start of `load()` (or key the page on `stationId`) and add a sequence guard so a late response cannot land on another station.

### 3. Batch screening runs the last *saved* docking parameters, not the form on screen — except PLIP, which follows the unsaved form
- Where: web/src/components/BatchPanel.tsx:316-335 (`start`), web/src/pages/RunPage.tsx:1120-1128 (`enablePlip={plipOn}`, no save before batch); src/docking_pro/api/batch_routes.py:356-369, 394-402
- Severity: high
- Trigger: On the Run tab change exhaustiveness, number of poses, scoring engine, conformers, or the pre-dock filters, and — without pressing "Save run settings" — upload a batch CSV and click "Run local batch". The request body carries only `receptor_name`, `ligands`, `resume`, `top_n`, `enable_plip` and the cloud fields; the server builds `docking_params` and `workflow_cfg` from the station's saved master, so the whole screen of parameters on display is ignored and the batch silently runs the previous values. "Start docking" cannot show this because it calls `saveSettingsSilent()` first; the batch path never saves. The one exception makes it worse: `enable_plip` *is* taken from the live form and overrides the saved `run_enable_plip`, so a single flag follows the screen while every other parameter follows the disk. Nothing in the panel says batch uses saved settings.
- Evidence: client `const body = { receptor_name: receptor, ligands: resume ? undefined : ligands, resume, top_n: topN, enable_plip: enablePlip, cloud: …, cloud_backend: … };` / server `docking_params = dict(master.get("docking_params") or {})` … `workflow_cfg = dict(master.get("workflow") or {})` / `enable_plip = bool(body.enable_plip) if body.enable_plip is not None else bool(workflow_cfg.get("run_enable_plip"))`
- Confidence: confirmed
- Fix idea: Save the run settings before starting a batch (as `startJob` does), or send `docking_params`/`workflow` in the batch body so what is shown is what runs.

### 4. Before (or without) a tier answer the Run tab silently downgrades a Pro station's saved run config
- Where: web/src/pages/RunPage.tsx:52 (`isProPlus`), 79-83 (`load`), 218-231 / 312-328 (saves `runForms`), 356; web/src/state.tsx:178-184, 693-695, 726-729; web/src/runConfig.ts:221-244
- Severity: high
- Trigger: `tierHint` starts at `"academic"` and `tierKnown` stays false until a server response. Bootstrap sets `bootstrapped` in a `finally`, so a `clientConfig()` failure ("API may still be starting") or a response without `tier` leaves the whole app on Academic. RunPage is the one workflow page that never checks `tierKnown`: `formsForRun(..., false)` rewrites the form to `scoring_engine: "vina"`, `docking_mode: "standard"`, PLIP off, H-bond enforcement off, tautomers off, and both save paths persist that rewritten form with `putConfig`. So on a Pro/Enterprise station a Save — or a Start docking, which calls `saveSettingsSilent` first — overwrites the station's stored GNINA/covalent/PLIP settings with Academic values and submits the run with them. ExportPage:48-49 and ResultsPage:756 gate on `tierKnown` for exactly this reason.
- Evidence: `const [tierHint, setTierHint] = useState<Tier>("academic"); const [tierKnown, setTierKnown] = useState(false);` / `} catch { /* API may still be starting */ } finally { if (!cancelled) setBootstrapped(true); }` / `const isProPlus = tierHint === "pro" || tierHint === "enterprise";` / `: { ...docking, scoring_engine: "vina", docking_mode: "standard" }` / `docking_params: { ...(master.docking_params || {}), ...dockingFormToParams(runForms.docking) }`
- Confidence: confirmed
- Fix idea: Use the raw form (not `formsForRun`) until `tierKnown`, and disable Save/Start while the tier is unknown.

### 5. A selected pocket hijacks manual grid edits: typed center/size are discarded and "Use forced grid" off is ignored
- Where: web/src/pages/SetupPage.tsx:366-400 (manual Apply branch), 180-186 (seeding), 157; src/docking_pro/api/setup_ligands_routes.py:508-530, 615-620; src/docking_pro/pipeline/grid_box.py:269
- Severity: high
- Trigger: Any target that has ever had "Apply selected pocket" used (config keeps `detected_pockets` + `selected_pocket`, and the effect re-seeds `pockets`/`selectedPocketId` from it on every open). The user types a new Force center/size and clicks "Apply grid & receptor overrides" → the client still sends `selected_pocket` and `detected_pockets`, so the server takes the pocket branch (`elif body.selected_pocket is not None and body.detected_pockets`) *before* ever looking at `force_center`/`force_size`, and writes the pocket's center/size instead. The UI reports "Updated grid & advanced receptor fields" and the boxes snap back to the pocket values. Same branch also swallows unchecking "Use forced grid": `force_center`/`force_size` are not cleared (only the no-pocket branch at 528-530 clears them), and the pipeline keys on their presence, so the run still uses the forced grid.
- Evidence: client `detected_pockets: pockets.length ? pockets : undefined, selected_pocket: selectedPocketId ?? undefined,` / server `elif body.selected_pocket is not None and body.detected_pockets:` … `entry["force_center"] = [float(v) for v in center]` / `elif body.use_forced_grid is False: for key in ("force_center", "force_size", ...): entry.pop(key, None)` / grid_box `if force_center and force_size:`
- Confidence: confirmed (branch order and the pipeline's presence check both traced)
- Fix idea: Only send `selected_pocket`/`detected_pockets` from the "Apply selected pocket" button, and on the server check `body.force_center is not None` before the pocket branch.

### 6. Drawer "Download best pose (PDBQT)" ignores the row's run and can return another ligand's pose by prefix
- Where: web/src/components/LigandDetailDrawer.tsx:85-87; web/src/api.ts:1065-1070; src/docking_pro/api/results_export_routes.py:1377-1402
- Severity: high
- Trigger: (a) Scope = an older selected run → request carries no run_id → server reads only `results/docked_poses/<target>` (latest output), not `runs/<run_id>/docked_poses`, so the file can belong to a different run than the score shown. (b) Ligand "L1" whose pose is missing (failed dock) → server globs `L1*_docked.pdbqt` and returns `L10_docked.pdbqt`, a different compound, with no error.
- Evidence: `await api.downloadPosePdbqt(stationId, target, stem);` / `pose_path = rel("results", "docked_poses", safe_target, f"{safe_stem}.pdbqt")` / `matches = sorted(folder.glob(f"{safe_stem}*_docked.pdbqt"))` / `pose_path = matches[0] if matches else pose_path`
- Confidence: confirmed for the prefix fallback and the missing run_id; plausible that the shared folder holds a different run's file (depends on pipeline overwrite behaviour)
- Fix idea: Pass `row.run_id`, resolve with the existing `_pose_pdbqt_path(target, stem, run_id)` (exact names only, line 299), and drop the prefix glob.

### 7. Hits filters keep the previous run's/station's targets, so new results are silently hidden
- Where: web/src/pages/ResultsPage.tsx:506-516, 518-531
- Severity: high
- Trigger: Hits filtered to run A (target "EGFR") → switch run, scope or station to one with target "ABL1" → `targetFilter` is still ["EGFR"]; the seeding effect only fills an empty filter, so every ABL1 row is filtered out ("No rows match the current filters"); with several targets only the new ones disappear, with no warning. Band and Status filters behave the same.
- Evidence: `if (targetOptions.length && !targetFilter.length) setTargetFilter(targetOptions);` / `}, [targetOptions.join("|")]);` / `const allow = new Set(targetFilter); out = out.filter((r) => allow.has(String(r.Target ?? "")));` — no other `setTargetFilter` call besides the user toggle (line 1277).
- Confidence: confirmed
- Fix idea: When options change, drop selections that no longer exist and auto-select newly appearing options (or store exclusions instead of inclusions).

### 8. A failed CSV parse leaves the previous CSV's ligands armed behind the error message
- Where: web/src/components/BatchPanel.tsx:291-314 (`onCsv`), 430-455 (parse panel), 495-507 (Run local batch enablement)
- Severity: medium
- Trigger: Upload batch CSV A (parses fine, N ligands), then upload CSV B and have the parse call fail — bad encoding, a 400 from the parser, a 413 over the upload limit, or any network error. The catch only calls `onError`, so `ligands` and `parseMeta` still hold A's set and A's counts; the panel still reads "N/N ligands ready · sample: …" and "Run local batch" stays enabled. Clicking it screens A's ligands while the user believes B is loaded, and the resulting CSV is attributed to the new upload.
- Evidence: `catch (e) { onError(e instanceof Error ? e.message : String(e)); }` with no `setLigands({})` / `setParseMeta(null)` / `disabled={busy || Boolean(status?.running) || !caps.permissions.run_jobs || Object.keys(ligands).length === 0}`
- Confidence: confirmed
- Fix idea: Clear `ligands` and `parseMeta` at the start of `onCsv` (and in its catch), so a failed upload cannot leave a runnable set behind.

### 9. Results page keeps the previous station's state after a station switch
- Where: web/src/pages/ResultsPage.tsx:305-310, 177-205; web/src/components/ResultsAnalyticsPanel.tsx:37-45 (mounted at ResultsPage.tsx:1596 without `key`); route web/src/main.tsx:150 (no station key)
- Severity: medium
- Trigger: On station X run Compare / generate an Analysis report, then switch to station Y → the stationId effect resets only `selectedRunId`/`scopedRunId`; `compareRows`, `compareWarnings`, `detailKey`, `plipRows`/`admetRows` and the analytics panel's `benchReport`/`vsMetrics`/`pubFiles` keep X's data under Y's selectors. `loadCore` has no sequence guard (unlike poses/export/interactions), so a slow X `/runs` response arriving after Y's overwrites Y's run list and capabilities.
- Evidence: `useEffect(() => { setSelectedRunId(requestedRunId); setScopedRunId(null); void load(); }, [stationId]);` / `setRuns(list);` (no seq check) / `setCompareRows(data.rows || [])` is the only writer of compareRows (line 597)
- Confidence: confirmed (stale state); plausible (out-of-order `/runs` needs a slow response)
- Fix idea: Remount on station change (`key={stationId}` on ResultsPage/ResultsAnalyticsPanel) and add a seq guard to `loadCore`.

### 10. Inline ligand edits bypass SMILES validation and silently drop stored provenance
- Where: web/src/pages/LigandsPage.tsx:268-279 (`setActive`), 299-310 (`updateLigandSmiles`), 32-40 (`ligandInfo`), 961-972 (the inline SMILES cell); src/docking_pro/api/setup_ligands_routes.py:981-990; src/docking_pro/api/workspace_routes.py:495-496
- Severity: medium
- Trigger: (a) Edit a ligand's SMILES in the table → `putConfig` writes the typed string straight into `master.ligands`, skipping `validateAddLigands`, which is the only path that parses the SMILES, canonicalises it and rejects duplicates — an unparsable or mistyped structure is stored and only fails later, at prep time, inside a run. (b) Tick/untick Active, or edit any SMILES, on a ligand added from PubChem or an upload → the row is rebuilt from `ligandInfo`, which keeps only `smiles`/`active`/`warhead`, so the `source` and `pubchem_cid` the server recorded are dropped and the whole-map PUT persists the stripped entry. `setWarhead` (281-297) spreads the raw object precisely to avoid this, so the other two handlers are inconsistent with it.
- Evidence: client `const prev = ligandInfo(ligands[id] as LigandRow | string); ligands[id] = { ...prev, active };` / `return { smiles: String(info.smiles || ""), active: info.active !== false, warhead: String(info.warhead || "") };` / server `record: dict[str, Any] = {"smiles": canonical, "active": True}` … `record["pubchem_cid"] = entry.pubchem_cid` / `master["ligands"] = body.ligands`
- Confidence: confirmed
- Fix idea: Spread the raw entry (as `setWarhead` does) in both handlers, and route SMILES edits through `validateAddLigands` instead of `putConfig`.

## Verified but below the cap

- Dashboard per-ligand score keeps the first row, not the best, across runs — src/docking_pro/api/results_export_routes.py:750-755 (rendered by ResultsOverviewPanel "Top 20" and the histogram); `drop_duplicates` runs before `sort_values`, medium, confirmed.
- Affinity histogram spreads every score into `Math.min`/`Math.max` — web/src/components/ResultsOverviewPanel.tsx:42-44; a ~120k-ligand scope can blow the argument limit and blank the overview, medium, plausible.
- EULA/privacy gate is skipped on any load error, not just 404 — web/src/components/LegalDocuments.tsx:92-107; a transient `productLegal()` failure lets the user in without accepting the current version, medium, confirmed client-side.
- Beginner "Selected pose" matches the top ligand by substring — web/src/components/StructureViewer.tsx:144-151, 166-169; `CHEMBL123_docked` can be shown as `CHEMBL12`’s pose, medium, plausible (list-order dependent).
- Export page PyMOL button can send a target from the previous scope/station — web/src/pages/ExportPage.tsx:146-164, 439; `poseTargets` is cleared without clearing `poseTarget`, medium, confirmed client-side.

Also noted, not verified far enough to rank: multi-run key collision `lig@@target`/`stem` in the viewer and detail drawer (never proven that a multi-run table keeps two rows for the same ligand/target); the 3Dmol viewer is not disposed on unmount (browsers evict old WebGL contexts, so the effect is warnings and memory, not wrong data).

Dropped during verification: 7 (this Opus 5 pass over SetupPage / LigandsPage / RunPage / BatchPanel: upload "heterogens retained" message vs. persisted flag, redock badge staleness on target switch, `buildPayload` mixing `runForms.workflow` and `workflow` — the fields it mixes are the ones `formsForRun` leaves untouched, `Number("")` coercing cleared numeric inputs to 0, batch status polling failing to start after an instantly-finished batch, the batch CSV download using the live Top-N box, and BatchPanel capabilities from a previous station landing after the reset. The earlier pass's own count was lost with its blocked write-up.)

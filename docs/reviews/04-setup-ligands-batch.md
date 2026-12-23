# Review 04 — Setup, ligands, batch, ELN station routes

Area: `04-setup-ligands-batch` (review only, no fixes).

Files reviewed:
- `src/docking_pro/api/setup_ligands_routes.py`
- `src/docking_pro/api/batch_routes.py`
- `src/docking_pro/api/eln_station_routes.py`
- `src/docking_pro/batch/__init__.py`, `src/docking_pro/batch/queue_runner.py`

Callees checked only where a trace needed them: `paths.py`, `pipeline/cancel.py`, `workflow/cache_manager.py`, `workflow/ensemble_io.py`, `pipeline/orchestrator.py`, `integrations/eln/dispatch.py`, `identity.py`.

Every route in all three route files calls `_station_guard` (per-station access). The ELN routes return no credentials: only booleans, with errors passed through `public_eln_error`.

---

### 1. Station selection goes through the process-wide env var, so concurrent requests on different stations resolve paths into each other's workspace (reopens P3-019)
- Where: src/docking_pro/paths.py:47-55, 59-75; used by every `with active_station_context(station_id):` in these routes (e.g. batch_routes.py:159, which holds it for the whole batch; setup_ligands_routes.py:1381)
- Severity: critical
- Trigger: The routes are sync `def` and run on threadpool threads.
  - Station A's batch worker sits inside `active_station_context("A")` for hours.
  - Any request for station B sets `os.environ["DOCKING_PRO_STATION"]="B"`.
  - `get_active_station()` checks the env var before the ContextVar, so from then on A's `rel()` calls resolve into B's workspace. That covers the checkpoint, `batch_results.csv`, the run lock, ligand prep dirs, and the targets of start-fresh and cache-clear.
  - The result is cross-station corruption and deletion, and per-station run locks stop working.
  - An overlapping exit restores a stale `prev_env`, which can leave the wrong station set for later requests.
- Evidence:
  ```
  49  env_station = os.environ.get("DOCKING_PRO_STATION")
  50  if env_station:
  51      return env_station
  52  station = _active_station_var.get()
  67  os.environ["DOCKING_PRO_STATION"] = station_id
  ```
- Confidence: confirmed from code (env-first lookup plus a global write per request); the concurrent timing was not run. P3-019 is tagged FIXED because the ContextVar was added, but the env var still takes priority over it.
- Fix idea: read the ContextVar first (or only) in `get_active_station`, stop writing `os.environ` in `active_station_context`, and pass the station explicitly to subprocesses.

### 2. Ligand cache preview/clear passes `ligand_ids` unvalidated into paths and globs: traversal deletes files outside the station, and `*` deletes every docked pose
- Where: src/docking_pro/api/setup_ligands_routes.py:1388-1401 (also the GET `.../ligands/{ligand_id}/cache` preview, ~1365-1369) → src/docking_pro/workflow/cache_manager.py:91-103, 140-151
- Severity: high
- Trigger:
  - `POST /stations/X/ligands/cache/clear {"ligand_ids":["../../OTHER/pdbqt_ligands/lig1"],"clear_input":true}` unlinks `.pdbqt`/`.sdf`/`.meta` files in another station's workspace, or anywhere the process can write.
  - `{"ligand_ids":["*"],"clear_docked":true}` becomes the glob `docked_poses/*/*_*_docked.pdbqt` and deletes every docked pose in the station.
  - Requires only access to station X.
- Evidence:
  ```
  setup_ligands_routes 1388  targets = [str(x).strip() for x in (body.ligand_ids or []) if str(x).strip()]
  cache_manager 92   ("Input PDBQT", rel("pdbqt_ligands", f"{ligand_name}.pdbqt")),
  cache_manager 102  for pose_path in sorted(glob.glob(str(rel("results", "docked_poses", "*", f"{ligand_name}_*_docked.pdbqt")))):
  cache_manager 151  Path(path).unlink()
  ```
- Confidence: confirmed (body variant; the route-param preview variant depends on URL decoding)
- Fix idea: in both routes, require each id to be an existing library key (or pass it through `_sanitize_ligand_name` and reject `*?[`), and `glob.escape` the name in cache_manager.

### 3. Ligand names/ids are stored and docked without path sanitization (validate-add, CSV import, enantiomer/stereo, batch start, batch CSV); the orchestrator then unlinks and writes files at those paths
- Where: setup_ligands_routes.py:924→988 (validate-add), 1232-1236 (CSV import), ~1151/1183/1269-1285 (enantiomer/stereo base_name); batch_routes.py:392; batch/queue_runner.py:135 → pipeline/orchestrator.py:866-875
- Severity: high
- Trigger: `POST .../ligands/validate-add {"entries":[{"name":"../../../../x","smiles":"CCO"}]}` is accepted and saved. The same name can come from a CSV `ligand_id`, or from `POST .../batch/start {"ligands":{"../../OTHER/pdbqt_ligands/x":"CCO"}}`. On the next run the orchestrator builds `ligand_sdf_dir / f"{name}.sdf"` and `ligand_pdbqt_dir / f"{name}.pdbqt"`, unlinks them on a cache-identity miss, and then writes prep output there. That deletes or overwrites `.sdf`/`.pdbqt`/`.meta`/`.prep_tool` files outside the workspace. `_sanitize_ligand_name` exists but only the tautomer-apply route (line 1340) calls it.
- Evidence:
  ```
  setup_ligands_routes 924  name = entry.name.strip()
  setup_ligands_routes 1236 existing[lig_id] = {"smiles": smiles, "active": True}
  orchestrator 866  cache_meta = ligand_cache_dir / f"{name}.meta"
  orchestrator 869  for path in (ligand_sdf_dir / f"{name}.sdf", ligand_pdbqt_dir / f"{name}.pdbqt"):
  orchestrator 871          path.unlink()
  ```
- Confidence: confirmed. **Settled 2026-12-23.** `ligand_prep.py:182` is `output_path = target_dir / f"{mol_name}.sdf"` with no sanitisation of `mol_name`, and a run proves it rather than only reading it: `generate_3d_conformers(mol, "../escaped", output_dir=…)` writes `escaped.sdf` in the *parent* of the output directory. So prep does keep the raw name, and the containment check has to happen before prep, not inside it. Repro: `tests/test_path_containment.py::test_ligand_prep_writes_at_the_raw_name` (contained entirely within `tmp_path` — the escape is from a nested output directory to its parent). The sibling question, whether such a name still reaches that sink after pre-dock filtering and expansion, is traced under 06#6.
- Fix idea: apply `_sanitize_ligand_name` to every persisted or queued ligand id (validate-add, CSV rows, enantiomer/stereo names, batch start, `parse_ligand_csv`), and add a containment check in the orchestrator.

### 4. Batch cancel is process-wide: cancelling one station's batch kills another station's batch, and a new batch clears a pending cancel
- Where: src/docking_pro/pipeline/cancel.py:36-39, 136-147; batch_routes.py:503; batch/queue_runner.py:182-184
- Severity: high
- Trigger: Per-station run locks allow batches on stations A and B at the same time.
  - A user who only has access to A calls `POST /stations/A/batch/cancel`. That sets the single `_batch_cancel_event` and terminates `_batch_proc`, the subprocess registered most recently, which may be B's. B's batch is cancelled, which bypasses the station check for a destructive action.
  - When B starts, `clear_cancel()` inside `batch_cancel_scope` clears A's pending cancel, so A's cancel is ignored.
- Evidence:
  ```
  cancel.py 36   _batch_cancel_event = threading.Event()
  cancel.py 39   _batch_proc: Popen | None = None
  cancel.py 142  _batch_cancel_event.set()
  batch_routes 503  request_batch_cancel()
  ```
- Confidence: confirmed
- Fix idea: key the batch cancel event and the tracked Popen by station_id.

### 5. Ensemble ZIP upload deletes the existing ensemble before validating the new ZIP; a corrupt ZIP returns 500
- Where: src/docking_pro/workflow/ensemble_io.py:45-62; setup_ligands_routes.py:676-688
- Severity: high
- Trigger: A target already has a working ensemble, and someone uploads a non-ZIP file, a ZIP with fewer than 2 PDBs, or more frames than the tier allows.
  - `shutil.rmtree(dest)` runs first, so every existing frame is lost while the config still lists them, and later docking fails.
  - `zipfile.BadZipFile` is not a `ValueError`, so the route returns an unhandled 500.
  - The tier-limit check runs after extraction, so the new frames stay on disk and the config is not updated.
- Evidence:
  ```
  ensemble_io 46  if dest.exists():
  ensemble_io 47      shutil.rmtree(dest)
  ensemble_io 51  with zipfile.ZipFile(io.BytesIO(upload_bytes)) as archive:
  route 681       except ValueError as exc:
  route 684       if len(members) > int(limits.max_ensemble_frames):
  ```
- Confidence: confirmed
- Fix idea: extract into a temp dir, validate the count, the tier limit and each PDB, swap it into place atomically, and map `BadZipFile` to 400.

### 6. Resuming a batch keeps the old failed rows: the output has duplicate rows, the outcome is reported "failed", and the checkpoint is never cleared
- Where: src/docking_pro/batch/queue_runner.py:260-261, 464-465; batch_routes.py:180-189
- Severity: high
- Trigger: A chunk fails, so failed rows are saved in `checkpoint.results`. The user resumes, and the retried ligands succeed.
  - `all_rows` already holds the old failed rows, so `batch_results.csv` has both a failed row and a success row per retried ligand.
  - `all(...)` sees the stale failure, so the checkpoint is never cleared and "Resume" keeps showing.
  - The route finds `status == "failed"` and reports outcome "failed" with the stale error.
- Evidence:
  ```
  queue_runner 260  if checkpoint.get("results"):
  queue_runner 261      all_rows.extend(checkpoint["results"])
  queue_runner 464  if all_rows and all(row.get("status") in ("success", "partial") for row in all_rows):
  batch_routes 183  if isinstance(row, dict) and str(row.get("status") or "") == "failed"
  ```
- Confidence: confirmed (by reading the code)
- Fix idea: when seeding from the checkpoint, keep only success/partial rows, or drop the earlier rows for any ligand_id that is retried.

### 7. Two quick `batch/start` calls on one station both launch; the first batch is no longer tracked and can't be cancelled
- Where: src/docking_pro/api/batch_routes.py:353-355, 480-482
- Severity: medium
- Trigger: A double-click or two tabs send overlapping POSTs (the sync handlers run on parallel threads). Both pass the `existing.running` check, because the check and the insert are not under one `_workers_lock` section.
  - Both workers clear `batch_results.csv` and rewrite the checkpoint.
  - The second worker replaces the first in `_batch_workers`, hits the run lock, and saves a "paused" checkpoint with only its own ligands.
  - Status then shows "locked", and cancel no longer reaches the first batch, which is still running.
- Evidence:
  ```
  353  existing = _get_worker(station_id)
  354  if existing and existing.running:
  480  with _workers_lock:
  481      _batch_workers[station_id] = worker
  ```
- Confidence: confirmed race in code; the timing was not reproduced.
- Fix idea: check and insert (as "starting") inside one `_workers_lock` critical section.

### 8. Redocking validation clears the process-global docking cancel state, so a running job's cancel is lost
- Where: src/docking_pro/api/setup_ligands_routes.py:752-758 → pipeline/cancel.py (non-batch branch of `clear_cancel`: `_cancel_event.clear()`, `_active_proc = None`)
- Severity: medium
- Trigger: A docking job is running on any station, and any user calls `POST .../validate/redocking`. A cancel that was already requested is erased, and `_active_proc` is set to None. A later `request_cancel()` then cannot terminate the running Vina/GNINA subprocess.
- Evidence:
  ```
  752  from docking_pro.pipeline.cancel import clear_cancel
  758  clear_cancel()
  ```
- Confidence: confirmed for the state reset; the lost cancel requires the two to overlap.
- Fix idea: run redocking in its own cancel scope, or don't touch the global docking cancel state from this route.

### 9. PATCH grid accepts any `ensemble_members` path, including absolute paths into other stations
- Where: src/docking_pro/api/setup_ligands_routes.py:562-563 → workflow/ensemble_io.py:87-89
- Severity: medium
- Trigger: `PATCH .../receptors/T/grid {"ensemble_enabled":true,"ensemble_members":["<abs path>/workspaces/OTHER/proteins/custom/x.pdb", ...]}` is stored as-is. `resolve_ensemble_member_path` returns any existing file, so a docking run reads another station's receptor (a cross-station read) and writes the derived output into the caller's station.
- Evidence:
  ```
  563  entry["ensemble_members"] = list(body.ensemble_members)
  ensemble_io 87  path = Path(member)
  ensemble_io 88  if path.is_file():
  ensemble_io 89      return path.resolve()
  ```
- Confidence: confirmed as far as storage; **the consuming run was traced 2026-12-23 and does not reach an output file.** The PATCH grid route validates members now, so the live route for a planted path is a hand-edited `config_master.yaml` — and that half stands: nothing on the write side confines it (`save_master_config`'s `_check_library_names` checks ligand and receptor *names* only), and `build_active_config` copies the receptor entry verbatim, so a later unrelated edit syncs the planted path into the `config.yaml` a run reads. The read side then refuses it before opening anything: every consumer that turns members into paths goes through `list_configured_ensemble_members` (`orchestrator.py:1045`, `dry_run.py:449`, `complexity_estimate.py:56`); the three other readers take only `len(members)`. Repro: `tests/test_path_containment.py::test_hand_edited_ensemble_member_is_stored_and_synced_but_refused_at_run_time`.
- Fix idea: accept only members that resolve inside `rel("proteins","ensemble",<target>)`, both in the route and in `resolve_ensemble_member_path`.

### 10. The ELN push audit event records the server identity instead of the API caller, and stores the raw vendor error
- Where: src/docking_pro/api/eln_station_routes.py:321 → src/docking_pro/integrations/eln/dispatch.py:198-207; identity.py:45-51
- Severity: medium
- Trigger: An API caller with EXPORT_DATA pushes a run to Benchling on Enterprise (audit trail enabled).
  - The `eln_push` audit event's user comes from `resolve_run_user()`, which reads the server env (SSO env user or `DOCKING_PRO_USER`/"local"), not the authenticated caller. The compliance record therefore names the wrong person.
  - The event also stores the raw `result.error` (the vendor response text) rather than `public_eln_error(...)`.
- Evidence:
  ```
  eln_station_routes 321  _maybe_audit_eln_push("benchling", safe, station_id, result)
  dispatch 200            resolve_run_user(),
  dispatch 207            "error": result.error,
  ```
- Confidence: confirmed for the wrong attribution; not proven that vendor error bodies contain secrets.
- Fix idea: pass `caller.email` and `public_eln_error(result.error)` into `_maybe_audit_eln_push`.

---

Dropped during verification: 2. One was ensemble ZIP decompression with no uncompressed-size cap; there is a compressed-size cap and a 20-member limit, so I kept it out of the top 10 as a lower-priority DoS. The other was SDF upload replacing same-named or same-SMILES library entries; that looks like intended dedup behaviour, not a bug.

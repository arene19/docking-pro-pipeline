# Review 05: Workspace and database

Area: `05-workspace-db`. This is a review only; no source files were changed.

Files reviewed (read in full):
- `src/docking_pro/api/workspace_routes.py`
- `src/docking_pro/workspace/__init__.py`, `manager.py`, `transfer.py`, `demo_loader.py`
- `src/docking_pro/db/workspace_db.py`

Read only to trace calls: `paths.py` (station context, `rel`), `pipeline/config_utils.py` (`load/save_master_config`), `shared/onboarding.py`, `web/src/pages/FirstRunPage.tsx` (demo button), `tests/test_paths_station_isolation.py` (whether P3-019 is covered).

Already-known items I checked and did not re-report: P11-001, P11-002, P11-003, P11-008 and P11-012 (SQL is parameterized; the only f-strings build `WHERE` clauses from fixed column names). All still hold in the current code. Finding 2 reopens P3-019.

---

### 1. Station transfer: receptor and ligand names, and stored file paths, are used unchecked. A caller can write `.pdb` files into stations they have no access to, and copy any readable file into a station they can open
- Where: `src/docking_pro/workspace/transfer.py:148-166` (receptor), `:187-210` (ligand); entry names come from `src/docking_pro/api/workspace_routes.py:493-496` (`PUT /stations/{id}/config` stores `receptors` / `ligands` dicts as sent)
- Severity: high
- Trigger: A user is granted stations A and B but not C. They upload any PDB into A. Then they `PUT /stations/A/config` with a receptor named `../../../C/proteins/custom/Target` whose `custom_pdb_path` is the absolute path of their upload. Finally they `POST /stations/B/transfer` with `{"source_station_id":"A","proteins":["../../../C/proteins/custom/Target"],"overwrite":true}`. The destination resolves to `workspaces/B/proteins/custom/../../../C/proteins/custom/Target.pdb`, which is `workspaces/C/proteins/custom/Target.pdb`, so station C's receptor is silently replaced and its next docking run uses the attacker's structure. The ligand branch does the same with `ligands/{name}{ext}`. There is a read side as well. `custom_pdb_path` and the ligand `path`/`sdf_path`/… keys accept any absolute path (`candidate.is_file()` / `Path(raw).is_file()`). That copies files from another station, or any file the server can read, into B. The route only checks access to A and B (`workspace_routes.py:425-426`).
- Evidence:
  ```python
  candidate = Path(str(custom_cfg))
  if candidate.is_file():
      custom_src = candidate                      # any absolute path
  ...
  dest_custom = dest_root / "proteins" / "custom" / f"{name}.pdb"   # name unvalidated
  ...
  def _resolve_src(raw): path = Path(raw); if path.is_file(): return path
  ```
- Confidence: confirmed for the write outside the destination station (traced from PUT config → transfer → `shutil.copy2`). **The read side is now traced too (2026-12-23), and the answer is neither backup nor export:**
  - `GET /stations/{station_id}/poses/{target}/{stem}/pdb` with `include_receptor` returns the receptor file's **whole text** as `receptor_pdb` and its absolute server path as `receptor_path` (`results_export_routes.py:1388`, returned at :1413-1414). It reaches the file via `_receptor_for_target` → `resolve_protonated_receptor`, whose documented tie-break **step 2** is the configured `custom_pdb_path` — exactly the key transfer writes.
  - `GET /stations/{station_id}/exports/pymol.pml` is the second such route: it passes the same text to `viz.pose_interactions.pymol_script`, which embeds it in a `cmd.read_pdbstr(...)` line (`pose_interactions.py:1081`; "Receptor and poses are embedded", per its docstring).
  - `…/interactions` (`:1475`) is the third caller and does *not* return the text — it computes contacts from it — but it does return `receptor_path` (`:1519`), so the server path leaks there as well.
  - **What stops it is two independent read-side guards, measured both ways in one `tmp_path`.** With a canary PDB at `proteins/custom/T1.pdb` named by the master config, the `/pdb` route returned 200 with the canary in `receptor_pdb` and the absolute path in `receptor_path`. With `custom_pdb_path` repointed outside the station and the in-station fallback removed, the same route returned 200 with both fields `null` and logged "custom_pdb_path is outside the active station; ignored". Transfer's `_source_inside` refuses to copy an out-of-station source at all; `resolve_custom_receptor_pdb` → `_custom_path_allowed` refuses an out-of-station `custom_pdb_path` whenever a station is active, which every API route is (`active_station_context`).
  - Repros: `tests/test_path_containment.py::test_pose_pdb_route_hands_an_in_station_custom_receptor_back_to_the_caller` and `::test_pose_pdb_route_refuses_a_custom_receptor_outside_the_station`.
- Fix idea: In `transfer_station_assets`, reject receptor and ligand names that fail a safe-name regex. Resolve every source path and require it to sit under `src_root`, and every destination path to sit under `dest_root`. Also validate names in `PUT /config`.

### 2. P3-019 regression: `active_station_context` writes the process-wide `DOCKING_PRO_STATION`, and `get_active_station` reads that before the per-thread ContextVar. Concurrent API requests can resolve each other's station paths
- Where: `src/docking_pro/paths.py:47-55` (env checked first), `:65-75` (context sets and restores the env); reached from every `with active_station_context(...)` + `rel(...)` block in `workspace_routes.py` (for example `:535-537`, `:594-596`, `:720-722`, `:762-789`, `:940-942`, `:970-972`)
- Severity: high
- Trigger: FastAPI runs these sync routes in a thread pool. Request A (station A) enters its context, which sets env=A. Request B (station B) enters, which sets env=B. Every `rel()` call in A now resolves to `workspaces/B/...`. A's screening rows, run list, summary file, live log, and the demo results copy then read or write station B. That is a cross-station leak and can corrupt B. The exit order can also leave the env set after both requests finish: B saved `prev_env=A`, so when B exits it writes A back. From then on, every `rel()` that runs outside a context (for example `/ui/diagnostics`, `workspace_routes.py:1015,1032`) resolves to station A.
- Evidence:
  ```python
  def get_active_station():
      env_station = os.environ.get("DOCKING_PRO_STATION")
      if env_station:
          return env_station            # process-global wins over ContextVar
  ...
  os.environ["DOCKING_PRO_STATION"] = station_id   # in active_station_context
  ```
  The P3-019 regression test `tests/test_paths_station_isolation.py:25-29` is now `@pytest.mark.xfail(...)` and its reason string names this exact cause.
- Confidence: confirmed (code path, and the project's own regression test is marked as expected to fail)
- Fix idea: In `get_active_station`, read the ContextVar first and use the env var only as a fallback for a process with no context. Stop writing `os.environ` in `active_station_context`; pass the env explicitly to subprocesses that need it. Then remove the xfail.

### 3. `POST /stations/{id}/onboarding/resolve` with `mode=demo` overwrites a populated station's whole library and its summary report, with no check that onboarding is still pending
- Where: `src/docking_pro/api/workspace_routes.py:937-945`; `src/docking_pro/workspace/demo_loader.py:33-49`; UI trigger `web/src/pages/FirstRunPage.tsx:1190-1209` (the "Use the example" button shows even when `status.has_targets` is true)
- Severity: high
- Trigger: A user replays the guide (first-run `reset`, or just opens `/first-run`) on a station that already has their receptors, ligands and results, then clicks "Use the example". `load_demo_project` builds `config_master.yaml` and `config.yaml` from `config/default.yaml` and saves them wholesale. Every user receptor, ligand, binding box and docking parameter is lost. The sample pack is then copied over `results/` with `copy2`, which replaces the real `results/docking_summary_report.txt`, `admet_profile.csv` and `interaction_profile.csv`. No backup is made and the route asks for no confirmation.
- Evidence:
  ```python
  if mode == "demo":
      ...
      load_demo_project(station_id, include_sample_results=True)   # no wizard-pending check
  # demo_loader.py
  config = yaml.safe_load(handle) or {}
  save_master_config(config, safe_id)                              # full replace
  shutil.copy2(source_file, target)                                # over results/
  ```
- Confidence: confirmed
- Fix idea: Refuse `mode=demo` (409) unless `onboarding_wizard_pending` is set or the station has no receptors and no ligands. Alternatively, merge the demo entries into the existing library and skip results files that already exist.

### 4. `GET /stations/{id}/exports/screening.csv` silently keeps only the first 2,000 rows
- Where: `src/docking_pro/api/workspace_routes.py:550` (page cap), `:564` (export reuses the paged handler)
- Severity: medium
- Trigger: A station's screening results total more than 2,000 rows across targets (for example 1,000 ligands × 3 targets). The export asks for `limit=10000`, but `station_screening` clamps the page to `min(limit, 2000)`. The CSV ends after 2,000 rows. Rows come in target-directory order, so whole later targets can be missing. The response does not mark the file as truncated (only the empty case sets `X-Arene-Export-Empty`). Also plausible: `csv.DictWriter` takes its fieldnames from `rows[0]` and uses the default `extrasaction="raise"`. If two targets' CSVs have different columns, the export fails with a 500.
- Evidence:
  ```python
  page = rows[max(0, offset) : max(0, offset) + max(1, min(limit, 2000))]
  ...
  payload = station_screening(station_id, x_api_key=x_api_key, limit=10000, offset=0)
  writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
  ```
- Confidence: confirmed (truncation). The DictWriter crash is plausible: I did not prove that two targets can produce different column sets.
- Fix idea: Have the export read every row directly rather than through the paged handler. Build fieldnames from the union of all rows' keys, or pass `extrasaction="ignore"`.

### 5. The guard against demoting the last Admin (N-006) is not atomic: two concurrent demotions can leave zero Admins
- Where: `src/docking_pro/db/workspace_db.py:386-409`
- Severity: medium
- Trigger: There are exactly two Admins, and two `set_user_role(<admin>, "manager")` calls for different Admins run at the same time (two Admins demoting each other, or a double-submitted bulk edit). With Python `sqlite3`'s default deferred mode, the `SELECT COUNT(*)` runs before any write transaction, so both calls see 2. Both `UPDATE`s then commit one after the other (`busy_timeout` serializes them), and the count is never checked again. No Admin is left, and the admin panel is locked out. That is the outcome N-006 was meant to prevent.
- Evidence:
  ```python
  admin_count = conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = ?", ("admin",)).fetchone()
  if int(admin_count["c"] if admin_count else 0) <= 1: raise ValueError(...)
  ...
  cursor = conn.execute("UPDATE users SET role = ?, updated_at = ? WHERE email = ?", ...)
  ```
- Confidence: plausible. The interleaving follows from the code and SQLite's locking. I did not confirm whether the admin route serializes role changes above this layer.
- Fix idea: Run `BEGIN IMMEDIATE` before the count (as `consume_desktop_auth_code` already does), or make it one conditional `UPDATE ... WHERE email=? AND (role!='admin' OR (SELECT COUNT(*) FROM users WHERE role='admin')>1)` and check `rowcount`.

---

Dropped during verification: 3

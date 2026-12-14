# Review 03: results and export

- Area: `03-results-export`
- Date: 2026-12-13
- Files reviewed:
  - `src/docking_pro/api/results_export_routes.py`
  - `src/docking_pro/export/__init__.py`, `export_paths.py`, `ligand_provenance.py`, `limitations.py`, `medchem_pack.py`, `methods_export.py`, `pdf_export.py`, `report_export.py`, `timezone_utils.py`
- Read only for call tracing: `src/docking_pro/paths.py`, `workflow/run_manager.py`, `pipeline/gnina_engine.py`, `pipeline/docking_engine.py`, `web/src/components/LigandDetailDrawer.tsx`
- Backlog checked (Grep): P3-019 (reopened below), P4-005, P4-006, P7-001, P7-004 and P7-005 (no regressions found)

---

### 1. Concurrent requests can resolve another station's paths: `os.environ` wins over the per-request ContextVar (reopens P3-019)
- Where: src/docking_pro/paths.py:47-55 (`get_active_station`) and :66-75 (`active_station_context`). Every export handler uses it, e.g. results_export_routes.py:1929, :2036, :2151. The async benchmark route holds the context across `await` (around :970-995).
- Severity: critical
- Trigger: user A (allowed only on station X) downloads `/stations/X/exports/report.xlsx`. While that sync handler runs in the threadpool, user B calls any route on station Y. `active_station_context("Y")` sets `os.environ["DOCKING_PRO_STATION"]="Y"`, and that value is process-global. `get_active_station()` checks the env var before the ContextVar, so A's `rel(...)` calls now resolve under station Y. A receives Y's results, which bypasses `_station_guard`/`assert_station_access`, and `save_export_copy` writes the file into Y's tree. When either context exits, it restores its own `prev_env`, so the env var can also be left pointing at the wrong station.
- Evidence:
  - paths.py:49 `env_station = os.environ.get("DOCKING_PRO_STATION")`
  - paths.py:50-51 `if env_station:` / `return env_station`
  - paths.py:67 `os.environ["DOCKING_PRO_STATION"] = station_id`
  - The ContextVar fix for P3-019 is bypassed, because the ContextVar is read only when the env var is empty.
- Confidence: confirmed from the code. Only the timing (two overlapping requests) is not demonstrated, and that is normal for a multi-user server. `tests/test_paths_station_isolation.py:30` looks as if it should fail against this code (both threads set the env var before the barrier). I did not run it, because the test creates stations on disk.
- Fix idea: make `get_active_station()` prefer the ContextVar, and stop writing `os.environ` inside `active_station_context` (keep the env var only as a process-start default).
- Note: `paths.py` is listed under area 02. It is reported here because every route in this area depends on it.

### 2. Both med-chem pack endpoints always return HTTP 500 (positional argument passed to wrappers that accept keywords only)
- Where: src/docking_pro/export/medchem_pack.py:524-529; called at src/docking_pro/api/results_export_routes.py:2043-2044 and :2094-2095
- Severity: high
- Trigger: any GET of `/stations/{id}/exports/medchem-pack.pdf` or `.zip` raises `TypeError: ... takes 0 positional arguments but 1 was given`. The route's generic `except Exception` turns it into a 500, so the feature cannot be used at all.
- Evidence:
  - medchem_pack.py:524 `def export_medchem_pack_pdf_bytes(**kwargs: Any) -> bytes:`
  - medchem_pack.py:528 `def export_medchem_pack_zip_bytes(**kwargs: Any) -> bytes:`
  - routes:2043-2044 `payload = export_medchem_pack_pdf_bytes(` / `project,`
  - routes:2094-2095 `payload = export_medchem_pack_zip_bytes(` / `project,`
- Confidence: confirmed. No test calls these wrappers or routes.
- Fix idea: declare `def export_medchem_pack_pdf_bytes(project_name=None, **kwargs)` and forward `project_name` (do the same for zip), or pass `project_name=project` in the routes.

### 3. Unsanitized `run_id` / `selected_run_id` lets a caller read another station's run manifest and config snapshot (path traversal)
- Where: results_export_routes.py:2115-2129 (`_methods_run_id` returns `run_id` unchanged), :1865 (`_export_kwargs` passes `selected_run_id` through as-is), :764-766 (overview `selected_run_id`). The values are used at methods_export.py:20-23, report_export.py:105 and :338, pdf_export.py:515, and medchem_pack.py:62-68/288-298. `rel()` is a plain `joinpath` (paths.py:117-122).
- Severity: high
- Trigger: a user allowed only on station A sends `GET /stations/A/exports/methods.txt?run_id=../../B/runs/<rid>`, or `report.xlsx|report.pdf?view_scope=selected&selected_run_id=../../B/runs/<rid>`. The resolved path is `workspaces/A/runs/../../B/runs/<rid>/manifest.json`. The response then includes station B's docking parameters, receptors, seed, ligand count, environment, run warnings and errors (methods paragraph, Excel "Run Caveats" sheet, PDF run notes). The overview route leaks B's scoring engine, PLIP flag and ranking-gate reasons the same way. An absolute path replaces the base path entirely.
- Evidence:
  - routes:2118 `return run_id`
  - routes:1865 `kwargs: dict[str, Any] = {"view_scope": scope, "selected_run_id": selected_run_id}`
  - routes:766 `manifest_path = rel("runs", str(run_id), "manifest.json")`
  - methods_export.py:23 `run_dir = rel("runs", rid)`
  - Other handlers in the same file already call `_safe_run_id()` (routes:48-52, e.g. :452). These three do not.
- Confidence: confirmed (`rel` does no containment check; `sanitize_run_id` is not called on these paths).
- Fix idea: run `_safe_run_id()` on `run_id` in `_methods_run_id`, on `selected_run_id` in `_export_kwargs` and in `results_overview`.

### 4. Spreadsheet formula-injection protection is skipped for every text column under pandas 3
- Where: src/docking_pro/export/report_export.py:254-260 (used by the CSV and Excel builders at :708 and :739)
- Severity: high
- Trigger: `requirements.txt:8` pins `pandas==3.0.2`. In pandas 3, string columns use the `str`/`StringDtype` dtype by default, so `dtype == object` is False for Ligand_ID, SMILES, Target, the PLIP residue columns and others. A ligand named `=HYPERLINK("http://evil","x")` or `+cmd|'/c calc'!A1` is written to `report.csv`/`report.xlsx` unescaped and runs when a colleague opens the file in Excel.
- Evidence:
  - :258 `for column in working.columns:`
  - :259 `if working[column].dtype == object:`
  - :260 `working[column] = working[column].map(neutralize_spreadsheet_formulas)`
- Confidence: confirmed. The subagent checked on the installed pandas 3.0.3 that `pd.Series(['=x']).dtype == object` is False. The tests cover only the single-value helper (`tests/test_arene_audit_fixes.py:331-334`), not the dataframe path.
- Fix idea: apply the helper to every non-numeric column (`if not pd.api.types.is_numeric_dtype(working[column])`).

### 5. The ligand drawer's pose PDBQT download can return a different ligand's pose (prefix glob)
- Where: src/docking_pro/api/results_export_routes.py:1392-1402
- Severity: high
- Trigger: the drawer sends the ligand id as `stem` (`LigandDetailDrawer.tsx:85 const stem = selected.lig;`). Pose files are named `{ligand}_{target}_docked.pdbqt` (docking_engine.py:1197, gnina_engine.py:567), so neither exact candidate exists and the code always reaches the glob. For `stem=lig1`, `lig1*_docked.pdbqt` matches both `lig1_T_docked.pdbqt` and `lig10_T_docked.pdbqt`. Because '0' sorts before '_', `matches[0]` is lig10, and the user silently downloads the wrong ligand's pose. The route also ignores the selected run and only reads `results/docked_poses` (the latest run).
- Evidence:
  - 1392 `pose_path = rel("results", "docked_poses", safe_target, f"{safe_stem}.pdbqt")`
  - 1399 `matches = sorted(folder.glob(f"{safe_stem}*_docked.pdbqt")) if folder.is_dir() else []`
  - 1402 `pose_path = matches[0] if matches else pose_path`
- Confidence: confirmed
- Fix idea: try `f"{stem}_{target}_docked.pdbqt"` first and drop the prefix glob, or require an exact match. Accept `run_id` as well.

### 6. Run comparison inverts GNINA results: it takes the min of CNN affinity (higher is better) and labels it kcal/mol
- Where: src/docking_pro/api/results_export_routes.py:462-466 and :1825-1845; the source values come from workflow/run_manager.py:232-234
- Severity: high
- Trigger: compare two runs docked with GNINA. The manifest's `ligand_scores` stores `best_cnn_affinity` when present (`_manifest_ligand_score`: "Prefer GNINA CNN affinity"), and that value is higher-is-better (gnina_engine.py:636 sorts `ascending=False`). `_scores_from_run` takes `min()` across targets, which picks the worst target. The rows are labelled `*_kcal_mol` and sorted by ascending delta, so regressions are listed as the top improvements. When Vina and GNINA runs are compared, pK is subtracted from kcal/mol, and the only warning is that the result is "directional only", even though the direction is also wrong.
- Evidence:
  - 466 `scores[str(ligand_id)] = float(min(values))`
  - 1829 `delta = round(vb - va, 3)`
  - 1833 `"Baseline_kcal_mol": va,`
  - gnina_engine.py:636 `df_new = df_new.sort_values("best_cnn_affinity", ascending=False)`
- Confidence: confirmed for GNINA runs
- Fix idea: carry the score kind from the engine signature, use max() and flip the sign/sort for CNN affinity, and refuse deltas between engines.

### 7. The main PDF report crashes when the project name has a character outside Latin-1
- Where: src/docking_pro/export/pdf_export.py:464 (project from routes:2004)
- Severity: medium
- Trigger: `project_name` such as "PI3Kα screen" or "β-lactamase". It is written with the core Helvetica font without `_pdf_safe()`, unlike every other user string in the file (and unlike medchem_pack.py:314). fpdf2 raises an encoding error, so `report.pdf` returns 500.
- Evidence:
  - :453 `project = project_name or "Arene Docking Run"`
  - :464 `pdf.cell(0, 8, f"Project: {project}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)`
  - :45-49 `_pdf_safe` exists for exactly this case
- Confidence: plausible. Unproven step: fpdf is not installed in the system Python, so the exception was not reproduced. fpdf2 ≥2.8 raises `FPDFUnicodeEncodingException` for core fonts.
- Fix idea: `pdf.cell(0, 8, _pdf_safe(f"Project: {project}"), ...)`.

### 8. Results overview affinity series keeps an arbitrary row per ligand and sorts GNINA scores worst-first
- Where: src/docking_pro/api/results_export_routes.py:738-755
- Severity: medium
- Trigger: with the comparable or all scope, a ligand with several rows (runs) in a target's screening CSV keeps whichever row comes first, because `drop_duplicates` runs before `sort_values`. That row is not the best score. For GNINA (`score_col="best_cnn_affinity"`), the ascending sort puts the worst ligands at the top of the preview.
- Evidence:
  - 742 `if engine == "gnina" and "best_cnn_affinity" in df.columns ...: score_col = "best_cnn_affinity"`
  - 753 `.drop_duplicates(subset="ligand_name")`
  - 754 `.sort_values(score_col)`
- Confidence: confirmed
- Fix idea: sort first (descending for CNN affinity), then drop duplicates.

### 9. Pose SDF export has no size cap and builds the whole file in memory
- Where: src/docking_pro/api/results_export_routes.py:1634-1666
- Severity: medium
- Trigger: `GET /exports/poses.sdf?view_scope=all&poses_per_ligand=50`. `top_n` defaults to 0, which means all ligands. Every pose becomes an RDKit molecule, the output is joined into one string, encoded, written to disk by `save_export_copy`, and returned. With thousands of ligands this uses gigabytes of memory in the server process. The PyMOL route caps `top_n` at 200 (:1709); SDF has no cap.
- Evidence:
  - 1634 `top_n: int = 0,`
  - 1654 `top_n=max(0, top_n),`
  - 1666 `payload = "".join(pose_tools.pose_sdf_block(pose, label, props) for pose, props, label in records)`
- Confidence: confirmed
- Fix idea: cap `top_n × poses_per_ligand` (for example ≤5000) or stream the response.

### 10. Every export download writes a permanent copy into the station's `results/exports`, and nothing deletes these copies
- Where: src/docking_pro/api/results_export_routes.py:1909; src/docking_pro/export/export_paths.py:43-48
- Severity: medium
- Trigger: each CSV/XLSX/PDF/SDF/PML/ZIP download adds a timestamped file, and nothing prunes them. Repeated downloads of large exports (see #9) fill the disk in a long-running server. Two identical exports in the same second overwrite each other.
- Evidence:
  - routes:1909 `saved = save_export_copy(payload, filename)`
  - export_paths.py:48 `path.write_bytes(payload)`
- Confidence: confirmed (export_paths.py has no retention logic)
- Fix idea: keep the last N copies per kind, or make the saved copy opt-in.

---

Also seen but cut by the 10-finding limit (medium or lower; re-check before fixing):
- Methods `view_scope=all` and the med-chem pack (`all`/`comparable`) label the export with the latest run's id and settings (methods_export.py:20, :253; medchem_pack.py:62-68). Confirmed for methods.
- The med-chem pack embeds every `figures/publication/*.png` and every campaign heatmap, regardless of the selected run (medchem_pack.py:207-233). pdf_export restricts these to `all` (H-09).
- ADMET dedupe by `Name` (keep="last") before the per-run match can attach a newer run's descriptors to an older run's export (report_export.py:495-498, :567-573). Plausible: not shown that the ADMET CSV keeps several runs per name.
- The receptor fallback picks an arbitrary `proteins/raw/*.pdb`, possibly another target's, for pocket residues, contacts and PyMOL (routes:349-351). Plausible.
- An SDF/PyMOL export for an older run falls back to the station-wide latest pose file but labels it with the old run's id and scores (routes:247-251). Plausible.

Dropped during verification: 1 (3D viewer 400 on PDBQT without MODEL records: no engine path that writes such files was found)

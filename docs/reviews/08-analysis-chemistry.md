# Review 08: Analysis, chemistry, benchmark

Area: analysis, chemistry, benchmark (see `docs/REVIEW_PROMPTS.md` §8).

Second pass on Opus 5 (2026-12-14). The first pass was blocked by the model safety
filter on every file and produced no result; this pass read each file directly, in
order, with no subagents. ~3,800 lines.

## Progress

- [x] src/docking_pro/pipeline/analysis.py
- [x] src/docking_pro/pipeline/plip_backfill.py
- [x] src/docking_pro/chemistry/__init__.py
- [x] src/docking_pro/chemistry/ccd_cache.py
- [x] src/docking_pro/chemistry/enantiomer_tools.py
- [x] src/docking_pro/chemistry/ensemble_tools.py
- [x] src/docking_pro/chemistry/ligand_preview.py
- [x] src/docking_pro/chemistry/protonation.py
- [x] src/docking_pro/chemistry/reference_ligands.py
- [x] src/docking_pro/chemistry/sascorer.py
- [x] src/docking_pro/chemistry/tautomer_tools.py
- [x] src/docking_pro/chemistry/vs_metrics.py
- [x] src/docking_pro/chemistry/warhead_presets.py
- [x] src/docking_pro/chemistry/sa_score/*.py (`__init__.py`, `ertl_sascorer.py`; `*.pkl.gz` skipped per scope)
- [x] src/docking_pro/benchmark/__init__.py
- [x] src/docking_pro/benchmark/demo_data.py
- [x] src/docking_pro/benchmark/export.py
- [x] src/docking_pro/benchmark/pipeline.py
- [x] src/docking_pro/benchmark/report.py

## Findings

### 1. With GNINA scoring, every variant-collapse helper keeps the WORST protomer / tautomer / stereoisomer / ensemble frame

- Where: `src/docking_pro/chemistry/ensemble_tools.py:99-124`, `src/docking_pro/chemistry/protonation.py:230-237`, `src/docking_pro/chemistry/tautomer_tools.py:108-114` (and `enantiomer_tools.py:370-378`, which delegates to the tautomer collapse); convention set by `src/docking_pro/pipeline/gnina_engine.py:636,681`
- Severity: critical
- Trigger: any run with `scoring_engine: gnina` plus ensemble frames, protonation states, tautomers or stereoisomer expansion → the collapse sorts `best_cnn_affinity` **ascending** and keeps `keep="first"`, i.e. the lowest CNN affinity. GNINA's CNNaffinity is a pK-like score where higher is better, so the row surviving into `*_screening_results.csv`, the UI and every export is the worst-scoring variant, reported under the parent ligand's name. `collapse_ensemble_screening_results(scoring="worst")` is symmetrically inverted and returns the best frame.
- Evidence:
  ```python
  # ensemble_tools.py
  if engine == "gnina" and "best_cnn_affinity" in working.columns and ...:
      sort_col = "best_cnn_affinity"
  ...
  if method == "worst":
      working = working.sort_values(sort_col, ascending=False)
  else:
      working = working.sort_values(sort_col)          # "best" → lowest CNN affinity
  collapsed = working.drop_duplicates("ligand_name", keep="first")
  ```
  ```python
  # gnina_engine.py:636 — the engine's own convention for the same column
  df_new = df_new.sort_values("best_cnn_affinity", ascending=False)
  ```
- Confidence: confirmed (all four collapses are called from the main pipeline: `orchestrator.py:1159,1226,1231,1233`, with `scoring_engine` taken from `dock_cfg`)
- Fix idea: sort `best_cnn_affinity` descending (or negate it into a single internal "lower is better" column) in all three helpers, matching `gnina_engine`.

### 2. GNINA CNN affinity is sorted ascending in the summary report and affinity plot, so the reported "best binder" is the worst ligand

- Where: `src/docking_pro/pipeline/analysis.py:902-906` (`_primary_score_column`), `:937` (plot sort), `:1060`, `:1075-1080` ("Best binder")
- Severity: critical
- Trigger: a run with `scoring_engine: gnina` and populated `best_cnn_affinity` → `docking_summary_report.txt` lists ligands worst-to-best and names the lowest-CNN-affinity ligand as "Best binder"; `<target>_affinities.png` bars are ordered backwards and the y-axis is labelled kcal/mol for a pK-scale number.
- Evidence:
  ```python
  if engine == "gnina" and "best_cnn_affinity" in df.columns and df["best_cnn_affinity"].notna().any():
      return "best_cnn_affinity", "Ranking score (kcal/mol)"
  ...
  df_sorted = df.sort_values(score_col)      # analysis.py:1060 — ascending
  best = finite_df.iloc[0]                   # analysis.py:1077
  ```
- Confidence: confirmed (`orchestrator.py:1290-1299` and `:1307-1312` pass `scoring_engine` straight from `dock_cfg`)
- Fix idea: branch the sort direction (and `iloc[0]`) on `score_col == "best_cnn_affinity"`.

### 3. PLIP backfill silently falls back to an arbitrary receptor PDB, writing another protein's interactions under the target's name

- Where: `src/docking_pro/pipeline/plip_backfill.py:45-54` (used at `:37-41`)
- Severity: high
- Trigger: a screening CSV row whose `receptor_pdb` is missing or no longer on disk (restored workspace, moved station, older run) → `_default_receptor_pdb` first does a loose substring match over `proteins/protonated/*.pdb` and, failing that, returns `matches[0]` — the alphabetically first protonated receptor in the workspace. PLIP then profiles the docked pose against a different protein and the result is written into `results/interaction_profile.csv` as `Receptor=<target_name>, PLIP_Status=ok`.
- Evidence:
  ```python
  for path in sorted(protonated.glob("*.pdb")):
      if target_name.replace("_", "") in path.stem.replace("_", ""):
          return str(path)
  matches = sorted(protonated.glob("*.pdb"))
  if matches:
      return str(matches[0])
  ```
- Confidence: confirmed (the fallback is unconditional and the caller treats any non-empty path as usable)
- Fix idea: return `""` when no receptor matches the target exactly, and skip the job instead of backfilling against a guess.

### 4. The PLIP subprocess pipes are never drained until the child exits, so a chatty PLIP run stalls for the full 600 s timeout and loses the result

- Where: `src/docking_pro/pipeline/analysis.py:596-625`
- Severity: high
- Trigger: a receptor/pose for which PLIP writes more than one pipe buffer (~64 KB) to stdout or stderr → the child blocks on write, `proc.poll()` never returns, the polling loop runs to the deadline, the process tree is killed and `run_plip_analysis` returns `None` (no interactions for that ligand). Repeats per ligand, so a batch can stall for 10 min × ligands.
- Evidence:
  ```python
  while proc.poll() is None:
      ...
      if time.time() > deadline:
          terminate_subprocess_tree(proc, wait_timeout=5)
          logger.warning("PLIP subprocess timed out for %s", docked_ligand_pdbqt)
          return None
      time.sleep(0.2)
  stdout, stderr = proc.communicate()
  ```
- Confidence: plausible (the deadlock mechanism is certain; not proven that PLIP exceeds the pipe buffer on a typical receptor)
- Fix idea: redirect stderr to a temp file, or use `communicate(timeout=…)` in a loop so the pipes drain while the child runs.

### 5. `_analyze_plip_complex` takes an arbitrary PLIP interaction set, so a cofactor's contacts can be reported as the ligand's

- Where: `src/docking_pro/pipeline/analysis.py:293-330`
- Severity: high
- Trigger: a receptor PDB that still holds HETATM cofactors, ions or modified residues — the complex file copies every receptor line except `END`/`CONECT` — so PLIP finds more than one ligand and `next(iter(atoms.interaction_sets))` may return the cofactor's set. The whole row (`Num_H_Bonds`, residue lists, `Interaction_Score`, and therefore the post-dock H-bond filter at `orchestrator.py:1190-1200`) then describes the cofactor, not the docked pose.
- Evidence:
  ```python
  for line in receptor_file:
      if not line.startswith(("END", "CONECT")):
          complex_file.write(line)
  ...
  if atoms.interaction_sets:
      ligand_key = next(iter(atoms.interaction_sets))
      buckets = _classify_plip_interactions(atoms.interaction_sets[ligand_key])
  ```
- Confidence: plausible (one step unproven: whether the prepared receptor handed in at `orchestrator.py:1174-1178` ever retains HETATM records)
- Fix idea: pick the interaction set whose ligand residue matches the pose written from the PDBQT (resname/chain), and log a warning when several sets are present.

### 6. Ligands whose names end in `_R`/`_S`/`_isoN` collide after stereoisomer expansion and one compound is silently dropped

- Where: `src/docking_pro/chemistry/enantiomer_tools.py:98-101` (`_strip_suffix`), `:254`, `:307-357`
- Severity: medium
- Trigger: a library containing `drug_R` and `drug_S` (a common naming convention) where stereochemistry is undefined in the SMILES → `enumerate_stereoisomers` strips the suffix from both base names to `drug`, both expansions emit the keys `drug_R`/`drug_S`, and the second ligand's entries overwrite the first in the `expanded` dict. The run docks fewer compounds than were uploaded, under names that map back to the wrong parent via `base_map`.
- Evidence:
  ```python
  stripped = re.sub(r"_iso\d+$", "", name)
  stripped = re.sub(r"_[RS]+$", "", stripped)
  ...
  for variant_name, variant_smiles in entries:
      expanded[variant_name] = variant_smiles      # silent overwrite
      base_map[variant_name] = base_name
  ```
- Confidence: confirmed from the code (dict assignment with no collision check; `_strip_suffix` is applied to the caller's name unconditionally)
- Fix idea: keep the caller's name intact and de-duplicate variant keys (append `_isoN` on collision) instead of stripping suffixes.

### 7. `merge_mode="replace"` is identical to `"additive"` for the PLIP CSV, so the latest-run-only policy still carries older runs' interaction rows

- Where: `src/docking_pro/pipeline/analysis.py:487-498`; policy source `src/docking_pro/workflow/results_policy.py:148-152`
- Severity: medium
- Trigger: any results policy other than `additive` (→ `merge_mode="replace"`) with `--report-all` → `results/interaction_profile.csv` keeps rows for ligands/targets of previous runs and `generate_interaction_heatmap` plots them as part of the current run.
- Evidence:
  ```python
  if output_csv.exists() and merge_mode == "additive":
      df_old = pd.read_csv(output_csv)
      ... concat(df_old, df_new) ...
  elif output_csv.exists():
      df_old = pd.read_csv(output_csv)
      ... identical concat(df_old, df_new) ...
  ```
- Confidence: confirmed that the two branches are identical; blast radius is limited because `results_policy` pre-trims rows for the current run's own ligand/target pairs.
- Fix idea: in the non-additive branch write `df_new` alone, or drop every row whose `run_id` differs from the current one.

### 8. PLIP temp files are shared between ligands with a common name prefix, and the cleanup glob deletes another analysis's pose files

- Where: `src/docking_pro/pipeline/analysis.py:429-433`, `:525-532`
- Severity: medium
- Trigger: ligands named `lig_1`, `lig_2` (no `_docked` in the PDBQT stem) both reduce to `temp_prefix="lig"`, so they share `results/temp_lig_pose*.pdb` and `temp_lig_<target>_complex.pdb`; the `finally` glob then unlinks the other call's files. Harmless while PLIP is strictly sequential, but the API/backfill path (`plip_backfill.backfill_missing_plip`) can run while a station run is profiling, giving interactions computed from the wrong pose file.
- Evidence:
  ```python
  temp_prefix = stem.split("_docked")[0] if "_docked" in stem else stem.split("_")[0]
  ...
  for path in glob.glob(str(rel("results", f"temp_{temp_prefix}_pose*.pdb"))):
      Path(path).unlink(missing_ok=True)
  ```
- Confidence: plausible (no concurrent PLIP caller found inside `orchestrator.py`; concurrency comes from the API/backfill entry point)
- Fix idea: use `tempfile.mkdtemp()` per call, as `calculate_docking_rmsd` already does.
- Resolution: fixed in PR #42 — each `_run_plip_analysis_impl` call now gets its own
  `tempfile.mkdtemp(prefix="plip_")` and the `finally` removes only that directory, so the
  destructive `temp_<prefix>_pose*.pdb` glob is gone (`glob` is no longer imported in
  `pipeline/analysis.py`). `temp_prefix` survives only as the fallback ligand record name.
- Scope note, settled 2026-12-23 on merged `main` (PR #42's body left this open, because #23
  landed between the branch being written and its merge and scoped PLIP analysis to the run
  that produced it): **#42's concurrency premise is still reachable.** `backfill_missing_plip`
  has two live callers on `main` that are independent of any running station pipeline —
  `api/results_export_routes.py:1292` and `ui/app.py:1699` — and neither is gated on whether a
  run is in progress. So the shared-prefix collision was reachable in practice and the private
  scratch directory is load-bearing, not merely defensive. The confidence above stays
  *plausible* only because the interleaving itself was never captured in a repro; the two
  entry points are read from the code, not inferred.

### 9. `generate_summary_report` raises `TypeError` instead of reporting a failed ligand when a frame has no numeric score column

- Where: `src/docking_pro/pipeline/analysis.py:1056-1065`
- Severity: medium
- Trigger: a screening frame lacking `best_affinity` (an engine failure path that writes only `ligand_name`/`error`) → `row.get(score_col, row.get("best_affinity"))` is `None` and `np.isfinite(None)` raises `TypeError: ufunc 'isfinite' not supported`, aborting the whole summary report rather than printing `[FAIL]`.
- Evidence:
  ```python
  affinity = row.get(score_col, row.get("best_affinity"))
  row_success = bool(row.get("success", True)) if "success" in df_sorted.columns else True
  if (not row_success) or (not np.isfinite(affinity)):
  ```
- Confidence: plausible (the `None` path is certain; not proven that any live writer emits such a frame — `empty_screening_dataframe()` includes `best_affinity`)
- Fix idea: `affinity = pd.to_numeric(..., errors="coerce")` before the finite check.

### 10. Failed CCD fetches are cached but never honoured, so every lookup of an unresolvable residue retries the network

- Where: `src/docking_pro/chemistry/ccd_cache.py:164-177`, `:211-221`
- Severity: medium
- Trigger: RCSB reachable but erroring (5xx, proxy, DNS blackhole) → `fetch_ccd_smiles` writes `status="fetch_failed"`, but `_missing_cache_is_fresh` returns `False` for anything other than `"missing"`, so `ccd_smiles_for_resname` re-fetches on every call — up to `_CCD_FETCH_TIMEOUT_S` (8 s) per residue name, repeated for every pose/validation pass.
- Evidence:
  ```python
  def _missing_cache_is_fresh(status: dict) -> bool:
      if str(status.get("status") or "") != "missing":
          return False
  ...
  status = read_cached_ccd_status(resname)
  if status and _missing_cache_is_fresh(status):
      return None
  if not allow_network:
      return None
  return fetch_ccd_smiles(resname)
  ```
- Confidence: confirmed (the only early return is the `"missing"` branch)
- Fix idea: apply a short TTL to `fetch_failed` as well (or any non-`ok` status) so repeated failures back off.

Dropped during verification: 4

- `warhead_presets.tether_smarts_indices=(3, 2)` against the 3-atom SMARTS `SCC` — looked out of range, but Meeko's `--tether_smarts_indices` is 1-based, so (3, 2) is correct (`covalent_prep.py:125-145`).
- `vs_metrics.roc_auc` tie handling (no 0.5 credit for equal scores) — real but no reachable material effect on float docking scores; style/precision, not a major bug.
- `benchmark/pipeline.py` importing `ui.components.vs_metrics_panel` (and therefore Streamlit) instead of the Streamlit-free `shared.vs_metrics` — Streamlit is a hard requirement in `requirements.txt`, so no import failure today.
- `ertl_sascorer.calculateScore` dividing by `nf` — unreachable with `nf == 0` because the empty-molecule case returns early at `:53`.

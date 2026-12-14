# Review 07: docking engines and structure prep

Area: `docs/REVIEW_PROMPTS.md` §7. Review only — no source file was changed.

## Progress

- [x] src/docking_pro/pipeline/docking_engine.py
- [x] src/docking_pro/pipeline/gnina_engine.py
- [x] src/docking_pro/pipeline/covalent_engine.py
- [x] src/docking_pro/pipeline/protein_prep.py
- [x] src/docking_pro/pipeline/ligand_prep.py
- [x] src/docking_pro/pipeline/prep_policy.py
- [x] src/docking_pro/pipeline/pdb_quality.py — reviewed, nothing major found
- [x] src/docking_pro/pipeline/grid_box.py
- [x] src/docking_pro/pipeline/pocket_detection.py
- [x] src/docking_pro/pipeline/covalent_prep.py — reviewed in a later session (Opus 5, read directly, no subagents); findings 11–15 below.

Every finding below was re-verified in this session by opening the cited lines.

## Findings

### 1. Batch Vina worker deadlocks on a full stdout pipe, then is reported as a timeout after dock_timeout × ligand_count seconds
- Where: `src/docking_pro/pipeline/docking_engine.py:54-74` (`_run_python_worker`), `:1027-1037` (worker prints one JSON blob for the whole batch), `:1036` (`timeout = max(120, int(dock_timeout) * ligand_count)`)
- Severity: critical
- Trigger: a screening batch of a few hundred ligands (`orchestrator.py:1111` passes the whole library at once, no chunking). The child's single final `print(json.dumps(...))` — a few hundred bytes per ligand, including `all_affinities` — plus INFO logging on stdout exceeds the OS pipe buffer. The child blocks in `write()`, so `proc.poll()` never returns, because the parent only drains the pipes with `communicate()` *after* the process exits. Docking has in fact finished, but the run hangs until `deadline` (900 s × 300 ligands ≈ 75 h), then every completed result is discarded and the batch is reported as "Vina batch timed out". The timeout path also never calls `communicate()`, so two pipe fds leak per batch in a long-running server.
- Evidence:
  ```
      while proc.poll() is None:
          if is_cancelled():
  ...
          time.sleep(0.2)
      stdout, stderr = proc.communicate()
  ```
- Confidence: confirmed (unread `PIPE`s plus a poll loop; the ligand count needed to fill the buffer is environment-dependent). `tests/test_vina_batch_worker.py` patches `_run_vina_screening_batch` out, so nothing covers it.
- Fix idea: have the worker write results to a file the parent reads, or drain both pipes from reader threads instead of polling with unread `PIPE`s.

### 2. Modified polymer residues (MSE, SEP, HYP…) are classified as "cofactor" and deleted from the receptor chain
- Where: `src/docking_pro/pipeline/protein_prep.py:255-267` (+ `:214-228`), `src/docking_pro/pipeline/prep_policy.py:84-99` and `:128-131`; call site `src/docking_pro/pipeline/orchestrator.py:1072`
- Severity: high
- Trigger: any structure encoding polymer residues as HETATM — selenomethionine `MSE` (very common in X-ray entries), `SEP`/`TPO`/`PTR`, `HYP`, `MLY`, `CSO`. Biopython gives them hetflag `H_MSE`, so `accept_residue` sends them to `classify_heteroresidue`, which returns `"cofactor"` (the deliberate catch-all), and the default policy is `cofactors="remove"`. `clean_protein` drops every MSE from the chain before PDBFixer runs, so `replaceNonstandardResidues()` at `protein_prep.py:608` — which exists precisely to convert MSE to MET — has nothing left to convert. The receptor is docked with a gap wherever a selenomethionine was; the only user-visible signal is a run warning listing `MSE` as a removed "heterogen". There is no modified-residue allowlist anywhere in `pipeline/`, and `ReceptorPrepPolicy.from_config` is passed unconditionally at `orchestrator.py:1072`, so this is always the production path.
- Evidence:
  ```
          if not _is_hetero_residue(residue) and resname not in WATER_RESNAMES:
              return True

          category = classify_heteroresidue(resname)
          keep = self.policy.disposition_for(category) == "keep"
  ```
- Confidence: confirmed (classification and wiring traced end to end). Unproven detail: whether the resulting residue-number gap leaves PDBFixer's `findMissingResidues` with an unrepaired break or a guessed rebuilt loop — both are wrong.
- Fix idea: before the heterogen branch, treat known modified amino acids and nucleotides (or anything PDBFixer's `nonstandardResidues` map covers) as polymer and keep them for `replaceNonstandardResidues()`.

### 3. Meeko's `write_string` success flag is discarded, so a failed ligand prep writes an empty PDBQT, caches it, and reports `tool="meeko"`
- Where: `src/docking_pro/pipeline/ligand_prep.py:226-229`; cached and reused at `:266-274`
- Severity: high
- Trigger: any ligand Meeko cannot fully type (an atom left with `atom_type is None` — B, Si, some metals or odd valences — or a NaN charge). `PDBQTWriterLegacy.write_string` returns a 3-tuple `(string, is_ok, error_msg)`; the code takes `[0]` only, so on failure it writes a zero-byte `.pdbqt`, returns `(path, "meeko")`, and the OpenBabel fallback at `:233-248` never fires. `batch_convert_ligands` then short-circuits on `expected.exists()`, so the empty file is reused by every later run and the `.prep_tool` sidecar records a successful Meeko prep. Docking on an empty PDBQT fails or silently produces nothing for that ligand.
- Evidence:
  ```
          for setup in preparator.prepare(mol):
              pdbqt_string = PDBQTWriterLegacy.write_string(setup)[0]
              output_path.write_text(pdbqt_string, encoding="utf-8")
              return str(output_path), "meeko"
  ```
  The repo's own `tests/test_pose_interactions.py:31` unpacks all three values (`body, ok, err = PDBQTWriterLegacy.write_string(...)`), confirming the tuple shape against the pinned `meeko==0.7.1`.
- Confidence: confirmed that the success flag is discarded and an empty string would be written and cached. Not re-confirmable here: that Meeko 0.7.1 returns `("", False, msg)` rather than raising (meeko is not importable in this checkout; the subagent read `writer.py:594-611` in the installed package).
- Fix idea: unpack `pdbqt_string, is_ok, error_msg`, and raise when `not is_ok` or the string is empty, so the OpenBabel fallback and its run warning fire.

### 4. Stale Meeko output is promoted into a different cache key — the wrong flexible side-chains are docked and still reported as FLEX
- Where: `src/docking_pro/pipeline/docking_engine.py:472-484` and `:511-522` (`_promote_meeko_flex_outputs`)
- Severity: high
- Trigger: receptor `X.pdb` is docked once with flex list `["A:217"]`; Meeko writes `X_rigid.pdbqt` / `X_flex.pdbqt` at the unhashed basename, which `_promote_meeko_flex_outputs` **copies** (never moves or deletes). A later run with `["B:330"]` misses the hashed cache, runs `mk_prepare_receptor.py`, and that call fails or writes nothing (bad residue spec, or a missing binary → `run_external_command` returns `returncode=127` rather than raising, `pipeline_utils.py:79-84`). `result.returncode` is never checked before promotion, so run 1's leftover files are copied into run 2's hashed names, the existence check passes, and docking proceeds with run 1's flexible residues — no error, no `add_run_warning`, pose mode recorded as `FLEX`.
- Evidence:
  ```
  result = run_external_command(cmd, env=clean_subprocess_env(), capture_output=True, text=True)
  _promote_meeko_flex_outputs(base_dir / pdb_name, rigid_output, flex_output)
  if rigid_output.exists() and flex_output.exists():
      return str(rigid_output), str(flex_output)
  ```
- Confidence: confirmed (traced end to end). Distinct from P1-001, which concerns mtime-based cache keys; here the shared unhashed basename is the problem.
- Fix idea: run Meeko into a per-call temp directory or a basename containing `flex_key`, and promote only after `result.returncode == 0`.

### 5. fpocket scores are never read — the reported pocket "score" is an atom count, and ranking follows it
- Where: `src/docking_pro/pipeline/pocket_detection.py:107-118`, `:139`, `:150` (sort); surfaced by `src/docking_pro/api/setup_ligands_routes.py:457-479`
- Severity: high
- Trigger: any real `detect_pockets_fpocket` run. fpocket nests its report at `{stem}_out/{stem}_info.txt` — which the same function acknowledges for pocket PDBs one block below — but `info_path` is built one level too high, so `info_path.is_file()` is False, `scores` stays empty, and every pocket falls back to `float(len(coords))`. Pockets are then sorted by atom count, and the REST response, manifest and site warning present e.g. `score 312.00` as an fpocket score. Secondary: `POCKET_SCORE_RE` (`:23`) is unanchored and case-insensitive, so it also matches fpocket's `Druggability Score :` line, which comes after `Score :` and overwrites it — the stored value would be the druggability score even once the path is fixed.
- Evidence:
  ```
  info_path = output_dir / f"{pdb_stem}_info.txt"
  ...
  pocket_dir = output_dir / f"{pdb_stem}_out" / "pockets"
  ...
      score = scores.get(pocket_id, float(len(coords)))
  ```
- Confidence: confirmed that the two paths contradict each other and that the regex matches both score lines; plausible on fpocket's exact on-disk layout. `tests/test_pocket_detection.py:32` writes `info.txt` at the top level, encoding the same assumption.
- Fix idea: read `{stem}_out/{stem}_info.txt` (with an `rglob` fallback), anchor the regex to a line-leading `Score`, and warn instead of substituting atom counts.

### 6. GNINA pose-table regex matches across line breaks, so a table with fewer than 5 numeric columns is misparsed and the screening CSV is sorted worst-first
- Where: `src/docking_pro/pipeline/gnina_engine.py:54-57` (pattern), `:210-213` (use), `:635-636` and `:680-681` (CSV sort)
- Severity: high
- Trigger: `cnn_scoring="none"` — offered in the UI as "Vina only — classic scoring, no AI" (`gnina_engine.py:51`, selectbox `ui/app.py:3348-3357`) and settable via config/API (`run_defaults.py:24`, `orchestrator.py:1133`). If GNINA's table in that mode has fewer than 5 numeric columns, each match runs past the end of its row: the next row's mode number is read as the CNN score and that row's affinity as the CNN affinity, and every second pose is skipped. `best_cnn_affinity` then holds affinity-like negatives in a run with no AI scoring, and the CSV is sorted by it **descending** — putting the weakest binders first. `trim_pdbqt_models` keeps the wrong models for the same reason.
- Evidence:
  ```
  POSE_MODE_RE = re.compile(
      r"^\s*(\d+)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)",
      re.MULTILINE,
  )
      cnn_scores.append(float(match.group(4)))
      df_new = df_new.sort_values("best_cnn_affinity", ascending=False)
  ```
- Confidence: plausible. The misparse itself is confirmed — run against a 3-column table the pattern returns a single match spanning two rows, `('1', '-8.50', '-0.12', '2', '-7.90')`, i.e. CNN score 2.0 and CNN affinity -7.90. Unproven: the exact column count GNINA prints with `--cnn_scoring none`. The only fixture is the 5-column CNN table (`tests/test_gnina_engine.py:23-31`).
- Fix idea: use `[ \t]+` instead of `\s+` so a match cannot leave its line, and in `none` mode parse only mode and affinity.

### 7. Covalent docking runs in-process with no timeout and no cancel check, so one slow ligand blocks the run indefinitely
- Where: `src/docking_pro/pipeline/covalent_engine.py:141` (`vina.dock`), loop at `:193-234`, import at `:18`; caller `src/docking_pro/pipeline/docking_engine.py:1121-1139`
- Severity: high
- Trigger: a large box or a many-torsion conjugate at the default `exhaustiveness=32` (`covalent_engine.py:170`). `vina.dock` runs inside the server process with no deadline, and a cancel request never reaches it, so the job hangs until the process is killed. The standard Vina path has both protections and GNINA runs as a killable subprocess with a 900 s default.
- Evidence:
  ```
  from docking_pro.pipeline.docking_engine import (
      DEFAULT_DOCK_TIMEOUT_S,
          vina.dock(exhaustiveness=exhaustiveness, n_poses=num_modes, min_rmsd=min_rmsd)
  ```
  `DEFAULT_DOCK_TIMEOUT_S` appears only on that import line in the whole file; neither `virtual_screening_covalent` (`:163-183`) nor `run_covalent_vina_docking` takes a timeout, the caller passes none, and the loop never calls `check_cancelled()` — compare `docking_engine.py:938` and `DEFAULT_DOCK_TIMEOUT_S = 900` at `docking_engine.py:38`.
- Confidence: confirmed (traced end to end).
- Fix idea: dock each conjugate through the existing isolated worker path (`_dock_with_timeout` / `_run_python_worker`) and call `check_cancelled()` once per ligand.

### 8. `--pH` is not an Open Babel option, so the protonation fallback silently ignores the requested pH while the manifest claims it was applied
- Where: `src/docking_pro/pipeline/protein_prep.py:688` and `:707` (notes written at `:680-683`)
- Severity: medium
- Trigger: PDBFixer/OpenMM not importable — the documented fallback. Open Babel's pH flag is `-p <pH>`; `-h` means "add all hydrogens (neutral)". `--pH` is not a recognised long option, so the pH is dropped and the receptor is protonated in its neutral form (wrong charge states for Asp/Glu/Lys/His) while `record.notes` and the manifest assert "hydrogens added by OpenBabel at pH 7.40". If Open Babel instead treats the stray `7.4` as an extra input filename, `check=True` turns it into a hard failure — a different but also wrong outcome.
- Evidence:
  ```
              cmd = [_obabel(), str(input_pdb), "-O", str(output_pdb), "-h", "--pH", str(pH)]
  ...
              cmd = [_obabel(), str(staging), "-O", str(output_pdb), "-h", "--pH", str(pH)]
  ```
- Confidence: plausible. Unproven step: Open Babel is not installed in this checkout, so `obabel -H` could not be consulted on whether `--pH` is accepted as an alias; `-p <pH>` is the documented spelling.
- Fix idea: use `-p <pH>` (dropping `-h`, which `-p` supersedes) and fail loudly if the tool rejects the option.

### 9. Box centre is the atom centroid while the size is the bounding-box extent, so the box is off-centre relative to what it was sized for
- Where: `src/docking_pro/pipeline/grid_box.py:170-174` (`auto_box_from_native_ligand`); same arithmetic in `src/docking_pro/pipeline/pocket_detection.py:56-59` (`_box_from_coords`, used for every fpocket pocket)
- Severity: medium
- Trigger: any ligand or pocket whose atoms are unevenly distributed. `size` is `(max-min) + 2*padding`, i.e. sized for a box centred at `(min+max)/2`, but `center` is `coords.mean(axis=0)`, which can sit several Å away. The effective padding becomes asymmetric (say 2 Å on one face, 10 Å on the other); with small padding, part of the reference ligand or pocket falls outside the search volume. Scores and poses look plausible but come from a shifted box, and the `_point_in_box` checks in `rank_pockets_for_config` inherit the same offset.
- Evidence:
  ```
  min_coords = coord_array.min(axis=0)
  max_coords = coord_array.max(axis=0)
  center = coord_array.mean(axis=0)
  size = np.array(force_size) if force_size is not None else (max_coords - min_coords) + (2 * padding)
  ```
- Confidence: confirmed as an arithmetic inconsistency (centroid ≠ bounding-box midpoint); magnitude is case-dependent. `tests/test_pocket_detection.py:49-52` uses two symmetric atoms, where the two coincide.
- Fix idea: use `center = (min_c + max_c) / 2` wherever `size` is derived from `max - min`.

### 10. P2Rank box size is derived from the lining residues but applied around P2Rank's own centre, and the fixed fallback double-counts padding
- Where: `src/docking_pro/pipeline/pocket_detection.py:273-290` (with `_extent_from_coords`, `:66-73`)
- Severity: medium
- Trigger: any `detect_pockets_p2rank` run with a receptor PDB. The extent is the bounding box of the whole set of lining residues (full side chains, fanning outward asymmetrically) but the box is centred on the CSV's `center_x/y/z`, so size and centre come from different reference frames — the box can overshoot on one side and clip the cavity on the other. The extent of 10–20 lining residues plus `2*padding` also routinely exceeds `MAX_SAFE_BOX_EDGE_A = 28.0` (`grid_box.py:18`). The fallback branch is worse: `default_size` 20 Å is already an edge length, so `default_size + 2*padding` with the REST route's default padding of 6.0 (`setup_ligands_routes.py:452`) yields a 32 Å cube.
- Evidence:
  ```
  size = (default_size + 2 * padding, default_size + 2 * padding, default_size + 2 * padding)
  ...
                  size = _extent_from_coords(np.concatenate(coord_chunks, axis=0), padding=padding)
  ```
- Confidence: confirmed for the arithmetic; plausible on how often the clipping is material. Reopens **P1-010** `[ALREADY OK]`, which credited this function with deriving size from the lining-residue extent: it does, but around the wrong centre, and the fallback still pads a finished edge length.
- Fix idea: compute centre *and* size from the same lining-residue coordinates, and treat `default_size` as the final edge.

## Verified but below the 10-finding cap

Each was traced in the code; they are listed in one line because the format allows at most ten full entries.

- **No external-tool subprocess in the pipeline has a timeout** (medium, confirmed) — `pipeline_utils.py:79-84` (`run_external_command`) and `protein_prep.py:123-130` (`run_system_command`) never pass `timeout=`, and neither do `pocket_detection.py:174-180` / `:330` or the direct `subprocess.run` calls at `protein_prep.py:689,708,803,841,866` and `ligand_prep.py:241`. A wedged `obabel`, `mk_prepare_receptor.py`, `fpocket` or `prank` blocks a FastAPI threadpool thread (`detect_pockets_route` is a plain `def`) or a run thread forever, holding the station run lock. Docking honours `dock_timeout_s`; prep and pocket detection are the unbounded stages.
- **Last receptor-prep tier returns success without checking that a PDBQT was written** (medium, plausible) — `protein_prep.py:858-867` runs `obabel -xr` with `check=True` and returns `ReceptorPrepResult(output_path, "openbabel")` without verifying the file exists or is newer than its input, so a pre-existing PDBQT from an earlier policy is re-blessed and `orchestrator.py:390-393` writes a fresh `.prep.meta` for it. Unproven: that `obabel -xr` can exit 0 while writing nothing.
- **P2Rank CSV without the expected centre columns yields a pocket at the origin** (medium, confirmed for the code path) — `pocket_detection.py:261-268` uses `float(row.get("center_x", 0))`, so a missing header silently gives `center=(0.0, 0.0, 0.0)` with a valid-looking rank and score instead of an error.
- **Covalent screening writes its CSV only after the whole batch** (medium, confirmed) — `covalent_engine.py:193-273` accumulates rows and calls `to_csv` once at `:272`, so a kill, cancel or late exception loses every finished ligand; GNINA writes per ligand with a `finally` (`gnina_engine.py:588-611`).

## Checked and found OK

- `pdb_quality.py` as a whole: fixed-column and REMARK regexes, NULL/NMR handling, atomic sidecar write; the per-station run lock (`orchestrator.py:598`) rules out a concurrent sidecar rewrite.
- GNINA box centre and size arguments; `--pose_sort_order CNNscore` handling (energy filter uses `min()`, trimming by index); the timeout partial-recovery path checks the pose file belongs to the current run; the GPU→CPU retry adds a run warning; descending `best_cnn_affinity` is right for a well-formed CNN table.
- Covalent docking writes the first N poses in Vina's best-first order, matching the reported affinities.
- `_recover_completed_vina_rows` / `_pose_belongs_to_current_batch` mtime gating; `trim_pdbqt_models` index handling; the additive CSV merge (backup plus fingerprint filter) behaves as documented.
- `_dock_with_timeout`'s unclosed `multiprocessing.Queue` and the uncaught `TimeoutExpired` out of `run_vina_docking`: unreachable, because inside the batch worker `_DOCKING_PRO_VINA_WORKER=1` forces the in-process paths.
- Minor and not reported: `_fix_implausible_terminal_oxt` keys residues without the altLoc column (`protein_prep.py:388`); `_is_pdb_hydrogen_name` excludes `HO*`; `_strip_hetatm_hydrogens` leaves a `*_nohetH.pdb` that `plip_backfill` globs (sort order favours the right file); the `Path`-vs-`str` comparison at `protein_prep.py:807` makes a same-path `shutil.move` a harmless no-op.

## Findings 11-15 — `covalent_prep.py` (added in a later session; the file was blocked on the first pass)

Read directly on Opus 5, no subagents. Every line below was opened and re-checked, including the
installed `meeko==0.7.1` CLI in `.venv`.

### 11. `-o` is passed without the `.pdbqt` extension, so Meeko writes a file the caller never looks for: the first covalent run aborts, and every later run silently re-blesses the previous ligand's conjugate
- Where: `src/docking_pro/pipeline/covalent_prep.py:145-146` (the `-o` argument), `:154` (existence check), `:194` and `:217` (cache gate and re-stamp); call site `src/docking_pro/pipeline/orchestrator.py:1086-1099`
- Severity: critical
- Trigger: any real covalent run (`docking_mode == "covalent"`). `-o str(output_pdbqt.with_suffix(""))` gives Meeko `..._covalent` with no extension, and `mk_prepare_ligand.py` uses `-o` **literally** — in the installed package, `filename = self.output_filename` with no suffix appended (`meeko/cli/mk_prepare_ligand.py:474-479`; the `.pdbqt` suffix is only added when `-o` is absent). So Meeko exits 0 having written `..._covalent`, while the code checks `..._covalent.pdbqt`. Two outcomes, both bad:
  1. **First run for a ligand** (no `.pdbqt` on disk): `returncode == 0` but the file is missing, so the `or not output_pdbqt.exists()` branch raises `RuntimeError("Meeko covalent prep failed: unknown error")` — `stderr` is empty, so the message carries no diagnosis. There is no `try` around the loop at `orchestrator.py:1086`, so the whole run fails on the first ligand.
  2. **Any later run whose cache key changed** (edited ligand SMILES, re-prepped receptor → new `receptor_fp`, different `covalent_residue`, different seed): the stale `..._covalent.pdbqt` from the earlier successful prep is still on disk, `output_pdbqt.exists()` is True and `returncode == 0`, so the function returns the **old** conjugate as if freshly built and `:217` overwrites `.meta` with the new cache key. The ligand is docked against the previous conjugate and reported `docking_mode="covalent"`. `verify_covalent_tether` (`covalent_engine.py:40-86`) only checks the `BEGIN_RES` chain:resnum, so a changed SMILES or receptor passes it.
- Evidence:
  ```
          "-o",
          str(output_pdbqt.with_suffix("")),
      ]
      result = subprocess.run(...)
      if result.returncode != 0 or not output_pdbqt.exists():
  ```
  meeko 0.7.1, `cli/mk_prepare_ligand.py:474-479`:
  ```
              if self.output_filename is None:
                  filename = "%s.pdbqt" % name
              else:
                  filename = self.output_filename
              with open(filename, "w") as f:
  ```
- Confidence: confirmed for the argument and for Meeko's handling of `-o` (read in the pinned package). The only step not executed here is an actual `mk_prepare_ligand.py` run (Prody/receptor parsing needed). `tests/test_covalent_prep.py:73-95` hides it: the mocked `subprocess.run` writes `lig_covalent.pdbqt` itself, so the real `-o` value is never exercised.
- Fix idea: pass `str(output_pdbqt)` to `-o`, and treat "Meeko exited 0 but the output is older than the conjugate SDF" as a failure rather than a cache hit.

### 12. Custom tether SMARTS/indices are not in the cache key, so changing them reuses the conjugate built with the old tether
- Where: `src/docking_pro/pipeline/covalent_prep.py:190-196` (cache key), `:206` (`resolve_tether_options` called *after* the cache gate); overrides read at `src/docking_pro/chemistry/warhead_presets.py:144-151`
- Severity: high
- Trigger: a ligand with a preset warhead (e.g. `acrylamide`) plus `tether_smarts` / `tether_smarts_indices` overrides in its ligand record. Correct the override (wrong attachment atom, wrong 1-based index) and re-run: `ligand_smiles`, `warhead`, `covalent_residue`, `receptor_fp`, `residue_type` and `seed` are all unchanged, so the key matches, `:195` logs "Using cached covalent PDBQT" and returns the conjugate tethered through the **old** atoms. The run reports `docking_mode="covalent"` and `verify_covalent_tether` passes, because the residue markers are unchanged — only the ligand-side attachment is wrong, and nothing downstream looks at it.
- Evidence:
  ```
      cache_key = hashlib.sha256(
          f"{ligand_smiles}|{warhead}|{covalent_residue}|{receptor_fp}|{residue_type}|seed={int(random_seed)}".encode()
      ).hexdigest()[:16]
  ```
  ```
      custom_smarts = ligand_info.get("tether_smarts")
      custom_indices = ligand_info.get("tether_smarts_indices")
      if custom_smarts and custom_indices and len(custom_indices) >= 2:
          return str(custom_smarts), (int(custom_indices[0]), int(custom_indices[1]))
  ```
- Confidence: confirmed (the two code paths are in this file and `warhead_presets.py`; the override fields are the documented way to drive a non-preset tether). Narrower than it looks: a `custom` warhead cannot reach here at all, because `build_conjugate_smiles` rejects it at `warhead_presets.py:90-92`.
- Fix idea: resolve the tether options before computing the key and hash `tether_smarts` and both indices into it.
- Related: this is the same class as **P1-002** `[FIXED]` (receptor content missing from the key). P1-002 itself is genuinely fixed — `receptor_fp` is in the key at `:189-192`.

### 13. The chain ID is upper-cased for Meeko but matched case-sensitively when validating, so a lower-case chain validates and then targets a different chain
- Where: `src/docking_pro/pipeline/covalent_prep.py:79` (`.strip().upper()`), `:58-61` (case-sensitive chain lookup), `:23` (token regex), `:207` (`rec_token` built from the parsed chain)
- Severity: medium
- Trigger: a receptor whose chains are lower-case — what PDB-format files carry when an mmCIF entry has more than 62 chains, and what several assembly/split tools emit. `covalent_residue = "a:797"` validates correctly (Biopython's `chain_id in model` is case-sensitive, so the CYS in chain `a` is found), but `meeko_rec_residue` emits `A:CYS:797`, i.e. a different chain. If chain `A` also has a CYS 797 (a symmetric dimer, the common case for a duplicated chain letter) Meeko tethers to the wrong copy; the run then fails late at `verify_covalent_tether`, which compares `chain_in_file != expected_chain` without folding case (`covalent_engine.py:78-86`), so the user sees "tether residue A:797 does not match the requested covalent_residue 'a:797'" rather than the real cause. Secondary, same lines: `_COVALENT_TOKEN` accepts exactly one alphanumeric chain character, so a blank chain ID — which Meeko itself supports as `:CYS:797`, and which this repo's own test uses (`tests/test_covalent_prep.py:90`) — and multi-character chain IDs cannot be expressed at all; the token is rejected as invalid.
- Evidence:
  ```
  _COVALENT_TOKEN = re.compile(r"^([A-Za-z0-9]):(\d+)$")
  ...
      chain = (chain_id or "A").strip().upper()
      return f"{chain}:{residue_type.strip().upper()}:{resnum}"
  ```
- Confidence: confirmed that validation is case-sensitive while the Meeko token is upper-cased, and that the failure surfaces as a mismatch message. Not proven: how often a customer receptor carries lower-case chains (it depends on the upstream file).
- Fix idea: pass the chain through unchanged (upper-case only the residue name), and widen the token to allow a multi-character or empty chain.

### 14. `detect_residue_type` matches on the residue number alone, ignoring the hetero flag and the insertion code
- Where: `src/docking_pro/pipeline/covalent_prep.py:60-63`
- Severity: medium
- Trigger: the loop returns the first residue in the chain whose `residue.id[1]` equals `resnum`, discarding `residue.id[0]` (hetflag) and `residue.id[2]` (insertion code). So (a) a HETATM residue or ion that Biopython places in the same chain with that author number — hetflag `H_*` or `W` — can be returned as the "residue type" of the reactive site, and (b) `797` and `797A` are indistinguishable: a structure whose reactive cysteine is `797A` can only be addressed as `A:797`, which resolves to the neighbouring residue `797` if one exists. In case (b) the detected type is the wrong residue's, so either the run is rejected with a misleading "is X, expected CYS", or — when both happen to be CYS — the conjugate is built and `--rec_residue A:CYS:797` is handed to Meeko, which matches by number too, so the tether can land on the wrong insertion variant with no warning.
- Evidence:
  ```
          for residue in model[chain_id]:
              if residue.id[1] == resnum:
                  return str(residue.get_resname()).strip().upper()
      raise ValueError(f"Residue {chain_id}:{resnum} not found in {pdb_path.name}")
  ```
- Confidence: confirmed for the matching logic. Mitigating detail, confirmed too: ATOM records precede HETATM in a well-formed PDB and Biopython keeps file order, so for (a) the polymer residue normally wins; the hetero case needs a file where the HETATM comes first.
- Fix idea: require `residue.id[0] == " "` (polymer) and let the token carry an optional insertion code, matching `residue.id[2]`.

### 15. `MMFFOptimizeMolecule`'s return code is discarded, so a force field that fails without raising yields un-optimized geometry and none of the promised warning
- Where: `src/docking_pro/pipeline/covalent_prep.py:104-112`
- Severity: medium
- Trigger: a conjugate RDKit cannot parameterise with MMFF — any element outside MMFF94's coverage (B, Si, Se, most metals), which covalent elaborations of a fragment hit routinely. `AllChem.MMFFOptimizeMolecule` signals that by **returning** `-1` (force field could not be set up), and returns `1` when it runs out of `maxIters=200` without converging; it does not raise. Only the `except Exception` path emits the run warning and the log line, so in both cases the conjugate is written from the raw ETKDG embedding while the manifest and the UI say nothing — exactly the situation the warning at `:109-112` exists to report. The geometry then feeds `mk_prepare_ligand.py` and docking.
- Evidence:
  ```
      try:
          AllChem.MMFFOptimizeMolecule(mol, maxIters=200)
      except Exception:
          logger.warning("MMFF optimization failed for conjugate — using embedded geometry")
  ```
- Confidence: confirmed (the return value is not bound to anything; RDKit's documented contract is 0 converged / 1 not converged / -1 no force field).
- Fix idea: capture the return value and take the same warning path when it is non-zero, distinguishing "not converged" from "no MMFF parameters".

### Verified but below the cap (`covalent_prep.py`)

- **`mk_prepare_ligand.py` runs with no timeout** (medium, confirmed) — `covalent_prep.py:148-153` calls `subprocess.run` without `timeout=`, so a wedged Meeko (Prody parsing a huge receptor, or a hung import) blocks the run thread forever while holding the station run lock, once per ligand. Add `covalent_prep.py:148` to the "No external-tool subprocess in the pipeline has a timeout" item above.
- **Conjugate SDF and PDBQT are named from the raw `ligand_name`** (low, confirmed in this file) — `:186-188` build three paths as `base_dir / f"{ligand_name}_covalent.*"` with no sanitisation; a library ligand name containing a separator or `..` writes outside `pdbqt_ligands/`. Whether such a name can be stored is an area-04 question (ligand import validation), so it is not claimed as reachable here.
- **The conjugate SDF is never invalidated on its own** (low, confirmed) — `build_conjugate_sdf` overwrites `{name}_covalent.sdf` on every miss, but nothing removes it when prep later fails, so the directory keeps a conjugate whose `.pdbqt` does not match it. Harmless while finding 11 stands, but it is the file finding 11's stale-reuse path leans on.

### Checked and found OK (`covalent_prep.py`)

- `stored_ligand_warhead`: the `(none)` choice really does stay empty on a missing key, `None`, blank or `"(none)"`, and `prepare_covalent_ligand_for_target:172-177` refuses rather than defaulting to acrylamide — no regression of that rule.
- The double `validate_covalent_residue` call at `:178-182` is redundant but correct: when the caller supplies `covalent_residue_type`, the second call does check the structure against it and raises on a mismatch, so a wrong `covalent_residue_type` in the target config cannot pass.
- Failure does not poison the cache: `.meta` is written only at `:217`, after Meeko returns, so a raising prep leaves the old key in place (the stale-file problem in finding 11 is the existence check, not the ordering).
- `build_conjugate_sdf` checks `MolFromSmiles` for `None` (`:92-94`) and treats a non-zero `EmbedMolecule` as fatal (`:101-102`); `build_conjugate_smiles` checks its own `MolFromSmiles` and the warhead substructure match.
- `detect_residue_type` over a multi-model (NMR) file returns the first model that has the chain, which matches how the rest of the pipeline treats model 1 as the receptor.

Dropped during verification (first pass): 0 (15 of 15 subagent findings held up; 2 full entries kept at "plausible" with the unproven step named, 1 below-cap item likewise)
Dropped during verification (covalent_prep.py pass): 0 — all five findings were traced in the code; two name an unproven step.

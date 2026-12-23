# Review 06 — Pipeline orchestration and run control

Area: `06-pipeline-orchestration` (see `docs/REVIEW_PROMPTS.md` §6). Review only; no source edited.

Files reviewed:
- `src/docking_pro/pipeline/orchestrator.py` — full
- `src/docking_pro/pipeline/pipeline_utils.py` — full (nothing major: argument-list subprocess calls only, no `shell=True`)
- `src/docking_pro/pipeline/receptor_paths.py` — full (nothing major)
- `src/docking_pro/pipeline/run_lock.py`, `cancel.py`, `dry_run.py`, `config_utils.py`, `run_defaults.py` — the first pass was stopped by an API safeguard before it finished these. **Completed in a follow-up pass (Opus 5, 2026-12-14)**, read directly without subagents; see the Progress section below. The four "not verified" lock leads from the first pass are now resolved into findings 7-10.

## Progress (follow-up pass, Opus 5)
- [x] `src/docking_pro/pipeline/run_lock.py` — read in full
- [x] `src/docking_pro/pipeline/cancel.py` — read in full
- [x] `src/docking_pro/pipeline/dry_run.py` — read in full
- [x] `src/docking_pro/pipeline/config_utils.py` — read in full
- [x] `src/docking_pro/pipeline/run_defaults.py` — read in full (nothing major; see note below)
- [x] 4 unverified lock leads from the first pass — verified (findings 7, 8, 9, 10)

Checked against `AUDIT_BACKLOG.md` (grepped for every file in this area). P3-015 (WONTFIX) is about `cancel.py` being cooperative-only for the UI, which is a different issue from findings 1 and 11. Finding 7 reopens P3-001 (`[FIXED v2026-07-07]`) for the in-process case, with current-code evidence; finding 12 is the unparseable-file case left open by P3-008 (`[FIXED]`). Nothing else matches a FIXED / ALREADY OK / WONTFIX item.

The findings format caps a review at 10; this file holds 13 because it covers two passes (1-6 from the first pass over `orchestrator.py`, 7-13 from this follow-up over the five previously blocked files). Nothing was dropped to fit the cap.

---

### 1. A cooperative cancel is swallowed as a per-target failure, so the run keeps going and never ends "cancelled"
- Where: src/docking_pro/pipeline/orchestrator.py:1253-1257 (per-target `except Exception`), :1375 (the `except PipelineCancelledError` that never sees it); src/docking_pro/pipeline/cancel.py:43
- Severity: high
- Trigger: the user or API cancels a docking job while target N is docking. `virtual_screening` (L1111) calls `check_cancelled()` (docking_engine.py:938) and raises `PipelineCancelledError`, which subclasses `Exception`.
  - The per-target `except Exception` catches it, logs "Target X failed and was skipped" and continues.
  - Every remaining target raises again immediately, because the flag is still set, and is swallowed the same way.
  - The run then goes on to RMSD, the report and archiving, and finalizes as `failed` or `completed_with_errors`.
  - The `cancelled` manifest, run-status and outcome path at L1375-1397 is never reached from docking.
- Evidence:
  - cancel.py:43 `class PipelineCancelledError(Exception):`
  - orchestrator.py:1253 `except Exception as exc:`
  - orchestrator.py:1256 `add_run_warning(f"Target {target_name} failed and was skipped: {exc}")`
  - orchestrator.py:1257 `continue`
  - orchestrator.py:1375 `except PipelineCancelledError as exc:`
- Confidence: confirmed (`grep` shows the orchestrator itself never calls `check_cancelled`; cancel is only raised from engine code, which runs inside the per-target `try` that starts at L998)
- Fix idea: add `except PipelineCancelledError: raise` ahead of the `except Exception` at L1253, and check the same in other broad `except` blocks inside the target loop.

### 2. Starting any new run marks a live run (older than 15 min) as failed on the same station
- Where: src/docking_pro/pipeline/orchestrator.py:541-558, called at :588 before `acquire_lock` at :598; src/docking_pro/workflow/run_manager.py:481-516
- Severity: high
- Trigger: run A holds the station lock and has been running for at least 900 s. Then a second `run_pipeline()` call is made (UI, API, batch chunk, or CLI `--dry-run`). `_sweep_startup_stale_runs()` runs before the lock check.
  - Because A's lock is active, `dead_run_id` stays `None`, and no `keep_run_id` is passed.
  - So `sweep_stale_in_progress_runs` fails every `in_progress` manifest older than 900 s, including A's live one. It calls `mark_run_failed`, which writes status `failed` and a `run_failed` audit event.
  - Only then does `acquire_lock` raise `PipelineLockError` for the second caller.
  - Run history shows A as failed while it is still docking, and the false audit event is permanent.
  - The other sweep caller (`sweep_interrupted_runs_all_stations`, run_manager.py:566-571) does pass `keep_run_id=_keep_run_id_from_active_lock()`. This one does not.
- Evidence:
  - orchestrator.py:546 `if lock and not is_lock_active():`
  - orchestrator.py:554-557 `return sweep_stale_in_progress_runs(stale_after_seconds=stale_after_seconds, dead_lock_pid=dead_pid, dead_lock_run_id=dead_run_id,)`
  - run_manager.py:510-511 `if started_at is None or (now - started_at) >= timedelta(...): should_fail = True`
  - run_manager.py:516 `mark_run_failed(run_dir, reason)`
- Confidence: confirmed
- Fix idea: pass `keep_run_id=_keep_run_id_from_active_lock()` (or skip the age-based sweep while a lock is active), or move the sweep after `acquire_lock` succeeds.

### 3. Redocking RMSD validation never runs: `NameError` on an undefined `receptor_info` is caught and logged
- Where: src/docking_pro/pipeline/orchestrator.py:1282 (loop variable bound at :1260; handler at :1285-1286)
- Severity: high (wrong results: validation metric silently missing)
- Trigger: any target with `native_ligand_resname` set, a raw PDB on disk, and a reference ligand (`*_ref` or `is_reference`) that docked. `receptor_info` is not defined anywhere in `orchestrator.py`, so the call raises `NameError`. The broad `except Exception` turns that into a warning in the log, `rmsd_results` stays empty, and the summary report has no RMSD.
- Evidence:
  - L1260 `for target_name, target_info in receptors_dict.items():`
  - L1282 `rmsd = calculate_docking_rmsd(..., native_chain=receptor_info.get("native_ligand_chain"), native_resnum=receptor_info.get("native_ligand_resnum"))`
  - L1285-1286 `except Exception as exc: logger.warning("RMSD failed for %s: %s", ligand_name, exc)`
- Confidence: confirmed (`grep receptor_info` matches only L1282)
- Fix idea: use `target_info`, and narrow the `except` so programming errors are not swallowed.

### 4. Uploaded custom receptors have no `pdb_id`, so the run hard-fails on them
- Where: src/docking_pro/pipeline/orchestrator.py:989 (outside the per-target `try` at :998) and :1262; src/docking_pro/api/setup_ligands_routes.py:707-718; src/docking_pro/pipeline/dry_run.py:256-259
- Severity: high
- Trigger: a user uploads a receptor PDB through the API. The upload route pops `pdb_id` and sets only `custom_pdb_path`, `source: upload` and `active: True`.
  - Dry-run then rejects the target with "missing pdb_id", so validated runs can never dock an uploaded receptor.
  - A run that skips validation raises `KeyError` at L989. That line is outside the per-target `try`, so the error goes to the outer handler and the whole run fails, including every other target.
  - Even with the L989 problem gone, L1262 raises `KeyError` after all docking has finished, so a completed run is discarded as failed.
- Evidence:
  - setup_ligands_routes.py:707-708 `for stale_key in ("pdb_id", ...): ... entry.pop(stale_key, None)`
  - setup_ligands_routes.py:718 `entry["custom_pdb_path"] = path`
  - dry_run.py:256-258 `pdb_code = str(target_info.get("pdb_id", "")).strip()` / `if not pdb_code: result.errors.append(f"Receptor {target_name}: missing pdb_id.")`
  - orchestrator.py:989 `pdb_code = target_info["pdb_id"]`
  - orchestrator.py:1262 `raw_pdb = rel("proteins", "raw", f"{target_info['pdb_id']}.pdb")`
- Confidence: **confirmed (traced 2026-12-23)**. Each step was already confirmed in the code — the follow-up pass re-read `dry_run.py:256-260` and confirmed the `continue` on "missing pdb_id" fires *before* `resolve_custom_receptor_pdb` at :269 would have found the upload.
  - The last unproven step — "every UI/API start path runs `validate_pipeline_config` first" — is now traced, and the answer is **no**. Enumerated over every caller of `run_pipeline` and every call site of `validate_pipeline_config`, then measured through the route. The UI validates at `ui/app.py:1400` and blocks the run (its only start call, `_start_pipeline_subprocess`, is at :1441 in the pass branch); the CLI `main()` validates at `orchestrator.py:1573` unless `--dry-run`; the batch queue, the API batch routes and the AWS Batch container all funnel through `_run_batch_queue_scoped` and validate per chunk at `queue_runner.py:337`. **`POST /jobs` validates only `if payload.run_validation` (`server.py:1461`)** — default `True`, both web clients send it explicitly, but client-settable under two names (`run_validation` and the legacy alias `validate`). `_run_pipeline_locked` validates only on its `dry_run` branch and returns there, so for a caller that opts out nothing validates at all. Measured: a config validation rejects returns 400 by default and `200 {"status":"queued"}` with either opt-out spelling.
  - **The finding's own either/or no longer applies**, which is why it is confirmed rather than reopened: the landed fix handles the pdb_id-less receptor on *both* routes, so an opted-out run loses that one target with a run warning instead of crashing. The dry run accepts `custom_pdb_path` (`dry_run.py:297-300`); the orchestrator raises a per-target `ValueError` inside the try (`orchestrator.py:1026-1028`).
  - Also checked and **not** a gate: `.dry_run_passed` is written by the UI and by `POST /jobs/dry-run`, but every read of it is for display (`ui/app.py:1129`, `components/onboarding.py:49`, `workspace_routes.py:819`). No start path refuses a run on it.
  - Repros: `tests/test_start_path_validation.py` (4 cases; needs `fcntl`, so they skip in plain mode).
- Fix idea: in `dry_run.py` and the orchestrator, accept `custom_pdb_path` in place of `pdb_id`; use `.get("pdb_id")` at L989/L1262; move L988-996 inside the per-target `try`.

### 5. In covalent mode, one ligand whose prep fails aborts the entire target, so no ligand is docked against it
- Where: src/docking_pro/pipeline/orchestrator.py:1086-1101 (per-ligand loop with no `try`), caught at :1253; src/docking_pro/pipeline/covalent_prep.py:96, :102, :156
- Severity: medium
- Trigger: a covalent run where one ligand's conjugate fails RDKit parsing or 3D embedding, or Meeko covalent prep fails. `prepare_covalent_ligand_for_target` raises `ValueError` or `RuntimeError`. The error leaves the ligand loop, so `virtual_screening` is never called for the target, and the whole target is recorded as "failed and was skipped" with zero results for every ligand. (Dry-run catches the warhead-is-none case at dry_run.py:378-381, but not embedding or Meeko failures, which only appear at runtime.)
- Evidence:
  - orchestrator.py:1086 `for ligand_name, smiles in flat_ligands.items():`
  - orchestrator.py:1093 `conjugate_paths[ligand_name] = prepare_covalent_ligand_for_target(`
  - covalent_prep.py:101-102 `if AllChem.EmbedMolecule(mol, params) != 0: raise ValueError(f"3D embedding failed ...")`
  - covalent_prep.py:156 `raise RuntimeError(f"Meeko covalent prep failed: {message}")`
- Confidence: confirmed
- Fix idea: wrap each per-ligand covalent prep in `try/except` (re-raising `PipelineCancelledError`), add a run warning, and drop that ligand from `conjugate_paths` and `needed_ligands`.

### 6. Ligand names are used as file names unchecked: path traversal from the add-ligands API into unlink and write calls
- Where: src/docking_pro/pipeline/orchestrator.py:866-875, :941; src/docking_pro/api/setup_ligands_routes.py:289, :924, :988 (sanitizer at :43-52, used only at :1340)
- Severity: high
- Trigger: an authenticated user calls the add-ligands route with a name such as `../../<other-station>/results/ligands/X`. `LigandAddEntry.name` only has a length limit, and this route only calls `.strip()`. The CSV-import route applies `_sanitize_ligand_name`; this one does not. On the next run, the orchestrator builds paths with `f"{name}.sdf"`, `.pdbqt`, `.prep_tool` and `.meta`. It unlinks the first three and writes `.meta` and the prepared files, all outside the station's ligand directories. Nothing in `orchestrator.py` or `dry_run.py` checks ligand names.
- Evidence:
  - setup_ligands_routes.py:289 `name: str = Field(min_length=1, max_length=120)`
  - setup_ligands_routes.py:924 `name = entry.name.strip()`
  - orchestrator.py:866 `cache_meta = ligand_cache_dir / f"{name}.meta"`
  - orchestrator.py:869-871 `for path in (ligand_sdf_dir / f"{name}.sdf", ligand_pdbqt_dir / f"{name}.pdbqt"): if path.exists(): path.unlink()`
- Confidence: confirmed. **The remaining step was traced 2026-12-23 and the guess in it was right.** Measured over the real functions, not read off the source: `../../../Victim/results/ligands/victim` passes `filter_ligands_pre_dock` undropped, becomes two keys through `expand_ligands_with_stereoisomers` (`…victim_R`, `…victim_S`), six through `expand_ligands_with_tautomers` (`…_taut_1..3` each), survives `dedupe_ligands_by_canonical_smiles`, and all six are still rejected by `is_safe_path_component`. Every expander builds its key as `f"{base_name}_…"`, so a traversal parent yields traversal children by construction — the suffix guess in the old wording holds. The orchestrator's guard therefore sees them, which is what makes it the right place for the check. Repro: `tests/test_path_containment.py::test_unsafe_ligand_name_survives_real_filtering_and_expansion` (protonation is driven through a stubbed `apply_dimorphite`, since Dimorphite-DL is absent in this checkout and that stage is otherwise a pass-through).
- Fix idea: apply `_sanitize_ligand_name` in the add route (`setup_ligands_routes.py:924`), and in the orchestrator reject any ligand or target name where `Path(name).name != name`.

### 7. Two runs in one API process both "hold" the station lock, and the first to finish releases it for the other
- Where: src/docking_pro/pipeline/run_lock.py:229-237; src/docking_pro/pipeline/orchestrator.py:598, :621; src/docking_pro/api/server.py:600, :817; src/docking_pro/api/batch_routes.py:454; src/docking_pro/batch/queue_runner.py:349
- Severity: high
- Trigger: the API process runs both the job worker thread (`server.py:817` -> `_worker_loop` -> `run_pipeline` at `server.py:600`) and a batch-queue thread (`batch_routes.py:454` -> `queue_runner.py:349` -> `run_pipeline`). Both call `acquire_lock(os.getpid(), ...)` with the **same** pid.
  - The second caller hits `FileExistsError`, then matches the `int(current["pid"]) == int(pid)` branch and returns as an "idempotent re-acquire", so two pipeline runs execute concurrently against one station's `results/`, `pdbqt_ligands/` and CSV merges.
  - Whichever run finishes first executes `release_lock(os.getpid())` in the orchestrator's `finally` (orchestrator.py:621); the pid matches, so the lock file is deleted while the other run is still going. A third run can then start as well.
  - Review 15 independently confirmed the re-entrancy from the other side: two batch queues on one station both hold the lock.
- Evidence:
  - run_lock.py:231 `if current and int(current.get("pid", -1)) == int(pid) and _is_lock_owner_alive(current):`
  - run_lock.py:237 `return`
  - orchestrator.py:598 `acquire_lock(os.getpid(), station_id, user=lock_user)`
  - orchestrator.py:621 `release_lock(os.getpid())`
- Confidence: confirmed (both in-process callers traced; the lock payload carries only pid, so same-process callers are indistinguishable)
- Reopens: P3-001 ("UI+API or UI+batch on one station can run concurrently"), tagged `[FIXED v2026-07-07]`. The fix closed the cross-process case only; the in-process case is live in the current code.
- Fix idea: key the lock on an owner token (pid + thread id, or a per-run uuid written by the acquirer and required by `release_lock`), and make re-acquire succeed only for the exact same owner token.

### 8. `update_lock_run_id` truncates the lock file in place, so a concurrent start can read it as empty and steal a live lock
- Where: src/docking_pro/pipeline/run_lock.py:264-268 (also `_write_lock_payload` at :182-183, used at :236); orchestrator.py:755; run_lock.py:119-129, :229-246
- Severity: high
- Trigger: run A is active and reaches `update_lock_run_id(os.getpid(), run_id)` (orchestrator.py:755), which does a plain `write_text` — truncate, then write — on the live lock file. If another process calls `acquire_lock` inside that window:
  - `os.link` fails with `FileExistsError` (the file exists, zero-length).
  - `read_lock()` returns `None` because `json.loads("")` raises `JSONDecodeError`.
  - Both `current and ...` guards are false, so control falls through to `path.unlink()` and a retry, which succeeds — the second caller takes the lock while A still holds it, and A's own `release_lock(os.getpid())` later deletes the second run's lock.
  - The same non-atomic rewrite is used at :236 when refreshing the `user` field during a re-acquire.
  - Note the acquire path itself was deliberately made atomic (temp file + `os.link`, see the comment at :216-222); these two writers bypass that.
- Evidence:
  - run_lock.py:268 `lock_path().write_text(json.dumps(current, sort_keys=True), encoding="utf-8")`
  - run_lock.py:183 `lock_path().write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")`
  - run_lock.py:125-126 `except (OSError, json.JSONDecodeError): return None`
  - run_lock.py:240-246 `# Stale lock ... try: path.unlink() ... continue`
- Confidence: confirmed from the code (every step traced); the window is short, so it is timing-dependent in practice.
- Fix idea: rewrite the lock through a temp file plus `os.replace`, and treat an unparseable lock file as "busy, retry" rather than "stale, delete".

### 9. Stale-lock reclaim deletes whatever file is present, so two reclaimers can both end up holding the lock
- Where: src/docking_pro/pipeline/run_lock.py:229-246
- Severity: medium
- Trigger: a lock left by a dead pid (crash, container restart) while two callers start at once.
  - Both read the stale payload and agree it is dead.
  - Caller A unlinks it, loops, and publishes its own lock with `os.link` — A now holds a *valid* lock.
  - Caller B, still in its first iteration, calls `path.unlink()` without re-reading, deleting **A's fresh lock**; B then links successfully and also believes it holds the lock.
  - Result: two concurrent runs on one station after any crash-recovery start, with no error on either side. `_MAX_RECLAIM_ATTEMPTS` does not help — each caller succeeds on its own second attempt.
- Evidence:
  - run_lock.py:230 `current = read_lock()`
  - run_lock.py:238-239 `if current and _is_lock_owner_alive(current): raise PipelineLockError(current) from None`
  - run_lock.py:242-246 `try: path.unlink() except OSError: pass` / `continue`
- Confidence: confirmed from the code (the unlink is unconditional and uses no identity from `current`); timing-dependent in practice.
- Fix idea: reclaim by `os.replace`-ing a fresh payload only when the on-disk file still matches the stale one (compare inode/mtime or the payload bytes), or hold a separate `flock` over the reclaim.

### 10. `clear_stale_lock` releases without a pid, deleting a lock acquired in the meantime
- Where: src/docking_pro/pipeline/run_lock.py:337-342, :271-282, :321; src/docking_pro/ui/app.py:502-503; src/docking_pro/api/workspace_routes.py:765
- Severity: medium
- Trigger: `clear_stale_lock()` reads the lock, finds its owner dead, then calls `release_lock()` with **no pid**, which unlinks unconditionally — the owner check at :275-278 is skipped entirely. Any run that acquires the lock between the aliveness check and the unlink loses it, and a later start is then granted while that run is still docking. Callers are on request paths that can run at any time: the Streamlit refresh handler (`run_lock.py:321`, `ui/app.py:503`) and the workspace route at `workspace_routes.py:765`.
  - `ui/app.py:502` widens it further: `release_lock(getattr(proc, "pid", None))` passes `None` when `proc` is absent, so that call also deletes whatever lock exists, including another user's live one on the same station.
- Evidence:
  - run_lock.py:341-342 `if not _is_lock_owner_alive(current): release_lock()`
  - run_lock.py:275-278 `if pid is not None: current = read_lock(); if current and int(current.get("pid", -1)) != int(pid): return`
  - ui/app.py:502 `release_lock(getattr(proc, "pid", None))`
- Confidence: confirmed for the code path; the race window is small, but the `ui/app.py:502` `None` case needs no race at all.
- Fix idea: pass the dead owner's pid — `release_lock(current.get("pid"))` — and make `release_lock(None)` a no-op instead of an unconditional delete.

### 11. A redock-validation request on the API thread clears the running job's cancel flag and detaches its docking subprocess
- Where: src/docking_pro/pipeline/cancel.py:35-40, :68-82, :161-175; src/docking_pro/api/setup_ligands_routes.py:752-758; src/docking_pro/validation/receptor_validation.py:656-664; src/docking_pro/api/server.py:759, :1389-1396; src/docking_pro/pipeline/docking_engine.py:62, :76
- Severity: high
- Trigger: a docking job is running in the API worker thread while any user calls the redock-validation route (`POST .../redock`) on the same API process. That route runs on a FastAPI request thread, outside `batch_cancel_scope`, and calls `clear_cancel()` before validating.
  - `clear_cancel()` clears the process-wide `_cancel_event` **and** sets `_active_proc = None`. The flags are per-process, not per-run, so this is the *same* state the running docking job uses.
  - Lost cancel: if the user cancelled that job a moment earlier, `cancel_job` has already written `status="cancelled"` and marked the run manifest cancelled (server.py:1389-1396), but the next `check_cancelled()` inside the run now returns normally. The run keeps docking and writing into a run folder reported as cancelled, and keeps the station lock, with no way to cancel it again except restarting the API.
  - Detached subprocess: with `_active_proc` reset to `None`, a later `request_cancel()` — including the graceful-shutdown path at server.py:759 — no longer terminates the live Vina/GNINA worker, so the subprocess survives the "cancel" and runs to its own timeout.
  - The same single slot is also overwritten the other way: the redock path calls `virtual_screening` on the request thread, so `_run_python_worker` does `register_subprocess(proc)` (docking_engine.py:62) for the redock worker — `request_cancel()` for the docking job then kills the redock worker instead — and its `finally: clear_subprocess()` (docking_engine.py:76) wipes whichever proc is registered at that moment.
- Evidence:
  - cancel.py:35-38 `_cancel_event = threading.Event()` / `_active_proc: Popen | None = None`
  - cancel.py:80-82 `_cancel_event.clear()` / `with _proc_lock: _active_proc = None`
  - setup_ligands_routes.py:758 `clear_cancel()`
  - receptor_validation.py:664 `clear_cancel()`
  - cancel.py:127-130 `with _proc_lock: proc = _active_proc` / `if proc is not None and proc.poll() is None: terminate_subprocess_tree(proc)`
- Confidence: confirmed (both call sites are on request threads; `_in_batch_scope()` is false there, so they take the docking-flag branch)
- Not the same as P3-015 (`[WONTFIX]`), which is about cancel not crossing the UI parent/subprocess boundary; this is corruption of the in-process cancel state that P3-015 says *does* work.
- Fix idea: key cancel state per run/job (a dict of run_id -> event and registered procs) instead of module globals, and have the redock path use its own scope rather than clearing the docking-job flag.

### 12. A malformed PDB makes dry-run raise instead of reporting an error — HTTP 500 on the validate/submit routes
- Where: src/docking_pro/pipeline/dry_run.py:95-96, :150-151, :179-181, :315, :443, :447-454; src/docking_pro/api/server.py:1034-1039; src/docking_pro/pipeline/orchestrator.py:1480
- Severity: medium
- Trigger: any receptor PDB that Biopython cannot parse (truncated or hand-edited coordinate lines). Two realistic sources: a file pre-staged by hand under `proteins/raw/` — which `dry_run.py:291-293` explicitly tells air-gapped installs to do — and ensemble member PDBs extracted from a user-uploaded ZIP, which `extract_ensemble_zip` stores without checking the contents.
  - `_validate_required_hbond_residues` (:95-96) and `detect_metal_ions_in_pdb` (:150-151) call `PDBParser().get_structure(...)` with no guard, and are invoked at :315 and :319-326 for the primary receptor and at :443 and :447-454 for every ensemble member.
  - The grid-box call right above them *is* wrapped (`except Exception` at :309-310), so the same bad file is reported as a validation error there and as a crash here.
  - `_validate_job_payload` (server.py:1034-1039) has no handler around `validate_pipeline_config`, so the dry-run and job-submit routes return 500 with a stack trace instead of a 400 listing the bad file; the CLI preflight at orchestrator.py:1480 ends in a traceback rather than "Preflight validation failed".
- Evidence:
  - dry_run.py:96 `structure = parser.get_structure("x", str(raw_pdb))`
  - dry_run.py:150-151 `parser = PDBParser(QUIET=True)` / `structure = parser.get_structure("x", str(pdb_path))`
  - dry_run.py:309-310 `except Exception as exc:` / `result.errors.append(f"{target_name}: grid box calculation failed — {exc}")`
  - server.py:1037 `result = validate_pipeline_config(config, enable_flexible=payload.enable_flexible)`
- Confidence: plausible. Traced end to end except one step: that a realistic truncated PDB makes `PDBParser(QUIET=True)` raise rather than warn (it does raise `PDBConstructionException` on unparseable coordinate fields; not reproduced here because this pass runs no code).
- Related to P3-008 (`[FIXED]`), which fixed the *missing-file* crash on the same code path; the unparseable-file case was not covered.
- Fix idea: wrap the two parser calls the way the grid-box call is wrapped and append a validation error, and add an `except Exception -> HTTPException(400)` around `validate_pipeline_config` in `_validate_job_payload`.

### 13. Concurrent station-config writes lose each other's edits (read-modify-write with no lock)
- Where: src/docking_pro/pipeline/config_utils.py:242-254, :257-271, :78-100; src/docking_pro/api/setup_ligands_routes.py:55-73 (`_load_master` / `_save_master`)
- Severity: medium
- Trigger: two API requests that edit the same station's library at once — e.g. a CSV ligand import and a receptor upload, or two users adding ligands. FastAPI serves them on separate threads in one process.
  - Each does `load_master_config(station_id)` -> mutate the whole dict in memory -> `save_master_config(...)`. There is no lock, no file lock and no version/mtime check anywhere on this path (`grep` for `Lock()`/`flock`/`fcntl` in the route module and `station_io.py` finds none).
  - `save_config` makes each individual write atomic (temp file + `os.replace`), which prevents a torn file but not a lost update: whoever writes second replaces the whole document, so the other request's ligands or receptor entry vanish silently while its HTTP response reports success.
  - `save_master_config` also writes two files in sequence (`config_master.yaml`, then `config.yaml` from `build_active_config`), so an interleaving or a crash between them leaves the active-only `config.yaml` — the file a run actually loads — inconsistent with the master.
- Evidence:
  - config_utils.py:253-254 `save_config(master_path, config)` / `save_config(root / "config.yaml", build_active_config(config))`
  - config_utils.py:266-271 `disk = load_master_config(sid)` / `disk["ligands"] = master["ligands"]` / `save_master_config(disk, sid)`
  - setup_ligands_routes.py:59 `return dict(load_master_config(station_id))`
- Confidence: confirmed from the code (no serialization on the path); which pair of requests collides is timing-dependent.
- Fix idea: serialize station-config mutations behind a per-station lock (file lock, so it also holds across processes), or re-read and merge under that lock before writing.

---

Dropped during verification: 0 in the first pass (all 6 orchestrator-side candidates confirmed or kept as plausible with the missing step stated); 3 in the follow-up pass (see "Considered and dropped" below).

### Resolution of the first pass's "not verified" lock leads
All four were re-read against `run_lock.py` in this follow-up pass and are now findings, not leads:
- same-pid re-acquire -> **finding 7** (confirmed; cross-referenced with review 15, which saw the same re-entrancy from two batch queues on one station)
- stale-lock reclaim without re-check -> **finding 9** (confirmed from the code; the unlink uses no identity from the payload it just read)
- `clear_stale_lock` releasing with no pid -> **finding 10** (confirmed; `ui/app.py:502` passes `None` with no race needed)
- `update_lock_run_id` rewriting in place -> **finding 8** (confirmed; an empty read is treated as a stale lock and reclaimed)
None dropped.

### Considered and dropped in the follow-up pass
- **Dry-run ignores `skip_pre_dock_filter`.** `validate_pipeline_config` has no such parameter and always previews the pre-dock filter (`dry_run.py:477-496`), so it could block a run that would not filter. Dropped: no caller reaches it — `skip_pre_dock_filter=True` comes only from batch resume (`batch_routes.py:465`), which never runs with `dry_run=True`, and `batch_routes.py:395-400` uses the same keys and defaults as `orchestrator.py:688-693`.
- **`is_process_alive` on Windows.** `os.kill(pid, 0)` terminates the target process on Windows rather than probing it. Dropped: the backend ships only in the Linux container (`open.bat` starts Docker and the desktop app only attaches to the API), and `run_lock.py`'s `/proc` helpers already assume Linux.
- **Dry-run ligand counts overstate the run.** The preview (`dry_run.py:477-520`) does not apply `dedupe_ligands_by_canonical_smiles`, which the run does (`orchestrator.py:725`). Dropped: dedupe only removes duplicates, so it cannot turn a passing dry-run into a failing run or vice versa — a count-display difference only.

### Nothing major found
- `src/docking_pro/pipeline/run_defaults.py` — defaults are merged user-wins (`merge_run_defaults:66-77`), and the one silent downgrade (`effective_enable_plip` returning False on a non-PLIP tier, :108-109) is handled by the caller: `orchestrator.py:661-678` turns `post_dock_enforce_hbond` off rather than enforcing an H-bond filter with no interaction data.
- `src/docking_pro/pipeline/cancel.py` — the signalling itself is sound: `_signal_process_tree:92-105` refuses to `killpg` its own process group, and workers are spawned with `start_new_session=True`, so Vina/GNINA children are included. The problem is the shared module state (finding 11).

# Review 02: API server core, jobs, uploads, backups, SDK

Area: `02-api-core` (see `docs/REVIEW_PROMPTS.md` §2). Review only; no source files were changed.

Files reviewed:
- `src/docking_pro/api/server.py`
- `src/docking_pro/api/job_store.py`
- `src/docking_pro/api/upload_limits.py`
- `src/docking_pro/api/react_static.py`
- `src/docking_pro/api/product_routes.py`
- `src/docking_pro/api/backup_routes.py`
- `src/docking_pro/paths.py`
- `sdk/python/src/arene/` (`__init__.py`, `_http.py`, `client.py`, `exceptions.py`, `job.py`)

Checked and found nothing major:
- `react_static.py`: absolute paths are rejected, and `resolve()` plus `is_relative_to(dist)` confines paths.
- `product_routes.py`: outbound URLs come from config only, and the routers are mounted with `auth_fn=_auth`.
- The SDK retries only GETs and maps every non-2xx response to a typed exception. `Job.wait()` has no default timeout, but the server only writes known terminal statuses, so it has no reachable infinite loop.
- Rate-limit map: capped at 2048 keys.
- Job routes: they call `verify_and_resolve_api_caller` and `_assert_job_owner`.

---

### 1. Station context writes the process-global env var, which `get_active_station()` reads first, so concurrent jobs and requests resolve paths into the wrong station (reopens P3-019)
- Where: src/docking_pro/paths.py:47-55, 58-75. Concurrent callers: src/docking_pro/api/server.py:578 (worker running a job), :1279 (`/jobs/dry-run`), :705, :722, :740, :1404, :1458; backup_routes.py:154.
- Severity: high
- Trigger: the API worker is running a docking job for station X inside `active_station_context(X)`. Meanwhile any sync request, such as `POST /jobs/dry-run` for station Y or a backup, enters `active_station_context(Y)`. That sets `os.environ["DOCKING_PRO_STATION"]="Y"`, and because `get_active_station()` checks the env var before the ContextVar, every `rel()` call in the running job now returns `workspaces/Y/...`. Job X then reads inputs from station Y and writes outputs into it, which is cross-station data corruption. Overlapping exits also restore a stale `prev_env`, which leaves a station pinned process-wide.
- Evidence:
  ```
  env_station = os.environ.get("DOCKING_PRO_STATION")
  if env_station:
      return env_station
  station = _active_station_var.get()
  ...
  os.environ["DOCKING_PRO_STATION"] = station_id
  ```
  The P3-019 regression test is now marked `xfail` with the reason "active_station_context also sets the process-global DOCKING_PRO_STATION, which get_active_station reads before the per-thread ContextVar" (tests/test_paths_station_isolation.py:25-29).
- Confidence: confirmed. The code logic was traced, and the regression test admits the race. The exact concurrent call pair in production comes from the worker thread plus the threadpool request paths listed above.
- Fix idea: read the ContextVar first and stop mutating `os.environ` in `active_station_context`/`set_active_station`; pass `DOCKING_PRO_STATION` explicitly in the env of any subprocess that needs it.

### 2. Upload size caps run only after the whole multipart body has been received and spooled, and before auth
- Where: src/docking_pro/api/upload_limits.py:51-103. Callers include batch_routes.py:293-304, setup_ligands_routes.py:640/840/1201 and results_export_routes.py:965/1027/2212.
- Severity: high
- Trigger: an unauthenticated client POSTs a multi-GB multipart file to, for example, `/stations/x/batch/csv/parse`. FastAPI resolves the `File(...)` parameter before the handler body runs, so Starlette parses the whole body and spools the file to a temp file with no limit. Only after that does `auth_fn(x_api_key)` run, followed by `read_upload_capped`. A few concurrent requests fill the temp or data disk, after which job-store writes (`JobStoreWriteError`) and runs fail. `_content_length()` reads the multipart *part* headers, which clients almost never send, so the early 413 is effectively dead code. There is no request-body-size middleware in server.py and no proxy limit in the repo.
- Evidence:
  ```
  raw = headers.get("content-length") or headers.get("Content-Length")   # part headers, normally absent
  ...
  file: UploadFile = File(...),        # batch_routes.py, parsed before the body runs
  caller = auth_fn(x_api_key)          # inside the handler body
  ```
- Confidence: confirmed for ordering and missing limits. The disk-exhaustion impact depends on the temp volume size.
- Fix idea: add ASGI middleware that rejects requests by request `Content-Length` and a running byte count before form parsing, and move auth into a `Depends` so it runs before the body is parsed.

### 3. Each open SSE `/jobs/{id}/events` stream ties up a threadpool thread for up to an hour, so a handful of clients can freeze all sync routes
- Where: src/docking_pro/api/server.py:1222-1251
- Severity: high
- Trigger: `event_stream` is a sync generator, so Starlette runs every `next()` call in the shared anyio threadpool (default 40 threads). Each call blocks in `time.sleep(1)`. About 40 concurrently open streams on long docking jobs (browser tabs, SDK watchers, or one caller opening them) occupy every worker thread. `/health`, `/jobs`, `/jobs/{id}` and all `def` workspace routes then hang. Each tick also takes `_jobs_lock` and may read the store files from disk.
- Evidence:
  ```
  def event_stream():
      deadline = time.time() + 3600
      while time.time() < deadline:
          with _jobs_lock:
              job = _jobs.get(job_id) or store_get_job(job_id)
          ...
          time.sleep(1)
  return StreamingResponse(event_stream(), media_type="text/event-stream")
  ```
- Confidence: confirmed (Starlette `iterate_in_threadpool` behaviour for sync iterators).
- Fix idea: make the generator `async` with `await asyncio.sleep(1)` and fetch the job via `run_in_threadpool`, plus cap concurrent streams per caller and globally.

### 4. Cancel acts on a stale status snapshot and sets a process-global cancel flag, so it can relabel a finished job as cancelled or cancel a different job
- Where: src/docking_pro/api/server.py:1356-1396; worker: :588-600, :689-690; pipeline/cancel.py:35, :120-126 (`_cancel_event` is a single module-level `threading.Event`)
- Severity: high
- Trigger, path A: job B reads as `running` at :1357, and the lock is released. B completes before :1389, which then overwrites `completed` with `status="cancelled"`, so `/results` returns 409 for a finished job. `request_cancel()` then sets the global event. If the worker has already dequeued job C and passed `clear_cancel()` (:599), C, possibly another user's job, is cancelled.
- Trigger, path B: a job is `queued` in the store but not in this process's queue (reload mode with `recover_jobs=False`, or a second API process on the same workspace). `cancel_queued` returns None, the code falls through, and `request_cancel()` cancels whatever job is currently running.
- Evidence:
  ```
  with _jobs_lock:
      job = _jobs.get(job_id) or store_get_job(job_id)
  ...
  if _current_job_id == job_id or status in {"running", "queued"}:
      if status == "running":
          _set_job_fields(job_id, cancel_requested=True, status="cancelled", pipeline_status="cancelled")
      ...
      request_cancel()
  ```
- Confidence: plausible. Path A needs a narrow completion-time race, and path B needs a store or queue mismatch. Both control flows were traced.
- Fix idea: under `_jobs_lock`, re-read the status and require `_current_job_id == job_id` before writing `cancelled` or calling `request_cancel()`, and never overwrite a terminal status.

### 5. Backup filename has one-second resolution, so concurrent backups write the same zip and a station-scoped caller can be served another caller's install-wide zip
- Where: src/docking_pro/api/backup_routes.py:162-165, 201-215
- Severity: medium
- Trigger: two `POST /ui/backup-projects` requests land in the same second, either a double-click or a scoped Chemist plus an Admin under RBAC. Both compute `arene-projects-<YYYYmmdd_HHMMSS>.zip` and both `ZipFile(dest, "w")` the same file with no lock. The download is then truncated or corrupt. If the Admin's full-scope write finishes last, the Chemist's `FileResponse(dest)` streams other stations' data, which bypasses `backup_station_scope`.
- Evidence:
  ```
  stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
  dest = dest_dir / f"arene-projects-{stamp}.zip"
  with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
  ...
  return FileResponse(dest, media_type="application/zip", ...)
  ```
- Confidence: confirmed (deterministic name collision, no lock). The cross-scope leak needs same-second timing.
- Fix idea: write to a unique temp name (uuid) and `os.replace` it to a unique final name, serialize backups with a lock, and serve the caller's own path.

### 6. Failed or partial backup zips stay on disk, are reported as the latest good backup, and are never pruned
- Where: src/docking_pro/api/backup_routes.py:56-72 (latest by mtime), 165-177 (no cleanup on error), 163 (no retention anywhere)
- Severity: medium
- Trigger, partial file: `zf.write` raises mid-archive, for example ENOSPC or a Windows `PermissionError` on a file held open by another process. A partial `arene-projects-*.zip` is left behind, and `GET /ui/backup-status` then reports `exists: True` with its timestamp, so the admin believes a valid backup exists. A Chemist's station-filtered backup is also reported as the install backup.
- Trigger, growth: every POST leaves a full copy of `workspaces/`, `runs/` and `results/` in `<root>/backups` permanently. Repeated backups on a long-running server fill the disk, which breaks runs and DB writes.
- Evidence:
  ```
  for path in folder.glob("arene-projects-*.zip"):
      if latest is None or path.stat().st_mtime > latest.stat().st_mtime:
          latest = path
  ```
  There is no `try`/`unlink` around the `ZipFile` block (:165-177), and a repo-wide grep finds no other `arene-projects-` deletion.
- Confidence: confirmed (code path). The failure trigger depends on an environment error.
- Fix idea: write to `*.zip.partial` and rename on success, deleting it on failure. Record the scope in the sidecar so status counts only full backups, and keep the newest N backups.

### 7. One job-store write error in the worker's error path kills the worker thread, so all queued jobs stall
- Where: src/docking_pro/api/server.py:679-687 (`_execute_job` except), 799-808 (`_worker_loop` except), 477-484; job_store.py:248-255 (`JobStoreWriteError`)
- Severity: medium
- Trigger: a station's `.api_jobs.json` cannot be written (disk full or read-only dir) while a job fails. `_execute_job`'s handler calls `_set_job_fields`, which raises. `_worker_loop`'s handler calls `_set_job_fields` again, which raises again with no guard, so the exception exits `while True` and the daemon thread dies. Queued jobs for every station stay `queued` until a new submit happens to call `_ensure_worker`, and `temp_config` is leaked.
- Evidence:
  ```
  except Exception as exc:
      _set_job_fields(
          job_id,
          status="failed",
  ...
      Path(temp_config).unlink(missing_ok=True)
  ```
- Confidence: plausible. The control flow is confirmed; the trigger needs a store write failure.
- Fix idea: wrap the worker's error-path `_set_job_fields` and unlink in try/except that logs and continues.

### 8. The in-memory `_jobs` dict is never pruned, so memory and lock hold time grow without bound in a long-running server
- Where: src/docking_pro/api/server.py:80, 477-484; job_store.py:136-150, 243 (TTL prune applies to disk only); the only `_jobs.pop` is the submit rollback at server.py:1343
- Severity: medium
- Trigger: every `POST /jobs` keeps its full record, including `request.ligands` (potentially thousands of SMILES), in `_jobs` forever. `_queue_position` and `/jobs/active` scan all of `_jobs` under `_jobs_lock` on every poll. Over weeks of uptime, memory and the lock's critical section keep growing. Jobs already expired from disk also stay readable from memory.
- Evidence:
  ```
  _jobs: dict[str, dict[str, Any]] = load_jobs()
  ...
  job.update(fields)
  _jobs[job_id] = job
  upsert_job(job_id, job)
  ```
- Confidence: confirmed
- Fix idea: apply the same TTL prune to `_jobs` (for example inside `_set_job_fields`), or evict terminal jobs from memory once persisted.

### 9. `GET /jobs/{id}/results` returns the raw job error in `warning`, bypassing the error redaction applied by `/jobs/{id}` and SSE (N-009 gap)
- Where: src/docking_pro/api/server.py:1483-1484; compare :288-290 and :1238-1243
- Severity: medium
- Trigger: redaction is active (RBAC on, or `DOCKING_PRO_API_REDACT_JOBS=1`), and a job ends `completed_with_errors` with an error string containing SMILES or absolute paths. `GET /jobs/{id}` scrubs that error, but `GET /jobs/{id}/results` returns it verbatim.
- Evidence:
  ```
  if job_status == "completed_with_errors":
      payload["warning"] = job.get("error") or "Pipeline completed with errors"
  # vs. sanitized["error"] = _redact_error_text(error, _known_smiles_from_job(job))
  ```
- Confidence: confirmed
- Fix idea: run the warning through `_redact_error_text(..., _known_smiles_from_job(job))` when `_api_redact_enabled()`.

### 10. Job-store exception handlers return absolute server paths and OS error text to API callers
- Where: src/docking_pro/api/server.py:1143-1149; job_store.py:41-44, 252-254
- Severity: medium
- Trigger: a corrupt or unwritable station store during submit or cancel returns a 503 response whose `detail` holds the full store path, for example `/app/workspaces/<station>/.api_jobs.json ... set aside as ...corrupt.<ts>`, along with the OS error. That discloses the install root and station directory layout to any authenticated caller, contrary to the path-scrubbing policy (N-009).
- Evidence:
  ```
  return JSONResponse(status_code=503, content={"detail": str(exc)})
  f"The job store {path} is corrupt, so no job was started.{moved} "
  f"The job store {path} could not be written ({exc.strerror or exc}). "
  ```
- Confidence: confirmed
- Fix idea: return a generic 503 message (at most the station id) and log the full path server-side.

---

Dropped during verification: 0. Two backup findings were merged into #6. The SDK notes (`Job.wait()` with no default timeout, a cosmetic timeout message) were not reported because they have no reachable major impact.

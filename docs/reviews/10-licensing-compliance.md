# Review — area 10: Licensing, compliance, cloud

Files reviewed: `src/docking_pro/licensing/{license_manager,tier,tier_manager}.py`, `src/docking_pro/compliance/{audit_events,audit_trail,retention}.py`, `src/docking_pro/compliance/pack/{__init__,esign,evidence,iqoq,retention_policy}.py`, `src/docking_pro/cloud/{aws_batch,job_submitter,usage_stats}.py`.

## Progress
- [x] reviewed src/docking_pro/licensing/license_manager.py
- [x] reviewed src/docking_pro/licensing/tier.py
- [x] reviewed src/docking_pro/licensing/tier_manager.py
- [x] reviewed src/docking_pro/compliance/audit_events.py
- [x] reviewed src/docking_pro/compliance/audit_trail.py
- [x] reviewed src/docking_pro/compliance/retention.py
- [x] reviewed src/docking_pro/compliance/pack/__init__.py
- [x] reviewed src/docking_pro/compliance/pack/esign.py
- [x] reviewed src/docking_pro/compliance/pack/evidence.py
- [x] reviewed src/docking_pro/compliance/pack/iqoq.py
- [x] reviewed src/docking_pro/compliance/pack/retention_policy.py
- [x] reviewed src/docking_pro/cloud/aws_batch.py
- [x] reviewed src/docking_pro/cloud/job_submitter.py
- [x] reviewed src/docking_pro/cloud/usage_stats.py

## Findings

### 1. Purging audit events archives at most 10,000 rows but deletes every matching row
- Where: src/docking_pro/compliance/pack/retention_policy.py:336-385; audit_events.py:98-109, 131-145; db/workspace_db.py:737-749
- Severity: critical
- Trigger: `purge_old_audit_events(days)` runs when more than 10,000 events are older than the cutoff (a busy site, or the first purge after months). The archive comes from `export_audit_events_bytes`, which goes through `list_verified_audit_events(limit=10_000)`, so only 10,000 rows are written. `delete_audit_events_before` then deletes **all** rows before the cutoff. Every row past 10,000 is permanently lost, and the result still reports the full count as deleted.
- Evidence:
  - `rows = query_audit_events_before(cutoff_iso)` (all rows, used only for `matched` and the fallback)
  - `payload = export_audit_events_bytes(end=cutoff_iso, fmt="jsonl")` → `list_verified_audit_events(...)` with `limit: int = 10_000`
  - `deleted = delete_audit_events_before(cutoff_iso)` → `"DELETE FROM audit_events WHERE created_at < ?"`
- Confidence: confirmed
- Fix idea: Build the archive from the unlimited `rows`, verifying each one. Check that the archived count equals `matched`, then delete only the archived row ids.

### 2. The retention purge deletes e-signature records (`esign.jsonl`)
- Where: src/docking_pro/compliance/retention.py:28, 220-244; compliance/pack/esign.py:50, 246
- Severity: high
- Trigger: A run is e-signed, which appends to `<run>/esign.jsonl`. Later the run gets purged by `DOCKING_PRO_RETENTION_DAYS` or the retention policy. `esign.jsonl` is not in the preserve list, so it is unlinked along with the bulk artifacts, and the run's signature records (Part 11 evidence) are gone for good.
- Evidence:
  - `_PRESERVED_FILENAMES = frozenset({"manifest.json", "config_snapshot.yaml", "audit.jsonl"})`
  - `if item.name in _PRESERVED_FILENAMES: continue`
  - `item.unlink(missing_ok=True)`
- Confidence: confirmed
- Fix idea: Add `esign.jsonl` to `_PRESERVED_FILENAMES`, or better, import the filename constant from `esign.py`.

### 3. A legal hold fails open: an unreadable or corrupt hold file, or any error in the check, lets held runs be purged
- Where: src/docking_pro/compliance/pack/retention_policy.py:121-132; compliance/retention.py:32-40
- Severity: high
- Trigger: `legal_holds.json` is half-written, holds bad JSON, or is briefly locked (an OSError from antivirus or a Windows share lock). `_load_holds_unlocked` returns `[]`, and `_is_on_legal_hold` returns `False` on any exception. Every held run then counts as eligible and its artifacts are deleted.
- Evidence:
  - `except (OSError, json.JSONDecodeError) as exc: logger.warning(...); return []`
  - `except Exception as exc:  # noqa: BLE001 — hold check must not break retention` … `return False`
- Confidence: confirmed
- Fix idea: When the hold file exists but can't be read, or the check raises, abort the purge (fail closed) instead of treating the run as "not held".

### 4. AWS Batch results are never uploaded, so a successful job is reported as failed or imports stale local results
- Where: src/docking_pro/cloud/aws_batch.py:196-224, 262-272; batch/queue_runner.py:497-513
- Severity: high
- Trigger: An AWS job SUCCEEDS. The worker (`queue_runner --s3-input-prefix`) downloads its inputs, runs, and writes results only inside its container; nothing in the repo uploads them. The poller then calls `import_results_from_s3(bucket, <input prefix>)`, which downloads only `ligands.csv` and `batch_config.yaml` into the station's `results/`. If there's no local `batch_results.csv`, the job comes back `failed: S3 import failed`. If an older one exists, the job is reported `completed` with that unrelated CSV as its `results_path`. This is the N-015 stale-results problem again on the AWS path.
- Evidence:
  - queue_runner: `download_s3_prefix(args.s3_input_prefix, work)` … `return _run_from_paths(...)` (no upload)
  - `import_results_from_s3(bucket, prefix)` (the prefix comes from the *input* `s3_prefix`)
  - `batch_csv = results_dir / "batch_results.csv"` / `if not batch_csv.is_file(): raise FileNotFoundError(...)`
- Confidence: plausible (unproven: whether the deployed job-definition image wraps the command with its own upload; nothing in the repo does)
- Fix idea: Have the worker upload its results to `<prefix>/output/`, and import only from that per-job prefix into a per-job directory.

### 5. The "customer build" licensing marker is found through the runtime `DOCKING_PRO_ROOT` env var, so the customer can bypass it (reopens H-06 / P4-001)
- Where: src/docking_pro/licensing/license_manager.py:75-97, 338-345; paths.py:18-23; Dockerfile:132; docker-compose.customer.yml:29-31, 84-86
- Severity: high
- Trigger: In the customer compose file, set `DOCKING_PRO_ROOT` to any directory without the marker, for example `/app/workspaces`, and drop `DOCKING_PRO_DEPLOY=customer` / `DOCKING_PRO_USE_PREBUILT`. `_is_customer_build()` reads `get_project_root()/.docking_pro_build_mode` and returns False, so `is_production_deploy()` is False. Then `DOCKING_PRO_TIER=enterprise` is honored without a key, and HMAC keys are accepted again (signed with the default dev secret). That is exactly the bypass the H-06 build marker was meant to close.
- Evidence:
  - `marker = get_project_root() / _BUILD_MODE_MARKER_FILENAME`
  - paths.py: `env_root = os.environ.get("DOCKING_PRO_ROOT")` / `return Path(env_root).resolve()`
  - `if is_production_deploy(): return None` / `return _verify_hmac(decoded)`
  - Dockerfile: `RUN echo "${DOCKING_PRO_BUILD_MODE}" > /app/.docking_pro_build_mode`
- Confidence: confirmed
- Fix idea: Read the marker from a fixed absolute path, or from a constant baked into the package at build time, and never resolve it through `DOCKING_PRO_ROOT`.

### 6. "Refresh all cloud jobs" re-syncs completed jobs over the station's current results
- Where: src/docking_pro/cloud/job_submitter.py:381-405, 120-150
- Severity: high
- Trigger: An admin runs refresh-all after the user has produced newer local batch results. Every record is polled again, including those already `completed`. For each one, `sync_cloud_batch_results` `copy2`s that job's `batch_results.csv` and poses over `results/batch_results.csv` and `results/docked_poses/<receptor>/`. The AWS path likewise re-imports into `results/`. The newest results are silently replaced by whichever completed job sorts last.
- Evidence:
  - `for path in sorted(jobs_dir.glob("*.json")):` … `status = poll_cloud_job(record)` (no skip for terminal status)
  - `if source_csv.is_file(): shutil.copy2(source_csv, batch_csv)`
  - `shutil.copy2(path, dest_poses / path.name)`
- Confidence: confirmed
- Fix idea: Skip records already in a terminal status during refresh, and sync results into a per-job directory instead of the shared station CSV.

### 7. The tenant's license key is sent in plaintext in AWS Batch container overrides
- Where: src/docking_pro/cloud/aws_batch.py:39-66, 126
- Severity: high
- Trigger: Any AWS submission while `DOCKING_PRO_LICENSE_KEY` is set. The key goes into `containerOverrides.environment`. Anyone in the AWS account with `batch:DescribeJobs` can read it in plaintext, and so can the console and CloudTrail SubmitJob records. AWS keeps those after the job ends.
- Evidence:
  - `_TIER_ENV_VARS = ("DOCKING_PRO_TIER", "DOCKING_PRO_LICENSE_KEY", ...)`
  - `overrides.append({"name": name, "value": value})`
  - `*_tier_environment_overrides(),`
- Confidence: confirmed
- Fix idea: Pass the key through the job definition's `secrets` (a Secrets Manager or SSM ARN), or as a short-lived signed tier token, not as a raw env override.

### 8. The e-signature digest covers a PDF that is never delivered
- Where: src/docking_pro/compliance/pack/esign.py:378-419, 282-294
- Severity: medium
- Trigger: `sign_audit_certificate(fmt="pdf")` hashes `unsigned` (from `export_audit_certificate_pdf_bytes`) and then throws it away. It returns `_embed_esign_pdf(record)`, a separately rebuilt PDF built from a second audit-trail load. The stored `artifact_sha256` therefore matches no bytes the user holds. If `audit.jsonl` changes between the two loads, the signed PDF can show different data from what was hashed. The signature isn't verifiably bound to the delivered content.
- Evidence:
  - `digest = compute_artifact_sha256(unsigned)`
  - `signed_bytes = _embed_esign_pdf(record)`
  - docstring: "``record.artifact_sha256`` is the digest of the *unsigned* certificate PDF"
- Confidence: plausible (unproven: that regenerating the unsigned PDF is non-deterministic, e.g. fpdf2's creation date; the hash/delivery mismatch itself is confirmed)
- Fix idea: Hash the content actually delivered (or a canonical text body that is embedded in it), and build both from a single audit-record load.

### 9. Audit-trail verification checks only the last line and doesn't bind the record to the run requested
- Where: src/docking_pro/compliance/audit_trail.py:221-252
- Severity: medium
- Trigger: (a) Truncating the newest lines of `audit.jsonl` leaves an older line that still verifies, so the certificate and e-sign use a stale record. (b) Copying run A's `audit.jsonl` into run B's folder makes `load_audit_trail_verified("B")` pass, so B's certificate and e-signature carry A's data. Requires write access to the run folder, which is the tampering this check exists to catch.
- Evidence:
  - `envelope = json.loads(text.splitlines()[-1])`
  - `_verify_record(record, str(signature or ""))`
  - `return record` (no `record["run_id"] == run_id` / station check)
- Confidence: confirmed
- Fix idea: Require `record.run_id` and `record.station_id` to match the request, and chain lines (a previous-HMAC field) so truncation and reordering are detected.

### 10. Cloud job IDs have one-second resolution, so concurrent submissions overwrite each other
- Where: src/docking_pro/cloud/job_submitter.py:36-42, 208-209
- Severity: medium
- Trigger: Two submissions with the same backend and ligand count in the same second, e.g. a double-click, two API clients, or two stations sharing `DOCKING_PRO_CLOUD_OUT`. Both get `batch_<ts>_<n>_<backend>`, the same `job_dir` (`exist_ok=True`), the same S3 prefix and the same `cloud_jobs/<id>.json`. One job runs on the other's inputs, and the first job's `aws_job_id`/`slurm_id` metadata is overwritten, so it drops out of tracking.
- Evidence:
  - `job_id = f"batch_{int(time.time())}_{len(ligands)}_{backend}"`
  - `job_dir.mkdir(parents=True, exist_ok=True)`
  - `metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")`
- Confidence: confirmed
- Fix idea: Add a uuid4 suffix to `job_id` and create `job_dir` with `exist_ok=False`.

Not included (confirmed, but lower impact than the 10 above): `usage_stats._is_stale_cloud_job` counts never-polled `submitted` jobs as "stale", so `queue_depth` under-reports new jobs until they are first polled (usage_stats.py:51-58).

Dropped during verification: 6 (license expiry vs. clock rollback, treated as an offline-design limit; non-atomic writes of cloud-job metadata, never shown to tear; HMAC not covering DB `created_at`/`event_type`, which needs DB write access; the IQ/OQ legal-hold check not exercising a real purge, a test-quality issue; IQ/OQ and evidence temporarily patching `audit_trail.rel` for the whole process, which wasn't shown to run beside live requests; the Enterprise key with an `academic` tier env, which the subagent itself ruled out)

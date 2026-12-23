# Review 11 — Integrations and workflow

Area: `src/docking_pro/integrations/` (incl. `eln/`), `src/docking_pro/workflow/`, `src/docking_pro/library_presets/`

Files reviewed: all of `integrations/` (url_safety, webhooks, pubchem, eln/*) in the first pass; all of `workflow/` and `library_presets/` in a second pass (read directly on Opus 5, no subagents — the safety filter that stopped the first attempt did not recur). Every file in the area is now reviewed.

Known-issue check (AUDIT_BACKLOG): none of the findings below matches a FIXED/ALREADY OK/WONTFIX item. N-008 (webhook signing) and NEW-005 (webhook retries) are different issues. P3-019 is not re-investigated.

## Progress

Subagent A (integrations):
- [x] reviewed integrations/url_safety.py
- [x] reviewed integrations/webhooks.py
- [x] reviewed integrations/pubchem.py
- [x] reviewed integrations/eln/__init__.py, base.py
- [x] reviewed integrations/eln/config.py
- [x] reviewed integrations/eln/dispatch.py
- [x] reviewed integrations/eln/payload.py
- [x] reviewed integrations/eln/benchling.py
- [x] reviewed integrations/eln/cdd.py
- [x] reviewed integrations/eln/dotmatics.py

Subagent B (workflow + library_presets):
- [x] reviewed workflow/__init__.py (Opus 5)
- [x] reviewed workflow/cache_fingerprint.py (Opus 5)
- [x] reviewed workflow/cache_manager.py (Opus 5)
- [x] reviewed workflow/complexity_estimate.py (Opus 5) — no major issues
- [x] reviewed workflow/duplicate_ligands.py (Opus 5) — no major issues (`canonicalize_smiles` keeps stereo, so enantiomers are not collapsed)
- [x] reviewed workflow/pre_dock_filter.py (Opus 5) — no major issues (SA/PAINS gates fail open, which is intended)
- [x] reviewed workflow/pharmacophore_filter.py (Opus 5)
- [x] reviewed workflow/ensemble_io.py (Opus 5)
- [x] reviewed workflow/results_policy.py (Opus 5)
- [x] reviewed workflow/results_view.py (Opus 5)
- [x] reviewed workflow/run_manager.py (Opus 5)
- [x] reviewed workflow/station_io.py (Opus 5) — zip-slip guard at :49-64 is sound
- [x] reviewed library_presets/__init__.py, catalog.py, loader.py (Opus 5) — no major issues (preset ids are dict-validated before any path use; CSVs are packaged, not user data)

## Findings

### 1. Webhook POST follows redirects with no url_safety check (SSRF)
- Where: src/docking_pro/integrations/webhooks.py:290-298 (URL source: 155-171, per-station `workflow.webhook_url`)
- Severity: high
- Trigger: The configured webhook endpoint answers 307 or 308 with `Location: http://169.254.169.254/...` (or another internal host). requests follows the redirect and re-POSTs the signed payload there. The pinned SNI adapter is mounted only for `https://`, so an `http://` redirect target is resolved and connected to normally. url_safety is checked only on the first hop.
- Evidence:
  ```
  session = _requests.Session()
  if use_sni_adapter:
      session.mount("https://", _SNIHostAdapter(original_host))
  session.post(post_url, data=body.encode("utf-8"), headers=headers, timeout=_POST_TIMEOUT_S,
  ).raise_for_status()
  ```
- Confidence: confirmed (requests follows redirects on `Session.post` by default)
- Fix idea: Pass `allow_redirects=False` and treat any 3xx response as a failed delivery.

### 2. ELN pushes follow redirects; CDD forwards its API token to the redirect host
- Where: src/docking_pro/integrations/eln/cdd.py:292-301; benchling.py:156, 212; dotmatics.py:184; url_safety.py:120-131
- Severity: high
- Trigger: The ELN base URL (or a compromised or misconfigured vendor host) answers 30x with a Location on another host. requests follows it with no url_safety check. On a host change requests strips only `Authorization`, so CDD's custom `X-CDD-Token` header is sent to the new host (credential leak + SSRF). Benchling (Basic auth) and Dotmatics (Bearer) lose their credentials on the redirect, but the request still reaches the unvalidated target. The ELN senders also validate with `allow_unresolved_https=True` and do no resolve-and-pin step, so a DNS-rebinding name passes (plausible).
- Evidence:
  ```
  response = requests.post(url, json=body,
      headers={"X-CDD-Token": api_key, ...},
      timeout=_POST_TIMEOUT_S,)
  ```
  (no `allow_redirects=False` in any ELN call)
- Confidence: confirmed for redirects; plausible for DNS rebinding (it needs an attacker-controlled DNS name configured as the base URL)
- Fix idea: Use `allow_redirects=False` on every ELN call, validate at send time with `allow_unresolved_https=False`, and reuse the webhook resolve-and-pin session.

### 3. The url_safety blocklist misses IPv4-mapped IPv6 addresses (and `::`, NAT64, and others)
- Where: src/docking_pro/integrations/url_safety.py:10-22, 30-31, 89-96
- Severity: medium
- Trigger: A webhook or ELN URL `https://[::ffff:10.0.0.5]/` or `https://[::ffff:169.254.169.254]/`, or a hostname whose AAAA record is `::ffff:127.0.0.1`. `IPv6Address in IPv4Network` is always False, so the URL is accepted and the connection reaches the IPv4 target. HTTPS certificate verification limits this to internal services whose certificate is valid for that address, which is why it is medium and not high. Combined with #1 or #2, plain `http` targets are also reachable.
- Evidence:
  ```
  def ip_is_blocked(ip): return any(ip in network for network in _BLOCKED_NETWORKS)
  ipaddress.ip_network("::1/128"), ipaddress.ip_network("fc00::/7"), ipaddress.ip_network("fe80::/10"),
  ```
  Verified locally: `ip_address('::ffff:10.0.0.5') in ip_network('10.0.0.0/8')` → `False`.
- Confidence: confirmed (the check bypass; the actual connection was not exercised)
- Fix idea: Unwrap `ip.ipv4_mapped` (and NAT64/6to4) before checking, and reject anything that is not `ip.is_global`, or that is multicast, unspecified or reserved.

### 4. Secret webhook URLs (Slack/Teams tokens in the path) are written to logs
- Where: src/docking_pro/integrations/webhooks.py:298, 318-331; also 169, 246, 366
- Severity: medium
- Trigger: A Slack incoming-webhook URL `https://hooks.slack.com/services/T../B../<secret>` returns 4xx/5xx. The message of the `HTTPError` raised by `raise_for_status()` contains `for url: <full URL>`. The worker logs `exc` up to 3 times per run. Rejected or unsafe URLs are also logged in full.
- Evidence:
  ```
  logger.warning("Webhook delivery attempt %d/%d failed for run %s: %s — retrying in %.1fs", ..., exc, delay)
  logger.warning("Webhook URL rejected (invalid or unsafe): %s", raw_url)
  raise ValueError(f"Webhook URL became unsafe at send time: {webhook_url}")
  ```
- Confidence: confirmed (secret reaches the logs; who can read the logs was not checked)
- Fix idea: Log only the scheme and host, and the exception type and status code, never the full URL or `str(exc)`.

### 5. An ELN push for a run with no archived CSVs sends the live `results/` hits under that run's ID
- Where: src/docking_pro/integrations/eln/payload.py:251-262 (with `_resolve_run_dir` at 166-190)
- Severity: medium
- Trigger: The run folder has no `*_screening_results.csv`. Examples: a run with zero scored ligands, an archive copy that failed and was only logged, or a manual push of an older run. `_iter_screening_csvs` then falls back to `results/docked_poses` and `results/`, the shared and cumulative live results. Those ligands are pushed to Benchling, CDD or Dotmatics labeled with this `run_id`, which writes wrong records to the ELN.
- Evidence:
  ```
  from_run = _collect_csvs([run_dir / "docked_poses", run_dir])
  if from_run:
      return from_run
  ...
  return _collect_csvs([rel("results", "docked_poses"), rel("results")])
  ```
- Confidence: plausible (unproven step: that live `results/` holds other runs' rows when this run's folder has none; it is a shared cache under the default additive results policy)
- Fix idea: If a run directory was resolved, never fall back to live `results/`; push run metadata only, or report "no hits".

No issues: pubchem.py has a fixed host, URL-encodes the query, sets `allow_redirects=False`, rejects 3xx, and caps the timeout at 30s. Every outbound call in scope sets a timeout.

Dropped during verification: 0

---

## Findings — second pass (`workflow/`, `library_presets/`; read directly on Opus 5)

Listed in file order rather than severity order. By severity: high — 6, 7, 8, 12; medium — 9, 10, 11, 13, 14, 15, 16.

### 6. Cache clear deletes files outside the station and mass-deletes poses: ligand name is never sanitized
- Where: src/docking_pro/workflow/cache_manager.py:68-125, 128-170 (names used raw in `rel(...)` and `glob.glob`); caller src/docking_pro/api/setup_ligands_routes.py:1381-1399 (`body.ligand_ids` is not checked against `library_ids`)
- Severity: high
- Trigger: `POST /stations/{id}/ligands/cache/clear` with `{"ligand_ids": ["../../other_station/pdbqt_ligands/compound"], "clear_input": true}` → `rel("pdbqt_ligands", "../../other_station/pdbqt_ligands/compound.pdbqt")` resolves outside the station and `Path(path).unlink()` deletes it. With `{"ligand_ids": ["*"], "clear_docked": true}` the pose glob `results/docked_poses/*/*_*_docked.pdbqt` matches every pose of every ligand for every target and all of them are deleted in one call. Names from a CSV ligand upload reach the same code through the UI (ui/app.py:3062).
- Evidence:
  ```
  ("Input PDBQT", rel("pdbqt_ligands", f"{ligand_name}.pdbqt")),
  for pose_path in sorted(glob.glob(str(rel("results", "docked_poses", "*", f"{ligand_name}_*_docked.pdbqt")))):
  ...
  Path(path).unlink()
  ```
  and in the route: `targets = [str(x).strip() for x in (body.ligand_ids or []) if str(x).strip()]` (no membership test against `library_ids`, unlike `body.all`)
- Confidence: confirmed (traced route → `clear_ligand_cache` → `unlink`; deletion is limited to `.pdbqt`/`.sdf`/`.meta` names only because those are the suffixes appended)
- Fix idea: Reject any name that is not in the station master library, and in any case escape glob metacharacters (`glob.escape`) and require the resolved path to stay under the station root before unlinking.
- Cross-ref: reviews 04 and 06 report the unsanitized name on the *add*-ligand path; this is the same name on the *delete* path.

### 7. `ARCHIVE_ROOT` is bound at import, so "fresh start" archives land in the wrong station
- Where: src/docking_pro/workflow/cache_manager.py:17, 46-65; `rel()` at src/docking_pro/paths.py:118-123; callers src/docking_pro/workflow/results_policy.py:39, src/docking_pro/api/setup_ligands_routes.py:1453-1455, src/docking_pro/ui/app.py:169,3127
- Severity: high
- Trigger: `rel()` resolves against *whatever station is active when it is called*, but `ARCHIVE_ROOT` is a module-level constant evaluated once at import. The API imports `docking_pro.workflow` (via `results_policy`) before any station is selected, so `ARCHIVE_ROOT` is `<project_root>/results/archive`; the UI imports it at module load (app.py:169) for the same result. Afterwards, running a `fresh_start`/`archive` policy inside station B collects station B's CSVs (`find_archivable_results()` calls `rel()` live, so those *are* station-scoped) and `shutil.move`s them into the project-root archive — or, if the first import happened inside `active_station_context(A)`, into station A's archive. The station's results vanish from the station and reappear under another root, where its own history view will not find them.
- Evidence:
  ```
  ARCHIVE_ROOT = rel("results", "archive")
  ...
  archive_dir = ARCHIVE_ROOT / archive_name
  for src in find_archivable_results():            # rel() called live -> current station
      relative = src_path.relative_to(_workspace_root())
      dest = archive_dir / relative
      shutil.move(str(src_path), str(dest))
  ```
- Confidence: confirmed (the mismatch between the import-time constant and the live `rel()` calls is in the code; which root wins depends on import order, both are wrong for at least one station)
- Fix idea: Replace the constant with a function `_archive_root() -> Path: return rel("results", "archive")`, called inside `archive_previous_results()`.

### 8. Chain-qualified required residue is satisfied by *any* contact on that chain (filter keeps ligands that lack the required H-bond)
- Where: src/docking_pro/workflow/pharmacophore_filter.py:101-109 (contradicting the documented behaviour at :46-51); reached from src/docking_pro/pipeline/orchestrator.py:1190-1201 and src/docking_pro/ui/components/results_filters.py:90
- Severity: high
- Trigger: `required_hbond_residues: "A:217"` with `post_dock_enforce_hbond` on. A pose whose only PLIP H-bond is `A:99` produces `found_keys = {"A:99"}`; the `any(...)` test hits `k.startswith("A:")`, so the token is treated as satisfied and the ligand is kept as a hit. The suffix branch is wrong the same way: `ASP1217` satisfies a requirement for residue 217, and `ASP217` satisfies `A:17`. In the results-table filter path the same rows are shown as matching the pharmacophore.
- Evidence:
  ```
  if any(
      (
          k == f"{chain}:{resnum}"
          or k.startswith(f"{chain}:")
          or (re.match(r"^[A-Z]{3}\d+$", k) and k.endswith(str(resnum)))
      )
      for k in found_keys
  ):
      continue
  ```
- Confidence: confirmed (the two over-broad disjuncts are unconditional; `found_keys` holds other residues of the same chain whenever the pose has any chain-qualified contact)
- Fix idea: Drop the `startswith` disjunct and replace the suffix test with an exact `^[A-Z]{3}0*<resnum>$` match, i.e. compare the parsed residue number, not a string suffix.

### 9. The post-dock H-bond filter reads the cumulative station-wide PLIP profile with no run scoping
- Where: src/docking_pro/workflow/pharmacophore_filter.py:122-126, 148 (`match.iloc[-1]`); caller src/docking_pro/pipeline/orchestrator.py:1191-1192 (`plip_df = pd.read_csv(rel("results","interaction_profile.csv"))`); `match_plip_rows` at src/docking_pro/pipeline/analysis.py:370-405 filters on Ligand and Receptor only
- Severity: medium
- Trigger: `results/interaction_profile.csv` accumulates across runs (additive is the default results policy) and carries no run id, so `_plip_row_for_ligand` can return a row written by an *earlier* run of the same ligand/target — a different box, exhaustiveness or receptor conformer. If PLIP produced no row for the current run (PLIP failed, pose count 0, or `plip_max_poses` exhausted) the stale row decides whether the ligand is kept, so a ligand can be reported as satisfying a pharmacophore it does not satisfy in this run. Conversely, when the profile is missing entirely every ligand is judged against `"None"` and the whole target's hit list is emptied.
- Evidence:
  ```
  def _plip_row_for_ligand(plip_df, ligand_id, target_name):
      match = match_plip_rows(plip_df, ligand_id, target_name or None)
      if match.empty: return None
      return match.iloc[-1].to_dict()
  ```
  and `match_plip_rows` has no `Run_ID`/timestamp predicate.
- Confidence: confirmed. **Settled 2026-12-23 — and the unproven step's premise was wrong.** There is no "appended after": neither CSV ever holds two rows for one (receptor, ligand). The profile writer drops the pair's older row before concatenating (`analysis.py`, both merge modes) and `drop_old_rows_sharing_parent` does the same for screening results, which `docking_engine` then re-sorts by `best_affinity` — so row position carries no run information at all and "is the current row last?" cannot be asked. The real window is the opposite one: when this run writes **no** row for the pose (PLIP skipped it, unsupported elements, no poses), the earlier run's row is the *only* row, and `iloc[-1]` returned it.
- Fix idea: Pass the current `run_id`/`run_timestamp` down and select the PLIP row for this run only; treat "no PLIP row for this run" as an explicit error rather than as "no contacts".
- Fix landed, then completed 2026-12-23: run scoping went in with the PR 17 group, but it was conditional on the profile carrying a `run_id` column — and `plip_backfill` wrote rows without one, so a profile it created (or any profile predating the fix) fell straight back to `iloc[-1]`. Three changes close it: the reader treats a requested run id with no column to match as "not scored" (`pharmacophore_filter._plip_row_for_ligand`); the backfill stamps each row with the run that produced the pose, read from the pose's own screening row (`docking_engine` writes `run_id` there); and `find_missing_plip_jobs` no longer lets an earlier run's `ok` row suppress a backfill this run needs. Repro: `tests/test_analysis_filters_pr17.py::test_profile_without_a_run_id_column_is_not_trusted` and the four `run_id` tests in `tests/test_plip_backfill.py`.

### 10. An ensemble ZIP upload deletes the existing ensemble before it is validated
- Where: src/docking_pro/workflow/ensemble_io.py:45-62
- Severity: medium
- Trigger: A target already has a valid 10-frame ensemble. A user uploads a ZIP that is corrupt, or holds 1 PDB, or 25 PDBs. `shutil.rmtree(dest)` has already run by the time `zipfile.ZipFile(...)` raises `BadZipFile` or the member-count checks raise `ValueError`, so the old frames are gone and the error surfaces as "upload failed". The config still lists `ensemble_members`, so the next run fails at `resolve_ensemble_member_path` with `FileNotFoundError` instead of running.
- Evidence:
  ```
  dest = ensemble_dir(target_name)
  if dest.exists():
      shutil.rmtree(dest)
  dest.mkdir(parents=True, exist_ok=True)
  ...
  with zipfile.ZipFile(io.BytesIO(upload_bytes)) as archive:
      ...
      raise ValueError(f"Ensemble ZIP must contain at least {MIN_ENSEMBLE_MEMBERS} PDB files ...")
  ```
- Confidence: confirmed
- Fix idea: Open and validate the archive first, extract into a sibling temp dir, then swap it into place (`os.replace`) and only then remove the old directory.
- Also here (same file, lower severity): only the *compressed* upload size is capped (:38-43); `shutil.copyfileobj` writes the decompressed members with no limit, so 20 highly compressible PDBs can fill the station disk.

### 11. Configured `ensemble_members` paths are never confined to the station
- Where: src/docking_pro/workflow/ensemble_io.py:85-101; writer src/docking_pro/api/setup_ligands_routes.py:562-563 (`entry["ensemble_members"] = list(body.ensemble_members)`, no validation)
- Severity: medium
- Trigger: `PATCH`/`POST` the receptor entry with `{"ensemble_members": ["C:/Users/.../other_station/proteins/clean/secret.pdb"]}` or `["../../station_b/proteins/ensemble/t/frame_001.pdb"]`. `resolve_ensemble_member_path` accepts the first branch for any absolute path that is a file, and the `rel(str(member))` branch follows `..` out of the station root. The run then docks against — and copies pose/receptor artifacts derived from — another station's (or any readable) PDB, bypassing station isolation.
- Evidence:
  ```
  path = Path(member)
  if path.is_file():
      return path.resolve()
  candidate = rel(str(member))
  if candidate.is_file():
      return candidate.resolve()
  ```
- Confidence: confirmed for the resolver; **the end-to-end leak was traced 2026-12-23 and is closed — no frame content reaches an output file.** `ensemble_member_path` refuses the member before it is opened, so nothing is read to leak. Two details found while tracing, both of which look like holes and are not: `member_frame_label` is `sanitize_station_id(member_path.stem) or member_path.stem`, and that `or` fallback is **dead code** — `sanitize_station_id` ends in `cleaned or "Station"` and so never returns a falsy value. Measured over hostile stems (`..`, `.`, `...`, `" "`), every label comes back `Station`, so no separator or dot reaches the output filenames built from it. It would become a real hole if `sanitize_station_id` were ever changed to return `""`. And the orchestrator creates the target's own output folder (`results/docked_poses/<target>`, named from the guarded target name) at :1030, *before* the ensemble block at :1043 — so "reaches no output file" means no member is read and nothing is written from the planted path, not that a refused run leaves no directory behind.
- Fix idea: Require every member to resolve under `ensemble_dir(target_name)` and reject anything else.

### 12. API shutdown marks *other processes'* running docks as failed and deletes their Vina maps
- Where: src/docking_pro/workflow/run_manager.py:533-586 (`keep_live_lock_owner=False` → `keep_run_id=None`, `stale_after_seconds=0`), 389-439 (`_finalize_run_terminal`), 442-455 (`cleanup_temp_vina_maps`); caller src/docking_pro/api/server.py:771-774
- Severity: high
- Trigger: A dock is executing — started from the Streamlit UI, the desktop app, or a second API process — while the API server is restarted or stopped. The shutdown hook calls `sweep_interrupted_runs_all_stations(interrupted, keep_live_lock_owner=False)`, which walks *every* station with a 0-second staleness threshold and no `keep_run_id`, so each live `in_progress` manifest is rewritten as `failed`, a `run_failed` audit event is recorded and a "failed" webhook is delivered for a run that is still docking and will later write `completed` over it. Each of those `mark_run_failed` calls also ends in `cleanup_temp_vina_maps()`, which `shutil.rmtree`s that station's `results/vina_maps` while the live run is reading those maps.
- Evidence:
  ```
  keep_run_id = (_keep_run_id_from_active_lock() if keep_live_lock_owner else None)
  found = sweep_stale_in_progress_runs(stale_after_seconds=0, keep_run_id=keep_run_id)
  ```
  and in `_finalize_run_terminal`: `manifest["status"] = status ... write_run_manifest(path, manifest)` then `cleanup_temp_vina_maps()`
- Confidence: confirmed for the status/webhook/audit effect; plausible for the map deletion corrupting the in-flight dock (depends on whether Vina still reads the map files at that moment)
- Fix idea: Always honour the live lock owner (never pass `keep_live_lock_owner=False` while any lock is active), and only sweep runs whose owning PID is gone; don't call `cleanup_temp_vina_maps()` from the sweep path at all.
- Also here (medium): `_finalize_run_terminal` rewrites the status unconditionally, so a cancel that arrives after the run finished (src/docking_pro/api/server.py:1407, src/docking_pro/ui/app.py:3627) turns a `completed` manifest into `cancelled`/`failed` and fires a webhook saying so. It should only act on an `in_progress` manifest.

### 13. `archive_run_outputs` copies the whole cumulative results tree into the run folder, so a run's "immutable" artifacts contain other runs' data
- Where: src/docking_pro/workflow/run_manager.py:589-641 (esp. 630-639)
- Severity: medium
- Trigger: Under the default `additive` results policy, `results/docked_poses/`, `results/interaction_profile.csv` and `results/admet_profile.csv` accumulate across runs. At the end of run B, `archive_run_outputs` copies that entire tree into `runs/run_B/` — poses and PLIP/ADMET rows produced by run A land inside run B's archive, which the run-history and comparison views, the ELN payload builder and exports then read as run B's output.
- Evidence:
  ```
  poses_src = rel("results", "docked_poses")
  if poses_dst.exists(): shutil.rmtree(poses_dst)
  shutil.copytree(poses_src, poses_dst)
  ```
- Confidence: confirmed (the copy is unconditional and unfiltered; `results/` is cumulative unless the policy is `fresh`/`replace_run`)
- Fix idea: Copy only rows/files whose `run_id` matches this run (poses by the ligand/target set of this run), or snapshot from the run-scoped output dir instead of `results/`.

### 14. `replace_run` deletes poses of unrelated ligands whose names share a prefix
- Where: src/docking_pro/workflow/results_policy.py:105-114 (pattern at :108)
- Severity: medium
- Trigger: The library holds both `lig` and `lig_analog`. A `replace_run` run that re-docks `lig` globs `results/docked_poses/<target>/lig_*_docked.pdbqt`, which also matches `lig_analog_<target>_docked.pdbqt`, and unlinks it. `lig_analog` is not part of this run, so its screening CSV row is kept (the row filter uses parent-id resolution, not the glob), leaving a hit whose pose file no longer exists — pose viewer and pose export then fail for it. A ligand name containing a glob metacharacter widens the match further.
- Evidence:
  ```
  for pattern in (
      rel("results", "docked_poses", target_name, f"{ligand_name}_{target_name}_docked.pdbqt"),
      rel("results", "docked_poses", target_name, f"{ligand_name}_*_docked.pdbqt"),
  ):
      for pose_path in glob.glob(str(pattern)):
          Path(pose_path).unlink(missing_ok=True)
  ```
- Confidence: confirmed (the second pattern is a bare prefix glob; the CSV row filter at :95 uses `resolve_parent_ligand_id`, which does not treat `lig_analog` as a child of `lig`)
- Fix idea: Enumerate the pose files from the CSV rows being removed (or from the known enumerant ids), and `glob.escape` the name before globbing.

### 15. Station export builds the entire station in memory, so one request can OOM the API process
- Where: src/docking_pro/workflow/station_io.py:163-180 (`io.BytesIO` + `path.read_bytes()` per file); route src/docking_pro/api/results_export_routes.py:2182-2207 (returns the bytes as a `Response` body)
- Severity: medium
- Trigger: `GET /stations/{id}/export.zip` on a station holding a real campaign (docked poses, `vina_maps`, figures — easily several GB). Every file is read whole into memory, appended to an in-memory ZIP buffer, then `buffer.read()` copies the archive again and FastAPI holds the result as a response body, so peak RSS is roughly two to three times the station size. The API process is the same one running docking jobs, so an OOM kill takes in-flight runs with it. No tier or permission check bounds the station's size, and nothing streams.
- Evidence:
  ```
  buffer = io.BytesIO()
  with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
      for path in root.rglob("*"):
          archive.writestr(str(path.relative_to(root)), _read_export_payload(path))
  buffer.seek(0)
  return buffer.read()
  ```
- Confidence: confirmed (everything is in-memory; the exact multiplier depends on compression)
- Fix idea: Write the archive to a temp file with `ZipFile.write()` and return a `FileResponse`/streaming response.
- Also here (lower severity): `import_station_zip` caps only the *compressed* upload (`station_zip_max_bytes()`, default 500 MB) and then `shutil.copyfileobj`s each member with no limit, so a crafted archive can fill the workspaces volume; this path is Admin-gated when RBAC is active. Station exports also carry `config.yaml`, which holds the per-station `workflow.webhook_url` — a Slack/Teams URL with its secret token travels inside the backup.

### 16. "Comparable" results scope silently falls back to every run when the selected run has no rows
- Where: src/docking_pro/workflow/results_view.py:83-98
- Severity: medium
- Trigger: The Results tab is in the default `comparable` scope and the selected (or latest) run produced no rows in the table being shown — a run that failed after docking, a target with no hits, or a table like ADMET that the run did not populate. `scoped.empty` is true, so `working` stays the *whole* additive frame; the scope then keeps whichever `param_fingerprint` happens to sit in the last row. The banner still reads "comparable row(s) from one parameter fingerprint", but the rows come from an older run with different docking parameters, and are presented as the ranking.
- Evidence:
  ```
  scoped = working[working["run_id"].astype(str) == str(run_id)]
  if not scoped.empty:
      working = scoped
  ...
  target_fp = str(fps.iloc[-1])
  return working[working[fp_col].astype(str) == target_fp]
  ```
- Confidence: confirmed (the fallback is the `if not scoped.empty` guard; `filter_dataframe_by_scope` fails closed for `latest`/`selected` but not for `comparable`)
- Fix idea: When a run id is in hand and its subset is empty, return the empty frame (fail closed) as the `latest` branch already does.

Dropped during verification (second pass): 3 — a config-type crash in `complexity_estimate.py` (`int()` on a non-numeric `max_tautomers`), stereo collapse in `dedupe_ligands_by_canonical_smiles` (`Chem.MolToSmiles` keeps stereo, so enantiomers are not merged), and `n_ligands` metadata drift in `library_presets/catalog.py` (cosmetic).

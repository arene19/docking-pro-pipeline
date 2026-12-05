# Batch 25 — Categorized Fix Prompts

Paste each category block into an agent chat (or run sequentially). After all categories land, append **Batch 25** to `AUDIT_BACKLOG.md` and tag rows `[FIXED v2026-07-09 — Batch 25]`.

Source audit: third-pass findings NEW-001–NEW-011 + OPEN-P2-007 / OPEN-P5-008 / OPEN-P4-012 / OPEN-P10-06 / OPEN-P12-001.

---

## Category A — API integrity (P1)

```text
Fix Arene Docking Batch 25 Category A (API integrity). Repo: docking_pro_pipeline.

### NEW-001 — REST_API gate on job read/SSE
In `src/docking_pro/api/server.py`, `Feature.REST_API` is checked on POST /jobs, POST /jobs/dry-run, and GET /jobs/{id}/results/screening, but NOT on:
- GET /jobs/{job_id}
- GET /jobs/{job_id}/results
- GET /jobs/{job_id}/events

Add the same check (403 "REST API requires Pro tier") to those three handlers, matching screening.

### NEW-002 — Job results summary fail-closed
In `get_job_results`, when `run_id` is set, do NOT fall back to `results/docking_summary_report.txt`. If `runs/{run_id}/docking_summary_report.txt` is missing, return 404. Only use the station-wide path when the job has no `run_id` (legacy).

### Tests
- Academic (or REST_API disabled) client: GET status/results/events → 403
- Completed job with run_id but only station-level summary → 404
- Completed job with per-run summary → 200 (existing behavior)

Update any tests that relied on the station-wide fallback for run-scoped jobs.
Do not reopen N-001–N-019. Minimal diffs only.
```

---

## Category B — Cancel / run provenance (P1)

```text
Fix Arene Docking Batch 25 Category B (cancel provenance). Repo: docking_pro_pipeline.

### NEW-003 — UI cancel marks stale _latest_run_id
In `src/docking_pro/ui/app.py` (~3504–3510), Cancel reads `runs/_latest_run_id` and calls `mark_run_failed`. That marker is only written after `create_run_folder()` in `orchestrator.py` (~528–533). Cancelling during early prep can mark the PREVIOUS run as "Cancelled by user".

Fix:
1. Prefer the in-flight run_id from the pipeline lock (`read_lock` / lock payload `run_id`) for the cancelled process PID when present and not "pending".
2. If lock has no run_id yet (still pending), do NOT call `mark_run_failed` on `_latest_run_id` — only terminate the process and release the lock.
3. Optionally track `pipeline_run_id` in session_state when the subprocess reports it (if already available); otherwise lock-based is enough.

Add a unit/source test that documents: cancel before run folder exists must not mark a prior run failed.
Minimal diffs; do not change cooperative cancel.py semantics.
```

---

## Category C — Science / dry-run parity (P2)

```text
Fix Arene Docking Batch 25 Category C (science / dry-run parity). Repo: docking_pro_pipeline.

### OPEN-P2-007 — Tautomer truncation warning
In `chemistry/tautomer_tools.py::enumerate_tautomers`, when more unique tautomers exist than `max_tautomers`, emit `_emit_run_warning` (mirror `protonation.apply_dimorphite` max_states warning). Add regression test.

### OPEN-P5-008 — Dry-run vs orchestrator + complexity label
1. Extend `validate_pipeline_config` (or a shared helper used by it) to simulate/report:
   - physiological protonation expansion count (when enabled)
   - tautomer expansion (when enabled + tier allows)
   - pre-dock PAINS/SA filter remaining count
   If post-filter active ligand count would be 0, add an ERROR (dry-run must fail like the real run).
2. In `complexity_panel.py`, label "Total Tasks Generated" as a task-count proxy (not wall-clock); note protonation/exhaustiveness/PLIP not included. Optionally extend `estimate_run_complexity` with a protonation multiplier when physiological_protonation is on (keep formula documented).

### OPEN-P4-012 — CLI preflight
In `orchestrator.main()`, when `not args.dry_run`, call `validate_pipeline_config` (load config first) and exit non-zero on failure before `run_pipeline`. Avoid double-validate when dry_run=True (run_pipeline already validates).

Minimal diffs; add focused tests.
```

---

## Category D — Ops / docs / deps (P2–P3)

```text
Fix Arene Docking Batch 25 Category D (ops / docs / deps). Repo: docking_pro_pipeline.

### NEW-004 — .env.backup* secrets
- Add `.env.backup*` (and optionally `.env.pre-upgrade*`) to `.gitignore`
- In `scripts/switch-tier.sh`, after creating a backup, print a one-line reminder that backups contain secrets and must not be committed
- Do NOT commit or delete existing backups in this change unless the user asks; ignoring is enough for the product fix

### OPEN-P10-06 — prody in requirements.txt
Add `prody>=2.4.0` to `requirements.txt` to match `requirements-docker.txt`, OR if intentionally Docker-only, document that clearly in requirements.txt and ensure `test_docker_deps.py` is Docker-gated. Prefer adding the dependency for parity.

### NEW-007 — CLI_QUICKSTART
Add required `--target` to the `receptor_validation` example in `docs/CLI_QUICKSTART.md`.

### NEW-008 — API_QUICKSTART Academic reachability
Clarify that under Academic, `./start.sh` does not enable `--profile api`, so `:8000` is connection-refused (not 403). 403 applies when the API container is running but tier lacks REST_API. Align with CUSTOMER_INSTALL.md wording.

No unrelated refactors.
```

---

## Category E — API QoL / SDK / compliance / desktop (P3–P4)

```text
Fix Arene Docking Batch 25 Category E (QoL). Repo: docking_pro_pipeline.

### NEW-005 — Webhook retries
In `integrations/webhooks.py`, add a small bounded retry (e.g. 3 attempts, exponential backoff) inside `_post_webhook` or the async worker. Keep fire-and-forget; still never raise to callers. Log final failure.

### NEW-006 — Screening pagination
Add optional `limit` (default e.g. 1000, max 5000) and `offset` (default 0) query params to GET `/jobs/{id}/results/screening`. Return `row_count` (page), `total_count`, `limit`, `offset`. SDK: pass through if easy; otherwise document.

### NEW-009 — SDK timeout typing
In `sdk/python/src/arene/_http.py`, raise `AreneTimeoutError` on `requests.exceptions.Timeout` instead of generic `AreneError`. Update README if needed. Add/adjust a unit test.

### NEW-010 — Retention visibility
In Admin retention UI (`admin_tab.py`), add a clear caption that retention is manual-only (no cron/startup purge) and operators must run Apply Retention. Optional: log at API/UI startup if `DOCKING_PRO_RETENTION_DAYS` is set, reminding that auto-purge is not enabled.

### NEW-011 — Desktop JWT comment (P4)
In `desktop/src-tauri/src/lib.rs` around `provider_name_from_streamlit_token`, strengthen the comment that this is provider-name extraction only (not auth), and prefer the signed Streamlit provider query param when present. No behavior change required unless a signed param path already exists unused.

### OPEN-P12-001 (partial)
Add at least one focused helper test for a remaining untested UI module (prefer `export_panel` or `progress_panel` pure helpers). Do not attempt full Streamlit E2E.

Minimal diffs; keep N-008 webhook signing behavior intact.
```

---

### Batch 25.1 — Close remaining partials

```text
Already applied in-repo (Batch 25.1). Do not re-implement unless regression:

1. OPEN-P5-008 — ComplexityEstimate.protonation_multiplier + panel formula
2. NEW-006 — SDK Job.screening_results(limit=, offset=) + screening_results_page
3. OPEN-P12-001 — progress_panel / vs_metrics_panel / help_text helper tests

Verify with: pytest tests/test_batch25_fixes.py tests/test_batch25_partial_closure.py tests/test_complexity_estimate.py sdk/python/tests/test_job.py -q
```

## Category F — Backlog hygiene (after A–E)

```text
Update AUDIT_BACKLOG.md for Batch 25 (do not rewrite history):

1. Append section "## Batch 25 — Third-pass NEW/OPEN remediation (ALL FIXED, verified YYYY-MM-DD)" with a table of NEW-001–NEW-011 and OPEN-* items, fix summary, evidence/tests.
2. Tag each remediated finding `[FIXED vYYYY-MM-DD — Batch 25]`.
3. Update "Current status snapshot" to say remediation is current through Batch 25; note Batch 14 customer image rebuild is ALREADY OK (marker present in release tars).
4. Update docs/AUDIT_PROMPT.md closed baseline to include Batch 25 NEW-* as closed.
```

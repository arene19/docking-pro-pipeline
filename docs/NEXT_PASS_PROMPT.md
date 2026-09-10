# Arene Docking — Next-Pass Prompt (Batch 26 prep)

Paste the block below into a **new agent chat** (Agent or Plan mode).
Last aligned with `AUDIT_BACKLOG.md` on **2026-07-09** (through **Batch 25.1**).

**Goal of this pass:** identify *everything still left* — re-verify untagged backlog rows, finish remaining UI tests, and hunt net-new gaps. Prefer tagging history cleanly over inventing speculative work.

---

```text
# Arene Docking — Remaining-Work Pass (Batch 26 prep)

You are working on **Arene Docking** (`docking_pro_pipeline`): FastAPI + React UI (default `:8000/app`; optional Streamlit rollback), REST API, Tauri desktop, Docker/customer deploy, licensing (Academic / Pro / Enterprise), stations/workspaces, and the scientific pipeline (Vina/GNINA, prep, PLIP, ADMET, exports).

## Mission
Produce a **complete remaining-work inventory** and (if the user asks) start remediation. This is **not** a greenfield audit.

Prioritize, in order:
1. **Re-verify every untagged** findings-table row in `AUDIT_BACKLOG.md` against current code → tag `[ALREADY OK]`, `[FIXED]`, `[WONTFIX]`, or confirm still open with fresh evidence (`OPEN-<id>` / keep ID).
2. **Finish P12-001** remaining UI module helper tests (list below).
3. **Hygiene:** sync duplicate/stale table cells that Batch 24–25.1 fixed in batch notes but left untagged in older phase tables (e.g. NEW-006, P2-007, P5-008, P10-06 appear both tagged in Batch 25 and untagged in older tables — reconcile).
4. **Net-new** high-signal bugs only (security, science, data integrity, authz, deploy) — do not restate Batch 24/25/25.1.

Prefer high-signal over volume. Untagged ≠ broken until you prove it.

## Mandatory backlog protocol (read first)
1. Open **`AUDIT_BACKLOG.md`** as source of truth.
2. Read at least:
   - Status Legend
   - **Current status snapshot (updated 2026-07-09)**
   - Batch 24 (N-001–N-019 — all FIXED)
   - Batch 25 + **Batch 25.1** (NEW-001–NEW-011 + OPEN-* — all FIXED; P12-001 still partial)
   - [`docs/BATCH_25_FIX_PROMPTS.md`](BATCH_25_FIX_PROMPTS.md) (what was already implemented)
3. Treat as **closed** unless regression with file:line proof:
   - Tagged `[FIXED]` / `[ALREADY OK]` / `[WONTFIX]`
   - E-001–E-046, S-001–S-005
   - N-001–N-019
   - NEW-001–NEW-011, OPEN-P2-007, OPEN-P5-008, OPEN-P4-012, OPEN-P10-06, Batch 25.1 protonation multiplier / SDK pagination / extra UI helpers
4. Do **not** re-litigate closed work. Do **not** silently rewrite history — append **Batch 26** (or “Re-verify pass”) when updating the backlog.
5. If unsure between two severities, pick the lower one.

## Closed baseline (do not re-fix)
- Auth/RBAC/API: N-001–N-019 (hashed API keys, desktop SSO gate, screening fail-closed, station busy delete, webhook signing, etc.)
- Third-pass: REST_API on job reads, summary fail-closed, cancel lock run_id, tautomer truncation warning, dry-run expansion/pre-dock, CLI preflight, `.env.backup*` ignore, prody in requirements, webhook retries, screening pagination (API+SDK), docs, SDK timeouts, retention caption, complexity protonation multiplier
- Customer release image build marker `customer` present in `release/*/docking-pro-image.tar`

## Workstream A — Untagged backlog re-verification (primary)

Extract all findings-table IDs with **no** status tag. As of 2026-07-09 the untagged set included (reconcile against live file; some may already be fixed in Batch sections but still untagged in older tables):

| Series | Example IDs (re-check live list) |
|--------|----------------------------------|
| P2 | P2-001–004, P2-006–007, P2-011–012, P2-016–023 |
| P3 | P3-003, P3-006–007, P3-009–010, P3-012, P3-014–015, P3-017–019 |
| P4 | P4-011, P4-015–018 |
| P5 | P5-007–009, P5-011–012, P5-014–015 |
| P6 | P6-013–015 |
| P7 | P7-013–019 |
| P9 | P9-001, P9-003, P9-008–009, P9-011, P9-013–014 |
| P10 | P10-06–07, P10-11, P10-13, P10-15 |
| P11 | P11-002–010, P11-012–013, P11-015 |
| P12 | P12-004–015 |
| Hygiene | NEW-006 (Batch 25 table may be tagged while older row is not) |

For **each** ID:
1. Read the original finding text.
2. Trace current code (and existing tests).
3. Classify:
   - `[ALREADY OK — verified YYYY-MM-DD]` — bug gone; cite file:line / test
   - `[FIXED vYYYY-MM-DD — Batch 26]` — you fixed it this pass
   - `[WONTFIX — reason]` — intentional / out of scope / accepted risk
   - **Still open** — keep ID, severity, fresh evidence, minimal fix direction
4. Batch output: a markdown table of all re-verified IDs + counts (OK / FIXED / WONTFIX / OPEN).

Do **not** invent new IDs for already-known untagged rows — reuse the P-/NEW- ID.

Suggested order inside Workstream A (risk first):
1. P11 (security/workspace/path) → P4 (licensing) → P10 (deploy) → P3 (locks/cache) → P2 (chemistry) → P5/P6/P7 (UI/export) → P9 (desktop) → P12 (coverage)

## Workstream B — Finish P12-001 UI helper tests

Batch 23 covered: `results_filters`, `structure_viewer`, `admet_dashboard`, `results_scope`, `batch_run`.
Batch 25/25.1 covered: `export_panel`, `progress_panel`, `vs_metrics_panel`, `help_text`.

**Still lacking direct tests (reconcile — drop any that gained tests):**
- `complexity_panel` (formula/caption already changed — add unit/source tests if missing)
- `ligand_detail`, `ligand_input`, `onboarding`
- `receptor_input`, `result_previews`, `results_table`
- `run_comparison`, `station_selector`, `upgrade_panel`

Rules:
- Prefer **pure helpers** + mocked `st` — no full Streamlit E2E unless necessary.
- One focused test file per module (or grouped `test_ui_*_helpers.py`).
- If a module has no extractable helper, either extract a tiny pure function or document `[WONTFIX — Streamlit-only render; smoke covered elsewhere]` with evidence.
- Update Batch 23 “Remaining” list and P12-001 snapshot when done.

Also triage untagged **P12-004–P12-015** (validation/coverage gaps) during this workstream.

## Workstream C — Other leftover / ops / QoL (only if evidence-backed)

Hunt only if you find concrete harm (or confirm ALREADY OK):
- Desktop splash/progress (historical P9-*)
- Retention auto-purge (explicitly manual today — only change if product wants cron)
- Concurrent SSE per-job connection limits (historical P8-03 partial note)
- Doc↔code drift beyond Batch 25 docs fixes
- Flaky tests / wrong assertions
- Secrets hygiene: leftover `.env.backup*` files on disk (gitignore done; purge is operator choice)
- SDK/docs examples for screening pagination
- Multi-station API concurrency edge cases not covered by ContextVar tests

Do **not** propose large refactors. No speculative “could be nicer” without user/operator harm.

## Workstream D — Net-new audit (light)

After A–C, do a **short** journey spot-check for regressions only:
install → desktop boot → SSO → station → prep → dry-run → dock → cancel → results/compare/matrix → export → API jobs/webhooks → tier gates → admin.

Any new finding: `NEW-1xx` (start at NEW-100 to avoid colliding with NEW-001–011), severity P0–P4, types, evidence, confirmed vs suspected.

## Severity rubric (exact)
- **P0** — data loss, wrong science as correct, auth bypass, RCE/path traversal, secret leak, license bypass, corrupt results without warning
- **P1** — crashes on common paths, silent wrong results with clue, broken cancel/resume, cross-station bleed, install/desktop failures
- **P2** — misleading copy, missing warnings, incomplete redaction, doc commands that fail, tier UI/API inconsistency
- **P3** — QoL, test gaps for defended code, friction
- **P4** — cosmetic / speculative hardening

## Output format

### 1. Executive summary
- Counts: untagged re-verified → OK / FIXED / WONTFIX / OPEN
- P12-001 modules newly covered vs still missing
- Any NEW-1xx findings
- Overall: ship-ready? remaining risk theme?

### 2. Re-verification table
| ID | Verdict | Evidence (path:line or test) | Notes |

### 3. Still-open findings (if any)
Same columns as prior audits: Sev, Type, Area, Title, Evidence, Impact, Fix direction, Repro, Backlog relation.

### 4. P12-001 progress
| Module | Status | Test file |

### 5. Recommended Batch 26 fix order
Only for **still-open** or **new** items (Batch A/B/C…).

### 6. Backlog update notes (for the human)
Exact tags/sections to append — **do not edit `AUDIT_BACKLOG.md` unless the user asks**.

### 7. Explicit non-findings
Spot-checks of Batch 24/25/25.1 controls that still hold.

## Rules of evidence
- No finding without file:line (or precise failing behavior).
- Distinguish **confirmed** vs **suspected**.
- Prefer user/operator harm language.
- When re-verifying, cite the test that proves ALREADY OK when one exists.

Begin with a one-paragraph closed-baseline summary, then Workstream A (untagged list from live `AUDIT_BACKLOG.md`), then B–D.
```

---

## How to use

1. Paste the fenced block into a new chat.
2. Optionally add: *“Start with Workstream A only; do not edit the backlog until I approve.”* or *“Re-verify + implement P12 tests + update AUDIT_BACKLOG as Batch 26.”*
3. After the agent finishes, accept backlog edits only if the re-verify table looks right.

## Related docs
- [`AUDIT_BACKLOG.md`](../AUDIT_BACKLOG.md) — status snapshot + Batch 24/25/25.1
- [`AUDIT_PROMPT.md`](AUDIT_PROMPT.md) — full product audit (broader); this file is the **remaining-work** specialist prompt
- [`BATCH_25_FIX_PROMPTS.md`](BATCH_25_FIX_PROMPTS.md) — already-applied third-pass fixes
- [`BATCH_26_FIX_PROMPTS.md`](BATCH_26_FIX_PROMPTS.md) — **4 paste-ready fix chats** for Workstream A open items

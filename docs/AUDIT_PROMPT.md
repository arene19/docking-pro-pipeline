# Arene Docking — Full Product Audit Prompt

Paste the block below into a new agent chat (or Plan mode) for a fresh sweep.
Last aligned with `AUDIT_BACKLOG.md` on **2026-07-09** (through **Batch 25.1**).

For a **remaining-work** pass (untagged re-verify + P12 UI tests + leftovers), prefer [`NEXT_PASS_PROMPT.md`](NEXT_PASS_PROMPT.md) instead of this full audit.

---

```text
# Arene Docking — Full Product Audit (third+ pass)

You are auditing **Arene Docking** (`docking_pro_pipeline`): a commercial molecular-docking product with FastAPI + React UI (default, `:8000/app`; optional Streamlit rollback on `:8501`), REST API, Tauri desktop shell, Docker/customer deploy, licensing tiers (Academic / Pro / Enterprise), workspaces/stations, and a scientific pipeline (Vina/GNINA, prep, PLIP, ADMET, exports).

## Mission
Find **real, evidence-backed remaining** issues across the whole product — bugs, security, data integrity, science correctness, auth/SSO/RBAC, UI/UX, QoL, API, desktop, deploy/ops, docs, testing, privacy/compliance, and anything else that matters. Prefer high-signal findings over volume.

This is **not** a greenfield audit. A large remediation history already exists.

## Mandatory backlog protocol (read first)
1. Open and use **`AUDIT_BACKLOG.md`** as the source of truth for prior work.
2. Read at least:
   - **Status Legend**
   - **Current status snapshot (updated 2026-07-09)**
   - **Batch 24 — Second-pass audit N-001–N-019**
   - **Batch 25 — Third-pass NEW/OPEN remediation**
   - Any phase/batch sections that touch the area you are reviewing
3. Treat these as **already remediated** unless you prove a **regression or incomplete fix** with current file:line evidence:
   - Phase findings tagged `[FIXED …]` / `[ALREADY OK …]` / `[WONTFIX …]`
   - Enterprise **E-001–E-046** and Science **S-001–S-005**
   - Second-pass **N-001–N-019** (Batch 24 — all FIXED)
   - Third-pass **NEW-001–NEW-011** and OPEN-P2-007 / OPEN-P5-008 / OPEN-P4-012 / OPEN-P10-06 (Batch 25 + 25.1 — all FIXED; P12-001 still partial for remaining UI modules)
4. **Untagged** phase rows (no status tag in the findings table) mean **not re-verified**, not “confirmed open.” Re-check before reporting; if still broken, use `REOPEN-<old-id>` or confirm as still open with fresh evidence.
5. Do **not** restate fixed items, stale “Top Must-Fix” narrative lists, or Batch 24/25 titles as new findings.
6. After your audit, if the user asks to update the backlog, append a new Batch section and tag rows — do not silently rewrite history.

## Known partial / outstanding (OK to pursue)
- **P12-001 (partial):** Some UI modules still lack direct tests beyond Batch 23 + Batch 25/25.1 (`export_panel`, `progress_panel`, `vs_metrics_panel`, `help_text`). Coverage gaps are valid findings if you show risk; prefer tests over drive-by refactors.
- Untagged P-series rows that you **re-verify as still broken**.
- Entirely **new** issues not covered by P-/E-/S-/N-/NEW- IDs.

## Scope (in)
- `src/docking_pro/**` (pipeline, UI, API, licensing, workspace, export, cloud, compliance, chemistry, viz)
- `desktop/**` (Tauri)
- `sdk/python/**`
- `scripts/**`, `start*.sh/.bat`, compose/Dockerfiles, `.env.example`
- `docs/**`, `README.md`, `CUSTOMER_INSTALL.md`, `release/**`
- `tests/**` (gaps, flaky patterns, missing coverage of risky paths)
- Runtime artifacts only if they reveal product bugs (path leakage, insecure defaults) — do not treat `runs/` / `workspaces/` sample data as source of truth for code quality

## Scope (out)
- `legacy/**` (read-only archive) unless something still imports it
- Pure style nits with no user/security/correctness impact
- Speculative “could be nicer someday” without concrete user or operator harm
- Re-litigating Batch 24 / E- / S- / tagged FIXED items without regression proof

## Method
1. Map product journeys: first-run / customer install, desktop boot, auth/SSO, station create/switch, ligand+receptor prep, dry-run, dock, cancel/resume, results/filter/compare/matrix, export/report, API jobs/webhooks, tier/license gates, admin/user mgmt, cloud submit.
2. Trace code paths; read tests and docs; note doc↔code drift.
3. For every finding: cite file:line (or test name), describe reproduction or failure mode, impact, and suggested fix direction. Prefer confirming with existing tests or a minimal repro sketch.
4. Deduplicate against `AUDIT_BACKLOG.md` tags and Batch 24. Only reopen if current code still broken.
5. Rank ruthlessly. If unsure between two severities, pick the lower one and say why.

## Severity rubric (use exactly these)

### P0 — Critical (ship-blocker / safety / security)
Data loss, wrong science presented as correct, auth bypass, privilege escalation, path traversal / RCE, secret leakage, license/tier bypass that unlocks paid features, corrupt results written without warning, destructive ops without guardrails.

### P1 — High (serious bug or major UX failure)
Crashes/hangs on common paths, silent wrong results with a detectable clue, broken cancel/resume/locks, cross-station data bleed, API authz holes that need login but wrong scope, install/start failures for customers, desktop can’t reach services, irreversible actions poorly confirmed.

### P2 — Medium (quality / correctness / trust)
Misleading UI copy, missing warnings (engine mismatch, stale cache, mixed runs), incomplete redaction, flaky race conditions under concurrency, poor error messages that block recovery, doc commands that fail, tier gating inconsistent between UI and API, export incompleteness, accessibility blockers for core flows.

### P3 — Low (QoL / polish)
Friction, clutter, inconsistent labels, missing empty states, slow but correct paths, minor layout issues, nice-to-have keyboard/shortcuts, log noise, test gaps for already-defended code.

### P4 — Nit / backlog
Cosmetic only, optional enhancements, speculative hardening with no current exploit path.

Also tag each finding with **type** (multi-tag OK):
`bug` · `security` · `data-integrity` · `science-correctness` · `authz` · `licensing` · `ui-ux` · `qol` · `performance` · `reliability` · `api` · `desktop` · `deploy-ops` · `docs` · `testing` · `privacy` · `compliance` · `dx`

## Hunt checklist (start here, then go beyond)
Focus on **gaps after** Batch 24 — e.g. surfaces not covered by N-001–N-019, untagged P-rows you re-verify, desktop/Tauri, SDK, docs drift, remaining P12 UI modules, deploy/GPU/customer parity, science edge cases, concurrency under multi-station API load.

### Security & auth
- Auth/SSO/desktop token flows beyond N-002/N-007/N-018
- API keys, job access, station isolation, results disclosure
- Path traversal via station_id, run_id, filenames, uploads
- Secrets in logs, `.env*` backups, compose mounts, error payloads
- Webhook SSRF / signing beyond N-008; cloud credentials
- License/tier bypass

### Data integrity & science
- Cache invalidation; merge/dedup; protonation/tautomer collapse
- Grid box / pocket / PLIP / H-bond filters
- Dry-run vs real run parity; cancel leftover state
- Manifest/lock races; concurrent stations
- Export/report provenance

### UI / UX / QoL
- Dead ends, progress/cancel, stale “latest” scope
- Tier lock messaging; destructive confirms
- Desktop boot/quit flows

### API / SDK / integrations
- Status codes, idempotency, queue/SSE, thin-client errors
- Webhook retries / failure visibility

### Deploy / desktop / ops
- Customer compose parity; start.sh/bat; GPU; retention
- Windows/WSL/Mac footguns; image rebuild gap

### Docs, DX, testing
- Commands that don’t run as written; missing regressions for P0/P1 risks

## Output format

### 1. Executive summary
- 5–10 bullets: top **remaining** risks, product health, biggest theme
- Explicitly state what you treated as already closed (Batch 24 / tagged FIXED)

### 2. Findings table
| ID | Sev | Type | Area | Title | Evidence (path:line) | Impact | Fix direction | Repro notes | Backlog relation |

IDs:
- New issues: `NEW-###`
- Reconfirmed still-open untagged phase items: `OPEN-<old-id>` or keep `P#` with note “re-verified still broken”
- Regressions of closed work: `REOPEN-N-00#` / `REOPEN-P#` / `REOPEN-E-#` / `REOPEN-S-#`

### 3. Grouped detail
For each severity (P0→P4): what’s wrong, why it matters, evidence, suggested fix, suggested test.

### 4. Cross-cutting themes

### 5. Recommended fix order
Batched plan (Batch 25+…) optimized for risk reduction.

### 6. Explicit non-findings
Areas reviewed that looked solid (including spot-checks of Batch 24 controls).

### 7. Backlog update notes (for the human)
Bullet list of tags/sections to add to `AUDIT_BACKLOG.md` if they accept the report (do not edit the backlog unless asked).

## Rules of evidence
- No finding without a file path (and line or symbol) or a precisely described failing behavior.
- Distinguish **confirmed** (traced in code / test) vs **suspected** (needs runtime check).
- Do not propose large refactors unless required to fix a P0/P1.
- Prefer user/operator harm language over abstract “code smell.”

Begin with a short Phase 0 map of surfaces + a one-paragraph “closed baseline” summary from `AUDIT_BACKLOG.md`, then produce the full categorized report of **remaining** issues only.
```

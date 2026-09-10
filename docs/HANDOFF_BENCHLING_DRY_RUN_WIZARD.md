# Handoff — Benchling live dry-run wizard (paste into a NEW chat)

## Inventory (already in repo — do NOT rebuild)

| Piece | Where | What it does today |
| --- | --- | --- |
| Enterprise gate | `Feature.ELN_CONNECTORS` | Enterprise only |
| Benchling push | `integrations/eln/benchling.py` | Live `POST …/assay-results` after successful runs |
| Shared payload | `integrations/eln/payload.py` | `HitExportPayload` / `HitLigand` from run artifacts |
| Post-run dispatch | `integrations/eln/dispatch.py` | Best-effort push; never crashes docking |
| Admin status UI | `ui/components/admin_tab.py` → ELN section | Enabled / registered / configured table + setup captions |
| Admin “Test connection” | `eln/config.py` → `probe_connector_connection` | Config check; optional `health`/`ping`/`test_connection` if connector exposes it |
| Docs / env | `docs/ELN_CONNECTORS.md`, `.env.customer.enterprise` | How to enable Benchling |

**Gap:** Benchling has **no** `health`/`ping` method, so Admin “Test connection” is **config-only** for Benchling. There is **no** wizard to preview the payload, confirm field mapping, or push a tiny labeled dry-run sample. (Pipeline “Dry-run validation” on Run is unrelated — it checks docking config, not ELN.)

---

Copy everything inside the fenced block below as the **entire first message** of a new Agent chat.

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Who I am / how to talk to me
I am the product owner, not a software engineer. Prefer plain language. When you need decisions, ask in business terms (Enterprise buyers, what Admins/chemists see). Do not dump large code tours unless I ask. Keep diffs small.

## Product (one paragraph)
Arene Docking is a commercial Docker + desktop (Tauri) molecular docking product sold as Academic / Pro / Enterprise from one image. Pro = lab science. Enterprise = team/governance (SSO, audit, ELN/LIMS, compliance, identity/metering) and inherits Pro science. We license it; Enterprise is quote-based.

## Already shipped (do NOT rebuild / do NOT reopen)
- ELN/LIMS connectors (Enterprise) — Feature.ELN_CONNECTORS; Benchling / Dotmatics / CDD push after successful runs
  - integrations/eln/benchling.py, payload.py, dispatch.py, config.py (probe_connector_connection)
  - Admin → ELN / LIMS connectors status + “Test connection” (config ± optional ping)
  - docs/ELN_CONNECTORS.md
- Compliance pack, Identity & metering, Benchmark pack, Library screening presets
- Customer bundles under release/… — rebuild only if I ask to ship
- Pipeline dry-run on Run tab (validate_pipeline_config) — UNRELATED; do not confuse with ELN dry-run

## This chat’s mission
Plan and implement a **Benchling live dry-run wizard** for **Enterprise** so IT/Admin (and demos) can prove “our Benchling wiring works” **before** waiting for a full docking run — without reopening Dotmatics/CDD unless a shared helper is trivial.

### Goal (sales / support)
Enterprise POCs and onboarding: Admin opens a short wizard → sees config readiness → previews the JSON/fields that would be sent → optionally runs a **live** dry-run (tiny synthetic sample, clearly labeled) → gets a clear pass/fail message (HTTP status / Benchling error text). Cuts “is ELN broken or is the run empty?” support loops.

### Building blocks ALREADY in repo (reuse — do not fork)
- Feature.ELN_CONNECTORS + BenchlingConnector.push_hits / is_configured
- HitExportPayload / HitLigand (build a tiny synthetic payload; do not require a completed run)
- probe_connector_connection + Admin ELN section (extend; don’t duplicate status table)
- Optional connector health/ping hook already called by probe_connector_connection — Benchling currently has NONE (config-only today)
- docs/ELN_CONNECTORS.md + upgrade_panel / TIER_COMPARISON ELN row (update docs; no new Feature enum unless clearly needed — prefer reuse ELN_CONNECTORS)

### Product decisions (default unless I override)
- **Tier:** Enterprise only (`Feature.ELN_CONNECTORS`). Academic/Pro: short teaser or hide (match existing Admin ELN teaser pattern).
- **Surface:** **Admin → ELN / LIMS connectors** — add a “Benchling dry-run wizard” expander/steps under the existing section (Manager/Admin same gate as ELN status). Not a second Admin tab.
- **v1 steps (short wizard):**
  1. **Readiness** — enabled? configured? (reuse list_connector_statuses / probe without secrets)
  2. **Preview** — show sample payload fields / ligand count that would POST (synthetic 1–3 DEMO_* ligands; IDs like `ELN_DRYRUN_01`)
  3. **Live dry-run (optional, explicit confirm)** — call Benchling for real:
     - Prefer: add `BenchlingConnector.ping()` or `health()` (safe GET, e.g. schema or whoami if available) so “Test connection” becomes a real ping; **and**
     - Optional second button: “Push dry-run sample (live)” → `push_hits` with synthetic payload clearly labeled `source`/`ligand_name` as dry-run demo — **writes to customer Benchling** only after confirm checkbox (“I understand this creates assay result rows in our Benchling tenant”).
  4. Show result: ok / HTTP error / external_id if returned.
- **Honest copy:** dry-run sample is for **integration testing**; not a real docking result; may create real Benchling assay-result rows when live push is confirmed. Link docs/ELN_CONNECTORS.md.
- **NOT in v1:** Dotmatics/CDD wizards (shared helpers OK if cheap); rewriting push_hits; changing post-run dispatch behavior; new license Feature; customer bundle rebuild unless I ask.

### Suggested chat split (if large)
0) Benchling `ping`/`health` + synthetic dry-run payload helper + unit tests (mocked HTTP); docs note
1) Admin wizard UI (readiness → preview → confirm live sample push) wired into admin_tab ELN section
2) docs/ELN_CONNECTORS.md “Dry-run wizard” section + .env one-liner if needed; thin glue test

Or do 0+1 in one chat if the diff stays small.

## Do NOT
- Reopen Dotmatics/CDD full features or Compliance/Identity/Benchmark/Library presets
- Show API keys or secrets in the UI
- Auto-push dry-run samples without explicit confirm
- Confuse with Run-tab pipeline dry-run validation
- Browse AUDIT_BACKLOG.md wholesale / whole repo
- Call live Benchling from unit tests (mock requests)

## First actions in this new chat
1. Skim ONLY: integrations/eln/benchling.py; eln/config.py (probe_connector_connection); eln/payload.py (HitExportPayload/HitLigand); admin_tab.py `_render_eln_connectors_section`; docs/ELN_CONNECTORS.md; tests/test_eln_benchling.py + test_eln_admin_or_config.py (patterns)
2. Propose a ½-page plan (what Admin clicks; ping vs live sample push; disclaimer)
3. Ask me to confirm 1 decision if needed (e.g. live sample push in v1 vs ping+preview only), then implement OR write docs/BENCHLING_DRY_RUN_AGENT_PROMPTS.md Chat 0–2 first if the split is large

Begin now with the short plan — no giant exploration.
```

---

### One decision to lock before / in that chat

| Option | Meaning |
| --- | --- |
| **A (safer POC)** | Wizard = readiness + payload preview + real **ping** only (no write to Benchling) |
| **B (recommended for “live dry-run”)** | A + optional **confirmed** push of 1–3 synthetic `ELN_DRYRUN_*` assay rows |

Prior roadmap called this a **live** dry-run wizard — **B** matches that name; **A** is enough if buyers fear stray Benchling rows.

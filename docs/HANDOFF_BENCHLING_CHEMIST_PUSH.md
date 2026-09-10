# Handoff — Benchling chemist one-click push (paste into a NEW chat)

## Context (read this first)

**Already shipped — do NOT rebuild:**

| Piece | Where | Role |
| --- | --- | --- |
| Admin Benchling **dry-run wizard** | Admin React + Streamlit; `GET/POST /admin/eln/benchling/dry-run/*` | IT proves wiring with **synthetic** `ELN_DRYRUN_*` rows |
| Auto post-run push | `integrations/eln/dispatch.py` → `maybe_push_eln_hits` from `orchestrator.py` | Best-effort after successful docking (silent; chemist may not notice) |
| Payload builder | `integrations/eln/payload.py` → `HitExportPayload.from_run_artifacts` | Scores + optional `interactions_summary` from screening CSVs |
| Benchling POST | `integrations/eln/benchling.py` | Assay Results API |
| Docs | `docs/ELN_CONNECTORS.md` | Env + Admin dry-run |

**Gap (this chat):** Chemists need a **Results-tab, one-click handoff of a real completed run** — preview what will go to Benchling (top hits, scores, interaction summary), confirm, push, see pass/fail with Benchling id/error. Admin dry-run is for IT; auto-dispatch is invisible. This is the sales “ELN handoff” story.

---

Copy everything inside the fenced block below as the **entire first message** of a new Agent chat.

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Who I am / how to talk to me
I am the product owner, not a software engineer. Prefer plain language. Ask decisions in business terms (what chemists / Admins see). Keep diffs focused. Do not dump large code tours unless I ask.

## Product (one paragraph)
Arene Docking is a commercial Docker + desktop molecular docking product (Academic / Pro / Enterprise). Enterprise sells workflow + IP sovereignty + ELN handoff — not “better Vina.” Target buyers: early biotech / CRO medchem teams. Academic is a free/cheap funnel; do not build this feature for Academic.

## Already shipped (do NOT rebuild / do NOT reopen as bugs)
- Feature.ELN_CONNECTORS (Enterprise)
- Benchling / Dotmatics / CDD connectors under `src/docking_pro/integrations/eln/`
- `HitExportPayload` / `HitLigand` / `from_run_artifacts` / `build_eln_dry_run_payload`
- Auto push after successful runs: `maybe_push_eln_hits` in `dispatch.py` (orchestrator)
- **Admin → ELN** Benchling dry-run wizard (synthetic sample + confirm live push) — React `AdminPage.tsx`, Streamlit `admin_tab.py`, routes in `admin_routes.py`
- docs/ELN_CONNECTORS.md

Dry-run wizard ≠ this task. Pipeline Run-tab “dry-run validation” ≠ this task.

## This chat’s mission
Finish the **chemist-facing Benchling handoff**: from **Results**, push a **real completed docking run** (scores + interaction summary) to Benchling in one confirmed click.

### Goal (buyer story)
“After docking, my medchem lead opens Results, clicks Push to Benchling, previews top hits (affinity + interaction blurb), confirms, and the assay results appear in our Benchling project — without copying CSVs.”

### Out of scope for v1
- Dotmatics / CDD one-click UI (reuse shared helpers if cheap; no full wizards)
- Rewriting Admin dry-run wizard
- Changing auto post-run `maybe_push_eln_hits` semantics (keep it; this is an **explicit** push)
- Uploading pose PDBQT / images as Benchling blobs (text/assay fields only unless already trivial)
- New license Feature enum (reuse `ELN_CONNECTORS`)
- Mac DMG / GPU tar / full customer rebuild unless I explicitly ask to ship
- Browsing AUDIT_BACKLOG wholesale

### Product decisions (default unless I override)
1. **Tier:** Enterprise only (`Feature.ELN_CONNECTORS`). Pro/Academic: short teaser on Results (“Enterprise: push hits to Benchling”) matching existing upgrade patterns — no fake button that 403s silently.
2. **Surface:** **React Results page** (`web/src/pages/ResultsPage.tsx`) primary. Streamlit Results parity nice-to-have if small; React first.
3. **Who can push:** same gate as other station Results actions that mutate external systems — prefer Chemist+ who can access the station; if existing RBAC has a clearer permission (e.g. export), reuse it. Do **not** require Admin-only (Admins already have dry-run).
4. **Which run:** the currently selected / scoped run on Results (same `view_scope` / `selected_run_id` pattern Results already uses). If no completed run, disable button with clear caption.
5. **What is pushed:** `HitExportPayload.from_run_artifacts` for that run (top N via existing `DOCKING_PRO_ELN_MAX_LIGANDS`). Include `interactions_summary` when present in screening CSV; if PLIP summaries live elsewhere, best-effort enrich **without** a large PLIP rewrite — document if often empty.
6. **UX steps (short):**
   - Button: **Push to Benchling**
   - Panel/modal: readiness (Benchling enabled+configured — reuse `list_connector_statuses` / probe, no secrets) + preview (ligand count, sample rows: name, affinity, target, interaction snippet) + confirm checkbox (“Create assay result rows in our Benchling tenant for this run”)
   - On success: show connector result / external_id; on failure: HTTP/Benchling error text
7. **Idempotency (pragmatic):** v1 may create duplicate assay rows if clicked twice — warn in UI (“Pushing again may create duplicate Benchling rows”). Optional: store last push status on run manifest if easy; do not block on perfect dedupe.
8. **Honest copy:** This pushes **docking hit assay results**, not a full Benchling notebook entry. Link `docs/ELN_CONNECTORS.md`.

### Suggested implementation
**Backend**
- Add station-scoped routes (not Admin-only), e.g.:
  - `GET /stations/{station_id}/runs/{run_id}/eln/benchling/preview` → payload summary (no secrets; ligand preview rows)
  - `POST /stations/{station_id}/runs/{run_id}/eln/benchling/push?confirm=true` → build payload from that run → `BenchlingConnector.push_hits` → return `ElnPushResult`-shaped JSON
- Reuse `HitExportPayload.from_run_artifacts`, `get_registered_connectors()["benchling"]`, `list_connector_statuses` / `is_configured`
- Require `confirm=true` (mirror dry-run push)
- Feature + station access checks; never log API keys
- Record audit event if the codebase already audits ELN pushes (see `dispatch.py`)

**Frontend**
- `web/src/api.ts` clients
- Results UI card/section when Enterprise + Benchling configured (or always show with disabled reason)
- Wire to selected run id

**Tests**
- Unit tests with mocked `requests` / fake connector — no live Benchling
- Preview builds from fixture screening CSV; push requires confirm; missing config → clear 4xx

**Docs**
- Update `docs/ELN_CONNECTORS.md` with “Results → Push to Benchling (chemist)” section distinct from Admin dry-run

### Acceptance checklist
- [ ] Chemist on Enterprise can preview + push a **real** completed run from Results
- [ ] Synthetic Admin dry-run still works and remains clearly labeled demo
- [ ] Auto post-run push still works when env enabled
- [ ] Academic/Pro see upgrade teaser, not a broken push
- [ ] No secrets in UI or API responses
- [ ] Tests pass without network to Benchling
- [ ] Docs distinguish Admin dry-run vs Results handoff

## Do NOT
- Confuse this with Admin dry-run or Run-tab pipeline dry-run
- Auto-push from Results without confirm
- Show API keys
- Rebuild Dotmatics/CDD UIs
- Ship `update-customer.sh` unless I ask

## First actions
1. Skim `payload.py`, `benchling.py`, `dispatch.py`, Admin dry-run routes in `admin_routes.py`, and Results page run-selection.
2. Propose a short plan (routes + UI placement) in plain language; then implement.
3. Stop when acceptance checklist is done; summarize what chemists click.
```

## Optional follow-ups (not in the prompt above)

- Benchling **Notebook** entry (markdown methods + link to run) — larger schema work.
- Attach top-pose files / ChimeraX exports.
- Deduplicate assay results by `run_id` + `ligand_name`.

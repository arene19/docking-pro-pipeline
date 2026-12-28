# Handoff — Pro “First paid hour” onboarding (paste into a NEW chat)

## Context (read this first)

**Already shipped — do NOT rebuild as the core product:**

| Piece | Where | Role today |
| --- | --- | --- |
| Station demo/empty choice | Stations page + `POST …/onboarding/resolve` | Load demo project **or** start empty |
| Sidebar “What’s next?” checklist | `OnboardingChecklist.tsx` + Run preflight flags | Passive checklist (Setup jargon, passive) |
| Setup tab | `SetupPage.tsx` | Proteins, grid, pockets, redock, checklist — full chemist UI |
| Run tab | `RunPage.tsx` | Docking params + submit |
| Results | `ResultsPage.tsx` | Hits, pose gallery, publication figures, Benchmark |
| Demo loader | `workspace/demo_loader.py` | Seeds the VKORC1 demo config (no sample results since 2026-12-28: the pack described the wrong molecules) |
| Library presets | Pro+ | Curated mini-libraries |
| Benchmark pack | Results → Benchmark | Enrichment report (separate sales story) |

**Gap (this chat):** A **guided “first paid hour” path for Pro** so a medchem / wet-lab buyer (not a CADD specialist) can go **structure → pocket/grid sanity → dock ~5–20 ligands → slide-ready export** with almost **no Setup jargon**. Today they land on a dense Setup tab + a passive checklist.

---

Copy everything inside the fenced block below as the **entire first message** of a new Agent chat.

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Who I am / how to talk to me
I am the product owner, not a software engineer. Prefer plain language. Ask decisions in business terms (what a Pro chemist clicks in the first hour). Keep diffs focused. Do not dump large code tours unless I ask.

## Product (one paragraph)
Arene Docking is a commercial Docker + desktop molecular docking product (Academic / Pro / Enterprise). Strategy: Academic = funnel; Pro = revenue (save labor hours for biotech/CRO medchem); Enterprise = sovereignty + ELN/audit. Sell workflow, not “better Vina.”

## Already shipped (do NOT rebuild / do NOT reopen as bugs)
- Station create → demo vs empty (`onboarding/resolve`, StationsPage wizard)
- Sidebar “What’s next?” checklist + glossary (`OnboardingChecklist`, Run preflight `onboarding` flags)
- Full Setup / Run / Results React pages (and Streamlit counterparts)
- Demo project loader, redock validation, validation checklist, pocket detect, library presets, Benchmark pack, Benchling Results push (Enterprise)
- Customer image/release pipeline — rebuild/ship only if I ask

Do not confuse this mission with: Admin Benchling dry-run, Results → Push to Benchling, Benchmark enrichment wizard, or Enterprise ELN.

## This chat’s mission
Design and implement **Pro “First paid hour” onboarding** — a guided, jargon-light path:

1. **Load a structure** (upload PDB or use demo / pick PDB ID)
2. **Find the binding site** (auto pocket or “use co-crystal ligand”) + optional one-click redock sanity
3. **Dock 5–20 ligands** (paste SMILES / small CSV / tiny preset — not a 10k screen)
4. **Export slide-ready viz** (publication figures / methods line / top-hit table — something they can drop in a deck)

### Goal (buyer story)
“In my first hour on Pro, without reading Setup docs, I docked a small set on my target and downloaded figures for tomorrow’s medchem meeting.”

### Product decisions (default unless I override)
1. **Tier:** Pro+ (Enterprise inherits). Academic: short teaser (“Pro guided first run”) or a thinner read-only tour — **no** fake Pro-only buttons that 403 mid-flow. Prefer Feature reuse if one exists; add `Feature.GUIDED_FIRST_RUN` (or similar) in `_PRO_FEATURES` only if gating is cleaner that way — ask before inventing a Feature if optional.
2. **Surface (React primary):** A dedicated **guided flow** entry, not another wall of Setup fields. Prefer one of:
   - New route/page e.g. `/app/first-run` or Stations/Home card **“Start my first docking (guided)”**, OR
   - A stepped wizard overlay that deep-links into Setup/Run/Results with pre-filled next actions  
   Default: **dedicated First-run page/wizard** that *drives* existing APIs (do not fork docking science).
3. **Language:** Chemist words only in the wizard UI — “protein structure”, “where the drug binds”, “test compounds”, “download figures”. Hide or footnote jargon (PDBQT, exhaustiveness, force_center, fpocket, RMSD) behind “Advanced” / tips.
4. **Happy path v1:**
   - Option A: continue from **demo station** (fastest POC)
   - Option B: **upload one PDB** + paste **5–20 SMILES** (or upload small CSV)
   - Auto: detect pocket **or** use native ligand if present; show grid in plain language
   - Optional: “Check pocket” = redock if native ligand exists (reuse existing redock API); skip gracefully if none
   - Run docking with **safe defaults** (low exhaustiveness / small library — fast feedback; document that production screens use Run tab)
   - Results step: show top hits + **Generate publication figures** / download methods or report (reuse existing Results export APIs)
5. **Not a second Setup:** Wizard should call existing station/setup/run/results endpoints. Do not duplicate receptor prep science.
6. **Dismissal:** “Skip guided setup” → normal Stations/Setup. Persist completion in `station.yaml` (e.g. `first_paid_hour_completed_at`) so it doesn’t nag every launch; allow “Replay first-run guide” from Help or Stations.
7. **Streamlit:** React first; Streamlit parity only if trivial.
8. **Honest copy:** Fast defaults ≠ publication-quality screen; link SCIENTIFIC_LIMITATIONS where scores are shown.

### Suggested implementation shape
**Backend (thin)**
- Optional: `GET/POST /stations/{id}/first-run/status` (completed? next step?) and/or extend station meta
- Prefer composing existing routes: config, receptor upload, pocket detect, grid apply, ligands CSV/SMILES add, job submit, results publication assets
- If a single “bootstrap mini-run” helper is needed, keep it in `workspace/` or `shared/` — no new docking engine

**Frontend**
- Wizard steps with progress (1–4), plain CTAs, disabled states with one-line reasons
- Deep-link to Results when job completes (poll existing job status patterns)
- Academic teaser card if tier is academic

**Tests**
- Wizard status persistence; Pro sees flow / Academic teaser; step APIs mocked (no long live Vina in unit tests)
- One integration-style test that walks API bootstrap with fixtures if cheap

**Docs**
- Short `docs/FIRST_PAID_HOUR.md` (what chemists click) + row/note in UPDATES or TIER_COMPARISON if needed
- Do not rewrite CUSTOMER_INSTALL

### Acceptance checklist
- [ ] Pro user can complete structure → site → 5–20 ligands → export figures without opening full Setup by default
- [ ] Jargon minimized in the wizard; advanced terms only in tips
- [ ] Uses existing docking/setup/results APIs (no forked science path)
- [ ] Completing or skipping persists; does not block power users
- [ ] Academic: teaser only (or clearly limited), no silent 403 mid-wizard
- [ ] Tests pass without requiring a full production dock in CI
- [ ] Docs describe the chemist path

## Out of scope for v1
- Full library screens, cloud batch, ensemble/covalent deep wizards
- Benchling / ELN (Enterprise — already shipped separately)
- Benchmark enrichment pack changes
- Mac DMG, GPU tar, `update-customer` ship unless I ask
- Redesigning all of SetupPage

## Do NOT
- Browse AUDIT_BACKLOG.md wholesale
- Reopen Benchling / Benchmark / station transfer unless a regression blocks this
- Add Setup jargon into the wizard primary labels
- Claim the fast first-run equals validated lead discovery

## First actions
1. Skim ONLY: StationsPage onboarding, `shared/onboarding.py`, `demo_loader.py`, SetupPage entry points (upload/grid/redock), RunPage job submit, Results publication/export APIs, `OnboardingChecklist` / glossary, tier_manager Feature list.
2. Propose a 1-page plan in plain language: screens, clicks, what is reused vs new.
3. Ask me 1–2 decisions only if needed (e.g. dedicated page vs overlay), then implement.
4. Stop at acceptance checklist; summarize the chemist click path.

Begin with the short plan — no giant exploration.
```

## How to use

1. Open a **new Agent chat**.
2. Paste the fenced block as the **entire first message**.
3. After the plan, say **“Implement it”** (or resolve any 1–2 decisions they ask).
4. When done, ask them to **rebuild web + `update-customer`** if you want desktop synced (same pattern as Benchling Results push).

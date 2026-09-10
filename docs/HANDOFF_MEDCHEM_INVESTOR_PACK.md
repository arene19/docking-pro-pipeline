# Handoff — Results medchem / investor pack (paste into a NEW chat)

## Context (read this first)

**Already shipped — pieces exist but are scattered (do NOT rebuild as separate products):**

| Piece | Where | Role today |
| --- | --- | --- |
| Screening PDF report | `exports/report.pdf` + `export/pdf_export.py` | Tables / caveats — not a slide pack |
| Methods paragraph | `exports/methods.txt` | Text methods dump |
| Publication figures | `results/publication-figures` + `viz/publication_plots.py` | Score/enrichment-style PNGs (separate click) |
| Pose gallery / 3D | Results page | Interactive; not a one-file deck export |
| PLIP / interaction profile | `results/plip`, heatmaps, `interaction_profile.csv` | Pro+; 2D maps may already exist as figures |
| Redock sidecar | `results/redocking_validation.json` | RMSD if chemist ran Validate |
| Benchmark pack | Results → Benchmark | Enrichment AUC/EF — **different** sales story |
| First-run guide | `/app/first-run` | Ends with “download figures” using existing APIs |
| Benchling push | Results → Push to Benchling | Enterprise ELN — **not** this |

**Gap (this chat):** One **PDF/PPT-friendly pack** from Results: top poses + 2D interaction maps + a clean **methods line** (engine, grid box, redock RMSD if available) — one click for tomorrow’s medchem / investor deck.

---

Copy everything inside the fenced block below as the **entire first message** of a new Agent chat.

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Who I am / how to talk to me
I am the product owner, not a software engineer. Prefer plain language. Ask decisions in business terms (what a medchem lead downloads for a slide deck). Keep diffs focused. Do not dump large code tours unless I ask.

## Product (one paragraph)
Arene Docking is a commercial Docker + desktop molecular docking product (Academic / Pro / Enterprise). Strategy: Academic = funnel; Pro = sell time/workflow to biotech/CRO medchem; Enterprise = sovereignty + ELN. Sell handoffs into meetings — not “better Vina.”

## Already shipped (do NOT rebuild / do NOT reopen as bugs)
- Results exports: screening CSV, methods.txt, report.pdf, report.xlsx (`results_export_routes.py`, `export/pdf_export.py`, `export/report_export.py`)
- Publication figures generate/list/download (`viz/publication_plots.py`, Results analytics panel)
- Pose gallery / structure viewer; PLIP panel + interaction_profile / heatmaps (Pro+)
- Redock validation sidecar + Results Benchling push (Enterprise)
- Benchmark / enrichment pack (AUC/EF) — separate feature
- Pro first-run guided flow (`docs/FIRST_PAID_HOUR.md`)
- Customer rebuild/ship only if I ask

Do not confuse this with: Benchmark enrichment, Benchling push, First-run wizard, or Admin ELN dry-run.

## This chat’s mission
Implement **Results → Medchem / investor pack**: one-click (or one short panel) download of a **PDF and/or ZIP** that a chemist can drop into PowerPoint / Google Slides.

### Goal (buyer story)
“After a run, I click **Download medchem pack**, get one file with my top poses, 2D interaction maps, and a methods line (engine, box, redock RMSD if I validated) — ready for tomorrow’s meeting.”

### Pack contents (v1 — commit to this unless I override)
1. **Cover / run header** — station, run id, target(s), date, engine (Vina/GNINA), docking mode if relevant
2. **Methods line (1 short paragraph or bullet block)** — scoring engine; grid box center/size (or “auto from native ligand”); exhaustiveness/modes if cheap; **redock RMSD** when present in `redocking_validation.json` for the target; honest score disclaimer (reuse `export/limitations.py` / SCIENTIFIC_LIMITATIONS tone — one line, not a lecture)
3. **Top hits table** — top N ligands (default 10, configurable 5–20): name, affinity (+ CNN if Pro/GNINA), target
4. **2D interaction maps** — best-effort embed of existing PLIP/interaction heatmaps or per-ligand 2D summaries when files exist; if PLIP was not run, say so calmly and still ship the rest of the pack (do not hard-fail)
5. **Top pose visuals** — best-effort: embed existing publication/pose preview PNGs if available; optional simple 2D ligand depiction from SMILES (RDKit) for top hits when 3D screenshots are missing. Do **not** require ChimeraX in v1 for the pack to succeed
6. **Optional appendix** — link/path note that full CSVs live under Results exports (don’t dump huge tables)

### Deliverable formats
- **Primary:** one **PDF** (`*_medchem_pack.pdf` or similar) — slide/print friendly (landscape or portrait pages that screenshot well)
- **Secondary (strongly preferred if cheap):** a **ZIP** with the PDF + individual PNGs (maps / pose cards) named for PPT insertion
- **Not required in v1:** real `.pptx` generation (PDF + PNGs is enough for “PPT-friendly”)

### Product decisions (defaults)
1. **Tier:** Pro+ (Enterprise inherits). Academic: teaser on Results (“Pro: one-click medchem pack”) — no silent mid-flow 403. Prefer reuse existing export permissions (`export_data` / same as report.pdf).
2. **Surface:** React **Results** page — clear button **Download medchem pack** near publication figures / exports (not buried only in Benchmark). Streamlit parity only if trivial.
3. **Scope:** Uses current Results view scope (selected / latest / all → resolve to a concrete run like other exports).
4. **Top N:** default 10; query/body param `top_n` capped (e.g. 5–20).
5. **No new docking.** Compose existing artifacts + PDF builder. Prefer extending `pdf_export` / a new `export/medchem_pack.py` rather than a second science path.
6. **Honest copy:** Pack is a communication aid, not clinical validation; scores are docking scores.

### Suggested implementation
**Backend**
- e.g. `GET` or `POST /stations/{id}/exports/medchem-pack.pdf` (+ optional `/medchem-pack.zip`)
- Gather: manifest, screening rows, grid/engine from run config/manifest, redock sidecar, publication/PLIP figure paths under `results/`
- Build PDF with FPDF (already used) embedding images when present
- Unit tests with fixture CSVs + tiny PNG bytes — no live Vina/ChimeraX

**Frontend**
- `api.ts` download helper
- Results button + busy/error states; Academic teaser

**Docs**
- Short `docs/MEDCHEM_PACK.md` (what’s in the pack, Pro+)
- Note in `docs/UPDATES.md` / TIER_COMPARISON if needed

### Acceptance checklist
- [ ] Pro chemist downloads one PDF (and ideally ZIP) from Results for a completed run
- [ ] Pack includes methods line with engine + box; RMSD when redock exists
- [ ] Top hits table present; 2D maps / pose images best-effort with calm gaps if missing
- [ ] Academic teaser only
- [ ] Reuses artifacts/APIs — no new docking engine
- [ ] Tests without live docking / ChimeraX
- [ ] Distinct from Benchmark enrichment and Benchling push in UI copy + docs

## Out of scope for v1
- Native PowerPoint `.pptx` authoring
- Full ChimeraX ray-trace movie export
- Auto-running PLIP if missing (optional “hint: enable PLIP on next run” is enough)
- Benchmark AUC/EF pages inside this pack
- ELN push, first-run wizard changes
- `update-customer` / desktop rebuild unless I ask

## Do NOT
- Browse AUDIT_BACKLOG.md wholesale
- Reopen Benchling / First-run / Benchmark packs unless a regression blocks this
- Claim the pack proves potency or replaces crystal structures
- Fail the whole download solely because PLIP figures are absent

## First actions
1. Skim ONLY: `export/pdf_export.py`, `export/limitations.py`, `results_export_routes.py` (methods + report.pdf + publication-figures), `viz/publication_plots.py`, redock sidecar load helpers, Results UI export/publication controls, PLIP figure paths if obvious.
2. Propose a 1-page plan: button label, PDF page outline, what is reused vs new.
3. Ask at most 1–2 decisions if needed (PDF-only vs PDF+ZIP; landscape vs portrait), then implement.
4. Stop at acceptance checklist; summarize the chemist click path.

Begin with the short plan — no giant exploration.
```

## How to use

1. Open a **new Agent chat**.
2. Paste the fenced block as the **entire first message**.
3. After the plan, confirm any small format choice (e.g. **PDF + ZIP**, portrait), then say **Implement**.
4. When done, ask them (or this chat) to **rebuild web + image** if you need desktop synced.

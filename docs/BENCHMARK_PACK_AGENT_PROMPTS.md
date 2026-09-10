# Benchmark / Enrichment Pack — Agent Prompts (token-minimized)

Copy **one** block into a **new Agent chat**. Run in order **0 → 1 → 2 → 3 → 4**.  
Do **not** paste this whole file into one chat.

**Goal:** Pro+ **Benchmark / enrichment pack** — one-click (or short wizard) answer to: “Does this docking setup recover known actives / enrich vs decoys?” Chemist-facing report (AUC, EF, optional redock summary). Builds trust in demos and POCs.

**Already exists — DO NOT rebuild:**
- `src/docking_pro/chemistry/vs_metrics.py` — `roc_auc`, `enrichment_factor`
- `src/docking_pro/ui/components/vs_metrics_panel.py` — manual labeled CSV upload UI (extend / wrap; don’t duplicate math)
- `src/docking_pro/validation/receptor_validation.py` — per-target redock + `results/redocking_validation.json` sidecar
- `docs/SCIENTIFIC_LIMITATIONS.md` — honest score caveats (keep positioning)
- `src/docking_pro/export/pdf_export.py` — FPDF report style to reuse for PDF export

**Product decisions (locked):**
- **Tier:** Pro+ (`Feature.BENCHMARK_PACK` in `_PRO_FEATURES` → Pro and Enterprise). Academic: teaser / upgrade CTA only.
- **Entry point:** Main wizard under **Results** (next to existing VS metrics). Optional short link/note on **Setup** near “Validate this target” pointing to Results — **not** a second full wizard.
- **Inputs:** (a) tiny **built-in demo** actives/decoys set for one-click POC demos — must be **clearly labeled as demo data**; (b) **template CSV** upload for real labeled screens (reuse / extend VS metrics template).
- **v1 report:** ROC-AUC, EF@1% (+ one other EF fraction if cheap), counts, optional latest redock for the target, Markdown + PDF export.
- **Honest copy:** enrichment ≠ clinical validation; link `docs/SCIENTIFIC_LIMITATIONS.md`. No Part 11 / calibrated Kd/IC50 claims.

**Design rules (all chats):**
- Minimal diffs; reuse `vs_metrics` and redock sidecar loaders.
- Gate new pack capabilities on `Feature.BENCHMARK_PACK` (Pro+).
- Focused unit tests; no live external decoy DB downloads.
- Do not reopen ELN / Compliance / Identity unless a regression blocks benchmarks.
- Do not implement full CASF suite, FEP/MM-GBSA, or native SAML/IT packs.
- Do not edit `AUDIT_BACKLOG.md` unless a chat explicitly says to.
- Do not browse the whole repo — Read ONLY lists are law.

**Report artifact contract** (Chat 0 stubs; Chat 1 defines; Chats 2–3 consume):

```text
BenchmarkReport
  schema_version: 1
  created_at: str (ISO-8601 UTC)
  source: "demo" | "labeled_csv" | "screening_plus_labels"
  is_demo: bool                    # True when built-in demo data used
  target_name: str | None
  run_id: str | None
  n_compounds: int
  n_actives: int
  n_decoys: int
  roc_auc: float | None            # nan → None in JSON
  ef_1pct: float | None
  ef_xpct: float | None            # e.g. EF@5% or EF@10% — pick one, document
  ef_fraction: float               # the x in ef_xpct (e.g. 0.05)
  redock: {                        # optional; omit or null if none
    target_name, status, rmsd_angstrom, detail, checked_at
  } | None
  disclaimer: str                  # short fixed honest text + SCIENTIFIC_LIMITATIONS pointer
```

---

## CHAT 0 — Feature gate + package scaffold + tier docs (run first)

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Who I am
Product owner, not a software engineer. Prefer plain language in the End summary. Keep the diff small.

## Mission
Scaffold the Pro+ Benchmark / enrichment pack. Do NOT implement the metrics pipeline, demo set, UI wizard, or PDF export yet — only the feature gate, package layout, positioning docs, and TIER_COMPARISON row.

## Read ONLY these files
- src/docking_pro/licensing/tier_manager.py
- src/docking_pro/chemistry/vs_metrics.py
- src/docking_pro/ui/components/vs_metrics_panel.py  (header + compute_vs_metrics_from_frame / scores_df_to_vs_template only)
- src/docking_pro/validation/receptor_validation.py  (RedockingResult + load_redocking_result only — grep then read)
- docs/TIER_COMPARISON.md
- docs/SCIENTIFIC_LIMITATIONS.md  (tone for disclaimers — first ~60 lines)
- docs/COMPLIANCE_PACK_AGENT_PROMPTS.md OR docs/IDENTITY_METERING_AGENT_PROMPTS.md  (Chat 0 style only — do not edit)

## Implement
1. Add Feature.BENCHMARK_PACK = "benchmark_pack" to Feature enum and _PRO_FEATURES in tier_manager.py (Pro and Enterprise inherit; Academic false).
2. Create package layout (stubs OK — NotImplementedError or TODO placeholders for later chats):
   - src/docking_pro/benchmark/__init__.py
   - src/docking_pro/benchmark/report.py       # BenchmarkReport dataclass stub + schema_version=1 fields from docs/BENCHMARK_PACK_AGENT_PROMPTS.md contract
   - src/docking_pro/benchmark/pipeline.py     # stub: build_benchmark_report(...) for Chat 1
   - src/docking_pro/benchmark/demo_data.py    # stub: load_demo_labels() for Chat 2
   - src/docking_pro/benchmark/export.py       # stub: to_markdown / to_pdf for Chat 3
3. docs/BENCHMARK_PACK.md (< ~90 lines):
   - What chemists get: AUC, EF, optional redock, Markdown/PDF report
   - Pro+ gating; Academic teaser only
   - Inputs: built-in demo (clearly labeled) + labeled CSV / screening+labels
   - Explicit non-claims: enrichment ≠ clinical validation; not full CASF; not calibrated Kd/IC50; point to SCIENTIFIC_LIMITATIONS.md
   - Entry point: Results wizard; Setup only links to Results
   - Env / follow-up placeholders for Chats 1–4 (keep short)
4. docs/TIER_COMPARISON.md:
   - One row under an appropriate science/analysis or deployment section:
     "Benchmark / enrichment pack (AUC, EF, redock summary report)" — Academic —, Pro ✓, Enterprise ✓
   - One sentence in the Pro sales blurb (not only Enterprise)
5. tests/test_benchmark_pack_feature.py — Feature.BENCHMARK_PACK true for Pro and Enterprise; false for Academic.

## Do NOT
- Implement AUC/EF pipeline beyond stubs
- Add demo CSV contents yet
- Touch Results/Setup UI, upgrade_panel, or PDF export
- Move ELN/Compliance/Identity features or reopen those packs
- Claim Part 11 or clinical validation

End with: files changed, Feature name, package paths, how Chats 1–3 should import from docking_pro.benchmark.
```

---

## CHAT 1 — Core metrics pipeline → report artifact

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Implement the core Benchmark report builder: labeled scores → ROC-AUC + EF metrics → BenchmarkReport artifact. Reuse existing vs_metrics math. No UI, no demo set, no PDF yet.

## Prerequisites
Chat 0 must exist:
- Feature.BENCHMARK_PACK
- src/docking_pro/benchmark/report.py
- src/docking_pro/benchmark/pipeline.py
If missing, STOP and say Chat 0 is required.

## Read ONLY
- src/docking_pro/benchmark/report.py
- src/docking_pro/benchmark/pipeline.py
- src/docking_pro/benchmark/__init__.py
- src/docking_pro/chemistry/vs_metrics.py
- src/docking_pro/ui/components/vs_metrics_panel.py  (compute_vs_metrics_from_frame, _REQUIRED_VS_COLUMNS, aliases — reuse column rules)
- src/docking_pro/licensing/tier_manager.py  (Feature.BENCHMARK_PACK only)
- docs/BENCHMARK_PACK.md  (update metrics section if needed)
- docs/BENCHMARK_PACK_AGENT_PROMPTS.md  (report contract only)

## Implement
1. report.py: solidify BenchmarkReport dataclass matching the contract (schema_version=1). Include to_dict() / from_dict() with nan→None for JSON safety. Fixed short disclaimer string pointing at docs/SCIENTIFIC_LIMITATIONS.md.
2. pipeline.py:
   - normalize_labels_frame(df) → DataFrame with ligand_id, score, label (1/0); raise ValueError on missing columns (same rules as VS panel)
   - build_benchmark_report(labels_df, *, source, is_demo=False, target_name=None, run_id=None, redock=None, ef_fraction=0.05) -> BenchmarkReport
     - Gate: if Feature.BENCHMARK_PACK not enabled, raise PermissionError (or clear DomainError if one exists — match repo style)
     - Compute roc_auc, ef_1pct via chemistry.vs_metrics; also EF at ef_fraction (default 5%)
     - Fill n_compounds / n_actives / n_decoys
     - Attach redock dict only if provided (Chat 2 wires loader)
   - Optional: save_benchmark_report(report, path) / load_benchmark_report(path) as JSON under results/benchmark/ (atomic write if easy)
3. Prefer calling into compute_vs_metrics_from_frame or shared helpers rather than copying AUC/EF loops.
4. tests/test_benchmark_pipeline.py:
   - Perfect ranking → high AUC / EF
   - All-active or all-decoy → nan/None handled cleanly
   - Feature off → rejected
   - to_dict round-trip

## Do NOT
- Build Streamlit UI
- Add demo molecules/CSV
- Generate PDF
- Call GNINA/Vina or run docking
- Download external decoy databases

End with: build_benchmark_report signature, where JSON is saved (if any), EF fraction chosen.
```

---

## CHAT 2 — Demo data + template CSV + redock attach

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Add (1) a tiny built-in demo actives/decoys set clearly labeled as demo, (2) helpers to build a labeled template from screening scores, (3) attach latest redock summary for a target into the report. No full Results wizard UI yet (thin helpers only).

## Prerequisites
Chat 0 package + Chat 1 build_benchmark_report. If missing, STOP.

## Read ONLY
- src/docking_pro/benchmark/demo_data.py
- src/docking_pro/benchmark/pipeline.py
- src/docking_pro/benchmark/report.py
- src/docking_pro/ui/components/vs_metrics_panel.py  (scores_df_to_vs_template)
- src/docking_pro/validation/receptor_validation.py  (RedockingResult, load_redocking_result, classify_redocking_rmsd)
- docs/BENCHMARK_PACK.md
- tests/test_benchmark_pipeline.py

## Implement
1. demo_data.py:
   - Tiny synthetic set (~20–40 rows): mix of actives (label=1) and decoys (label=0) with scores that produce a sensible non-trivial AUC for demos
   - ligand_id values prefixed or named so they are obviously fake (e.g. DEMO_ACTIVE_01, DEMO_DECOY_01)
   - load_demo_labels() -> DataFrame[ligand_id, score, label]
   - DEMO_BANNER / is_demo metadata constant for UI copy: must say this is **demo data**, not a customer assay
   - Optional: ship as package data CSV under src/docking_pro/benchmark/data/demo_actives_decoys.csv if cleaner than inline
2. pipeline.py (or small labels_io helper):
   - template_from_scores(scores_df) — reuse scores_df_to_vs_template (import; don’t fork)
   - merge_uploaded_labels(scores_or_template_df, labels_df) if useful; else document that upload must include score+label
   - attach_redock(report_or_builder, target_name) -> uses load_redocking_result(target_name); map RedockingResult fields into report.redock; no-op if none
3. Convenience: build_demo_benchmark_report(target_name: str | None = None) -> BenchmarkReport with source="demo", is_demo=True, optional redock attach
4. docs/BENCHMARK_PACK.md: document demo vs real CSV paths; stress demo labeling
5. tests/test_benchmark_demo_data.py:
   - demo loads; is_demo True; AUC is finite
   - redock attach when sidecar fixture present; None when absent
   - template columns match VS panel expectations

## Do NOT
- Build the Streamlit wizard (Chat 3)
- PDF export (Chat 3)
- Fetch DUD-E / LIT-PCBA / huge public sets from the network
- Change redocking science thresholds

End with: how to load demo, how redock attaches, demo row count.
```

---

## CHAT 3 — Results wizard UI + Setup note + Markdown/PDF export

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Ship the chemist-facing Benchmark wizard on Results (next to VS metrics), a short Setup note linking to Results (not a second wizard), and Markdown + PDF export of BenchmarkReport.

## Prerequisites
Chats 0–2: Feature.BENCHMARK_PACK, build_benchmark_report, demo_data, redock attach. If missing, STOP.

## Read ONLY
- src/docking_pro/benchmark/export.py
- src/docking_pro/benchmark/pipeline.py
- src/docking_pro/benchmark/demo_data.py
- src/docking_pro/benchmark/report.py
- src/docking_pro/ui/components/vs_metrics_panel.py
- src/docking_pro/ui/app.py  (ONLY the Results block that calls render_vs_metrics_panel ~1542, and Setup redock block ~2612–2680 — do not read whole file)
- src/docking_pro/export/pdf_export.py  (FPDF patterns / _pdf_safe)
- src/docking_pro/ui/components/upgrade_panel.py  (teaser pattern only — full upgrade row is Chat 4)
- docs/BENCHMARK_PACK.md
- docs/SCIENTIFIC_LIMITATIONS.md  (disclaimer tone)

## Implement
1. export.py:
   - report_to_markdown(report: BenchmarkReport) -> str
   - report_to_pdf_bytes(report: BenchmarkReport) -> bytes  (reuse fpdf style from pdf_export; keep simple — title, metrics, counts, optional redock, disclaimer)
   - If is_demo: watermark/banner “DEMO DATA — not a customer assay” at top of Markdown and PDF
2. New UI module preferred: src/docking_pro/ui/components/benchmark_panel.py
   - render_benchmark_panel(scores_df, *, target_name=None, run_id=None)
   - If Feature.BENCHMARK_PACK off: short Academic teaser + render_upgrade_panel (or caption pointing to Pro) — no full wizard
   - If on: short wizard steps:
     a) Choose input: “Run built-in demo (demo data)” | “Upload labeled CSV” | “Download scores template (add labels)”
     b) Optional checkbox: include latest redock for current target (if target_name known)
     c) Generate report → show metrics + disclaimer
     d) Download Markdown + PDF
   - Keep existing render_vs_metrics_panel working; place benchmark panel adjacent (above/below) without removing VS metrics unless redundant — prefer benchmark as the Pro pack entry and leave VS panel as advanced/manual
3. Wire in app.py Results section next to render_vs_metrics_panel(filtered_df) — pass target/run if already in scope (minimal change).
4. Setup: near “Validate this target”, add one short caption/link: e.g. “After redocking, generate an enrichment report under Results → Benchmark” — no second wizard.
5. Honest UI copy: enrichment ≠ clinical validation; link or cite SCIENTIFIC_LIMITATIONS.
6. tests: tests/test_benchmark_export.py — markdown contains AUC/disclaimer; demo banner present when is_demo; PDF bytes non-empty (smoke).

## Do NOT
- Duplicate a full wizard on Setup
- Reimplement metrics math
- Touch Admin tab / upgrade_panel feature matrix row (Chat 4)
- Claim calibrated potency or Part 11

End with: Results entry point, Setup note location, export function names.
```

---

## CHAT 4 — upgrade_panel, env notes, tests glue, release docs

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Finish customer-facing glue for the Benchmark / enrichment pack: upgrade CTA matrix, env/docs notes, any missing feature tests, release doc pointers. Assume Chats 0–3 landed.

## Read ONLY
- src/docking_pro/ui/components/upgrade_panel.py
- src/docking_pro/licensing/tier_manager.py
- docs/TIER_COMPARISON.md
- docs/BENCHMARK_PACK.md
- docs/CUSTOMER_INSTALL.md  (or equivalent install doc — grep “ELN_CONNECTORS” / “IDENTITY_METERING” one-liners)
- .env.customer.pro and/or .env.customer.enterprise  (comment style only)
- src/docking_pro/benchmark/  (confirm public helpers)
- tests/test_benchmark_pack_feature.py
- docs/HANDOFF_BENCHMARK_PACK.md  (optional — do not expand scope)

## Implement
1. upgrade_panel.py: add row
   ("Benchmark / enrichment pack", "—", "✓", "✓", Feature.BENCHMARK_PACK)
2. Finalize docs/BENCHMARK_PACK.md: real UI paths (Results → Benchmark), demo labeling, export formats, non-claims, link SCIENTIFIC_LIMITATIONS.md
3. CUSTOMER_INSTALL.md (or closest customer doc): one-liner → docs/BENCHMARK_PACK.md
4. .env.customer.pro / .env.customer.enterprise: brief commented note that Benchmark pack is license-gated via Pro+ Feature.BENCHMARK_PACK (no new secrets required unless Chat 1–3 introduced an optional env — document only what exists)
5. If release/README or docs list packs for v1.0.x, add Benchmark pack to that list in one line (only if such a list already exists — don’t create a new release process)
6. tests/test_benchmark_pack_docs_or_upgrade.py — upgrade_panel row present; Feature Pro+/Academic asserts; optional docstring/path smoke for docs/BENCHMARK_PACK.md
7. Fix any small gaps from Chats 0–3 that block “pack complete” (import exports in benchmark/__init__.py if missing). Do not start CASF or new science.

## Do NOT
- Reopen ELN / Compliance / Identity
- Add native SAML or IT features
- Rebuild Windows bundles unless explicitly asked outside this chat
- Broad repo cleanup

End with: upgrade row, docs paths, confirmation Academic teaser vs Pro wizard behavior.
```

---

## Parallelism note

| Chat | Depends on | Can parallelize with |
| --- | --- | --- |
| 0 | — | alone |
| 1 | 0 | alone (before 2–3) |
| 2 | 0 + 1 | alone (before 3) |
| 3 | 0 + 1 + 2 | alone |
| 4 | 0 + ideally 1–3 | alone last |

Unlike ELN connectors, these chats are **mostly serial** (report → demo/redock → UI/export → glue).

---

## Suggested layout (Chat 0)

```text
src/docking_pro/benchmark/
  __init__.py
  report.py          # Chat 0 stub → Chat 1 solidify
  pipeline.py        # Chat 1 (+ Chat 2 redock/template helpers)
  demo_data.py       # Chat 2
  export.py          # Chat 3
  data/              # optional Chat 2 demo CSV
    demo_actives_decoys.csv
src/docking_pro/ui/components/benchmark_panel.py   # Chat 3
docs/BENCHMARK_PACK.md
```

## Out of scope (all chats)

- Full CASF / PDBbind suite automation  
- FEP / MM-GBSA  
- Live download of huge external decoy DBs without a caching strategy  
- Second full wizard on Setup  
- Part 11 / calibrated Kd/IC50 claims  
- ELN / Compliance / Identity pack changes  
- Native SAML SP / more IT packs  
```

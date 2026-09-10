# Library Screening Presets — Agent Prompts (token-minimized)

Copy **one** block into a **new Agent chat**. Run in order **0 → 1 → 2 → 3**.  
Do **not** paste this whole file into one chat.

**Goal:** Pro+ **Library screening presets** — one-click (or two-click) way for a chemist to load a **named, curated mini-library** into the ligand library — e.g. “Fragment-like demo (N)”, “Drug-like mini set (N)”, “Diversity POC set (N)” — without hunting for a CSV. Speeds demos, POCs, and first screens. Enterprise inherits Pro.

**Already exists — DO NOT rebuild:**
- `Feature.LOCAL_BATCH` + batch CSV upload / queue (`ui/components/batch_run.py`, `batch/queue_runner.py`)
- Ligand library add-from-CSV / SDF paths on Ligands tab (`ui/components/ligand_input.py`, `library_tables.py`, CSV import in `ui/app.py`)
- Tier gating: `Feature` enum + `_PRO_FEATURES` in `licensing/tier_manager.py`
- `upgrade_panel.py` + `docs/TIER_COMPARISON.md` row patterns (see Benchmark pack)
- Honest disclaimer tone from `docs/SCIENTIFIC_LIMITATIONS.md`

**Product decisions (locked):**
- **Tier:** Pro+ (`Feature.LIBRARY_PRESETS` in `_PRO_FEATURES` → Pro and Enterprise). Academic: teaser / upgrade CTA only.
- **v1 presets:** 2–3 tiny built-in sets as package data (CSV), clearly labeled **demo / curated examples**. Suggested: Fragment-like demo (~24), Drug-like mini (~24), Diversity POC (~24). Synthetic IDs (`PRESET_FRAG_XX`, `PRESET_DRUG_XX`, `PRESET_DIV_XX`).
- **Entry point:** **Ligands tab** (primary) — “Load screening preset” next to CSV/SDF import. Batch tab: short caption only (“presets land in the library first”) — **no** auto-queue in v1.
- **Action:** load preset → add ligands to current station library with confirm counts + disclaimer.
- **Honest copy:** example / demo libraries for workflow setup — not validated screening collections, not DUD-E/LIT-PCBA, not therapeutic claims.
- **NOT in v1:** live download of huge public decoy DBs; vendor marketplace; MM-GBSA; Academic batch beyond teaser; “queue for batch” checkbox.

**Design rules (all chats):**
- Minimal diffs; reuse existing library-add path (same shape as CSV import: `{id: {smiles, active: True}}`).
- Gate on `Feature.LIBRARY_PRESETS` (Pro+).
- Focused unit tests; no network downloads of chemical libraries.
- Do not reopen Benchmark / ELN / Compliance / Identity unless a regression blocks this.
- Do not edit `AUDIT_BACKLOG.md` unless a chat explicitly says to.
- Do not browse the whole repo — Read ONLY lists are law.

**Catalog / ligand contract** (Chat 0 stubs; Chat 1 defines; Chat 2 consumes):

```text
LibraryPresetMeta
  id: str                    # e.g. "fragment_like_demo"
  title: str                 # chemist-facing name
  description: str           # one short sentence
  n_ligands: int
  id_prefix: str             # e.g. "PRESET_FRAG_"
  is_demo: bool              # always True in v1
  disclaimer: str            # short fixed honest text + SCIENTIFIC_LIMITATIONS pointer

load_preset_ligands(preset_id) -> list[{ligand_id, smiles}]
  # or DataFrame with ligand_id, smiles columns
  # Feature.LIBRARY_PRESETS must be enabled or raise PermissionError
```

---

## CHAT 0 — Feature gate + package scaffold + tier docs (run first)

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Who I am
Product owner, not a software engineer. Prefer plain language in the End summary. Keep the diff small.

## Mission
Scaffold the Pro+ Library screening presets pack. Do NOT implement preset CSVs, loaders, or Ligands UI yet — only the feature gate, package layout, positioning docs, and TIER_COMPARISON row.

## Read ONLY these files
- src/docking_pro/licensing/tier_manager.py
- docs/TIER_COMPARISON.md
- docs/SCIENTIFIC_LIMITATIONS.md  (tone — first ~40 lines)
- docs/BENCHMARK_PACK.md  (pack-doc style only — do not edit)
- docs/LIBRARY_PRESETS_AGENT_PROMPTS.md  (this contract)
- pyproject.toml  (package-data section only — add library_presets data glob)

## Implement
1. Add Feature.LIBRARY_PRESETS = "library_presets" to Feature enum and _PRO_FEATURES in tier_manager.py (Pro and Enterprise inherit; Academic false).
2. Create package layout (stubs OK — NotImplementedError or TODO placeholders for later chats):
   - src/docking_pro/library_presets/__init__.py
   - src/docking_pro/library_presets/catalog.py   # LibraryPresetMeta stub + list_presets() stub
   - src/docking_pro/library_presets/loader.py    # load_preset_ligands(preset_id) stub
   - src/docking_pro/library_presets/data/        # empty dir + .gitkeep (CSVs in Chat 1)
3. pyproject.toml: add "docking_pro.library_presets" = ["data/*.csv"] under [tool.setuptools.package-data]
4. docs/LIBRARY_PRESETS.md (< ~90 lines):
   - What chemists get: named mini-libraries → ligand library in one/two clicks
   - Pro+ gating; Academic teaser only
   - Three v1 presets (names + synthetic ID prefixes); demo/curated labeling
   - Entry: Ligands tab; Batch caption only (no auto-queue)
   - Explicit non-claims; point to SCIENTIFIC_LIMITATIONS.md
   - Follow-up placeholders for Chats 1–3 (keep short)
5. docs/TIER_COMPARISON.md:
   - One row under Docking & scoring OR Analysis (prefer near library/batch science): 
     "Library screening presets (demo mini-libraries)" — Academic —, Pro ✓, Enterprise ✓
   - One sentence in the Pro sales blurb
6. tests/test_library_presets_feature.py — Feature.LIBRARY_PRESETS true for Pro and Enterprise; false for Academic.

## Do NOT
- Add preset CSV contents yet
- Touch Ligands/Batch UI or upgrade_panel
- Reopen Benchmark / ELN / Compliance / Identity
- Claim validated screening collections or therapeutic use

End with: files changed, Feature name, package paths, how Chats 1–2 should import from docking_pro.library_presets.
```

---

## CHAT 1 — Preset catalog + loaders + packaged CSVs + unit tests

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Implement the preset catalog and loaders: list_presets + load_preset_ligands → list/DataFrame of {ligand_id, smiles}. Ship three tiny packaged CSVs. No Streamlit UI yet.

## Prerequisites
Chat 0 must exist:
- Feature.LIBRARY_PRESETS
- src/docking_pro/library_presets/catalog.py
- src/docking_pro/library_presets/loader.py
If missing, STOP and say Chat 0 is required.

## Read ONLY
- src/docking_pro/library_presets/catalog.py
- src/docking_pro/library_presets/loader.py
- src/docking_pro/library_presets/__init__.py
- src/docking_pro/licensing/tier_manager.py  (Feature.LIBRARY_PRESETS only)
- src/docking_pro/batch/queue_runner.py  (parse_ligand_csv signature / expected CSV columns — reuse format)
- docs/LIBRARY_PRESETS.md
- docs/LIBRARY_PRESETS_AGENT_PROMPTS.md  (catalog contract only)
- docs/SCIENTIFIC_LIMITATIONS.md  (disclaimer tone)

## Implement
1. catalog.py:
   - LibraryPresetMeta dataclass matching the contract (is_demo=True for all v1)
   - Fixed DISCLAIMER string (demo / workflow setup; not validated screens; link SCIENTIFIC_LIMITATIONS)
   - list_presets() -> list[LibraryPresetMeta] for the three built-ins
   - get_preset(preset_id) -> LibraryPresetMeta | raise KeyError
2. Three packaged CSVs under src/docking_pro/library_presets/data/:
   - fragment_like_demo.csv  (~20–30 rows): ligand_id, smiles — IDs PRESET_FRAG_01…
   - drug_like_mini.csv      (~20–30 rows): PRESET_DRUG_01…
   - diversity_poc.csv       (~20–30 rows): PRESET_DIV_01…
   - Use simple, well-known public SMILES (e.g. common fragments / drug-like examples). Prefer chemically valid SMILES RDKit can parse. No vendor catalogs. Mark as demo in docs/filenames only — IDs already synthetic.
3. loader.py:
   - load_preset_ligands(preset_id) -> list[dict] with keys ligand_id, smiles (or DataFrame — pick one, document, export both helpers if cheap)
   - Gate: if Feature.LIBRARY_PRESETS not enabled, raise PermissionError
   - Unknown preset_id → KeyError / ValueError with clear message
4. __init__.py: export list_presets, get_preset, load_preset_ligands, LibraryPresetMeta, DISCLAIMER
5. docs/LIBRARY_PRESETS.md: document preset IDs, CSV paths, row counts, ID prefixes
6. tests/test_library_presets_catalog.py:
   - list_presets returns 3; each has n_ligands matching CSV
   - load_preset_ligands returns expected count; IDs match prefix; SMILES non-empty
   - Feature off → PermissionError
   - Unknown id → error

## Do NOT
- Build Streamlit UI (Chat 2)
- Auto-queue for batch
- Download external libraries from the network
- Touch upgrade_panel / CUSTOMER_INSTALL (Chat 3)

End with: preset_ids, row counts, load_preset_ligands return type.
```

---

## CHAT 2 — Ligands UI chooser + Academic teaser + library add path

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Ship the chemist-facing “Load screening preset” control on the Ligands tab: chooser → confirm count + disclaimer → add to station library. Academic teaser only. Optional short Batch caption. No upgrade_panel matrix row yet (Chat 3).

## Prerequisites
Chats 0–1: Feature.LIBRARY_PRESETS, list_presets, load_preset_ligands. If missing, STOP.

## Read ONLY
- src/docking_pro/library_presets/catalog.py
- src/docking_pro/library_presets/loader.py
- src/docking_pro/library_presets/__init__.py
- src/docking_pro/ui/components/ligand_input.py  (CSV add patterns)
- src/docking_pro/ui/app.py  (ONLY Ligands CSV/SDF import block ~869–960 — do not read whole file)
- src/docking_pro/ui/components/batch_run.py  (header + where to add one caption — grep LOCAL_BATCH / render)
- src/docking_pro/ui/components/upgrade_panel.py  (teaser pattern only — full row is Chat 3)
- src/docking_pro/licensing/tier.py  (pro_feature_label)
- docs/LIBRARY_PRESETS.md
- docs/SCIENTIFIC_LIMITATIONS.md  (disclaimer tone)

## Implement
1. Prefer new UI helper: src/docking_pro/ui/components/library_presets_panel.py
   - render_library_presets_loader(master, *, station_id) -> updated master (or None if no change)
   - If Feature.LIBRARY_PRESETS off: short Academic teaser + upgrade CTA (render_upgrade_panel or pro_feature_label) — no load
   - If on:
     a) Selectbox / radio of list_presets() titles with (N) counts
     b) Show disclaimer (catalog DISCLAIMER)
     c) Confirm button: “Add N ligands to library”
     d) On confirm: load_preset_ligands → merge into master["ligands"] as {id: {smiles, active: True}} (same shape as CSV import in app.py)
     e) Duplicate IDs: skip existing IDs and report how many added vs skipped (do not silently overwrite)
     f) success caption with counts
2. Wire in app.py Ligands section near CSV/SDF expanders — expander or section titled “Load screening preset”.
3. batch_run.py: one short caption when LOCAL_BATCH on: e.g. “Tip: load a screening preset under Ligands first, then queue from the library / CSV.” — no second chooser, no auto-queue.
4. docs/LIBRARY_PRESETS.md: document UI path (Ligands → Load screening preset).
5. tests: prefer a small unit test of merge/dedupe helper if extracted; avoid full Streamlit e2e unless repo already has a pattern — keep thin.

## Do NOT
- Auto-queue batch jobs from the preset loader
- Touch Admin / upgrade_panel feature matrix (Chat 3)
- Change Academic science limits beyond teaser
- Reopen Benchmark pack UI

End with: Ligands entry point, duplicate-ID behavior, Batch caption location.
```

---

## CHAT 3 — upgrade_panel, install/.env one-liners, docs glue tests

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Finish customer-facing glue for Library screening presets: upgrade CTA matrix, env/docs notes, any missing feature tests. Assume Chats 0–2 landed. Ship notes / customer bundles only if the product owner explicitly asks outside this chat.

## Read ONLY
- src/docking_pro/ui/components/upgrade_panel.py
- src/docking_pro/licensing/tier_manager.py
- docs/TIER_COMPARISON.md
- docs/LIBRARY_PRESETS.md
- docs/CUSTOMER_INSTALL.md  (or equivalent — grep BENCHMARK_PACK / LOCAL_BATCH one-liners)
- .env.customer.pro and/or .env.customer.enterprise  (comment style only)
- src/docking_pro/library_presets/  (confirm public helpers)
- tests/test_library_presets_feature.py

## Implement
1. upgrade_panel.py: add row
   ("Library screening presets", "—", "✓", "✓", Feature.LIBRARY_PRESETS)
2. Finalize docs/LIBRARY_PRESETS.md: real UI paths, preset names, non-claims, link SCIENTIFIC_LIMITATIONS.md
3. CUSTOMER_INSTALL.md (or closest): one-liner → docs/LIBRARY_PRESETS.md
4. .env.customer.pro / .env.customer.enterprise: brief commented note that Library presets are license-gated via Pro+ Feature.LIBRARY_PRESETS (no new secrets)
5. tests/test_library_presets_docs_or_upgrade.py — upgrade_panel row present; Feature Pro+/Academic asserts; optional docs path smoke
6. Fix small gaps from Chats 0–2 (exports in __init__.py if missing). Do not start marketplace or external DB downloads.

## Do NOT
- Rebuild customer bundles / Windows installers unless explicitly asked
- Reopen Benchmark / ELN / Compliance / Identity
- Broad repo cleanup

End with: upgrade row, docs paths, confirmation Academic teaser vs Pro loader behavior.
```

---

## Parallelism note

| Chat | Depends on | Can parallelize with |
| --- | --- | --- |
| 0 | — | alone |
| 1 | 0 | alone (before 2) |
| 2 | 0 + 1 | alone |
| 3 | 0 + ideally 1–2 | alone last |

Mostly serial: scaffold → data/loaders → UI → glue.

---

## Suggested layout (Chat 0)

```text
src/docking_pro/library_presets/
  __init__.py
  catalog.py         # Chat 0 stub → Chat 1 solidify
  loader.py          # Chat 1
  data/              # Chat 1 CSVs
    .gitkeep
    fragment_like_demo.csv
    drug_like_mini.csv
    diversity_poc.csv
src/docking_pro/ui/components/library_presets_panel.py   # Chat 2
docs/LIBRARY_PRESETS.md
docs/LIBRARY_PRESETS_AGENT_PROMPTS.md
```

## Out of scope (all chats)

- Live download of DUD-E / LIT-PCBA / huge public libraries  
- Vendor marketplace of paid libraries  
- Auto “queue for batch” from preset loader (v1 = library only)  
- MM-GBSA / FEP  
- Changing Academic batch limits beyond teaser  
- Clinical / validated screening collection claims  
- Benchmark / ELN / Compliance / Identity pack changes  

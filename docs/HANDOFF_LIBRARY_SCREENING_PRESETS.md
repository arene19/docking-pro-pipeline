# Handoff — Library screening presets (paste into a NEW chat)

Copy everything inside the fenced block below as the **entire first message** of a new Agent chat.

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Who I am / how to talk to me
I am the product owner, not a software engineer. Prefer plain language. When you need decisions, ask in business terms (Pro vs Enterprise, what chemists see). Do not dump large code tours unless I ask. Keep diffs small.

## Product (one paragraph)
Arene Docking is a commercial Docker + desktop (Tauri) molecular docking product sold as Academic / Pro / Enterprise from one image. Pro = lab science (GNINA, ADMET, API, Benchmark pack). Enterprise = team/governance (SSO, audit, ELN, compliance, identity/metering) and inherits Pro science features. We license it; Enterprise is quote-based.

## Already shipped (do NOT rebuild / do NOT reopen)
- Benchmark / enrichment pack (Pro+) — Feature.BENCHMARK_PACK, docs/BENCHMARK_PACK.md
- ELN/LIMS connectors, Compliance pack, Identity & metering (Enterprise)
- Batch CSV queue — Feature.LOCAL_BATCH, ui/components/batch_run.py, batch/queue_runner.py
- Ligand library editor / CSV / SDF upload on Ligands tab — ui/components/library_tables.py, ligand_input.py
- Customer bundles under release/docking-pro-{academic,pro,enterprise}-v1.0.1/ (rebuild only if I ask to ship)

## This chat’s mission
Plan and implement **Library screening presets** for **Pro and Enterprise** (Academic: teaser / upgrade CTA only).

### Goal (sales)
One-click (or two-click) way for a chemist to load a **named, curated mini-library** into the ligand library / batch path — e.g. “Fragment-like demo (N)”, “Approved-drug-like mini set (N)”, “Diversity POC set (N)” — without hunting for a CSV. Speeds demos, POCs, and first screens. Enterprise gets the same presets (inherits Pro).

### Building blocks ALREADY in repo (reuse — do not fork)
- Feature.LOCAL_BATCH + batch CSV upload / queue (Pro+)
- Ligand library add-from-CSV / SDF paths on Ligands tab
- Tier gating pattern: Feature enum + _PRO_FEATURES in licensing/tier_manager.py (Pro and Enterprise inherit)
- upgrade_panel.py + docs/TIER_COMPARISON.md row patterns (see BENCHMARK_PACK)
- Honest disclaimer tone from docs/SCIENTIFIC_LIMITATIONS.md

### Product decisions (LOCKED — do not re-ask unless I override)
- Tier: **Pro+** — Feature.LIBRARY_PRESETS = "library_presets" in _PRO_FEATURES (Enterprise inherits). Academic: teaser only.
- v1 presets (exactly three, ~24 each, packaged CSVs):
  - Fragment-like demo — PRESET_FRAG_XX
  - Drug-like mini set — PRESET_DRUG_XX
  - Diversity POC set — PRESET_DIV_XX
- Entry point: **Ligands tab** — “Load screening preset” next to CSV/SDF import.
- After load (**1A**): **library only** in v1. Batch tab gets a short caption: load presets on Ligands first. No “Also queue for batch” checkbox in v1.
- Honest copy: example libraries for workflow setup — not validated screens, not DUD-E/LIT-PCBA, not therapeutic claims.
- How to run (**2A**): write docs/LIBRARY_PRESETS_AGENT_PROMPTS.md, then implement Chat 0 in that conversation.
- NOT in v1: batch auto-queue checkbox; live huge public DB downloads; paid library marketplace; MM-GBSA.

## How I like work split (token-minimized)
If large, first write docs/LIBRARY_PRESETS_AGENT_PROMPTS.md with Chat 0–3 (or 0–4) style prompts (same pattern as docs/BENCHMARK_PACK_AGENT_PROMPTS.md): each chat lists Read ONLY files, Implement, Do NOT. Then implement Chat 0 in this conversation OR wait for me to run chats separately.

Suggested chat split:
0) Feature gate + package scaffold (docking_pro/library_presets/) + docs/LIBRARY_PRESETS.md + TIER_COMPARISON row + Pro sales blurb sentence + feature test
1) Preset catalog + loaders (list_presets, load_preset_ligands → DataFrame/list of {id, smiles, …}) + packaged tiny CSVs + unit tests
2) UI: Ligands “Load screening preset” wizard/chooser + Academic teaser; wire into library add path; optional Batch caption
3) upgrade_panel row, CUSTOMER_INSTALL / .env.customer.pro|enterprise one-liners, docs glue tests; ship notes only if I ask

## Do NOT
- Reopen Benchmark / ELN / Compliance / Identity unless a regression blocks this
- Download or vendor-ship large external libraries without an explicit product decision
- Claim clinical/validated screening collections or calibrated potency
- Touch Academic science beyond teaser CTA
- Bloat context: don’t read AUDIT_BACKLOG.md wholesale; don’t browse the whole repo

## First actions in this new chat
1. Skim ONLY: tier_manager.py Feature/_PRO_FEATURES; batch_run.py header + Ligands CSV import call sites in app.py; library_tables / ligand_input add-ligand helpers; TIER_COMPARISON.md; SCIENTIFIC_LIMITATIONS tone (~first 40 lines); BENCHMARK_PACK.md or HANDOFF style for pack docs
2. Propose a 1-page plan (what chemist clicks, which 2–3 presets, Pro gating, disclaimer)
3. Ask me to confirm 1–2 decisions if needed, then either write the agent prompt pack OR start Chat 0

Begin now with the short plan — no giant exploration.
```

---

After you paste that, tell the new chat either:
- **“Write the Chat 0–3 prompts only”**, or  
- **“Write prompts then implement Chat 0”**

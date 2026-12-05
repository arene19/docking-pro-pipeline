# Handoff — Benchmark / enrichment pack (paste into a NEW chat)

Copy everything inside the fenced block below as the **entire first message** of a new Agent chat.

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Who I am / how to talk to me
I am the product owner, not a software engineer. Prefer plain language. When you need decisions, ask in business terms (Pro vs Enterprise, what chemists see). Do not dump large code tours unless I ask.

## Product (one paragraph)
Arene Docking is a commercial Docker + desktop (Tauri) molecular docking product sold as Academic / Pro / Enterprise from one image. Pro = lab science (GNINA, ADMET, API). Enterprise = team/governance (SSO, audit, ELN connectors, compliance pack, identity/metering). We license it; Enterprise quote-based.

## Already shipped (do NOT rebuild)
- ELN/LIMS connectors (Benchling/Dotmatics/CDD) — docs/ELN_CONNECTORS.md, Feature.ELN_CONNECTORS
- Compliance & validation pack (e-sign PIN, legal hold, IQ/OQ) — docs/COMPLIANCE_PACK.md, Feature.COMPLIANCE_PACK
- Identity & metering (SAML→OIDC bridge readiness, SCIM, seat/job quotas) — docs/IDENTITY_METERING.md, Feature.IDENTITY_METERING
- Customer Windows bundles rebuilt under release/docking-pro-{academic,pro,enterprise}-v1.0.1/

## This chat’s mission
Plan and implement the **Benchmark / enrichment pack** — the next #1 sales feature for Pro (+ Enterprise POCs).

### Goal (sales)
One-click (or short wizard) answer to: “Does this docking setup recover known actives / enrich vs decoys?” Chemist-facing report (AUC, EF, redock summary). Builds trust in demos and POCs.

### Building blocks ALREADY in repo (reuse)
- src/docking_pro/chemistry/vs_metrics.py — roc_auc, enrichment_factor
- src/docking_pro/ui/components/vs_metrics_panel.py — manual labeled CSV upload UI
- src/docking_pro/validation/receptor_validation.py — per-target redock (“Validate this target”)
- docs/SCIENTIFIC_LIMITATIONS.md — honest score caveats (keep positioning)

### Product decisions (default unless I override)
- Tier: **Pro+** (Academic: no or teaser only; Enterprise inherits Pro)
- New Feature enum e.g. Feature.BENCHMARK_PACK = "benchmark_pack" in _PRO_FEATURES (and thus Enterprise)
- v1 scope: (a) wire screening scores + user active/decoy labels OR small built-in demo set, (b) compute AUC + EF@1%/EF@x%, (c) optional include latest redock result for the target, (d) PDF/markdown report + Results/Admin-adjacent UI entry
- NOT in v1: full CASF suite, FEP/MM-GBSA, live downloads of huge external DBs without caching strategy
- Honest copy: enrichment ≠ clinical validation; link SCIENTIFIC_LIMITATIONS

## How I like work split (token-minimized)
If the work is large, first write docs/BENCHMARK_PACK_AGENT_PROMPTS.md with Chat 0–4 style prompts (same pattern as docs/ELN_CONNECTOR_AGENT_PROMPTS.md, docs/COMPLIANCE_PACK_AGENT_PROMPTS.md, docs/IDENTITY_METERING_AGENT_PROMPTS.md): each chat lists Read ONLY files, Implement, Do NOT. Then implement Chat 0 in this conversation OR wait for me to run chats separately.

Suggested chat split if you create prompts:
0) Feature gate + package scaffold + docs/TIER_COMPARISON row
1) Core metrics pipeline (scores + labels → AUC/EF report artifact)
2) Built-in or template decoy/active input + redock summary attach
3) UI (Results or Setup) + PDF/export
4) Tests, upgrade_panel, .env notes, release doc list if needed

## Do NOT
- Reopen ELN / Compliance / Identity unless a regression blocks benchmarks
- Implement native SAML SP or more IT packs
- Claim Part 11 or calibrated Kd/IC50
- Bloat context: don’t read AUDIT_BACKLOG.md wholesale; don’t browse the whole repo

## First actions in this new chat
1. Skim ONLY: vs_metrics.py, vs_metrics_panel.py, receptor_validation redock entrypoints, tier_manager.py Feature enum, TIER_COMPARISON.md
2. Propose a 1-page plan (what user clicks, what report contains, Pro gating)
3. Ask me to confirm 1–2 decisions if needed, then either write the agent prompt pack OR start Chat 0 implementation

Begin now with the short plan — no giant exploration.
```

---

After you paste that, tell the new chat either:
- **“Write the Chat 0–4 prompts only”**, or  
- **“Write prompts then implement Chat 0”**

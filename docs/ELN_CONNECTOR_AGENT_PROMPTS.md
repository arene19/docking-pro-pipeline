# ELN / LIMS Connectors — Agent Prompts (token-minimized)

Copy **one** block into a **new Agent chat**. Run in order **0 → 1 → 2 → 3 → 4**.  
Do **not** paste this whole file into one chat.

**Goal:** Enterprise-only Native ELN/LIMS connectors for Benchling, Dotmatics, and CDD Vault — push docking hit results after a successful run.

**Design rules (all chats):**
- Minimal diffs; match existing `integrations/webhooks.py` patterns (tier gate, best-effort, no pipeline crash on failure).
- Secrets via env vars only (never commit tokens).
- Mock HTTP in tests; no live ELN calls.
- Do not implement SAML/SCIM, compliance pack, or new docking science.
- Do not edit unrelated files.

**Shared payload contract** (Chat 0 defines; Chats 1–3 consume):

```text
HitExportPayload
  station_id: str
  run_id: str
  project_name: str | None
  user_id: str | None
  completed_at: str (ISO-8601 UTC)
  ligands: list[{
    ligand_name: str
    smiles: str | None          # respect DOCKING_PRO_API_REDACT_JOBS / redaction helpers if present
    best_affinity: float | None
    best_cnn_affinity: float | None
    target: str | None
    interactions_summary: str | None
  }]
  source: "arene_docking"
  schema_version: 1
```

---

## CHAT 0 — Shared connector framework (run first)

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Build the SHARED Enterprise ELN/LIMS connector framework only. Do NOT implement Benchling, Dotmatics, or CDD clients yet (stubs/ABC only). Keep the diff small.

## Read ONLY these files (do not browse the whole repo)
- src/docking_pro/integrations/webhooks.py
- src/docking_pro/integrations/__init__.py
- src/docking_pro/licensing/tier_manager.py
- src/docking_pro/pipeline/orchestrator.py  (only the webhook/audit notify block near maybe_notify_run_webhook)
- tests/test_webhooks.py  (pattern for tier + mock HTTP tests)
- docs/TIER_COMPARISON.md  (add one row later in Chat 4 — skip docs here unless a one-line Feature note is required)

## Implement
1. Add Feature.ELN_CONNECTORS = "eln_connectors" to Feature enum and _ENTERPRISE_FEATURES in tier_manager.py.
2. Create package layout:
   - src/docking_pro/integrations/eln/__init__.py
   - src/docking_pro/integrations/eln/base.py
   - src/docking_pro/integrations/eln/payload.py
   - src/docking_pro/integrations/eln/dispatch.py
   - src/docking_pro/integrations/eln/config.py
3. payload.py: HitExportPayload dataclass + from_run_artifacts(station_id, run_id, ...) that loads screening CSV / manifest with best-effort column mapping (ligand_name, best_affinity, best_cnn_affinity, Target/target, SMILES if available). Cap ligands to top N (default 100, env DOCKING_PRO_ELN_MAX_LIGANDS). Respect SMILES redaction if an existing redaction helper exists; otherwise omit SMILES when DOCKING_PRO_API_REDACT_JOBS is truthy.
4. base.py: abstract ElnConnector with:
   - name: str
   - is_configured() -> bool
   - push_hits(payload: HitExportPayload) -> ElnPushResult (ok: bool, external_id: str | None, error: str | None)
5. config.py: resolve enabled connectors from env:
   - DOCKING_PRO_ELN_ENABLED=benchling,dotmatics,cdd (comma list; empty = none)
   - Per-connector secrets left for Chats 1–3 (document expected env names as comments only).
6. dispatch.py: maybe_push_eln_hits(station_id, run_id, status, ...) —
   - no-op unless Feature.ELN_CONNECTORS enabled
   - no-op unless status indicates success
   - best-effort; log warnings; never raise to caller
   - call each configured connector; collect results
   - optional: record_audit_event if Feature.AUDIT_TRAIL and helper is cheap to import (skip if import is heavy)
7. Wire ONE call in orchestrator.py next to maybe_notify_run_webhook (same try/except style). Do not refactor orchestrator beyond that.
8. Register stub connectors in a registry dict keyed by "benchling"|"dotmatics"|"cdd" that raise NotImplementedError or return is_configured=False until Chats 1–3 land. Prefer empty registry + import hooks so Chats 1–3 can register without editing dispatch much.
9. Tests: tests/test_eln_dispatch.py — tier gate off, success path with fake connector, failure does not raise, redaction/max ligands.

## Do NOT
- Implement real Benchling/Dotmatics/CDD HTTP
- Touch Admin UI, upgrade_panel, or TIER_COMPARISON (Chat 4)
- Add new dependencies unless requests is insufficient (reuse requests like webhooks)

End with: files changed, env vars introduced, how Chats 1–3 should register.
```

---

## CHAT 1 — Benchling connector

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Implement the Benchling ELN connector only, registering into the shared ELN framework from Chat 0.

## Prerequisites
Chat 0 must already exist:
- src/docking_pro/integrations/eln/base.py
- src/docking_pro/integrations/eln/payload.py
- src/docking_pro/integrations/eln/dispatch.py
- Feature.ELN_CONNECTORS

If missing, STOP and say Chat 0 is required.

## Read ONLY
- src/docking_pro/integrations/eln/base.py
- src/docking_pro/integrations/eln/payload.py
- src/docking_pro/integrations/eln/dispatch.py
- src/docking_pro/integrations/eln/config.py
- src/docking_pro/integrations/webhooks.py  (HTTP timeout / error logging style only)
- tests/test_eln_dispatch.py

## Implement
1. src/docking_pro/integrations/eln/benchling.py
   - Auth: DOCKING_PRO_BENCHLING_API_KEY (or BASIC user+key if needed)
   - Base URL: DOCKING_PRO_BENCHLING_BASE_URL (default https://YOUR.benchling.com/api/v2 — require explicit URL)
   - Target: create/update a Benchling Assays Result / Custom Entity / Notebook entry — pick the simplest stable public API that can store tabular hit data (document choice in module docstring). Prefer Assay Results or a JSON blob on a configured schema.
   - Config env:
     - DOCKING_PRO_BENCHLING_BASE_URL
     - DOCKING_PRO_BENCHLING_API_KEY
     - DOCKING_PRO_BENCHLING_PROJECT_ID (optional)
     - DOCKING_PRO_BENCHLING_SCHEMA_ID or ASSAY_ID (whatever the chosen API needs)
   - is_configured(): true when base URL + API key + required schema/assay id present
   - push_hits(): POST hits; map ligand fields into Benchling fields; return external_id
   - Timeouts ≤10s; raise no exceptions out of push_hits (return ElnPushResult)
2. Register connector under key "benchling" in the ELN registry (follow Chat 0 pattern).
3. tests/test_eln_benchling.py — mock requests; configured/unconfigured; success; HTTP 4xx → ok=False; no real network.

## Do NOT
- Implement Dotmatics or CDD
- Change tier_manager, orchestrator, or Admin UI
- Add SDKs (use requests only)
- Call live Benchling

End with: env vars, API endpoint chosen, test file path.
```

---

## CHAT 2 — Dotmatics connector

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Implement the Dotmatics ELN/LIMS connector only.

## Prerequisites
Chat 0 ELN framework must exist. If missing, STOP.

## Read ONLY
- src/docking_pro/integrations/eln/base.py
- src/docking_pro/integrations/eln/payload.py
- src/docking_pro/integrations/eln/dispatch.py
- src/docking_pro/integrations/eln/config.py
- src/docking_pro/integrations/eln/benchling.py  (style parity only; do not edit)
- tests/test_eln_benchling.py  (test style only)

## Implement
1. src/docking_pro/integrations/eln/dotmatics.py
   - Dotmatics often exposes customer-specific REST/Browser APIs. Implement a pragmatic adapter:
     - DOCKING_PRO_DOTMATICS_BASE_URL
     - DOCKING_PRO_DOTMATICS_API_TOKEN (or USER + PASSWORD if token unavailable)
     - DOCKING_PRO_DOTMATICS_STUDY_ID or PROJECT_ID
     - DOCKING_PRO_DOTMATICS_ENDPOINT_PATH (default a documented path e.g. /api/v1/results) so customers can point at their tenant route without code changes
   - push_hits(): POST JSON body = HitExportPayload serialized (plus optional field map)
   - Module docstring must state this is a configurable REST adapter for Dotmatics-compatible endpoints, not a full Studies API client.
   - is_configured() / ElnPushResult same contract as Benchling
2. Register under key "dotmatics".
3. tests/test_eln_dotmatics.py — mocked HTTP; same cases as Benchling tests.

## Do NOT
- Edit Benchling or CDD files
- Touch UI / tier docs
- Add vendor SDKs

End with: env vars, default endpoint path, tests.
```

---

## CHAT 3 — CDD Vault connector

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Implement the CDD Vault connector only.

## Prerequisites
Chat 0 ELN framework must exist. If missing, STOP.

## Read ONLY
- src/docking_pro/integrations/eln/base.py
- src/docking_pro/integrations/eln/payload.py
- src/docking_pro/integrations/eln/dispatch.py
- src/docking_pro/integrations/eln/config.py
- src/docking_pro/integrations/eln/benchling.py  (style only; do not edit)
- tests/test_eln_benchling.py  (style only)

## Implement
1. src/docking_pro/integrations/eln/cdd.py
   - CDD Vault API (Collaborative Drug Discovery):
     - DOCKING_PRO_CDD_BASE_URL (default https://app.collaborativedrug.com/api/v1)
     - DOCKING_PRO_CDD_API_KEY (X-CDD-Token or documented header)
     - DOCKING_PRO_CDD_VAULT_ID
     - DOCKING_PRO_CDD_PROTOCOL_ID or DOCKING_PRO_CDD_READOUT_DEFINITION (as required to create batch/readouts)
   - Prefer creating molecules (by SMILES when not redacted) + readout/batch data for affinities. If full molecule create is too heavy, push a protocol data batch JSON and document the limitation.
   - is_configured() / push_hits() / ElnPushResult contract identical to other connectors
2. Register under key "cdd".
3. tests/test_eln_cdd.py — mocked HTTP; configured/unconfigured; success; error path.

## Do NOT
- Edit Benchling/Dotmatics beyond registry import if required
- Touch Admin UI / docs (Chat 4)
- Live CDD calls

End with: env vars, which CDD resources are written, tests.
```

---

## CHAT 4 — Admin UI, tier docs, upgrade CTA, integration tests

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Wire Enterprise UX + docs for ELN connectors. Assume Chats 0–3 landed connectors under src/docking_pro/integrations/eln/.

## Read ONLY
- src/docking_pro/ui/components/admin_tab.py
- src/docking_pro/ui/components/upgrade_panel.py
- src/docking_pro/licensing/tier_manager.py
- docs/TIER_COMPARISON.md
- src/docking_pro/integrations/eln/config.py
- src/docking_pro/integrations/eln/dispatch.py
- .env.customer.enterprise  (if present; add commented ELN vars)
- tests/test_eln_dispatch.py

## Implement
1. Admin tab section "ELN / LIMS connectors" (Enterprise + Feature.ELN_CONNECTORS):
   - Show which connectors are enabled vs configured (no secret values)
   - Short setup captions listing required env vars per connector
   - Optional "Test connection" button that calls is_configured + a dry ping if connector exposes health/ping; otherwise just validate config
   - Gate with existing Admin/Manager permission patterns used in admin_tab
2. upgrade_panel.py: add ELN connectors row for Enterprise comparison if the panel lists Enterprise features.
3. docs/TIER_COMPARISON.md: one row under Deployment & collaboration — ELN/LIMS connectors (Benchling / Dotmatics / CDD) — Enterprise only.
4. Optional: docs/ELN_CONNECTORS.md — one short setup page (env vars + DOCKING_PRO_ELN_ENABLED). Keep < ~80 lines.
5. .env.customer.enterprise: commented placeholders for ELN env vars.
6. tests/test_eln_admin_or_config.py — lightweight tests for config parsing / enabled list (no Streamlit runtime if awkward; prefer testing config helpers).

## Do NOT
- Reimplement connector HTTP clients
- Change docking pipeline science
- Expand scope to SAML/SCIM

End with: UI entry point, docs paths, how a customer enables Benchling in .env.
```

---

## Parallelism note

| Chat | Depends on | Can parallelize with |
| --- | --- | --- |
| 0 | — | alone |
| 1 | 0 | 2, 3 |
| 2 | 0 | 1, 3 |
| 3 | 0 | 1, 2 |
| 4 | 0 + ideally 1–3 | alone last |

After Chat 0 merges, you can run Chats **1, 2, and 3 in three parallel Agent chats** to save calendar time. Merge carefully if they all touch the same registry file — prefer Chat 0 leaving an auto-discover import (`importlib` of `eln.benchling` / `dotmatics` / `cdd`) so parallel chats never conflict on one registry module.

---

## Suggested auto-discover registry (Chat 0 should use this)

```python
# In dispatch.py or eln/__init__.py — avoids merge conflicts across Chats 1–3
_MODULES = ("docking_pro.integrations.eln.benchling",
            "docking_pro.integrations.eln.dotmatics",
            "docking_pro.integrations.eln.cdd")
# importlib.import_module each; ignore ModuleNotFoundError
# each module calls register_connector("benchling", BenchlingConnector())
```

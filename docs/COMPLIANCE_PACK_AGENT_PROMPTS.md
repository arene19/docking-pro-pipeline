# Compliance & Validation Pack — Agent Prompts (token-minimized)

Copy **one** block into a **new Agent chat**. Run in order **0 → 1 → 2 → 3 → 4**.  
Do **not** paste this whole file into one chat.

**Goal:** Enterprise **Compliance & validation pack** on top of the existing HMAC audit trail:
1. **E-sign exports** — meaning + identity + timestamp on certificates / key exports  
2. **Retention hardening** — legal hold, event retention, clearer policy controls  
3. **IQ/OQ kit** — install + operational qualification scripts, checklists, evidence bundle  

**Already exists — DO NOT rebuild:**
- Per-run HMAC `audit.jsonl` + PDF/text certificate (`compliance/audit_trail.py`)
- Central signed audit-event stream (`compliance/audit_events.py` + `_team.db`)
- Bulk retention purge preserving audit tombstones (`compliance/retention.py` + Admin UI)
- `Feature.AUDIT_TRAIL` (Enterprise)

**Honest positioning (all chats):**
- This pack supports **QA/procurement questionnaires** and GLP-style traceability.
- It is **not** a claim of full 21 CFR Part 11 / GxP validation out of the box.
- Docs and UI must say: customer still owns validation for regulated use; see `docs/SCIENTIFIC_LIMITATIONS.md`.

**Design rules (all chats):**
- Minimal diffs; reuse `_sign_record` / `_audit_hmac_key` / `record_audit_event`.
- Gate new pack capabilities on a new `Feature.COMPLIANCE_PACK` (Enterprise), while keeping existing audit/retention working under `Feature.AUDIT_TRAIL`.
- Secrets via env only; never log signature secrets or passwords.
- Focused tests with mocks/tmp paths; no live IdP.
- Do not implement ELN connectors, SAML/SCIM, or new docking science.
- Do not edit `AUDIT_BACKLOG.md` unless a chat explicitly says to.

---

## CHAT 0 — Pack scaffolding + feature gate + positioning docs (run first)

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Scaffold the Enterprise Compliance & validation pack. Do NOT implement e-sign, retention changes, or IQ/OQ scripts yet — only the feature gate, package layout, and honest positioning docs.

## Read ONLY these files
- src/docking_pro/licensing/tier_manager.py
- src/docking_pro/compliance/audit_trail.py  (first ~80 lines + export function names)
- src/docking_pro/compliance/audit_events.py  (header + record_audit_event)
- src/docking_pro/compliance/retention.py  (header + get_retention_days / apply signatures)
- docs/TIER_COMPARISON.md
- docs/SCIENTIFIC_LIMITATIONS.md  (tone for disclaimers)
- docs/ELN_CONNECTOR_AGENT_PROMPTS.md  (prompt style only — do not edit)

## Implement
1. Add Feature.COMPLIANCE_PACK = "compliance_pack" to Feature enum and _ENTERPRISE_FEATURES in tier_manager.py.
2. Create package layout (stubs OK):
   - src/docking_pro/compliance/pack/__init__.py
   - src/docking_pro/compliance/pack/esign.py          # stub: raise NotImplementedError or empty helpers with TODO for Chat 1
   - src/docking_pro/compliance/pack/retention_policy.py  # stub for Chat 2 (legal hold helpers)
   - src/docking_pro/compliance/pack/iqoq.py           # stub for Chat 3
   - src/docking_pro/compliance/pack/evidence.py       # stub: build_evidence_bundle placeholder
3. docs/COMPLIANCE_PACK.md (< ~90 lines):
   - What ships today (HMAC audit.jsonl, certificates, audit events, retention purge)
   - What this pack adds (e-sign, retention hardening, IQ/OQ) — mark e-sign/IQ-OQ as "landing in follow-up" if stubs
   - Explicit non-claims: not full Part 11; not substitute for customer CSV/IQ/OQ sign-off
   - Env vars placeholder section for Chats 1–3
4. Add one row to docs/TIER_COMPARISON.md under Deployment & collaboration:
   "Compliance & validation pack (e-sign, retention hardening, IQ/OQ)" — Enterprise only
5. Mention pack in Enterprise sales blurb in TIER_COMPARISON (one sentence).
6. tests/test_compliance_pack_feature.py — Feature.COMPLIANCE_PACK enterprise-only; Academic/Pro false.

## Do NOT
- Change audit HMAC crypto
- Rewrite retention.py behavior
- Build Admin UI (Chat 4)
- Implement real e-sign or IQ/OQ runners

End with: files changed, Feature name, how Chats 1–3 should import from compliance.pack.
```

---

## CHAT 1 — Electronic signatures on exports

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Implement electronic signatures for compliance exports (audit certificates + optional PDF/CSV report exports). Identity + meaning + timestamp; HMAC-bound signature record; audit event on sign.

## Prerequisites
Chat 0 must exist: Feature.COMPLIANCE_PACK and src/docking_pro/compliance/pack/. If missing, STOP.

## Read ONLY
- src/docking_pro/compliance/pack/esign.py
- src/docking_pro/compliance/pack/__init__.py
- src/docking_pro/compliance/audit_trail.py  (export_audit_certificate_* , load/verify)
- src/docking_pro/compliance/audit_events.py
- src/docking_pro/licensing/rbac.py  (Permission / roles — who may sign)
- src/docking_pro/ui/auth.py  (current_identity / can — read patterns only)
- tests/test_audit_trail.py  (style)

## Implement
1. Replace stub in compliance/pack/esign.py with:
   - SignatureMeaning enum or constants: e.g. REVIEWED, APPROVED, RELEASED_FOR_ARCHIVE (short fixed set)
   - EsignRecord dataclass: signer_user_id, signer_display_name, meaning, signed_at (ISO UTC), artifact_sha256, artifact_kind, run_id, station_id, statement (fixed legal-ish text), hmac
   - compute_artifact_sha256(bytes) 
   - create_esign_record(...) using same HMAC key path as audit (_sign_record / shared helper — import from audit_trail, do not duplicate key logic)
   - verify_esign_record(record) -> bool / raises
   - append_esign_sidecar(run_dir or path): write/append `esign.jsonl` next to audit artifacts (append-only JSONL envelopes like audit.jsonl)
   - sign_audit_certificate(run_id, *, station_id, identity, meaning, password_or_reauth_token: optional) -> (certificate_bytes or pdf_bytes, esign_record)
     - Prefer signing the **verified** certificate content from existing export_audit_certificate_pdf_bytes / text export
     - Embed a short "Electronic signature" block in PDF/text if easy; else attach sidecar + cover page note
2. Gate: require Feature.COMPLIANCE_PACK (and existing AUDIT_TRAIL for certificate load).
3. Permission: only Admin/Manager (or Permission that already gates audit certificate download). Re-auth: if no password flow exists, require SSO identity present (user_source authenticated) and record that; do NOT invent a fake password store. Document limitation in module docstring.
4. record_audit_event("esign_applied", ...) with run_id, meaning, artifact_sha256 (no secrets).
5. tests/test_esign.py:
   - create + verify round-trip
   - tampered record fails
   - non-enterprise / feature off rejected
   - certificate sign produces sidecar line

## Do NOT
- Claim Part 11 compliance in UI strings
- Touch retention or IQ/OQ
- Build full Admin UI (minimal helper functions only; Chat 4 wires UI)
- Change core audit.jsonl format incompatibly

End with: env vars (if any), sidecar filename, who can sign, test path.
```

---

## CHAT 2 — Retention hardening (legal hold + event retention)

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Harden Enterprise retention: legal hold per station/run, optional audit-event retention, and policy helpers — without breaking the existing purge-preserving-audit behavior.

## Prerequisites
Chat 0 Feature.COMPLIANCE_PACK. Existing compliance/retention.py must remain the purge engine.

## Read ONLY
- src/docking_pro/compliance/retention.py
- src/docking_pro/compliance/pack/retention_policy.py
- src/docking_pro/compliance/audit_events.py
- src/docking_pro/db/workspace_db.py  (only tables/helpers needed for holds or event delete — grep first)
- src/docking_pro/ui/components/admin_tab.py  (_render_retention_section only — do not rewrite UI yet)
- tests/test_retention.py

## Implement
1. compliance/pack/retention_policy.py:
   - Legal hold store: simple JSON file under workspaces/_compliance/legal_holds.json OR a small SQLite table if workspace_db already has a clean pattern — prefer JSON file to avoid DB migration risk unless a migration helper already exists
   - set_legal_hold(station_id, run_id | None, *, reason, user_id) / clear_legal_hold / list_holds
   - is_on_hold(station_id, run_id) -> bool
2. Integrate with retention.py minimally:
   - preview_retention / apply_retention_policy skip candidates on legal hold
   - Do not delete audit.jsonl / manifest / config_snapshot (already preserved)
3. Audit-event retention (optional but required for this chat):
   - Env DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS
   - Function purge_old_audit_events(days) that deletes/exports-then-deletes events older than N days ONLY when Feature.COMPLIANCE_PACK enabled
   - Prefer export snapshot to workspaces/_compliance/audit_events_archive/ before delete if easy; else document that Admin should export first
   - record_audit_event for purge actions
4. Env docs in module docstring:
   - DOCKING_PRO_RETENTION_DAYS (existing)
   - DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS (new)
5. tests/test_retention_policy.py:
   - hold blocks purge
   - clear hold allows purge
   - event retention no-op when env unset
   - feature gate

## Do NOT
- Remove Admin preview/confirm UX (Chat 4 may extend it)
- Implement e-sign or IQ/OQ
- Auto-purge on a daemon/cron inside the app (provide callable only; document that customer schedules it)

End with: hold storage path, new env vars, how purge skips holds.
```

---

## CHAT 3 — IQ/OQ kit + evidence bundle

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Ship an Installation Qualification (IQ) + Operational Qualification (OQ) kit: runnable checks, markdown/PDF-friendly reports, and an evidence zip for QA binders. Not a claim of validated GxP status.

## Prerequisites
Chat 0 pack stubs. Prefer Feature.COMPLIANCE_PACK gate for generating customer-facing evidence bundles.

## Read ONLY
- src/docking_pro/compliance/pack/iqoq.py
- src/docking_pro/compliance/pack/evidence.py
- src/docking_pro/compliance/audit_trail.py  (version / hmac key presence checks)
- scripts/verify-release.sh  (patterns for checks — do not require Docker if unavailable)
- CUSTOMER_INSTALL.md  (what customers already run)
- docs/SCIENTIFIC_LIMITATIONS.md
- VERSION

## Implement
1. compliance/pack/iqoq.py:
   - IqCheck / OqCheck dataclasses: id, title, status (pass/fail/skip), detail, evidence_path optional
   - run_iq_checks() -> list[IqCheck] covering e.g.:
     - app VERSION readable
     - DOCKING_PRO_TIER / license present in customer deploy mode (best-effort)
     - DOCKING_PRO_AUDIT_HMAC_KEY set when production/customer deploy
     - audit write+verify round-trip in a temp run dir
     - retention module importable; COMPLIANCE_PACK feature resolves
     - critical packages importable (rdkit, fastapi optional skip if missing in unit test env)
   - run_oq_checks() -> list[OqCheck] covering e.g.:
     - dry-run config validation on a tiny fixture config (use existing dry_run if cheap; else skip with reason)
     - export_audit_certificate_bytes works on a synthetic signed audit.jsonl
     - esign create/verify if Chat 1 landed (skip if not)
     - legal hold skip-purge if Chat 2 landed (skip if not)
   - render_iqoq_markdown(iq, oq) -> str
   - CLI: python -m docking_pro.compliance.pack.iqoq  (or scripts/run-iqoq.py) writing report under workspaces/_compliance/iqoq/
2. compliance/pack/evidence.py:
   - build_evidence_bundle(output_zip: Path) including:
     - IQ/OQ markdown report
     - VERSION, tier (no secrets)
     - copy of docs/COMPLIANCE_PACK.md + SCIENTIFIC_LIMITATIONS.md
     - sample anonymized audit certificate text if available
   - Gate zip generation on Feature.COMPLIANCE_PACK
3. docs/IQOQ_RUNBOOK.md (< ~80 lines): how QA runs IQ then OQ; who signs; disclaimer
4. tests/test_iqoq.py:
   - IQ checks return structured results
   - evidence zip contains expected members (tmp_path)
   - feature gate on bundle

## Do NOT
- Require GPU/GNINA for OQ
- Call live ELN/cloud
- Assert scientific accuracy of docking scores as "validated"
- Edit AUDIT_BACKLOG.md

End with: CLI command, report path, zip contents list.
```

---

## CHAT 4 — Admin UI, tier docs, env templates, upgrade CTA

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Wire Admin UX + customer docs for the Compliance & validation pack. Assume Chats 0–3 landed code under compliance/pack/.

## Read ONLY
- src/docking_pro/ui/components/admin_tab.py
- src/docking_pro/ui/components/upgrade_panel.py
- src/docking_pro/licensing/tier_manager.py
- docs/TIER_COMPARISON.md
- docs/COMPLIANCE_PACK.md
- docs/IQOQ_RUNBOOK.md  (if present)
- .env.customer.enterprise
- src/docking_pro/compliance/pack/esign.py
- src/docking_pro/compliance/pack/retention_policy.py
- src/docking_pro/compliance/pack/iqoq.py
- src/docking_pro/compliance/pack/evidence.py

## Implement
1. Admin tab new section "Compliance & validation pack" (Feature.COMPLIANCE_PACK):
   - Short disclaimer callout (not full Part 11)
   - E-sign: select run → meaning → Sign audit certificate (Manager/Admin); download signed PDF/text; show last signatures from esign.jsonl
   - Legal hold: list holds; add/clear hold for station/run with reason
   - IQ/OQ: button "Run IQ checks" / "Run OQ checks" showing pass/fail table; "Download evidence zip"
   - Keep existing Data retention section; add caption about legal holds + link to event retention env
2. upgrade_panel.py: add Compliance & validation pack row for Enterprise
3. docs/COMPLIANCE_PACK.md: update stubs → actual env vars and Admin paths
4. .env.customer.enterprise: commented placeholders:
   - DOCKING_PRO_AUDIT_HMAC_KEY (if not already)
   - DOCKING_PRO_RETENTION_DAYS
   - DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS
5. Optional one-liner in CUSTOMER_INSTALL.md pointing to docs/COMPLIANCE_PACK.md and docs/IQOQ_RUNBOOK.md
6. tests/test_compliance_pack_admin_or_docs.py — lightweight: Feature in upgrade table data / TIER_COMPARISON row / env template comments present (string asserts OK)

## Do NOT
- Reimplement crypto or IQ logic
- Expand to SAML/SCIM or ELN
- Soften scientific limitations disclaimer

End with: Admin entry points, docs paths, example .env for enabling retention + running IQ/OQ.
```

---

## Parallelism note

| Chat | Depends on | Can parallelize with |
| --- | --- | --- |
| 0 | — | alone |
| 1 | 0 | 2, 3 |
| 2 | 0 | 1, 3 |
| 3 | 0 | 1, 2 (skip soft-deps if 1/2 not merged) |
| 4 | 0 + ideally 1–3 | alone last |

Chats **1, 2, 3** may run in parallel after Chat 0. Chat 3 must **skip** e-sign/hold OQ checks cleanly if those modules are still stubs.

---

## Suggested package surface (Chat 0)

```text
src/docking_pro/compliance/pack/
  __init__.py          # export public helpers once Chats 1–3 land
  esign.py             # Chat 1
  retention_policy.py  # Chat 2
  iqoq.py              # Chat 3
  evidence.py          # Chat 3
docs/COMPLIANCE_PACK.md
docs/IQOQ_RUNBOOK.md   # Chat 3
```

## Out of scope (do not put in these chats)

- Native SAML / SCIM / usage metering  
- Managed WORM object storage / immutable cloud buckets  
- Full 21 CFR Part 11 validation project for a named customer  
- Changing docking science or ELN connectors  
```

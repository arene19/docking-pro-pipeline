# Compliance & validation pack (Enterprise)

Enterprise add-on for **QA/procurement questionnaires** and GLP-style
traceability on top of the existing HMAC audit trail. Requires
`Feature.COMPLIANCE_PACK` (Enterprise license). Core audit/retention continue
to work under `Feature.AUDIT_TRAIL`.

> Honest positioning: this pack supports governance conversations. It is **not**
> a claim of full 21 CFR Part 11 / GxP validation out of the box. Customers
> still own CSV, IQ/OQ sign-off, and regulated-use validation. See
> [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md).

## What ships today (base Enterprise audit)

| Capability | Module |
| --- | --- |
| Per-run HMAC-signed `audit.jsonl` | `compliance/audit_trail.py` |
| Text / PDF audit certificates | `export_audit_certificate_*` |
| Cross-run signed audit-event stream | `compliance/audit_events.py` |
| Bulk retention purge (audit tombstones kept) | `compliance/retention.py` |

Set `DOCKING_PRO_AUDIT_HMAC_KEY` in production. Optional:
`DOCKING_PRO_RETENTION_DAYS`, `DOCKING_PRO_AUDIT_STRICT`.

## What this pack adds

| Capability | Module | Admin path |
| --- | --- | --- |
| Electronic signatures on audit certificates | `compliance.pack.esign` | **Admin → Compliance & validation pack → Electronic signatures** |
| Legal hold (blocks retention purge) | `compliance.pack.retention_policy` | **Admin → Compliance & validation pack → Legal hold** |
| Audit-event retention (callable / scheduled) | `compliance.pack.retention_policy` | Env + external schedule (no in-app cron) |
| IQ/OQ checks + evidence zip | `compliance.pack.iqoq`, `evidence` | **Admin → Compliance & validation pack → IQ / OQ** |

Preferred imports: `from docking_pro.compliance.pack import sign_audit_certificate, set_legal_hold, run_iq_checks, …`
(submodules also work: `from docking_pro.compliance.pack import esign`).

## Admin UI

1. Select a Docking Station, open the **Admin** tab.
2. Scroll to **Compliance & validation pack** (Enterprise + Manager/Admin for tools).
3. **E-sign:** pick a run → meaning → enter signing PIN when configured → **Sign audit certificate** (SSO required) → download signed PDF/text; recent rows come from `esign.jsonl`.
4. **Legal hold:** list holds; Admin can add/clear a station-wide or per-run hold with a reason.
5. **IQ/OQ:** **Run IQ checks** / **Run OQ checks** (pass/fail table) → **Prepare evidence zip** → **Download evidence zip**.
6. Existing **Data retention** section remains below; held runs are skipped. Event retention is configured via env (see below).

CLI alternatives (same checks): see [IQOQ_RUNBOOK.md](IQOQ_RUNBOOK.md).

## Environment variables

| Variable | Purpose |
| --- | --- |
| `DOCKING_PRO_AUDIT_HMAC_KEY` | HMAC key for audit trail + e-sign (required in production) |
| `DOCKING_PRO_ESIGN_REAUTH_SECRET` | Install-level e-sign PIN (required in production; optional in dev for SSO-only signing) |
| `DOCKING_PRO_AUDIT_STRICT` | Fail loudly on audit write errors (recommended `1`) |
| `DOCKING_PRO_RETENTION_DAYS` | Default bulk-artifact retention threshold (days); Admin preview/apply |
| `DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS` | Optional central `audit_events` retention; schedule `apply_audit_event_retention()` externally |

E-sign meanings are fixed in code (`reviewed` / `approved` / `released_for_archive`). The signing PIN is a **shared install secret**, not a per-user password store. Legal holds live at `workspaces/_compliance/legal_holds.json`.

## Explicit non-claims

- **Not** full 21 CFR Part 11 electronic-records / electronic-signatures compliance.
- **Not** a substitute for customer CSV, IQ/OQ protocols, or QA sign-off.
- Audit HMAC proves tamper-evidence of recorded payloads — not regulatory approval of docking science.
- Scientific score/ADMET limitations still apply; see SCIENTIFIC_LIMITATIONS.md.

## Related docs

- [IQOQ_RUNBOOK.md](IQOQ_RUNBOOK.md) — run IQ then OQ and archive evidence
- [TIER_COMPARISON.md](TIER_COMPARISON.md) — Enterprise feature matrix
- [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md) — scientific disclaimers
- [CUSTOMER_INSTALL.md](../CUSTOMER_INSTALL.md) — customer deploy env

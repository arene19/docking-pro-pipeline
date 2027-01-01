# IQ/OQ runbook (Compliance pack)

Short guide for QA to run Installation Qualification (IQ) then Operational
Qualification (OQ) and archive evidence. This is **not** a claim of validated
GxP or 21 CFR Part 11 status — customers still own CSV, protocols, and
regulated-use sign-off. See [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md).

## Prerequisites

- Enterprise tier with `Feature.COMPLIANCE_PACK` (for evidence zip).
- Production/customer deploy: set `DOCKING_PRO_AUDIT_HMAC_KEY` and license env
  vars per [CUSTOMER_INSTALL.md](../CUSTOMER_INSTALL.md).
- No GPU/GNINA required. Do not call live ELN/cloud for these checks.

## Run IQ then OQ

```bash
# From the install root (or inside the customer container):
python -m docking_pro.compliance.pack.iqoq
```

Report path (default):

`workspaces/_compliance/iqoq/iqoq_report_latest.md`

(also stamped `iqoq_report_<UTC>.md` + JSON summary).

Optional: exit non-zero on any `fail`:

```bash
python -m docking_pro.compliance.pack.iqoq --fail-on-fail
```

## Evidence zip (QA binder)

```bash
python -m docking_pro.compliance.pack.evidence
# or: python -m docking_pro.compliance.pack.evidence /path/to/evidence_bundle.zip
```

Requires `COMPLIANCE_PACK`. Zip includes IQ/OQ markdown, `VERSION`, tier
(no secrets), pack docs, scientific limitations, and a sample anonymized
audit certificate.

## Who signs

| Step | Role |
| --- | --- |
| Execute IQ/OQ CLI | System owner / IT or designated chemist |
| Review report | Scientific lead or process owner |
| Approve for binder | QA (customer) |

Use the sign-off table at the bottom of the markdown report (print/PDF).

## Pass / fail / skip

- **pass** — check succeeded in this environment.
- **fail** — fix config/env (e.g. missing HMAC key in customer deploy) and re-run.
- **skip** — not applicable (e.g. pack feature off for e-sign / legal-hold OQ).
  Document skips in the binder. A missing RDKit is a **fail**, never a skip.

## Disclaimer

IQ/OQ documents install and operational readiness of the software stack. It
does **not** validate docking score accuracy, ADMET heuristics, or regulatory
fitness for a specific study. Customer QA owns final acceptance.

# Arene Docking — Tier Comparison (v1.0 beta)

One-page feature matrix for sales and customer onboarding. Prices are placeholders until commercial launch.

| Feature | Academic | Pro | Enterprise |
| --- | :---: | :---: | :---: |
| **Price** | Free (beta) | TBD / year | TBD / year |
| **Audience** | Students, coursework | Labs, individual researchers | Teams, shared infrastructure |
| **License key** | Not required | Required | Required |

## Docking & scoring

| Capability | Academic | Pro | Enterprise |
| --- | :---: | :---: | :---: |
| AutoDock Vina scoring | ✓ | ✓ | ✓ |
| Vinardo scoring + consensus scoring (rank consensus across both, CPU) | — | ✓ | ✓ |
| GNINA CNN rescoring (GPU edition only) | — | ✓ | ✓ |
| Standard docking | ✓ | ✓ | ✓ |
| Covalent docking | — | — (not in this build) | — (not in this build) |
| Ensemble docking (≤20 frames) | — | ✓ | ✓ |
| Tautomer enumeration | — | ✓ | ✓ |

GNINA needs the GPU edition (a computer with an NVIDIA GPU). The standard CPU edition docks with Vina on every tier, because GNINA depends on NVIDIA libraries that may only be shipped for NVIDIA GPU systems.

Vinardo and consensus scoring need no GPU: both run in the standard CPU edition. Consensus docks every ligand with both physics-based functions and computes `Consensus_Rank`, `Consensus_Engines` and `Rank_Disagreement` — aggregating ranks, never scores, since Vinardo and Vina kcal/mol are different scales. Where the consensus columns live: the run's `*_screening_results.csv` and the Python API, **not** the exported CSV, Excel workbook, PDF report, `/results/export` payload or results table — consensus is off by default and every exported column is filled on every row, so exporting them would ship permanently-empty columns to runs that never asked for consensus. It is off by default and at least doubles dock time. What it has and has not been measured to do is in [VALIDATION.md](VALIDATION.md) and [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md); on the one target probed it did not improve on Vina alone.
| Stereoisomer enumeration | — | ✓ | ✓ |

## Pocket detection & interactions

| Capability | Academic | Pro | Enterprise |
| --- | :---: | :---: | :---: |
| fpocket pocket detection | ✓ | ✓ | ✓ |
| P2Rank pocket detection | — | ✓ | ✓ |
| PLIP interaction analysis | — | ✓ (3 poses) | ✓ (3 poses) |
| PDB structure quality gate (Setup) | ✓ | ✓ | ✓ |
| Redocking validation / self-dock RMSD (Setup) | ✓ | ✓ | ✓ |

## Analysis, reporting & API

| Capability | Academic | Pro | Enterprise |
| --- | :---: | :---: | :---: |
| ADMET dashboard | — | ✓ | ✓ |
| Run history | — | ✓ | ✓ |
| Run comparison | — | ✓ | ✓ |
| Publication figures (Results) | — | ✓ | ✓ |
| Benchmark / enrichment pack (AUC, EF, redock summary report) | Teaser | ✓ | ✓ |
| Medchem / investor pack (slide-ready PDF+ZIP from Results) | Teaser | ✓ | ✓ |
| Library screening presets (demo mini-libraries) | Teaser | ✓ | ✓ |
| Compound registry — cross-run compound view, triage decisions, backfill, export | — | ✓ | ✓ |
| "Already docked here?" check at ligand upload | ✓ | ✓ | ✓ |
| Diverse (cluster-aware) export — top N per scaffold / per cluster | — | ✓ | ✓ |
| Scaffold / cluster columns + chemotype diversity summary | ✓ | ✓ | ✓ |
| Cross-project "which project has this compound" | — | — | ✓ |
| Guided first docking (first paid hour) | Academic quick start | ✓ | ✓ |
| PDF reports with embedded figures | — | ✓ | ✓ |
| REST API (port 8000) | ✓ (React UI mode) | ✓ | ✓ |

The REST API row is a ✓ on Academic because the app's own screens are REST clients:
the React UI at `/app` drives the same `/jobs`, `/stations` and results routes your
scripts would, so `DOCKING_PRO_UI=react` — the default, and what the Docker pack
ships — answers them on every tier. A Streamlit-only install
(`DOCKING_PRO_UI=streamlit`) refuses them below Pro. What a Pro license adds is the
Pro capabilities those routes reach, not the routes.

## Deployment & collaboration

| Capability | Academic | Pro | Enterprise |
| --- | :---: | :---: | :---: |
| Local batch (Docker / desktop) | — | ✓ | ✓ |
| Cloud batch (Slurm / AWS) | — | — | ✓ |
| Audit trail | — | — | ✓ |
| Job completion/failure webhooks | — | — | ✓ |
| ELN/LIMS connectors (Benchling / Dotmatics / CDD) | — | — | ✓ |
| Compliance & validation pack (e-sign, retention hardening, IQ/OQ) | — | — | ✓ |
| Identity & metering (SAML bridge readiness, SCIM, seat/job quotas) | — | — | ✓ |
| Team workspace (shared/multi-user) | — | — | ✓ |
| Station backup ZIP (one project: export; import needs Admin when SSO is on) | — | ✓ | ✓ |
| All-project archive (`backup-projects.bat` / `.sh` in the install folder) | ✓ | ✓ | ✓ |
| SSO login (Okta / Azure AD / Google via OIDC) | — | — | ✓ (opt-in, `DOCKING_PRO_SSO_ENABLED`) |
| Role-based access control (Admin / Manager / Chemist) | — | — | ✓ |
| Per-station access grants (REST API + UI) | — | — | ✓ |
| Per-user REST API keys (Enterprise SSO) | — | — | ✓ |
| REST API station access enforcement | — | — | ✓ (SSO enabled) |
| REST API key enforcement | Required when React UI (default); optional Streamlit-only via `DOCKING_PRO_API_REQUIRE_KEY` | Required | Required |

## Tier limits (not separate features, but caps within an enabled feature)

| Limit | Academic | Pro | Enterprise |
| --- | :---: | :---: | :---: |
| Pocket detection engines | fpocket | fpocket, P2Rank | fpocket, P2Rank |
| Scoring engines | Vina only | Vina, Vinardo (+ consensus of the two); GNINA in the GPU edition | Vina, Vinardo (+ consensus of the two); GNINA in the GPU edition |
| Docking modes | Standard | Standard | Standard |
| Max ensemble receptor frames | 0 (disabled) | 20 | 20 |
| Max PLIP-analyzed poses per ligand | 0 (disabled) | 3 | 3 |
| Cloud batch backends | Local only | Local only | Local, Slurm, AWS |

## Environment variables (customer bundles)

| Tier | `DOCKING_PRO_TIER` | `DOCKING_PRO_LICENSE_KEY` |
| --- | --- | --- |
| Academic | `academic` | *(omit)* |
| Pro | `pro` | Vendor-signed key |
| Enterprise | `enterprise` | Vendor-signed key |

All customer installs set `DOCKING_PRO_USE_PREBUILT=true` and `DOCKING_PRO_IMAGE=docking-pro:<VERSION>` (set by the launchers from the pack's `VERSION` file). **The same image ships for every tier** — only `.env` differs. Pro and Enterprise production deployments require a valid license key; Academic runs without one.

Templates: `.env.customer.academic`, `.env.customer.pro`, `.env.customer.enterprise` in the repo root.

## Upgrade path

- **Academic → Pro:** Add a Pro license key and restart. Unlocks Vinardo and consensus scoring (no GPU needed), GNINA (GPU edition only — the CPU image carries no GNINA binary), ADMET, ensemble docking, REST API, and extended PLIP.
- **Pro → Enterprise:** Replace with an Enterprise license key. Adds cloud batch, audit trail, job webhooks, ELN/LIMS connectors, and team workspace.

Contact your vendor for license keys and pricing at commercial launch: [arene.docking.support@gmail.com](mailto:arene.docking.support@gmail.com). This is also the destination linked from the in-app "Upgrade" call-to-action (`ui/components/upgrade_panel.py`).

## Sales positioning

### Academic

Free or low-cost for verified students (`.edu` email). Vina-only scoring for coursework and teaching labs — no license key required. Position as the on-ramp: students learn standard docking without vendor friction; upgrade to Pro when they join a research lab.

### Pro

Annual lab subscription for active research groups. Vinardo scoring and the cross-engine consensus rank, GNINA CNN rescoring (GPU edition only — see the note under the feature table), ADMET, ensemble docking, REST API, and extended analysis. The Benchmark / enrichment pack (AUC, EF, optional redock summary — guide included with the Pro and Enterprise packs) helps labs show that a docking setup recovers known actives in demos and POCs. The Medchem / investor pack (guide included with the Pro and Enterprise packs) gives chemists one ZIP of top poses + methods for tomorrow’s slide deck — distinct from Benchmark. Library screening presets (guide included with the Pro and Enterprise packs) give chemists one-click demo mini-libraries for first screens and sales POCs. License key required; vendor generates per-customer keys.

### Enterprise

Quote-based pricing for pharma, biotech, and CRO teams. Adds cloud batch (Slurm / AWS), audit trail, team workspace, native ELN/LIMS connectors (Benchling / Dotmatics / CDD — guide included with the Enterprise pack), and enterprise SSO/RBAC (Okta, Azure AD, or Google login with Admin/Manager/Chemist roles and admin-approved onboarding) for shared infrastructure and compliance. The Compliance & validation pack (e-sign, retention hardening, IQ/OQ — guide included with the Enterprise pack) supports QA/procurement questionnaires and supports 21 CFR Part 11 workflows (validation is the customer's responsibility). Identity & metering (SAML→OIDC bridge readiness, SCIM provisioning, seat/job quotas — guide included with the Enterprise pack) covers IT procurement checkboxes and license usage controls on top of that SSO stack. The SSO configuration guide is included with the Enterprise pack.

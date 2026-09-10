# ELN / LIMS connectors (Enterprise)

After a **successful** docking run, Arene Docking can push top hit rows to Benchling, Dotmatics, or CDD Vault. Requires **Enterprise** (`Feature.ELN_CONNECTORS`) and a non-empty enable list.

Admin status (enabled vs configured, no secrets): **Admin → ELN / LIMS connectors** (Manager or Admin).

## Enable

```bash
DOCKING_PRO_ELN_ENABLED=benchling,dotmatics,cdd
# Optional cap (default 100):
# DOCKING_PRO_ELN_MAX_LIGANDS=100
```

Empty / unset → no pushes. Restart after changing `.env`.

## Benchling

Vendor live-demo checklist (env, schema fields, Admin ping → Results push, triage): [BENCHLING_LIVE_DEMO.md](BENCHLING_LIVE_DEMO.md).

Assay Results API v2 (`POST …/assay-results`).

| Variable | Required |
| --- | :---: |
| `DOCKING_PRO_BENCHLING_BASE_URL` | ✓ |
| `DOCKING_PRO_BENCHLING_API_KEY` | ✓ |
| `DOCKING_PRO_BENCHLING_SCHEMA_ID` or `…_ASSAY_ID` | ✓ |
| `DOCKING_PRO_BENCHLING_PROJECT_ID` | |

Example: `DOCKING_PRO_ELN_ENABLED=benchling` plus the three required vars above.

### Results → Push to Benchling (chemist)

On **Results**, chemists (anyone with station access + export permission) can push a
**real completed docking run** into Benchling — scores and interaction blurbs, without
copying CSVs.

1. Set **Scope** to the run you want (Selected run, or Latest / All uses the latest run).
2. Open **Push to Benchling** — readiness (enabled + configured, no secrets) and a
   preview of top hits (name, affinity, target, interaction snippet).
3. Check **“Create assay result rows in our Benchling tenant for this run”**, then
   **Confirm push to Benchling**.

API (Enterprise, station-scoped — not Admin-only):

- `GET /stations/{station_id}/runs/{run_id}/eln/benchling/preview`
- `POST /stations/{station_id}/runs/{run_id}/eln/benchling/push?confirm=true`

Payload comes from `HitExportPayload.from_run_artifacts` (same builder as auto
post-run push). Cap via `DOCKING_PRO_ELN_MAX_LIGANDS`. Interaction summaries are
included when present on the screening CSV; they are often empty if PLIP was not
run or not merged into that CSV.

Honest scope: this creates **docking hit assay result rows**, not a full Benchling
notebook entry. Pushing again may create **duplicate** rows (v1 does not dedupe);
the UI warns, and a last-push stamp may appear on the run manifest.

Academic / Pro see an upgrade teaser on Results — not a broken push button.

Distinct from **Admin dry-run** (synthetic demo below) and from automatic
post-run push when ELN is enabled.

### Dry-run wizard (Admin)

Under **Admin → ELN / LIMS connectors**, use the **Benchling dry-run** controls
(Enterprise, Manager/Admin) — Streamlit **wizard** or React Admin (preview +
confirmed live push via `POST /admin/eln/benchling/dry-run/push?confirm=true`).
Steps:


1. **Readiness** — enabled / configured; **Check readiness (ping)** calls a safe GET on your configured assay-result schema (no writes). The same ping powers **Test connection** when Benchling is selected.
2. **Preview** — shows 1–3 synthetic ligands (`ELN_DRYRUN_01`…, `source=arene_docking_eln_dryrun`). This is **integration testing only**, not a real docking result. Unrelated to Run-tab pipeline dry-run validation.
3. **Live sample push (optional)** — after checking **“I understand this creates assay result rows in our Benchling tenant”**, **Push dry-run sample (live)** POSTs those labeled rows via the same path as post-run hits. Pass/fail shows HTTP / Benchling error text and any returned id.

No auto-push: the confirm checkbox is required. API keys are never shown in Admin.

## Dotmatics

Configurable REST adapter (tenant-specific path).

| Variable | Required |
| --- | :---: |
| `DOCKING_PRO_DOTMATICS_BASE_URL` | ✓ |
| `DOCKING_PRO_DOTMATICS_API_TOKEN` **or** `USER` + `PASSWORD` | ✓ |
| `DOCKING_PRO_DOTMATICS_STUDY_ID` or `…_PROJECT_ID` | ✓ |
| `DOCKING_PRO_DOTMATICS_ENDPOINT_PATH` | (default `/api/v1/results`) |
| `DOCKING_PRO_DOTMATICS_FIELD_MAP` | (JSON rename map) |

## CDD Vault

Protocol-data batch (`POST …/vaults/{id}/protocols/{id}/data`). Not full Slurp/registration.

| Variable | Required |
| --- | :---: |
| `DOCKING_PRO_CDD_API_KEY` | ✓ |
| `DOCKING_PRO_CDD_VAULT_ID` | ✓ |
| `DOCKING_PRO_CDD_PROTOCOL_ID` | ✓ |
| `DOCKING_PRO_CDD_READOUT_DEFINITION` | ✓ |
| `DOCKING_PRO_CDD_BASE_URL` | (default CDD cloud API) |

## Notes

- Pushes are best-effort: failures are logged and never crash the docking pipeline.
- SMILES follow `DOCKING_PRO_API_REDACT_JOBS` when set.
- Placeholders like `YOUR.benchling.com` count as **not configured**.
- Commented source template: `.env.customer.enterprise.example`.
- Three Benchling paths: **Admin dry-run** (synthetic), **Results chemist push** (real run, confirmed), **auto post-run** (`maybe_push_eln_hits` when enabled).

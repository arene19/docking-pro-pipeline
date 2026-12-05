# Benchling live demo checklist (vendor)

Prove Enterprise ELN on a real Benchling tenant — or stop after this runbook if credentials are unavailable. Never commit `.env` with live API keys.

Related: [ELN_CONNECTORS.md](ELN_CONNECTORS.md) (full connector reference).

## Env vars

| Variable | Required | Notes |
| --- | :---: | --- |
| `DOCKING_PRO_ELN_ENABLED=benchling` | ✓ | Restart after changing `.env` |
| `DOCKING_PRO_BENCHLING_BASE_URL` | ✓ | e.g. `https://YOUR.benchling.com/api/v2` |
| `DOCKING_PRO_BENCHLING_API_KEY` | ✓ | Basic auth username; empty password |
| `DOCKING_PRO_BENCHLING_SCHEMA_ID` | ✓ | Assay **result** schema id (`…_ASSAY_ID` is an alias) |
| `DOCKING_PRO_BENCHLING_PROJECT_ID` | | Optional; included when set |
| `DOCKING_PRO_ELN_MAX_LIGANDS` | | Optional cap (default 100) |

Tier must be **Enterprise** (`Feature.ELN_CONNECTORS`). Placeholders like `YOUR.benchling.com` count as not configured.

## Schema fields Arene posts

Benchling Assay Results API (`POST …/assay-results`). Field **names** must exist on the tenant schema (or map equivalently). Each value is sent as `{"value": …}`.

**Per ligand row**

| Field | Typical type |
| --- | --- |
| `ligand_name` | text |
| `run_id` | text |
| `station_id` | text |
| `source` | text (`arene_docking` or dry-run marker) |
| `smiles` | text (omitted if redacted / missing) |
| `best_affinity` | float |
| `best_cnn_affinity` | float (when present) |
| `target` | text |
| `interactions_summary` | text (often empty if PLIP not merged) |
| `project_name` | text (when set) |
| `completed_at` | text/datetime (when set) |

**One run-metadata row** (same schema): `run_id`, `station_id`, `source`, `ligand_count`, plus optional `project_name` / `completed_at`.

Dry-run samples use ligand names `ELN_DRYRUN_01`… and `source=arene_docking_eln_dryrun`.

## Step 1 — Admin readiness (+ optional dry-run)

1. Open **Admin → ELN / LIMS connectors** (Manager or Admin).
2. Confirm Benchling shows **enabled** and **configured** (no secrets displayed).
3. **Check readiness (ping)** — safe GET on the assay-result schema. Expect “Ping OK — schema reachable…”.
4. Optional: **Preview** synthetic ligands → check confirm → **Push dry-run sample (live)**.
5. Record: HTTP status, any returned Benchling id(s), screenshot note.

APIs: readiness / dry-run preview / `POST /admin/eln/benchling/dry-run/push?confirm=true`.

## Step 2 — Results chemist push (real run)

1. Complete or select a **finished** docking run (Scope: Selected run, or Latest).
2. **Results → Push to Benchling** — readiness + preview (name, affinity, target, interaction snippet).
3. Check **“Create assay result rows…”** → **Confirm push to Benchling**.
4. Capture **external_id** / HTTP outcome and a screenshot note for the sales packet.

APIs (station-scoped):  
`GET …/runs/{run_id}/eln/benchling/preview`  
`POST …/runs/{run_id}/eln/benchling/push?confirm=true`

Honest scope: creates **assay result rows**, not a full notebook entry. Re-push may duplicate rows (v1 does not dedupe).

## Failure triage

| Symptom | Likely cause | What to check |
| --- | --- | --- |
| **401 / 403** | Bad key or insufficient Benchling permissions | Rotate key; confirm assay-results write access |
| **Schema mismatch / 400** | Field names or types don’t match tenant schema | Align schema to the field table above; verify `SCHEMA_ID` |
| **Ping fails, push never tried** | Wrong base URL or schema id | `BASE_URL` ends with `/api/v2`; schema is a **result** schema |
| **Empty interactions** | PLIP not run / not merged into screening CSV | Still a valid push; affinity + names should appear. Hint chemist to enable PLIP next run |
| **Academic / Pro teaser only** | Wrong tier | Need Enterprise + `DOCKING_PRO_ELN_ENABLED=benchling` |
| **Configured = false** | Placeholder URL or missing vars | Fill real tenant values; restart stack |

## Status for this ship host

| Item | Status |
| --- | --- |
| Runbook | Ready (this doc) |
| Live tenant demo | **Blocked on tenant** — no Benchling credentials in this environment. Provide `BASE_URL`, API key, `SCHEMA_ID`, and optional `PROJECT_ID` in-chat to execute end-to-end (keys will not be committed or printed). |

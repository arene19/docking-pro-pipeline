# REST API Quick Start

Arene Docking exposes a REST API on **port 8000** when the stack is running. It is the
same API the app's own screens use, so it answers on every tier in the shipped React
install; a Streamlit-only install (`DOCKING_PRO_UI=streamlit`) refuses the job routes
below Pro. The Pro and Enterprise capabilities these endpoints reach are still gated by
the license key — see [TIER_COMPARISON.md](TIER_COMPARISON.md).

**Using Python?** Skip the raw `curl`/`requests` calls below and use the official
[`arene-docking` SDK](SDK_QUICKSTART.md) instead — it wraps every endpoint on this page
with typed exceptions, a `Job.wait()` helper, and `pandas.DataFrame` results.

---

## 1. Start the stack

```bash
./start.sh
# Windows customer pack: double-click open.bat
# Linux desktop: ./start-desktop.sh
```

Ensure `.env` includes:

```bash
DOCKING_PRO_TIER=pro
DOCKING_PRO_USE_PREBUILT=true   # customer installs
DOCKING_PRO_IMAGE=docking-pro:<VERSION>   # the pack's VERSION file; the launchers set this
```

You do not type the image tag. `open.bat`, `start.sh` and `start-desktop.sh` set `DOCKING_PRO_IMAGE` to `docking-pro:<VERSION>` from the install's `VERSION` file on every start of a customer install (`scripts/set-env-image.sh`, or `.ps1` on Windows), adding the line if it is missing, and `update-from-pack` does the same on upgrade. Only set it by hand to pin a rolled-back install, together with `DOCKING_PRO_IMAGE_PIN=1`.

Optional API key (only required when `DOCKING_PRO_API_KEY` is set in `.env`):

```bash
DOCKING_PRO_API_KEY=your-secret-key
# DOCKING_PRO_API_REQUIRE_KEY=1   # reject job requests without X-API-Key
# DOCKING_PRO_HEALTH_SHOW_TIER=1  # include tier in unauthenticated GET /health
# DOCKING_PRO_API_REDACT_JOBS=1   # strip SMILES from GET /jobs/{id} responses (see Privacy below)
```

**Note:** On customer React installs, `docking-pro-api` is the **primary** service (serves `/app` on port **8000**). With `DOCKING_PRO_UI=react` (default), an API key is always required — including Academic packs, which ship a generated `DOCKING_PRO_API_KEY` (loopback SPA receives it via `/ui/client-config`). Streamlit-only Academic may remain keyless unless `DOCKING_PRO_API_REQUIRE_KEY=1`. Dev compose may still gate the API behind `--profile api` for older Streamlit-primary layouts — prefer `./start.sh` / desktop launchers, which start the React API path.

---

## Production TLS and bind address

The API process listens on **`DOCKING_PRO_API_BIND`** inside the container (compose sets `0.0.0.0` so Docker port publishing works). Host mappings in compose default to **`127.0.0.1:8000`** — localhost only.

| Context | Typical bind | Meaning |
|---------|--------------|---------|
| `python -m docking_pro.api.server` (no Docker) | `127.0.0.1` (default) | Local development / CLI |
| `docking-pro-api` in compose | `0.0.0.0` in-container | Accept connections forwarded by Docker; **not** a substitute for TLS |
| Production exposure | Reverse proxy on `:443` | Terminate TLS with nginx, Caddy, or ingress; proxy to `http://127.0.0.1:8000` |

**Do not** expose plain HTTP on a public network interface. Optional commented **Caddy/nginx `tls` profile** snippets live in `docker-compose.customer.yml` (enable with `docker compose --profile tls up` after configuring `config/caddy/Caddyfile`).

---

## 2. Health check

```bash
curl -s http://localhost:8000/health
```

Default response: `{"status": "ok"}` — **no tier field**.

When `DOCKING_PRO_HEALTH_SHOW_TIER=1` is set in `.env`, the response also includes `"tier": "pro"` (resolved tier name: `academic`, `pro`, or `enterprise`).

Interactive docs: **http://localhost:8000/docs**

### UI health

Primary UI is the React SPA served by the API (`http://127.0.0.1:8000/app`). Prefer:

```bash
curl -sf http://127.0.0.1:8000/health
```

Optional Streamlit rollback (`--profile streamlit`) does **not** serve `/health`. Compose polls:

```bash
curl -sf http://127.0.0.1:8501/_stcore/health
```

See `CUSTOMER_INSTALL.md` (Health checks section).

---

## 3. Dry-run validation (optional)

Validate ligands, receptors, and PDB cache **before** queueing a long job:

```bash
curl -s -X POST http://localhost:8000/jobs/dry-run \
  -H "Content-Type: application/json" \
  -d '{
    "ligands": {
      "aspirin": "CC(=O)OC1=CC=CC=C1C(=O)O"
    },
    "receptor_name": "VKORC1_Human",
    "receptor_info": {
      "pdb_id": "6WV3",
      "chain": "A",
      "active": true,
      "native_ligand_resname": "SWF"
    }
  }'
```

Returns `{ "ok": true/false, "messages": [...], "errors": [...] }`.

---

## 4. Submit a job

```bash
curl -s -X POST http://localhost:8000/jobs \
  -H "Content-Type: application/json" \
  -d '{
    "ligands": {
      "aspirin": "CC(=O)OC1=CC=CC=C1C(=O)O"
    },
    "receptor_name": "VKORC1_Human",
    "receptor_info": {
      "pdb_id": "6WV3",
      "chain": "A",
      "active": true,
      "native_ligand_resname": "SWF"
    },
    "enable_plip": false,
    "enable_flexible": true,
    "force_reprotonation": false,
    "report_current_only": true,
    "project_name": "API screening"
  }'
```

Add `-H "X-API-Key: your-secret-key"` only when `DOCKING_PRO_API_KEY` is configured.

| Field | Required | Description |
|-------|----------|-------------|
| `ligands` | yes | Map of `ligand_id` → SMILES |
| `receptor_name` | yes | Target name (matches station config) |
| `receptor_info` | yes | PDB ID, chain, and receptor metadata |
| `enable_plip` | no | Run PLIP after docking. Omit it and the station's `workflow.run_enable_plip` decides, the same precedence the batch routes and the UI use; send `true` or `false` to override that for one job. Requires Pro+ — on a tier without it the job still runs and the refusal appears in the run's Caveats. |
| `enable_flexible` | no | Flexible side-chain docking (default `true`) |
| `force_reprotonation` | no | Clear cached receptor protonation (default `false`) |
| `report_current_only` | no | Summary report scoped to this run (default `true`) |
| `workflow` | no | Workflow overrides merged with station defaults |
| `docking_params` | no | Docking parameter overrides |
| `project_name` | no | Label for the run |
| `station_id` | no* | Docking Station workspace id — scopes runs/results. Must be an id `GET /stations` lists (create the station first on the **Stations** page); an id this server does not know is refused with **E3023**. Leave it out to use the global workspace. |

\* **Required** on Enterprise installs with SSO enabled (`DOCKING_PRO_SSO_ENABLED=1`). Omitting
`station_id` returns **400** — jobs must not land in the global workspace when per-station RBAC is active.

Response includes a `job_id`. Jobs run sequentially in a **single global worker** that dequeues
fairly across stations (round-robin) so one busy station cannot starve others. `queue_position` on
`GET /jobs/{id}` reflects position within the caller's station queue only.

---

## 5. Poll job status

```bash
JOB_ID="<job_id from step 4>"
curl -s "http://localhost:8000/jobs/${JOB_ID}" \
  -H "X-API-Key: your-secret-key"
```

Repeat until status is `completed`, `completed_with_errors`, `failed`, or `cancelled`.

Job statuses:

| Status | Meaning |
|--------|---------|
| `queued` | Waiting for worker |
| `running` | Pipeline in progress |
| `completed` | Pipeline finished successfully |
| `completed_with_errors` | Partial results; some targets/ligands failed — check `error` field |
| `failed` | Pipeline failed; `GET /results` returns 409 |
| `cancelled` | Cancel requested and job stopped |

Queued/running jobs are persisted under `workspaces/.api_jobs.json` (no `station_id`) or
`workspaces/<station_id>/.api_jobs.json` and re-queued after API restart when no live run folder exists.

---

## 6. Fetch results

```bash
curl -s "http://localhost:8000/jobs/${JOB_ID}/results" \
  -H "X-API-Key: your-secret-key"
```

Returns `run_id`, optional `station_id`, `pipeline_status`, and the text of `docking_summary_report.txt` (404 if missing).

### Real-time job progress (SSE)

```http
GET /jobs/{job_id}/events
X-API-Key: your-secret-key
```

Server-Sent Events stream (`text/event-stream`) with JSON payloads on status changes:

```json
{"job_id": "abc123", "status": "running", "run_id": null, "pipeline_status": null, "error": null}
```

Stream ends when status is `completed`, `completed_with_errors`, `failed`, or `cancelled`.

### Structured screening results (JSON)

```bash
curl -s "http://localhost:8000/jobs/${JOB_ID}/results/screening" \
  -H "X-API-Key: your-secret-key"
```

Returns `screening_results` (array of row objects from `*_screening_results.csv`) plus `run_id` and `row_count`.

Job submit runs dry-run validation by default (`validate: true`). Set `"validate": false` in the POST body to skip pre-checks.

`GET /jobs/{id}` includes `queue_position` when status is `queued`.

---

## Privacy / SMILES redaction

On **Enterprise SSO** installs, SMILES redaction is **enabled by default** on job poll and
screening responses. Override with an explicit env var:

```bash
DOCKING_PRO_API_REDACT_JOBS=1   # force on (Pro / Enterprise without SSO too)
DOCKING_PRO_API_REDACT_JOBS=0   # force off on Enterprise SSO
```

When enabled, `GET /jobs/{id}` replaces every SMILES value in the stored `request.ligands` map
with `"[redacted]"`, and `GET /jobs/{id}/results/screening` redacts columns whose names contain
`smiles`. Job status and `run_id` are unchanged. Error and warning text is scrubbed too: a submitted SMILES,
the value after `SMILES:`, and anything that looks like a file path (it starts with `/` or a drive letter) become
`[redacted]` or `[REDACTED]`. Use this on shared or multi-tenant API
hosts when responses must not echo proprietary structures.

---

## Limitations (v1)

- Single worker thread — jobs queue when multiple are submitted; dequeue is round-robin across stations
- Poll `GET /jobs/{id}` or use `GET /jobs/{id}/events` for progress
- ChimeraX rendering is host-side only

---

## Enterprise multi-user (SSO + per-user API keys)

On **Enterprise** installs with **`DOCKING_PRO_SSO_ENABLED=1`**, the REST API enforces the same per-station RBAC as the React UI. The shared `DOCKING_PRO_API_KEY` env var is **rejected** (403) — each user needs their own key.

### Mint a per-user key

1. Sign in as an **Admin** in the React UI (`http://127.0.0.1:8000/app`).
2. Open **6. Admin → API Keys**.
3. Click **Mint API key** for the target user. Copy the key immediately — it is shown only once.

Keys inherit the user's global role (Admin / Manager / Chemist) and their **Station Access** grants from User Management.

### Use the key

Pass it as `X-API-Key` exactly like the shared key — no SDK changes required:

```bash
curl -s -X POST http://localhost:8000/jobs \
  -H "X-API-Key: adp_..." \
  -H "Content-Type: application/json" \
  -d '{"ligands": {"a": "CCO"}, "receptor_name": "T1", "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": true}, "station_id": "MyStation"}'
```

### Access rules

| Role | Submit to station | Read jobs |
|------|-------------------|-----------|
| Admin | Any station | Any job on any station |
| Manager | Granted stations only | Any job on granted stations |
| Chemist | Granted stations only | Own jobs on granted stations only |
| Pending | **403** on all job endpoints | **403** |

- **Station list and station routes** (`GET /stations`, `/stations/{id}/...`, station ZIP export) follow the same rule: Admins see every station; Managers and Chemists see only granted stations. There is no exception for an install with no grants yet: an ungranted caller gets an empty list and **403** on station routes.
- **`station_id` is required** on `POST /jobs` and `POST /jobs/dry-run` (400 if missing).
- **403** when submitting to a station the caller was not granted.
- **403** for users with role **Pending** (awaiting admin approval).
- **404** (not 403) when reading a job the caller may not see — avoids leaking job existence.
- **Pro tier** and **Enterprise with SSO disabled**: shared `DOCKING_PRO_API_KEY` behavior is unchanged; no station-access checks.

Jobs record `submitted_by_email` alongside `submitted_api_key` for audit attribution.

The SSO configuration guide is included with the Enterprise pack; see it and `docs/TIER_COMPARISON.md` for the full feature matrix.

---

See `docs/DUAL_TRACK.md` for customer vs developer delivery paths.

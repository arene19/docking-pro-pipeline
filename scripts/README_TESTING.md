# Pipeline E2E Testing

This directory contains an automated end-to-end verification script that exercises the full scientific pipeline without the Streamlit UI:

**Preparation → AutoDock Vina → PLIP → ADMET → PDF/CSV export**

## Prerequisites

1. Docker is running on the host.
2. The `docking-pro` container is up (from the repo root):

```bash
./start.sh
# or: docker compose up -d docking-pro
```

After pulling repo updates, recreate the container so volume mounts stay current:

```bash
docker compose up -d --force-recreate docking-pro
```

The compose file mounts `./scripts` into the container at `/app/scripts` (see `docker-compose.yml`).

## Run the E2E verifier

From the repository root on your **host machine**:

```bash
docker exec -e DOCKING_PRO_TIER=academic docking-pro \
  python /app/scripts/verify_pipeline_e2e.py
```

Alternative (one-off container, no running Streamlit required):

```bash
docker compose run --rm --no-deps docking-pro \
  python /app/scripts/verify_pipeline_e2e.py
```

## Which tier it runs as

`DOCKING_PRO_TIER` grants no tier; only a vendor-signed licence key does. So:

- **Pro run (what CI does):** `DOCKING_PRO_TIER=pro` with `tests/` mounted (the `docking-pro`
  service mounts it). The script arms the test suite's in-process licence issuer
  (`tests/license_test_keys.py`) and the run is a verified Pro run, so PLIP parsing and the
  ADMET profile are asserted. Add `--require-paid-tier` to make the script fail if it did not
  get Pro.
- **Academic run (no `tests/`, or `DOCKING_PRO_TIER=academic`):** PLIP and ADMET are not in the
  tier, so those two checks print `[SKIPPED] ...`, the export check expects only the columns
  Academic exports, and the final line reads `[PARTIAL] ... NOT checked: PLIP Parsing, ADMET.`
  instead of `[SUCCESS]`.

## Expected output

On success you should see green text:

```text
[SUCCESS] Pipeline E2E Verification Passed. All scientific modules are fully operational.
```

On failure the script prints `FAILED MODULE: <name>` plus a full traceback.

## Runtime and network

- Typical runtime: **~15 seconds to 2 minutes** on a warm container (exhaustiveness 8, one conformer, rigid receptor).
- The script prefers downloading PDB **`1HSG`** from RCSB (requires outbound network in the container).
- If download fails, it falls back to the bundled `tests/fixtures/minimal_receptor.pdb` as **`6WV3`**.

## Where artifacts are written

Run folders are **station-scoped**, not the repo-root `./runs` mount:

```text
workspaces/e2e_test_station/runs/run_YYYYMMDD_HHMMSS/
```

Key files inside the latest run folder:

| File | Description |
|------|-------------|
| `manifest.json` | Run status and ligand scores |
| `admet_profile.csv` | ADMET properties |
| `interaction_profile.csv` | PLIP interaction mapping |
| `docked_poses/` | Docked pose PDBQT outputs |
| `e2e_summary_export.csv` | Merged export table (written by verifier) |
| `e2e_summary_report.pdf` | Summary PDF (written by verifier) |

On the host, inspect:

```bash
ls -la workspaces/e2e_test_station/runs/
```

## Optional cleanup

Remove the test workspace after verification:

```bash
rm -rf workspaces/e2e_test_station
```

Or delete only run folders:

```bash
rm -rf workspaces/e2e_test_station/runs/run_*
```

## Local run (without Docker)

If your machine has Vina, OpenBabel, PLIP, and Python deps installed:

```bash
export DOCKING_PRO_ROOT="$(pwd)"
export DOCKING_PRO_TIER=academic
python scripts/verify_pipeline_e2e.py
```

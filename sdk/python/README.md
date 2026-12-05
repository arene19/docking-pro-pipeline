# arene-docking

Synchronous Python SDK for the Arene Docking REST API. Lets chemists write
`import arene` in a notebook instead of hand-writing `requests` calls against
the API described in `docs/API_QUICKSTART.md`.

## Install

From the repo root:

```bash
pip install -e sdk/python
```

For running the SDK's own test suite, install the dev extra too:

```bash
pip install -e "sdk/python[dev]"
```

## Quick start

```python
import arene

with arene.Client("http://localhost:8000", api_key="your-secret-key") as client:
    print(client.health())

    validation = client.validate(
        ligands={"aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"},
        receptor_name="VKORC1_Human",
        receptor_info={"pdb_id": "6WV3", "chain": "A", "active": True, "native_ligand_resname": "SWF"},
    )
    if not validation.ok:
        raise SystemExit(validation.errors)

    job = client.dock(
        ligands={
            "aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O",
            "ibuprofen": "CC(C)Cc1ccc(cc1)C(C)C(=O)O",
        },
        receptor_name="VKORC1_Human",
        receptor_info={"pdb_id": "6WV3", "chain": "A", "active": True, "native_ligand_resname": "SWF"},
        enable_plip=False,
    )
    print(job.id, job.status)

    job.wait(poll_interval=2.0, timeout=3600)  # raises AreneTimeoutError if it doesn't finish in time

    df = job.screening_results()  # pandas.DataFrame
    print(df.sort_values("best_affinity").head())
```

## Exceptions

Every non-2xx response raises a typed exception (all subclass `arene.AreneError`):
`AreneValidationError` (400), `AreneAuthError` (401), `ArenePermissionError` (403),
`AreneNotFoundError` (404), `AreneConflictError` (409), `AreneRateLimitError` (429),
`AreneServerError` (5xx). `AreneTimeoutError` is client-side — raised by
`Job.wait()` when the poll timeout elapses, and by the HTTP client when a
single request hits `requests`' timeout.

A failed `client.validate()` call is **not** an exception — it returns
`ValidationResult(ok=False, errors=[...], messages=[...])`.

## Notes

- `Job` properties (`.status`, `.queue_position`, `.run_id`, `.error`) read from a
  locally cached snapshot; call `.refresh()` or `.wait()` to update it. See the
  `Job` docstring in `src/arene/job.py`.
- `Client` is safe to reuse for sequential calls from one thread/notebook; use
  one `Client` per thread if you need concurrent submissions.
- `Job.wait()` polls `GET /jobs/{id}` rather than the SSE endpoint — see the
  docstring on `Job.wait` for why.

## Enterprise multi-user (SSO + per-user API keys)

On **Enterprise** installs with **`DOCKING_PRO_SSO_ENABLED=1`**, the REST API
enforces the same per-station RBAC as the React UI. The shared
`DOCKING_PRO_API_KEY` env var is **rejected** (403) — each user needs their own key.

1. Sign in to the React UI (`http://127.0.0.1:8000/app`) as an **Admin**.
2. Open **Admin → User Management → API Keys** for the target user.
3. Click **Mint API key**, copy the value (shown once — it starts with `adp_`).
4. Pass that key to the SDK exactly like the shared key:

```python
import arene

# Per-user key from Admin → User Management → API Keys (Enterprise + SSO only)
with arene.Client("https://arene.lab.example.com:8000", api_key="adp_...") as client:
    job = client.dock(
        ligands={"aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"},
        receptor_name="VKORC1_Human",
        receptor_info={"pdb_id": "6WV3", "chain": "A", "active": True},
        station_id="My_Project",  # must be a station you were granted access to
    )
    job.wait()
```

Each per-user key inherits that user's role and station grants. Submitting to a
station you weren't granted returns **403**; reading another Chemist's job on the
same station returns **404**. **Pro tier** and **Enterprise with SSO disabled**
continue to use the shared `DOCKING_PRO_API_KEY` with no station checks — see
`docs/API_QUICKSTART.md` for full details.

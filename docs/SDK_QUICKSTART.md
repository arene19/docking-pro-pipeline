# Python SDK Quick Start

A synchronous Python SDK (`arene`) wraps the [REST API](API_QUICKSTART.md) so
chemists can drive Arene Docking from a Jupyter notebook instead of
hand-writing HTTP requests. It lives in `sdk/python/` inside this repo and is
versioned independently of the main `docking-pro` package.

---

## 1. Install

```bash
pip install -e sdk/python
```

Customer Pro/Enterprise packs include `sdk/python/` next to this doc. From the pack
root, the command above works as written. If you only received the Docker image
without the pack tree, ask your vendor for the SDK sources or install from the
same release archive.

## 2. Health check

```python
import arene

client = arene.Client("http://localhost:8000", api_key="your-secret-key")
print(client.health())
# {"status": "ok"}
```

Add `-H "X-API-Key"` equivalent via the `api_key=` constructor argument only
when `DOCKING_PRO_API_KEY` is configured on the server (see
[API_QUICKSTART.md](API_QUICKSTART.md)).

## 3. Validate before docking (optional)

```python
result = client.validate(
    ligands={"aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"},
    receptor_name="VKORC1_Human",
    receptor_info={"pdb_id": "6WV3", "chain": "A", "active": True, "native_ligand_resname": "SWF"},
    station_id="Protein_A",
)
if not result.ok:
    print(result.errors)
```

`result.ok` is `False` on validation failure — this is a normal return value,
not an exception.

## 4. Submit and wait for a job

```python
job = client.dock(
    ligands={
        "aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O",
        "ibuprofen": "CC(C)Cc1ccc(cc1)C(C)C(=O)O",
    },
    receptor_name="VKORC1_Human",
    receptor_info={"pdb_id": "6WV3", "chain": "A", "active": True, "native_ligand_resname": "SWF"},
    enable_plip=False,
    station_id="Protein_A",
)
job.wait(poll_interval=2.0, timeout=3600)
print(job.status)  # JobStatus.COMPLETED / .COMPLETED_WITH_ERRORS / .FAILED
```

`job.status`, `.queue_position`, `.run_id`, `.error` read a cached snapshot —
call `job.refresh()` to force an update without waiting.

## 5. Fetch results

```python
summary = job.results()
print(summary["summary_report"])

df = job.screening_results()  # pandas.DataFrame
df.sort_values("best_affinity").head()
```

## Exceptions

Non-2xx responses raise typed exceptions subclassing `arene.AreneError`:
`AreneValidationError` (400), `AreneAuthError` (401), `ArenePermissionError`
(403 — tier upgrade required), `AreneNotFoundError` (404 — also returned for
job-ownership mismatches instead of 403, to avoid leaking job existence),
`AreneConflictError` (409 — job not in the right state, e.g. results
requested before completion), `AreneRateLimitError` (429), `AreneServerError`
(5xx). `job.wait(timeout=...)` raises `arene.AreneTimeoutError` client-side if
the deadline passes before the job finishes.

## Context manager

```python
with arene.Client("http://localhost:8000") as client:
    ...
# underlying requests.Session is closed automatically
```

See `sdk/python/README.md` for the full API surface and design notes.

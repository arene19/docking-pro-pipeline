"""Synchronous Python SDK for the Arene Docking REST API.

    import arene
    client = arene.Client("http://localhost:8000", api_key="secret")
    job = client.dock(ligands={...}, receptor_name="...", receptor_info={...})
    job.wait()
    df = job.screening_results()

See ``docs/SDK_QUICKSTART.md`` in the repo root for a fuller walkthrough.
"""

from .client import Client, ValidationResult
from .exceptions import (
    AreneAuthError,
    ArenePermissionError,
    AreneConflictError,
    AreneError,
    AreneHTTPError,
    AreneNotFoundError,
    AreneRateLimitError,
    AreneServerError,
    AreneTimeoutError,
    AreneValidationError,
)
from .job import Job, JobStatus

__version__ = "0.1.0"

__all__ = [
    "Client",
    "ValidationResult",
    "Job",
    "JobStatus",
    "AreneError",
    "AreneHTTPError",
    "AreneValidationError",
    "AreneAuthError",
    "ArenePermissionError",
    "AreneNotFoundError",
    "AreneConflictError",
    "AreneRateLimitError",
    "AreneServerError",
    "AreneTimeoutError",
    "__version__",
]

"""Shared upload size caps for REST multipart endpoints.

Station zip imports already enforce ``DOCKING_PRO_STATION_ZIP_MAX_MB`` in
``workflow.station_io``. These helpers cover receptor PDB, ensemble ZIP, and
batch CSV paths that previously called ``await file.read()`` unbounded.
"""

from __future__ import annotations

import os

from fastapi import HTTPException, UploadFile

# Align receptor uploads with ``validation.pdb_validator.MAX_PDB_BYTES``.
DEFAULT_RECEPTOR_UPLOAD_MAX_MB = 50
DEFAULT_ENSEMBLE_ZIP_MAX_MB = 200
DEFAULT_BATCH_CSV_MAX_MB = 50
DEFAULT_GENERIC_UPLOAD_MAX_MB = 50

_RECEPTOR_ENV = "DOCKING_PRO_RECEPTOR_UPLOAD_MAX_MB"
_ENSEMBLE_ENV = "DOCKING_PRO_ENSEMBLE_ZIP_MAX_MB"
_BATCH_CSV_ENV = "DOCKING_PRO_BATCH_CSV_MAX_MB"


def _max_mb(env_name: str, default_mb: int) -> int:
    raw = os.environ.get(env_name, str(default_mb)).strip()
    try:
        value = int(raw)
    except ValueError:
        return default_mb
    return default_mb if value < 1 else value


def receptor_upload_max_bytes() -> int:
    return _max_mb(_RECEPTOR_ENV, DEFAULT_RECEPTOR_UPLOAD_MAX_MB) * 1024 * 1024


def ensemble_zip_max_bytes() -> int:
    return _max_mb(_ENSEMBLE_ENV, DEFAULT_ENSEMBLE_ZIP_MAX_MB) * 1024 * 1024


def batch_csv_max_bytes() -> int:
    return _max_mb(_BATCH_CSV_ENV, DEFAULT_BATCH_CSV_MAX_MB) * 1024 * 1024


def generic_upload_max_bytes() -> int:
    return DEFAULT_GENERIC_UPLOAD_MAX_MB * 1024 * 1024


def _content_length(file: UploadFile) -> int | None:
    headers = getattr(file, "headers", None) or {}
    raw = headers.get("content-length") or headers.get("Content-Length")
    if raw is None:
        return None
    try:
        return int(str(raw).strip())
    except ValueError:
        return None


async def read_upload_capped(
    file: UploadFile,
    *,
    max_bytes: int,
    label: str = "Upload",
) -> bytes:
    """Read an UploadFile fully, rejecting oversized payloads before buffering.

    When ``Content-Length`` is present and exceeds the cap, raises 413 without
    reading the body. Otherwise streams in chunks and aborts if the running
    total exceeds ``max_bytes``.
    """
    if max_bytes < 1:
        raise HTTPException(status_code=500, detail=f"{label} size limit misconfigured")

    declared = _content_length(file)
    if declared is not None and declared > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=(
                f"{label} is too large ({declared // (1024 * 1024)} MB). "
                f"Limit is {max_bytes // (1024 * 1024)} MB."
            ),
        )

    chunks: list[bytes] = []
    total = 0
    chunk_size = 1024 * 1024
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=(
                    f"{label} is too large. "
                    f"Limit is {max_bytes // (1024 * 1024)} MB."
                ),
            )
        chunks.append(chunk)
    return b"".join(chunks)

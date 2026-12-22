"""Reject oversized request bodies before FastAPI parses or spools them.

Review 02#2: the per-field caps in :mod:`docking_pro.api.upload_limits` run
inside the handler, and FastAPI resolves ``File(...)`` parameters *before* the
handler body runs. Starlette therefore parses the whole multipart body and
spools the file to a temp file with no limit, and only then does the handler
authenticate the caller and check the size. An unauthenticated client posting a
multi-GB file could fill the temp or data volume, after which job-store writes
and runs fail. ``Content-Length`` on a multipart *part* header is almost never
sent, so the early 413 in ``read_upload_capped`` was effectively dead code.

This middleware sits in front of the application, where it sees the raw ASGI
receive channel: it rejects a declared ``Content-Length`` over the cap without
reading the body at all, and counts the bytes of an undeclared (chunked) body,
stopping the request as soon as the running total goes over.

The caps come from ``upload_limits`` and ``station_io`` so that lowering a
configured upload limit lowers the request limit with it. They are per path,
because the station-zip import legitimately carries hundreds of megabytes while
everything else does not.
"""

from __future__ import annotations

import json
import os

from starlette.requests import ClientDisconnect

from docking_pro.api.upload_limits import (
    batch_csv_max_bytes,
    ensemble_zip_max_bytes,
    generic_upload_max_bytes,
    receptor_upload_max_bytes,
)

_MAX_REQUEST_ENV = "DOCKING_PRO_MAX_REQUEST_MB"

# Multipart framing (boundaries, the other form fields) rides along with the
# payload, so the request cap sits a little above the field cap. Without this a
# file exactly at the field limit would be rejected here, before the route could
# answer with its own, more specific message.
_FRAMING_HEADROOM_BYTES = 1024 * 1024

_BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})


def _station_zip_max_bytes() -> int:
    from docking_pro.workflow.station_io import station_zip_max_bytes

    return station_zip_max_bytes()


def _configured_override() -> int | None:
    raw = os.environ.get(_MAX_REQUEST_ENV, "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return None if value < 1 else value * 1024 * 1024


def max_request_bytes(path: str) -> int:
    """The largest request body this path may carry, framing included."""
    override = _configured_override()
    if override is not None:
        return override

    normalized = (path or "").rstrip("/")
    if normalized.endswith("/import-zip"):
        field_cap = _station_zip_max_bytes()
    elif normalized.endswith("/batch/csv/parse") or normalized.endswith("/ligands/csv/import"):
        field_cap = batch_csv_max_bytes()
    elif normalized.endswith("/ligands/upload/structures"):
        field_cap = max(ensemble_zip_max_bytes(), generic_upload_max_bytes())
    elif normalized.endswith("/upload"):
        field_cap = max(receptor_upload_max_bytes(), ensemble_zip_max_bytes())
    else:
        field_cap = generic_upload_max_bytes()
    return field_cap + _FRAMING_HEADROOM_BYTES


async def _send_too_large(send, max_bytes: int) -> None:
    body = json.dumps(
        {
            "detail": (
                "Request body is too large. "
                f"Limit is {max(1, max_bytes // (1024 * 1024))} MB."
            )
        }
    ).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body, "more_body": False})


class BodyLimitMiddleware:
    """Pure-ASGI body size guard; see the module docstring (02#2)."""

    def __init__(self, app, *, max_bytes: int | None = None) -> None:
        self.app = app
        self._max_bytes = max_bytes

    def _limit_for(self, path: str) -> int:
        return self._max_bytes if self._max_bytes is not None else max_request_bytes(path)

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http" or str(scope.get("method", "")).upper() not in _BODY_METHODS:
            await self.app(scope, receive, send)
            return

        max_bytes = self._limit_for(str(scope.get("path", "")))
        if max_bytes < 1:
            await self.app(scope, receive, send)
            return

        for key, value in scope.get("headers") or []:
            if key.lower() == b"content-length":
                try:
                    declared = int(value.decode("latin-1").strip())
                except (ValueError, UnicodeDecodeError):
                    declared = None
                if declared is not None and declared > max_bytes:
                    # Nothing has been read, so nothing was spooled to disk.
                    await _send_too_large(send, max_bytes)
                    return
                break

        received = 0
        rejected = False
        response_started = False

        async def counting_receive():
            nonlocal received, rejected
            message = await receive()
            if message.get("type") == "http.request" and not rejected:
                received += len(message.get("body") or b"")
                if received > max_bytes:
                    rejected = True
                    # Looks like a dropped client to the app, which stops the
                    # form parser mid-stream instead of letting it spool on.
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message):
            nonlocal response_started
            if rejected:
                return
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, guarded_send)
        except ClientDisconnect:
            if not rejected:
                raise
        except Exception:
            if not rejected:
                raise
        if rejected and not response_started:
            await _send_too_large(send, max_bytes)

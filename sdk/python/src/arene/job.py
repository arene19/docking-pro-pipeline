"""``Job`` — a handle to a submitted docking job."""

from __future__ import annotations

import time
from enum import Enum
from typing import TYPE_CHECKING, Any

import pandas as pd

from .exceptions import AreneTimeoutError

if TYPE_CHECKING:
    from .client import Client


class JobStatus(str, Enum):
    """Mirrors the exact status strings written by ``docking_pro.api.server``.

    See ``_map_manifest_to_job_status`` and ``_execute_job`` in
    ``src/docking_pro/api/server.py`` — those are the only status strings the
    job store ever persists. ``UNKNOWN`` is a client-side fallback only (e.g.
    a future server version adds a status this SDK build doesn't know about
    yet); it never comes from the server directly.
    """

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"

    @classmethod
    def _missing_(cls, value: object) -> "JobStatus":
        return cls.UNKNOWN


_TERMINAL_STATUSES = frozenset(
    {
        JobStatus.COMPLETED,
        JobStatus.COMPLETED_WITH_ERRORS,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
    }
)


class Job:
    """Handle to a docking job submitted via ``Client.dock()``.

    Property access (``.status``, ``.queue_position``, ``.run_id``, ``.error``)
    reads from a **locally cached snapshot** — it does NOT make a network
    call every time you touch a property. The snapshot is populated when the
    ``Job`` is created (from the ``POST /jobs`` or ``GET /jobs/{id}``
    response) and updated only when you explicitly call ``.refresh()`` or
    ``.wait()``. Call ``.refresh()`` whenever you need the latest state.
    """

    def __init__(self, client: "Client", job_id: str, data: dict[str, Any] | None = None) -> None:
        self._client = client
        self._id = job_id
        self._data: dict[str, Any] = dict(data or {})

    def __repr__(self) -> str:
        return f"Job(id={self._id!r}, status={self.status.value!r})"

    @property
    def id(self) -> str:
        return self._id

    @property
    def status(self) -> JobStatus:
        return JobStatus(self._data.get("status", "unknown"))

    @property
    def queue_position(self) -> int | None:
        """Only present while ``status`` is ``queued``; ``None`` otherwise."""
        return self._data.get("queue_position")

    @property
    def run_id(self) -> str | None:
        return self._data.get("run_id")

    @property
    def error(self) -> str | None:
        return self._data.get("error")

    @property
    def raw(self) -> dict[str, Any]:
        """The full last-fetched job dict, exactly as the server returned it.

        Note ``raw.get("request", {}).get("ligands")`` may be the literal
        string ``"[redacted]"``-keyed dict (values redacted) rather than real
        SMILES when the server has ``DOCKING_PRO_API_REDACT_JOBS`` enabled —
        see ``_redact_job_response`` in ``server.py``. Don't assume ``ligands``
        round-trips unchanged.
        """
        return dict(self._data)

    def refresh(self) -> "Job":
        """Re-fetch this job's state from ``GET /jobs/{id}`` and return self."""
        self._data = self._client._http.get(f"/jobs/{self._id}")
        return self

    def cancel(self) -> "Job":
        """``POST /jobs/{id}/cancel`` then refresh and return self."""
        self._data = self._client._http.post(f"/jobs/{self._id}/cancel")
        return self.refresh()

    def wait(self, poll_interval: float = 2.0, timeout: float | None = None) -> "Job":
        """Block until the job reaches a terminal status, then return self.

        Implementation note: this polls ``GET /jobs/{id}`` rather than
        consuming the server's SSE endpoint (``GET /jobs/{job_id}/events``).
        That endpoint only ever writes a new chunk when the job's status
        *changes* (see ``event_stream()`` in ``server.py``) and sends no
        heartbeats in between, so a client read-timeout has no safe value:
        set it short and a job that sits in ``running`` for a long time looks
        like a dropped connection; set it long (or unset) and a genuinely
        dead connection hangs until the server's own 3600s deadline. Polling
        gives every request its own short, bounded timeout regardless of how
        long the job runs, reuses the same well-tested auth/ownership path as
        the rest of the SDK, and avoids competing with SSE's separate,
        stricter rate-limit bucket (``DOCKING_PRO_API_RATE_LIMIT_SSE``,
        default 20/window vs 30/window for submissions). The tradeoff is
        ``poll_interval`` latency instead of instant push updates, which is a
        good default for a synchronous notebook SDK.

        Raises:
            AreneTimeoutError: if ``timeout`` seconds elapse before the job
                reaches a terminal status. Does not cancel the job server-side.
        """
        start = time.monotonic()
        while True:
            self.refresh()
            if self.status in _TERMINAL_STATUSES:
                return self
            if timeout is not None and (time.monotonic() - start) >= timeout:
                raise AreneTimeoutError(
                    f"Timed out after {timeout}s waiting for job {self._id} "
                    f"(last known status: {self.status.value!r})"
                )
            time.sleep(poll_interval)

    def results(self) -> dict[str, Any]:
        """``GET /jobs/{id}/results`` — raises ``AreneConflictError`` (409) if not completed."""
        return self._client._http.get(f"/jobs/{self._id}/results")

    def screening_results(
        self,
        *,
        limit: int | None = None,
        offset: int | None = None,
    ) -> pd.DataFrame:
        """``GET /jobs/{id}/results/screening`` as a ``pandas.DataFrame``.

        Optional ``limit`` / ``offset`` map to the API pagination query params
        (server default limit 1000, max 5000). Returns an empty DataFrame if the
        job produced no screening rows, rather than raising.

        The raw response also includes ``total_count``; call
        :meth:`screening_results_page` when you need pagination metadata.
        """
        page = self.screening_results_page(limit=limit, offset=offset)
        return pd.DataFrame(page.get("screening_results") or [])

    def screening_results_page(
        self,
        *,
        limit: int | None = None,
        offset: int | None = None,
    ) -> dict[str, Any]:
        """``GET /jobs/{id}/results/screening`` including pagination metadata."""
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = int(limit)
        if offset is not None:
            params["offset"] = int(offset)
        return self._client._http.get(
            f"/jobs/{self._id}/results/screening",
            params=params or None,
        )

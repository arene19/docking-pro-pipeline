"""Exception hierarchy for the Arene Docking SDK.

Every non-2xx HTTP response from the API is translated into one of the typed
exceptions below, carrying the server's *actual* error message (whatever
FastAPI put in the JSON ``detail`` field, or the raw response body if it
wasn't JSON) as ``.args[0]``. Callers should never see a generic "request
failed" message — see ``_http.py::raise_for_response`` for the status-code
mapping.
"""

from __future__ import annotations

from typing import Any


class AreneError(Exception):
    """Base class for all errors raised by the Arene Docking SDK."""


class AreneHTTPError(AreneError):
    """Base class for errors that originated from an HTTP response.

    A coded failure (``{"code": "E3020", "title": ..., "hint": ..., "ref": ...}``
    as the whole body) becomes a readable sentence ending in the code and the
    reference, which is what support asks for. ``response_body`` keeps the body
    itself, so a caller that wants to branch on ``code`` can.

    Attributes:
        status_code: The HTTP status code of the response, if known.
        response_body: The parsed JSON body of the response (dict/list), or
            the raw text if the body wasn't valid JSON.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        response_body: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body


class AreneValidationError(AreneHTTPError):
    """Raised for HTTP 400 — malformed request or failed pre-flight checks.

    Covers cases like an unknown ``station_id`` or a ``POST /jobs`` submission
    that failed its default dry-run validation (``run_validation=True``). Note
    that ``Client.validate()`` (``POST /jobs/dry-run``) never raises this —
    a failed dry-run is a normal ``ValidationResult(ok=False, ...)`` return
    value, not an exception (see ``client.py``).
    """


class AreneAuthError(AreneHTTPError):
    """Raised for HTTP 401 — missing or invalid API key."""


class ArenePermissionError(AreneHTTPError):
    """Raised for HTTP 403 — the caller's tier doesn't unlock this feature.

    The message comes from the server's response body so the SDK never invents
    its own tier-upgrade copy; the server is the single source of truth for that
    wording (see ``docking_pro.licensing.tier_manager``). A coded answer — the
    error catalogue's ``code``/``title``/``hint``/``ref`` as the whole body, as
    ``GET /jobs`` sends for ``E5003`` — reads as its title and hint with the
    code and ref on the end; anything else is the ``detail`` verbatim. The raw
    body is on ``response_body`` either way.
    """


class AreneNotFoundError(AreneHTTPError):
    """Raised for HTTP 404 — job not found (or not owned by this API key).

    The server intentionally returns 404, not 403, when an API key requests
    a job it doesn't own (``_assert_job_owner`` in ``server.py``) to avoid
    leaking job existence to other identities (IDOR protection, H-07/P8-04).
    """


class AreneConflictError(AreneHTTPError):
    """Raised for HTTP 409 — the job isn't in a state that supports this call.

    E.g. calling ``.results()`` while the job is still ``queued``/``running``,
    or after it ``failed``.
    """


class AreneRateLimitError(AreneHTTPError):
    """Raised for HTTP 429 — too many requests for this identity.

    Attributes:
        retry_after: Seconds to wait before retrying, parsed from a
            ``Retry-After`` response header if the server sends one. As of
            this SDK version the server's rate limiter (``_enforce_rate_limit``
            in ``server.py``) does not send a ``Retry-After`` header or body
            field, so this will typically be ``None`` — the attribute exists
            so the SDK doesn't need a breaking change if the server adds it.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        response_body: Any = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message, status_code=status_code, response_body=response_body)
        self.retry_after = retry_after


class AreneServerError(AreneHTTPError):
    """Raised for HTTP 5xx — the server failed or is misconfigured.

    Also covers 503 (e.g. ``DOCKING_PRO_API_KEY`` not configured while a key
    is required) since that's a server-side operational failure, not a
    client auth mistake.
    """


class AreneTimeoutError(AreneError):
    """Raised on client-side timeouts (not an HTTP status code).

    Sources:
    - ``Job.wait()`` when ``timeout`` elapses before the job completes
    - ``_http.HttpClient`` when a single request hits ``requests``' timeout
    """

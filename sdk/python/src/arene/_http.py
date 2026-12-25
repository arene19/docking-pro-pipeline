"""Thin ``requests`` wrapper shared by ``Client`` and ``Job``.

Handles base-URL joining, the ``X-API-Key`` header, timeouts, a small retry
policy for idempotent GET requests, and translating non-2xx responses into
the typed exceptions in ``exceptions.py``.
"""

from __future__ import annotations

import re
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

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

# Only GET is retried automatically: POST /jobs is not idempotent (retrying a
# timed-out submission could queue the job twice), so callers must retry POSTs
# themselves if desired. GET /jobs/dry-run doesn't exist (dry-run is POST but
# side-effect-free); we intentionally do NOT add POST to this set.
_RETRYABLE_METHODS = frozenset({"GET"})


def _coded_message(body: dict[str, Any]) -> str | None:
    """A coded error body as one sentence, or None when this is not one.

    The API answers a coded failure with the catalogue entry as the whole body
    (``docking_pro.errors``): no ``detail`` field, so without this the message
    would be the repr of a dict. The code and the ref go on the end because they
    are what a user quotes back to support.
    """
    code = body.get("code")
    title = body.get("title")
    ref = body.get("ref")
    if not (isinstance(code, str) and isinstance(title, str) and isinstance(ref, str)):
        return None
    if not re.fullmatch(r"E\d{4}", code):
        return None
    sentences = [str(part).strip() for part in (title, body.get("hint")) if str(part or "").strip()]
    return f"{' '.join(sentences)} ({code}, ref {ref})"


def _extract_message(body: Any, response_text: str) -> str:
    if isinstance(body, dict):
        coded = _coded_message(body)
        if coded:
            return coded
        detail = body.get("detail", body)
        if isinstance(detail, str):
            return detail
        return str(detail)
    if body is not None:
        return str(body)
    return response_text or "(empty response body)"


def raise_for_response(response: requests.Response) -> None:
    """Raise the typed exception matching ``response``'s status code, if any."""
    status = response.status_code
    if 200 <= status < 300:
        return

    try:
        body: Any = response.json()
    except ValueError:
        body = None
    message = _extract_message(body, response.text)

    kwargs = {"status_code": status, "response_body": body}
    if status == 400:
        raise AreneValidationError(message, **kwargs)
    if status == 401:
        raise AreneAuthError(message, **kwargs)
    if status == 403:
        raise ArenePermissionError(message, **kwargs)
    if status == 404:
        raise AreneNotFoundError(message, **kwargs)
    if status == 409:
        raise AreneConflictError(message, **kwargs)
    if status == 429:
        retry_after_header = response.headers.get("Retry-After")
        retry_after = None
        if retry_after_header is not None:
            try:
                retry_after = float(retry_after_header)
            except ValueError:
                retry_after = None
        raise AreneRateLimitError(message, retry_after=retry_after, **kwargs)
    if 500 <= status < 600:
        raise AreneServerError(message, **kwargs)
    # Any other 4xx the server surface doesn't currently return, kept as a
    # generic HTTP error rather than silently succeeding.
    raise AreneHTTPError(message, **kwargs)


class HttpClient:
    """Session wrapper used internally by ``Client`` and ``Job``."""

    def __init__(
        self,
        base_url: str,
        *,
        api_key: str | None = None,
        timeout: float = 30,
        max_retries: int = 3,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.session = requests.Session()
        if api_key:
            self.session.headers["X-API-Key"] = api_key

        retry = Retry(
            total=max_retries,
            backoff_factor=0.5,
            status_forcelist=(502, 503, 504),
            allowed_methods=_RETRYABLE_METHODS,
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path if path.startswith('/') else '/' + path}"

    def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        timeout: float | None = None,
        stream: bool = False,
    ) -> requests.Response:
        try:
            response = self.session.request(
                method,
                self._url(path),
                json=json,
                timeout=timeout if timeout is not None else self.timeout,
                stream=stream,
            )
        except requests.exceptions.Timeout as exc:
            raise AreneTimeoutError(
                f"Request to {path} timed out after {self.timeout}s"
            ) from exc
        except requests.exceptions.RequestException as exc:
            raise AreneError(f"Request to {path} failed: {exc}") from exc
        raise_for_response(response)
        return response

    def get(
        self,
        path: str,
        *,
        timeout: float | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        if params:
            from urllib.parse import urlencode

            query = urlencode({k: v for k, v in params.items() if v is not None})
            if query:
                sep = "&" if "?" in path else "?"
                path = f"{path}{sep}{query}"
        return self.request("GET", path, timeout=timeout).json()

    def post(self, path: str, *, json: Any = None, timeout: float | None = None) -> Any:
        return self.request("POST", path, json=json, timeout=timeout).json()

    def close(self) -> None:
        self.session.close()

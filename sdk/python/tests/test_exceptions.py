from __future__ import annotations

import pytest

import arene
from arene._http import raise_for_response


class _FakeResponse:
    def __init__(self, status_code, json_body=None, text="", headers=None):
        self.status_code = status_code
        self._json_body = json_body
        self.text = text
        self.headers = headers or {}

    def json(self):
        if self._json_body is None:
            raise ValueError("no json body")
        return self._json_body


@pytest.mark.parametrize(
    "status_code,exc_type",
    [
        (200, None),
        (201, None),
        (204, None),
        (400, arene.AreneValidationError),
        (401, arene.AreneAuthError),
        (403, arene.ArenePermissionError),
        (404, arene.AreneNotFoundError),
        (409, arene.AreneConflictError),
        (429, arene.AreneRateLimitError),
        (500, arene.AreneServerError),
        (503, arene.AreneServerError),
    ],
)
def test_raise_for_response_maps_status_codes(status_code, exc_type):
    response = _FakeResponse(status_code, json_body={"detail": "some detail"})
    if exc_type is None:
        raise_for_response(response)  # should not raise
    else:
        with pytest.raises(exc_type) as excinfo:
            raise_for_response(response)
        assert excinfo.value.status_code == status_code
        assert "some detail" in str(excinfo.value)


def test_unhandled_4xx_falls_back_to_generic_http_error():
    response = _FakeResponse(418, json_body={"detail": "I'm a teapot"})
    with pytest.raises(arene.AreneHTTPError) as excinfo:
        raise_for_response(response)
    assert not isinstance(excinfo.value, (arene.AreneValidationError, arene.AreneAuthError))
    assert "I'm a teapot" in str(excinfo.value)


def test_non_json_body_uses_response_text():
    response = _FakeResponse(500, json_body=None, text="internal server error (plain text)")
    with pytest.raises(arene.AreneServerError) as excinfo:
        raise_for_response(response)
    assert "internal server error" in str(excinfo.value)


def test_dict_detail_body_stringified_when_not_a_string():
    detail = {"ok": False, "messages": [], "errors": ["No ligands defined in configuration."]}
    response = _FakeResponse(400, json_body={"detail": detail})
    with pytest.raises(arene.AreneValidationError) as excinfo:
        raise_for_response(response)
    assert "No ligands defined in configuration." in str(excinfo.value)
    assert excinfo.value.response_body == {"detail": detail}


def test_rate_limit_error_carries_retry_after_when_present():
    response = _FakeResponse(429, json_body={"detail": "Rate limit exceeded"}, headers={"Retry-After": "5"})
    with pytest.raises(arene.AreneRateLimitError) as excinfo:
        raise_for_response(response)
    assert excinfo.value.retry_after == 5.0


def test_rate_limit_error_retry_after_none_when_absent():
    response = _FakeResponse(429, json_body={"detail": "Rate limit exceeded"})
    with pytest.raises(arene.AreneRateLimitError) as excinfo:
        raise_for_response(response)
    assert excinfo.value.retry_after is None


def test_rate_limit_error_ignores_malformed_retry_after():
    response = _FakeResponse(
        429, json_body={"detail": "Rate limit exceeded"}, headers={"Retry-After": "not-a-number"}
    )
    with pytest.raises(arene.AreneRateLimitError) as excinfo:
        raise_for_response(response)
    assert excinfo.value.retry_after is None


def test_all_exceptions_subclass_arene_error():
    for exc_type in (
        arene.AreneValidationError,
        arene.AreneAuthError,
        arene.ArenePermissionError,
        arene.AreneNotFoundError,
        arene.AreneConflictError,
        arene.AreneRateLimitError,
        arene.AreneServerError,
        arene.AreneTimeoutError,
    ):
        assert issubclass(exc_type, arene.AreneError)


def test_permission_error_message_is_taken_verbatim_from_server():
    response = _FakeResponse(403, json_body={"detail": "REST API requires Pro tier"})
    with pytest.raises(arene.ArenePermissionError) as excinfo:
        raise_for_response(response)
    assert str(excinfo.value) == "REST API requires Pro tier"


def test_http_timeout_raises_arene_timeout_error(monkeypatch):
    import requests
    from arene._http import HttpClient

    class _TimeoutSession:
        def request(self, *args, **kwargs):
            raise requests.exceptions.Timeout("timed out")

        def close(self):
            pass

    client = HttpClient("http://example.test", api_key=None, timeout=1.0)
    client.session = _TimeoutSession()
    with pytest.raises(arene.AreneTimeoutError):
        client.request("GET", "/jobs/x")


def test_not_found_error_used_for_idor_mismatch_not_forbidden():
    """Server intentionally returns 404 (not 403) on job-owner mismatch (H-07/P8-04)."""
    response = _FakeResponse(404, json_body={"detail": "Job not found"})
    with pytest.raises(arene.AreneNotFoundError):
        raise_for_response(response)

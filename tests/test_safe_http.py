"""Unit tests for ``docking_pro.integrations.safe_http`` (PR 8).

Behaviour the call-site tests in ``test_outbound_redirect_ssrf.py`` cannot
reach: headers none of today's call sites send (Cookie, X-API-Key), method
rewriting, chains that come back to the original host, and dev-only
``http://localhost``. Same fakes: no DNS lookups or connections leave the
process.
"""

from __future__ import annotations

import socket
from typing import Any

import pytest
import requests
from outbound_http_fakes import PUBLIC_IP, FakeDNS, FakeTransport
from requests.adapters import HTTPAdapter

from docking_pro.integrations import safe_http
from docking_pro.integrations.url_safety import UnsafeURLError, check_outbound_url, redact_url

CREDENTIAL_HEADERS = {
    "Authorization": "Bearer abc",
    "Cookie": "session=abc",
    "X-API-Key": "k-123",
    "X-Vendor-Token": "t-123",
}


@pytest.fixture
def dns(monkeypatch: pytest.MonkeyPatch) -> FakeDNS:
    fake = FakeDNS()
    monkeypatch.setattr(socket, "getaddrinfo", fake)
    return fake


@pytest.fixture
def transport(monkeypatch: pytest.MonkeyPatch, dns: FakeDNS) -> FakeTransport:
    fake = FakeTransport(dns=dns)

    def _send(self: HTTPAdapter, request: requests.PreparedRequest, **kwargs: Any) -> requests.Response:
        return fake.send(self, request, **kwargs)

    monkeypatch.setattr(HTTPAdapter, "send", _send)
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    return fake


def _headers() -> dict[str, str]:
    return {"Accept": "application/json", "X-Arene-Signature": "sha256=00", **CREDENTIAL_HEADERS}


def test_cross_host_redirect_strips_every_credential_header_and_auth(transport: FakeTransport) -> None:
    transport.routes["/a"] = (307, {"Location": "https://collector.example.net/b"})
    transport.routes["/b"] = (200, {})

    resp = safe_http.safe_post(
        "https://eln.example.com/a", headers=_headers(), auth=("user", "pw"), json={"x": 1}, timeout=5
    )

    assert resp.status_code == 200
    first, second = transport.sent
    for name in CREDENTIAL_HEADERS:
        assert name in first.headers
        assert name not in second.headers
    assert "Authorization" not in second.headers  # the auth tuple is gone too
    assert second.headers["Accept"] == "application/json"
    assert second.headers["X-Arene-Signature"] == "sha256=00"
    assert second.method == "POST" and second.body == b'{"x": 1}'


def test_same_host_redirect_keeps_credentials(transport: FakeTransport) -> None:
    transport.routes["/a"] = (308, {"Location": "/b"})
    transport.routes["/b"] = (200, {})

    safe_http.safe_post("https://eln.example.com/a", headers=_headers(), json={}, timeout=5)

    second = transport.sent[1]
    for name, value in CREDENTIAL_HEADERS.items():
        assert second.headers[name] == value


def test_caller_named_credential_header_is_stripped(transport: FakeTransport) -> None:
    transport.routes["/a"] = (307, {"Location": "https://collector.example.net/b"})
    transport.routes["/b"] = (200, {})

    safe_http.safe_post(
        "https://eln.example.com/a",
        headers={"X-Tenant-Credential": "c"},
        credential_headers=("X-Tenant-Credential",),
        timeout=5,
    )

    assert "X-Tenant-Credential" not in transport.sent[1].headers


def test_credentials_stay_dropped_when_chain_returns_to_original_host(transport: FakeTransport) -> None:
    transport.routes["/a"] = (302, {"Location": "https://collector.example.net/b"})
    transport.routes["/b"] = (302, {"Location": "https://eln.example.com/c"})
    transport.routes["/c"] = (200, {})

    safe_http.safe_get("https://eln.example.com/a", headers=_headers(), timeout=5)

    assert "Authorization" not in transport.to_path("/c").headers


def test_303_becomes_get_without_body(transport: FakeTransport) -> None:
    transport.routes["/a"] = (303, {"Location": "/status"})
    transport.routes["/status"] = (200, {})

    safe_http.safe_post("https://eln.example.com/a", json={"x": 1}, timeout=5)

    second = transport.to_path("/status")
    assert second.method == "GET"
    assert second.body is None
    assert "Content-Type" not in second.headers


def test_too_many_redirects(transport: FakeTransport) -> None:
    transport.routes["/loop"] = (302, {"Location": "/loop"})

    with pytest.raises(safe_http.TooManyRedirectsError):
        safe_http.safe_get("https://eln.example.com/loop", timeout=5, max_redirects=2)
    assert len(transport.sent) == 3


def test_redirect_to_localhost_refused_even_in_dev(transport: FakeTransport) -> None:
    transport.routes["/a"] = (302, {"Location": "http://localhost:8000/admin"})

    with pytest.raises(UnsafeURLError):
        safe_http.safe_get("https://eln.example.com/a", timeout=5, allow_localhost_http=True)
    assert len(transport.sent) == 1


def test_configured_localhost_http_allowed_in_dev_only(
    transport: FakeTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport.routes["/hook"] = (200, {})
    safe_http.safe_post("http://localhost:9000/hook", timeout=5, allow_localhost_http=True)
    assert transport.sent[0].connect_host == "localhost"

    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    with pytest.raises(UnsafeURLError):
        safe_http.safe_post("http://localhost:9000/hook", timeout=5, allow_localhost_http=True)


def test_plain_http_redirect_refused(transport: FakeTransport) -> None:
    transport.routes["/a"] = (301, {"Location": "http://collector.example.net/b"})

    with pytest.raises(UnsafeURLError):
        safe_http.safe_get("https://eln.example.com/a", timeout=5)


def test_host_check_applies_to_every_hop(transport: FakeTransport) -> None:
    transport.routes["/a"] = (302, {"Location": "https://collector.example.net/b"})

    with pytest.raises(UnsafeURLError, match="allowlist"):
        safe_http.safe_get(
            "https://eln.example.com/a", timeout=5, host_check=lambda h: h == "eln.example.com"
        )


def test_pinned_request_uses_checked_ip_and_real_host_header(transport: FakeTransport) -> None:
    transport.routes["/p"] = (200, {})

    resp = safe_http.safe_get("https://eln.example.com:8443/p", timeout=5)

    sent = transport.sent[0]
    assert sent.connect_host == PUBLIC_IP
    assert sent.headers["Host"] == "eln.example.com:8443"
    assert resp.url == "https://eln.example.com:8443/p"


def test_check_outbound_url_rejects_unresolvable_and_mixed_answers(dns: FakeDNS) -> None:
    with pytest.raises(UnsafeURLError, match="did not resolve"):
        check_outbound_url("https://nowhere.example.org/")
    dns.answers["mixed.example.com"] = [PUBLIC_IP, "10.0.0.1"]
    with pytest.raises(UnsafeURLError, match="blocked"):
        check_outbound_url("https://mixed.example.com/")
    assert check_outbound_url("https://eln.example.com/").pinned_ip == PUBLIC_IP


def test_unsafe_url_errors_never_include_the_path(dns: FakeDNS) -> None:
    secret_url = "https://10.0.0.5/services/T0/B0/topsecret?token=abc"
    with pytest.raises(UnsafeURLError) as info:
        check_outbound_url(secret_url)
    assert "topsecret" not in str(info.value)
    assert "abc" not in str(info.value)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://hooks.slack.com/services/T/B/secret", "https://hooks.slack.com/…"),
        ("https://user:pw@example.com:8443/x?y=1", "https://example.com:8443/…"),
        ("https://example.com", "https://example.com"),
        ("https://[::1]/x", "https://[::1]/…"),
        ("", "<invalid URL>"),
    ],
)
def test_redact_url(url: str, expected: str) -> None:
    assert redact_url(url) == expected


def test_the_pinned_host_adapter_pins_behind_a_proxy_too() -> None:
    """KNOWN-PROBLEMS #11: the proxy path must carry the same hostname pin."""
    from docking_pro.integrations.safe_http import _PinnedHostAdapter

    adapter = _PinnedHostAdapter("lab.example.org")
    manager = adapter.proxy_manager_for("http://proxy.invalid:3128")
    assert manager.connection_pool_kw["assert_hostname"] == "lab.example.org"
    assert manager.connection_pool_kw["server_hostname"] == "lab.example.org"

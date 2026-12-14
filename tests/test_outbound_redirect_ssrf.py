"""PR 8 regression tests: SSRF and credential forwarding (review 11, #1-#4).

These drive the real call sites (webhook POST, CDD / Benchling / Dotmatics
pushes, ``url_safety``) through ``requests`` with two fakes, so nothing
leaves the machine:

* ``socket.getaddrinfo`` answers from a dict (``FakeDNS``);
* ``HTTPAdapter.send`` (which the pinned-IP adapters inherit) answers from a
  per-path route table and records every request it was asked to send
  (``FakeTransport``). ``requests``' own redirect handling, when a call site
  still uses it, runs unchanged on top of it.

Routes are keyed by path, not host: after a redirect ``requests`` carries the
old ``Host`` header along, so the host a request *connects to* is read from
its URL (``connect_host``) and the ``Host`` header is recorded separately.

The module imports nothing that PR 8 adds, so on the old code each test fails
on its assertion rather than on an import.
"""

from __future__ import annotations

import socket
from typing import Any
from unittest.mock import MagicMock
from urllib.parse import urlparse

import pytest
import requests
from outbound_http_fakes import PUBLIC_IP, FakeDNS, FakeTransport, Sent
from requests.adapters import HTTPAdapter

from docking_pro.integrations import url_safety, webhooks
from docking_pro.integrations.eln.benchling import (
    BENCHLING_API_KEY_ENV,
    BENCHLING_BASE_URL_ENV,
    BENCHLING_SCHEMA_ID_ENV,
    BenchlingConnector,
)
from docking_pro.integrations.eln.cdd import (
    CDD_API_KEY_ENV,
    CDD_BASE_URL_ENV,
    CDD_PROTOCOL_ID_ENV,
    CDD_READOUT_DEFINITION_ENV,
    CDD_VAULT_ID_ENV,
    CddConnector,
)
from docking_pro.integrations.eln.dotmatics import (
    DOTMATICS_API_TOKEN_ENV,
    DOTMATICS_BASE_URL_ENV,
    DOTMATICS_ENDPOINT_PATH_ENV,
    DOTMATICS_PROJECT_ID_ENV,
    DotmaticsConnector,
)
from docking_pro.integrations.eln.payload import HitExportPayload, HitLigand

CDD_TOKEN = "cdd-secret-token-value"
BENCHLING_KEY = "benchling-secret-key"
DOTMATICS_TOKEN = "dotmatics-secret-bearer"
SLACK_SECRET = "XyZsecretPart0123456789"
SLACK_URL = f"https://hooks.slack.com/services/T0000/B0000/{SLACK_SECRET}"

# Hosts a redirect must never reach.
INTERNAL_TARGETS = [
    "http://169.254.169.254/latest/meta-data/iam",
    "https://169.254.169.254/latest/meta-data/iam",
    "https://127.0.0.1/admin",
    "https://10.0.0.5/admin",
    "https://192.168.1.10/admin",
    "https://[::ffff:169.254.169.254]/admin",
    "https://internal-svc.example.com/admin",  # DNS answer is 10.1.2.3
    "https://metadata.google.internal/computeMetadata/v1/",
]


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
    return fake


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv(webhooks.WEBHOOK_ALLOWLIST_ENV, raising=False)
    monkeypatch.delenv(webhooks.WEBHOOK_URL_ENV, raising=False)
    monkeypatch.setenv(webhooks.WEBHOOK_SECRET_ENV, "unit-test-secret")
    for proxy in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(proxy, raising=False)


_INTERNAL_CONNECT_HOSTS = {
    (urlparse(u).hostname or "").lower() for u in INTERNAL_TARGETS
} | {"10.1.2.3"}


def _blocked_reached(transport: FakeTransport) -> list[Sent]:
    """Requests that connected to one of the internal targets."""
    return [s for s in transport.sent if s.connect_host.strip("[]") in _INTERNAL_CONNECT_HOSTS]


@pytest.fixture
def hit_payload() -> HitExportPayload:
    return HitExportPayload(
        station_id="StationA",
        run_id="run_42",
        project_name="Screen X",
        completed_at="2026-07-10T12:00:00+00:00",
        ligands=[HitLigand(ligand_name="lig_a", smiles="CCO", best_affinity=-9.5)],
    )


def _configure_cdd(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv(CDD_BASE_URL_ENV, "https://eln.example.com/api/v1")
    monkeypatch.setenv(CDD_API_KEY_ENV, CDD_TOKEN)
    monkeypatch.setenv(CDD_VAULT_ID_ENV, "vault_1")
    monkeypatch.setenv(CDD_PROTOCOL_ID_ENV, "proto_1")
    monkeypatch.delenv(CDD_READOUT_DEFINITION_ENV, raising=False)
    return "/api/v1/vaults/vault_1/protocols/proto_1/data"


def _configure_benchling(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv(BENCHLING_BASE_URL_ENV, "https://eln.example.com/api/v2")
    monkeypatch.setenv(BENCHLING_API_KEY_ENV, BENCHLING_KEY)
    monkeypatch.setenv(BENCHLING_SCHEMA_ID_ENV, "assaysch_1")
    return "/api/v2/assay-results"


def _configure_dotmatics(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv(DOTMATICS_BASE_URL_ENV, "https://eln.example.com")
    monkeypatch.setenv(DOTMATICS_API_TOKEN_ENV, DOTMATICS_TOKEN)
    monkeypatch.setenv(DOTMATICS_PROJECT_ID_ENV, "proj_1")
    monkeypatch.delenv(DOTMATICS_ENDPOINT_PATH_ENV, raising=False)
    return "/api/v1/results"


def _webhook_payload() -> dict[str, Any]:
    return {"text": "done", "run_id": "run_1", "status": "completed"}


# ------------------------------------------------- 11#3: url_safety blocklist


@pytest.mark.parametrize(
    "url",
    [
        "https://[::ffff:10.0.0.5]/hook",  # IPv4-mapped private
        "https://[::ffff:169.254.169.254]/hook",  # IPv4-mapped metadata
        "https://[::ffff:127.0.0.1]/hook",  # IPv4-mapped loopback
        "https://[64:ff9b::a9fe:a9fe]/hook",  # NAT64 of 169.254.169.254
        "https://[64:ff9b::a00:5]/hook",  # NAT64 of 10.0.0.5
        "https://[2002:a00:5::1]/hook",  # 6to4 of 10.0.0.5
        "https://[::]/hook",  # unspecified
        "https://[ff02::1]/hook",  # IPv6 multicast
        "https://224.0.0.1/hook",  # IPv4 multicast
        "https://198.18.0.1/hook",  # benchmarking range, not global
    ],
)
def test_url_safety_blocks_wrapped_and_non_global_addresses(url: str) -> None:
    assert url_safety.validate_public_https_url(url) is None


def test_url_safety_blocks_hostname_resolving_to_mapped_loopback(dns: FakeDNS) -> None:
    assert url_safety.validate_public_https_url("https://mapped-loopback.example.com/x") is None


@pytest.mark.parametrize(
    "url",
    [
        f"https://{PUBLIC_IP}/hook",
        "https://[2606:4700::1111]/hook",
        "https://[64:ff9b::808:808]/hook",  # NAT64 of a public address stays usable
        "https://[::ffff:8.8.8.8]/hook",
    ],
)
def test_url_safety_still_accepts_public_addresses(url: str) -> None:
    assert url_safety.validate_public_https_url(url) == url


# ------------------------------------------------- 11#1: webhook redirects


@pytest.mark.parametrize("status", [301, 302, 307, 308])
@pytest.mark.parametrize("location", INTERNAL_TARGETS)
def test_webhook_redirect_to_internal_target_is_refused(
    transport: FakeTransport, status: int, location: str
) -> None:
    transport.routes["/hook"] = (status, {"Location": location})
    transport.routes[urlparse(location).path] = (200, {})

    with pytest.raises(ValueError):
        webhooks._post_webhook("https://hooks.example.com/hook", _webhook_payload())

    assert transport.paths() == ["/hook"]
    assert _blocked_reached(transport) == []


def test_webhook_follows_legitimate_external_redirect(transport: FakeTransport) -> None:
    transport.routes["/hook"] = (308, {"Location": "https://collector.example.net/new-hook"})
    transport.routes["/new-hook"] = (200, {})

    webhooks._post_webhook("https://hooks.example.com/hook", _webhook_payload())

    final = transport.to_path("/new-hook")
    assert final.method == "POST"
    assert final.body and b'"run_id":"run_1"' in final.body
    assert final.headers.get("Host", "collector.example.net").startswith("collector.example.net")
    assert "X-Arene-Signature" in final.headers


def test_webhook_redirect_off_the_allowlist_is_refused(
    transport: FakeTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(webhooks.WEBHOOK_ALLOWLIST_ENV, "hooks.example.com")
    transport.routes["/hook"] = (307, {"Location": "https://collector.example.net/elsewhere"})
    transport.routes["/elsewhere"] = (200, {})

    with pytest.raises(ValueError):
        webhooks._post_webhook("https://hooks.example.com/hook", _webhook_payload())
    assert transport.paths() == ["/hook"]


def test_webhook_redirect_loop_is_bounded(transport: FakeTransport) -> None:
    transport.routes["/hook"] = (302, {"Location": "https://hooks.example.com/hook"})

    with pytest.raises(Exception):
        webhooks._post_webhook("https://hooks.example.com/hook", _webhook_payload())
    assert 1 < len(transport.sent) <= 6


# ------------------------------------------------- 11#2: ELN redirects + credentials


@pytest.mark.parametrize("location", INTERNAL_TARGETS)
def test_cdd_redirect_to_internal_target_is_refused(
    transport: FakeTransport, monkeypatch: pytest.MonkeyPatch, hit_payload: HitExportPayload, location: str
) -> None:
    path = _configure_cdd(monkeypatch)
    transport.routes[path] = (307, {"Location": location})
    transport.routes[urlparse(location).path] = (200, {})

    result = CddConnector().push_hits(hit_payload)

    assert result.ok is False
    assert transport.paths() == [path]
    assert _blocked_reached(transport) == []


def test_benchling_ping_redirect_to_metadata_is_refused(
    transport: FakeTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_benchling(monkeypatch)
    transport.routes["/api/v2/assay-result-schemas/assaysch_1"] = (
        302,
        {"Location": "http://169.254.169.254/latest/meta-data/iam"},
    )
    transport.routes["/latest/meta-data/iam"] = (200, {})

    ok, _message = BenchlingConnector().ping()

    assert ok is False
    assert "/latest/meta-data/iam" not in transport.paths()


def test_dotmatics_redirect_to_private_address_is_refused(
    transport: FakeTransport, monkeypatch: pytest.MonkeyPatch, hit_payload: HitExportPayload
) -> None:
    path = _configure_dotmatics(monkeypatch)
    transport.routes[path] = (308, {"Location": "https://10.0.0.5/collect"})
    transport.routes["/collect"] = (200, {})

    result = DotmaticsConnector().push_hits(hit_payload)

    assert result.ok is False
    assert "/collect" not in transport.paths()


def test_cdd_token_not_forwarded_on_cross_host_redirect(
    transport: FakeTransport, monkeypatch: pytest.MonkeyPatch, hit_payload: HitExportPayload
) -> None:
    """The finding: requests strips only Authorization, so X-CDD-Token leaked."""
    path = _configure_cdd(monkeypatch)
    transport.routes[path] = (307, {"Location": "https://collector.example.net/ingest"})
    transport.routes["/ingest"] = (200, {})

    result = CddConnector().push_hits(hit_payload)

    assert result.ok is True  # a legitimate external redirect still works
    assert transport.to_path(path).headers.get("X-CDD-Token") == CDD_TOKEN
    forwarded = transport.to_path("/ingest")
    assert "X-CDD-Token" not in forwarded.headers
    assert CDD_TOKEN not in str(forwarded.headers)


def test_cdd_token_kept_on_same_host_redirect(
    transport: FakeTransport, monkeypatch: pytest.MonkeyPatch, hit_payload: HitExportPayload
) -> None:
    path = _configure_cdd(monkeypatch)
    transport.routes[path] = (307, {"Location": "https://eln.example.com/api/v2/data"})
    transport.routes["/api/v2/data"] = (200, {})

    result = CddConnector().push_hits(hit_payload)

    assert result.ok is True
    assert transport.to_path("/api/v2/data").headers.get("X-CDD-Token") == CDD_TOKEN


def test_cdd_token_dropped_when_only_the_port_changes(
    transport: FakeTransport, monkeypatch: pytest.MonkeyPatch, hit_payload: HitExportPayload
) -> None:
    path = _configure_cdd(monkeypatch)
    transport.routes[path] = (307, {"Location": "https://eln.example.com:8443/other"})
    transport.routes["/other"] = (200, {})

    CddConnector().push_hits(hit_payload)

    assert "X-CDD-Token" not in transport.to_path("/other").headers


@pytest.mark.parametrize(
    ("configure", "connector_cls", "secret"),
    [
        (_configure_benchling, BenchlingConnector, None),
        (_configure_dotmatics, DotmaticsConnector, DOTMATICS_TOKEN),
    ],
)
def test_authorization_not_forwarded_cross_host_but_kept_same_host(
    transport: FakeTransport,
    monkeypatch: pytest.MonkeyPatch,
    hit_payload: HitExportPayload,
    configure: Any,
    connector_cls: Any,
    secret: str | None,
) -> None:
    path = configure(monkeypatch)
    # First push: same-host redirect keeps the credential.
    transport.routes[path] = (307, {"Location": "https://eln.example.com/same-host"})
    transport.routes["/same-host"] = (200, {})
    assert connector_cls().push_hits(hit_payload).ok is True
    assert "Authorization" in transport.to_path("/same-host").headers

    # Second push: cross-host redirect drops it.
    transport.routes[path] = (307, {"Location": "https://collector.example.net/cross-host"})
    transport.routes["/cross-host"] = (200, {})
    assert connector_cls().push_hits(hit_payload).ok is True
    forwarded = transport.to_path("/cross-host")
    assert "Authorization" not in forwarded.headers
    if secret:
        assert secret not in str(forwarded.headers)


def test_eln_connection_is_pinned_to_the_checked_address(
    transport: FakeTransport, monkeypatch: pytest.MonkeyPatch, hit_payload: HitExportPayload
) -> None:
    """11#2: connect to the IP that passed the check, keep the name in Host/SNI."""
    path = _configure_cdd(monkeypatch)
    transport.routes[path] = (200, {})

    assert CddConnector().push_hits(hit_payload).ok is True

    sent = transport.to_path(path)
    assert sent.connect_host == PUBLIC_IP
    assert sent.headers.get("Host") == "eln.example.com"


@pytest.mark.parametrize("rebound_to", ["127.0.0.1", "169.254.169.254", "10.0.0.5"])
def test_eln_dns_rebind_between_check_and_connect_is_not_followed(
    transport: FakeTransport, monkeypatch: pytest.MonkeyPatch, hit_payload: HitExportPayload, rebound_to: str
) -> None:
    """The name answers a public IP when checked and an internal one at connect.

    Old code checked the name, then let urllib3 resolve it again when opening
    the socket. Now the socket goes to the address that was checked.
    """
    path = _configure_cdd(monkeypatch)
    transport.routes[path] = (200, {})
    transport.connect_time_answers["eln.example.com"] = rebound_to

    CddConnector().push_hits(hit_payload)

    assert transport.sent, "the push should have been sent to the checked address"
    assert all(s.connect_ip == PUBLIC_IP for s in transport.sent)


# ------------------------------------------------- 11#4: secret webhook URLs in logs


def _logged_text(mock_logger: MagicMock) -> str:
    lines = []
    for call in mock_logger.method_calls:
        args = call.args
        if not args:
            continue
        try:
            lines.append(str(args[0]) % args[1:] if len(args) > 1 else str(args[0]))
        except (TypeError, ValueError):
            lines.append(" ".join(str(a) for a in args))
    return "\n".join(lines)


def _run_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    monkeypatch.setattr(webhooks.time, "sleep", lambda _s: None)
    webhooks.notify_run_webhook_async(_webhook_payload(), SLACK_URL)
    for thread in threading.enumerate():
        if thread.name == "docking-pro-webhook":
            thread.join(timeout=10)


def test_webhook_http_error_does_not_log_secret_url(
    transport: FakeTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_logger = MagicMock()
    monkeypatch.setattr(webhooks, "logger", mock_logger)
    transport.routes[urlparse(SLACK_URL).path] = (404, {})

    _run_worker(monkeypatch)

    assert len(transport.sent) == 3
    text = _logged_text(mock_logger)
    assert "404" in text
    assert SLACK_SECRET not in text


def test_webhook_connection_error_does_not_log_secret_url(
    transport: FakeTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_logger = MagicMock()
    monkeypatch.setattr(webhooks, "logger", mock_logger)
    transport.raise_exc = requests.ConnectionError(
        f"HTTPSConnectionPool(host='hooks.slack.com', port=443): Max retries exceeded with url: "
        f"{urlparse(SLACK_URL).path}"
    )

    _run_worker(monkeypatch)

    text = _logged_text(mock_logger)
    assert "ConnectionError" in text
    assert SLACK_SECRET not in text


def test_rejected_webhook_url_is_logged_without_its_path(
    dns: FakeDNS, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_logger = MagicMock()
    monkeypatch.setattr(webhooks, "logger", mock_logger)
    monkeypatch.setenv(webhooks.WEBHOOK_URL_ENV, SLACK_URL.replace("https://", "http://"))

    assert webhooks.resolve_webhook_url(None) is None

    text = _logged_text(mock_logger)
    assert "hooks.slack.com" in text
    assert SLACK_SECRET not in text

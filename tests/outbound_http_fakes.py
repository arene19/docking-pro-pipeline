"""Fake DNS and HTTP transport for the PR 8 outbound-request tests.

``FakeDNS`` replaces ``socket.getaddrinfo``; ``FakeTransport.send`` replaces
``requests.adapters.HTTPAdapter.send``. Together they let ``requests`` run its
real request (and, where a call site still uses it, redirect) logic with no
DNS lookup or connection leaving the process.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from requests.structures import CaseInsensitiveDict

PUBLIC_IP = "93.184.216.34"
OTHER_PUBLIC_IP = "93.184.216.35"


class FakeDNS:
    def __init__(self) -> None:
        self.answers: dict[str, list[str]] = {
            "hooks.example.com": [PUBLIC_IP],
            "hooks.slack.com": [PUBLIC_IP],
            "eln.example.com": [PUBLIC_IP],
            "collector.example.net": [OTHER_PUBLIC_IP],
            "internal-svc.example.com": ["10.1.2.3"],
            "mapped-loopback.example.com": ["::ffff:127.0.0.1"],
            "localhost": ["127.0.0.1"],
        }

    def __call__(self, host: Any, port: Any, *args: Any, **kwargs: Any) -> list[Any]:
        name = str(host).lower().rstrip(".")
        try:
            ipaddress.ip_address(name)
            ips = [name]
        except ValueError:
            ips = self.answers.get(name)
        if not ips:
            raise socket.gaierror(socket.EAI_NONAME, f"fake DNS: no answer for {name}")
        out = []
        for ip in ips:
            family = socket.AF_INET6 if ":" in ip else socket.AF_INET
            sockaddr = (ip, 0, 0, 0) if family == socket.AF_INET6 else (ip, 0)
            out.append((family, socket.SOCK_STREAM, 6, "", sockaddr))
        return out


@dataclass
class Sent:
    method: str
    url: str
    connect_host: str
    # The address the connection would really use: the URL host if it is a
    # literal IP (a pinned request), else what DNS answers *at connect time*,
    # the way urllib3 resolves the name again when it opens the socket.
    connect_ip: str
    path: str
    headers: dict[str, str]
    body: bytes | None


@dataclass
class FakeTransport:
    # path -> (status, response headers)
    routes: dict[str, tuple[int, dict[str, str]]] = field(default_factory=dict)
    sent: list[Sent] = field(default_factory=list)
    raise_exc: Exception | None = None
    dns: FakeDNS | None = None
    # host -> address DNS answers at connect time only (a rebinding attacker's
    # second answer). Check-time lookups still get ``dns.answers``.
    connect_time_answers: dict[str, str] = field(default_factory=dict)

    def _connect_ip(self, host: str) -> str:
        bare = host.strip("[]")
        try:
            ipaddress.ip_address(bare)
            return bare
        except ValueError:
            pass
        if bare in self.connect_time_answers:
            return self.connect_time_answers[bare]
        answers = (self.dns.answers if self.dns is not None else {}).get(bare) or [""]
        return answers[0]

    def send(self, adapter: HTTPAdapter, request: requests.PreparedRequest, **kwargs: Any) -> requests.Response:
        parsed = urlparse(request.url)
        body = request.body
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.sent.append(
            Sent(
                method=request.method or "",
                url=request.url or "",
                connect_host=(parsed.hostname or "").lower(),
                connect_ip=self._connect_ip((parsed.hostname or "").lower()),
                path=parsed.path,
                headers=dict(request.headers),
                body=body,
            )
        )
        if self.raise_exc is not None:
            raise self.raise_exc
        status, headers = self.routes.get(parsed.path, (404, {}))
        response = requests.Response()
        response.status_code = status
        response.headers = CaseInsensitiveDict(headers)
        response._content = b'{"id": "ext-1"}' if status < 300 else b""
        response._content_consumed = True
        response.encoding = "utf-8"
        response.url = request.url or ""
        response.request = request
        response.reason = "fake"
        response.raw = None
        return response

    def paths(self) -> list[str]:
        return [s.path for s in self.sent]

    def to_path(self, path: str) -> Sent:
        matches = [s for s in self.sent if s.path == path]
        assert matches, f"no request was sent to {path}; sent: {self.paths()}"
        return matches[-1]



"""Shared outbound HTTPS URL safety checks (SSRF defense for webhooks + ELN)."""

from __future__ import annotations

import ipaddress
import os
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

_BLOCKED_NETWORKS: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),  # CGNAT / shared address space
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("255.255.255.255/32"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),  # IPv6 unique local addresses
    ipaddress.ip_network("fe80::/10"),
)
_METADATA_HOSTS = frozenset({"metadata", "metadata.google.internal"})
# NAT64 prefixes (RFC 6052 well-known, RFC 8215 local-use): the last 32 bits
# are the IPv4 address the translator connects to.
_NAT64_NETWORKS: tuple[ipaddress.IPv6Network, ...] = (
    ipaddress.IPv6Network("64:ff9b::/96"),
    ipaddress.IPv6Network("64:ff9b:1::/48"),
)
_DEFAULT_PORTS = {"http": 80, "https": 443}


class UnsafeURLError(ValueError):
    """An outbound URL failed the SSRF checks.

    The message names only the scheme and host (see :func:`redact_url`), never
    the path or query, which can carry a secret (Slack/Teams webhook tokens).
    """


def is_customer_deploy() -> bool:
    return os.environ.get("DOCKING_PRO_DEPLOY", "").strip().lower() == "customer"


def _embedded_ipv4(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address an IPv6 address actually reaches, if it wraps one (11#3).

    Covers IPv4-mapped (``::ffff:a.b.c.d``), 6to4 (``2002::/16``) and NAT64
    (``64:ff9b::/96``, ``64:ff9b:1::/48``).
    """
    if ip.version != 6:
        return None
    assert isinstance(ip, ipaddress.IPv6Address)
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip.sixtofour is not None:
        return ip.sixtofour
    if any(ip in network for network in _NAT64_NETWORKS):
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return None


def _single_ip_is_blocked(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if any(ip in network for network in _BLOCKED_NETWORKS):
        return True
    return (
        not ip.is_global
        or ip.is_multicast
        or ip.is_unspecified
        or ip.is_reserved
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_private
    )


def ip_is_blocked(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True unless ``ip`` is a globally routable unicast address.

    An IPv6 address that wraps an IPv4 one is judged by the IPv4 address it
    reaches, so ``::ffff:10.0.0.5`` and ``64:ff9b::a9fe:a9fe`` are blocked and
    ``64:ff9b::808:808`` (NAT64 of 8.8.8.8, needed on IPv6-only networks) is
    not (11#3). The wrapper itself is not judged: Python marks all of
    ``::/8``, which holds the mapped and NAT64 ranges, as reserved.
    """
    if ip.version == 6 and int(ip) >> 32 == 0:
        return True  # ::, ::1 and the deprecated IPv4-compatible ::a.b.c.d
    embedded = _embedded_ipv4(ip)
    if embedded is not None:
        return _single_ip_is_blocked(embedded)
    return _single_ip_is_blocked(ip)


def resolve_host_ips(hostname: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        return [ipaddress.ip_address(hostname)]
    except ValueError:
        pass
    resolved: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    try:
        for _, _, _, _, sockaddr in socket.getaddrinfo(hostname, None):
            try:
                resolved.append(ipaddress.ip_address(sockaddr[0]))
            except ValueError:
                continue
    except OSError:
        return []
    return resolved


def validate_public_https_url(
    url: str,
    *,
    allow_localhost_http: bool = False,
    allow_unresolved_https: bool = False,
) -> str | None:
    """Return a safe public HTTPS URL, or None if invalid / SSRF-risky.

    ``allow_unresolved_https`` is for *validation-time* only when DNS may be
    temporarily unavailable; senders must still refuse empty resolution at POST.
    """
    candidate = str(url or "").strip()
    if not candidate:
        return None

    parsed = urlparse(candidate)
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return None
    if parsed.username or parsed.password:
        return None

    scheme = parsed.scheme.lower()
    local_http_ok = (
        allow_localhost_http
        and scheme == "http"
        and host == "localhost"
        and not is_customer_deploy()
    )
    if scheme != "https" and not local_http_ok:
        return None

    if host in _METADATA_HOSTS or host.endswith(".internal"):
        return None

    if local_http_ok:
        return candidate

    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None
    else:
        if ip_is_blocked(literal_ip):
            return None
        return candidate

    host_ips = resolve_host_ips(host)
    if host_ips:
        if any(ip_is_blocked(ip) for ip in host_ips):
            return None
        return candidate

    if allow_unresolved_https and scheme == "https" and "." in host:
        return candidate
    return None


def normalize_and_validate_eln_base_url(raw: str) -> str:
    """Normalize trailing slash and refuse SSRF-risky ELN base URLs.

    Raises ``ValueError`` when the URL is empty, non-HTTPS (except local
    non-customer http://localhost), or resolves to a blocked network.
    """
    candidate = str(raw or "").strip()
    if not candidate:
        raise ValueError("ELN base URL is empty")
    normalized = candidate.rstrip("/") + "/"
    # Validate without the trailing-path ambiguity: check origin + path as given.
    safe = validate_public_https_url(
        normalized.rstrip("/"),
        allow_localhost_http=True,
        allow_unresolved_https=True,
    )
    if safe is None:
        # Retry with trailing slash stripped already; also try original
        safe = validate_public_https_url(
            candidate.rstrip("/"),
            allow_localhost_http=True,
            allow_unresolved_https=True,
        )
    if safe is None:
        raise ValueError(
            "ELN base URL rejected: must be HTTPS to a public host "
            "(private/metadata addresses are blocked)"
        )
    return safe.rstrip("/") + "/"


def redact_url(url: str) -> str:
    """``scheme://host[:port]/…``: safe to log, never the path, query or userinfo (11#4)."""
    try:
        parsed = urlparse(str(url or "").strip())
        host = parsed.hostname or ""
        port = parsed.port
    except ValueError:
        return "<unparseable URL>"
    if not host:
        return "<invalid URL>"
    if ":" in host:
        host = f"[{host}]"
    scheme = parsed.scheme.lower() or "?"
    netloc = f"{host}:{port}" if port else host
    suffix = "/…" if (parsed.path not in ("", "/") or parsed.query or parsed.fragment) else ""
    return f"{scheme}://{netloc}{suffix}"


def url_origin(url: str) -> tuple[str, str, int]:
    """(scheme, host, port) with the default port filled in, for same-origin checks."""
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port or _DEFAULT_PORTS.get(scheme, 0)
    return scheme, host, port


@dataclass(frozen=True)
class OutboundTarget:
    """A URL that passed the send-time check, with the address to connect to."""

    url: str
    scheme: str
    host: str
    port: int
    # The resolved address the connection must use (anti DNS-rebinding), or
    # None when no pinning is needed: a literal IP, or the dev-only
    # ``http://localhost`` exception.
    pinned_ip: str | None


def check_outbound_url(url: str, *, allow_localhost_http: bool = False) -> OutboundTarget:
    """Send-time SSRF check for one request hop. Raises :class:`UnsafeURLError`.

    Stricter than :func:`validate_public_https_url`: the host must resolve now
    (no ``allow_unresolved_https``) and *every* address it resolves to must be
    public. The first address is returned so the caller can connect to exactly
    the address that was checked, closing the DNS-rebinding window (11#2).
    """
    candidate = str(url or "").strip()
    shown = redact_url(candidate)
    try:
        parsed = urlparse(candidate)
        host = (parsed.hostname or "").strip().lower().rstrip(".")
        port = parsed.port
    except ValueError as exc:
        raise UnsafeURLError(f"Outbound URL is malformed: {shown}") from exc
    if not host:
        raise UnsafeURLError(f"Outbound URL has no host: {shown}")
    if parsed.username or parsed.password:
        raise UnsafeURLError(f"Outbound URL carries credentials: {shown}")

    scheme = parsed.scheme.lower()
    local_http_ok = (
        allow_localhost_http
        and scheme == "http"
        and host == "localhost"
        and not is_customer_deploy()
    )
    if scheme != "https" and not local_http_ok:
        raise UnsafeURLError(f"Outbound URL must be HTTPS: {shown}")
    if host in _METADATA_HOSTS or host.endswith(".internal"):
        raise UnsafeURLError(f"Outbound URL targets a metadata/internal host: {shown}")

    effective_port = port or _DEFAULT_PORTS[scheme]
    if local_http_ok:
        return OutboundTarget(candidate, scheme, host, effective_port, None)

    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None
    if literal_ip is not None:
        if ip_is_blocked(literal_ip):
            raise UnsafeURLError(f"Outbound URL targets a blocked address: {shown}")
        return OutboundTarget(candidate, scheme, host, effective_port, None)

    host_ips = resolve_host_ips(host)
    if not host_ips:
        raise UnsafeURLError(
            f"Outbound host {host} did not resolve — refusing send "
            "(fail-closed against DNS rebinding)"
        )
    if any(ip_is_blocked(ip) for ip in host_ips):
        raise UnsafeURLError(f"Outbound host {host} resolves to a blocked address")
    return OutboundTarget(candidate, scheme, host, effective_port, str(host_ips[0]))

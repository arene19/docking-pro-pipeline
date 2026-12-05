"""Shared outbound HTTPS URL safety checks (SSRF defense for webhooks + ELN)."""

from __future__ import annotations

import ipaddress
import os
import socket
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


def is_customer_deploy() -> bool:
    return os.environ.get("DOCKING_PRO_DEPLOY", "").strip().lower() == "customer"


def ip_is_blocked(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return any(ip in network for network in _BLOCKED_NETWORKS)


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

"""One outbound HTTP path for customer-configured URLs (webhooks, ELN pushes).

The rule (review 11, findings 1-3): check the target on **every** hop, and
never send credentials to a host the caller did not configure.

``safe_request`` turns off ``requests``' automatic redirects and follows them
here, up to ``max_redirects``. On each hop it:

* runs :func:`url_safety.check_outbound_url` (HTTPS only, every resolved
  address public, metadata hosts refused, plus any caller ``host_check``);
* connects to the exact address that check resolved (the URL host becomes the
  literal IP; ``Host``, SNI and certificate checks keep the real hostname), so
  a second DNS answer cannot swap in an internal address (DNS rebinding);
* once the scheme, host or port differs from the original URL, drops
  ``Authorization``, ``Proxy-Authorization``, ``Cookie``, the caller's
  ``credential_headers``, any header whose name looks like a token or key, and
  ``auth``, for the rest of the chain.

Errors raised here are :class:`url_safety.UnsafeURLError` (a ``ValueError``)
or ``requests`` exceptions; neither message from this module contains a URL
path or query.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable, Iterable, Mapping
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

import requests
from requests.adapters import HTTPAdapter

from docking_pro.integrations import url_safety
from docking_pro.integrations.url_safety import OutboundTarget, UnsafeURLError, redact_url

DEFAULT_MAX_REDIRECTS = 3
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
_ALWAYS_CREDENTIAL_HEADERS = frozenset({"authorization", "proxy-authorization", "cookie"})
# Vendor API-key headers come in many spellings (X-CDD-Token, X-API-Key,
# Api-Key, X-Auth-Token, X-Session-Id, ...). Strip anything that looks like one.
_CREDENTIAL_HEADER_RE = re.compile(r"token|api[-_]?key|secret|passw|auth|cookie|session", re.IGNORECASE)
_BODY_HEADERS = frozenset({"content-type", "content-length", "transfer-encoding"})


class TooManyRedirectsError(UnsafeURLError):
    """The redirect chain was longer than ``max_redirects``."""


class _PinnedHostAdapter(HTTPAdapter):
    """HTTPS adapter for a URL whose host was replaced by a resolved IP.

    SNI and certificate hostname checks stay on the configured hostname, so
    TLS still proves we reached that host.
    """

    def __init__(self, server_hostname: str, **kwargs: Any) -> None:
        self._server_hostname = server_hostname
        super().__init__(**kwargs)

    def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):  # type: ignore[no-untyped-def]
        pool_kwargs["assert_hostname"] = self._server_hostname
        pool_kwargs["server_hostname"] = self._server_hostname
        return super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)

    def proxy_manager_for(self, proxy, **proxy_kwargs):  # type: ignore[no-untyped-def]
        # Behind HTTPS_PROXY requests builds a ProxyManager instead of the pool
        # manager above; without the same pin the IP-addressed URL fails
        # certificate verification (#11).
        proxy_kwargs["assert_hostname"] = self._server_hostname
        proxy_kwargs["server_hostname"] = self._server_hostname
        return super().proxy_manager_for(proxy, **proxy_kwargs)


def is_credential_header(name: str, extra: Iterable[str] = ()) -> bool:
    lowered = name.strip().lower()
    if lowered in _ALWAYS_CREDENTIAL_HEADERS:
        return True
    if lowered in {h.strip().lower() for h in extra}:
        return True
    return bool(_CREDENTIAL_HEADER_RE.search(lowered))


def _pinned_url(target: OutboundTarget) -> str:
    """The URL to hand ``requests``: host replaced by ``target.pinned_ip``."""
    assert target.pinned_ip is not None
    parsed = urlparse(target.url)
    ip = ipaddress.ip_address(target.pinned_ip)
    netloc_host = f"[{target.pinned_ip}]" if ip.version == 6 else target.pinned_ip
    netloc = f"{netloc_host}:{parsed.port}" if parsed.port else netloc_host
    return urlunparse(parsed._replace(netloc=netloc))


def _host_header(target: OutboundTarget) -> str:
    host = f"[{target.host}]" if ":" in target.host else target.host
    default = 443 if target.scheme == "https" else 80
    return host if target.port == default else f"{host}:{target.port}"


def _send_one(
    method: str,
    target: OutboundTarget,
    *,
    headers: Mapping[str, str],
    auth: Any,
    json_body: Any,
    data: Any,
    timeout: Any,
) -> requests.Response:
    hop_headers = {k: v for k, v in headers.items() if k.lower() != "host"}
    url = target.url
    session = requests.Session()
    try:
        if target.pinned_ip is not None:
            url = _pinned_url(target)
            hop_headers["Host"] = _host_header(target)
            if target.scheme == "https":
                session.mount("https://", _PinnedHostAdapter(target.host))
        response = session.request(
            method,
            url,
            headers=hop_headers,
            auth=auth,
            json=json_body,
            data=data,
            timeout=timeout,
            allow_redirects=False,
        )
    finally:
        session.close()
    # Report the configured URL, not the pinned IP, to callers.
    try:
        response.url = target.url
    except AttributeError:
        pass
    return response


def safe_request(
    method: str,
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    auth: Any = None,
    json: Any = None,
    data: Any = None,
    timeout: Any,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    allow_localhost_http: bool = False,
    credential_headers: Iterable[str] = (),
    host_check: Callable[[str], bool] | None = None,
) -> requests.Response:
    """Send one request to a configured URL, following redirects safely.

    Returns the final non-redirect response (status is not checked; callers
    decide what counts as failure). Raises :class:`UnsafeURLError` when any
    hop fails the target check and :class:`TooManyRedirectsError` past
    ``max_redirects``.
    """
    method = method.upper()
    extra_credential_headers = tuple(credential_headers)
    current_headers: dict[str, str] = dict(headers or {})
    current_auth = auth
    current_json = json
    current_data = data
    current_url = str(url or "").strip()
    original_origin = url_safety.url_origin(current_url)
    credentials_dropped = False

    for hop in range(max_redirects + 1):
        on_original_origin = url_safety.url_origin(current_url) == original_origin
        # http://localhost (dev only) is allowed for the configured URL, never
        # as somewhere a remote server redirects us to.
        target = url_safety.check_outbound_url(
            current_url,
            allow_localhost_http=allow_localhost_http and on_original_origin,
        )
        if host_check is not None and not host_check(target.host):
            raise UnsafeURLError(f"Outbound host {target.host} is not on the allowlist")

        if not on_original_origin and not credentials_dropped:
            current_headers = {
                k: v
                for k, v in current_headers.items()
                if not is_credential_header(k, extra_credential_headers)
            }
            current_auth = None
            credentials_dropped = True

        response = _send_one(
            method,
            target,
            headers=current_headers,
            auth=current_auth,
            json_body=current_json,
            data=current_data,
            timeout=timeout,
        )
        location = response.headers.get("Location") if response.status_code in _REDIRECT_CODES else None
        if not location:
            return response
        response.close()
        if hop >= max_redirects:
            raise TooManyRedirectsError(
                f"Outbound request to {redact_url(url)} exceeded {max_redirects} redirects"
            )

        next_url = urljoin(current_url, location.strip())
        next_url = urlunparse(urlparse(next_url)._replace(fragment=""))
        # Same method rewrite as browsers and requests: 303 always becomes
        # GET, and 301/302 turn a POST into a GET. 307/308 keep the body.
        if (response.status_code == 303 and method != "HEAD") or (
            response.status_code in (301, 302) and method == "POST"
        ):
            method = "GET"
            current_json = None
            current_data = None
            current_headers = {k: v for k, v in current_headers.items() if k.lower() not in _BODY_HEADERS}
        current_url = next_url

    raise AssertionError("unreachable")  # pragma: no cover


def safe_post(url: str, **kwargs: Any) -> requests.Response:
    return safe_request("POST", url, **kwargs)


def safe_get(url: str, **kwargs: Any) -> requests.Response:
    return safe_request("GET", url, **kwargs)


__all__ = [
    "DEFAULT_MAX_REDIRECTS",
    "TooManyRedirectsError",
    "UnsafeURLError",
    "is_credential_header",
    "safe_get",
    "safe_post",
    "safe_request",
]

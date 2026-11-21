"""URL validation and server-side request forgery (SSRF) protection.

Every outbound request — including each redirect hop — must pass
:func:`validate_url`:

* scheme must be http or https, no embedded credentials;
* port must be the default for the scheme (80/443);
* host must be inside the caller's allow-list (exact domain or subdomain);
* IP-literal hosts are rejected;
* the host's resolved addresses must all be public (no loopback, private,
  link-local, multicast, reserved or unspecified ranges).

If DNS cannot be resolved locally (common behind an HTTP proxy, which resolves
names itself) the domain allow-list still applies and the request proceeds; the
proxy cannot be steered to a private address via a name we have not allowed.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Callable, Iterable
from urllib.parse import urlsplit, urlunsplit

Resolver = Callable[[str, int], list[str]]


class UrlNotAllowed(ValueError):
    """Raised when a URL fails validation. The message is safe to show users."""


def default_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    return sorted({info[4][0] for info in infos})


def normalise_domain(domain: str) -> str:
    d = domain.strip().lower().rstrip(".")
    if d.startswith("http://") or d.startswith("https://"):
        d = urlsplit(d).hostname or ""
    return d


def host_in_domains(host: str, allowed_domains: Iterable[str]) -> bool:
    host = host.lower().rstrip(".")
    for dom in allowed_domains:
        dom = normalise_domain(dom)
        if not dom:
            continue
        if host == dom or host.endswith("." + dom):
            return True
    return False


def _is_public_ip(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def validate_url(
    url: str,
    allowed_domains: Iterable[str],
    *,
    allow_private: bool = False,
    resolver: Resolver | None = default_resolver,
) -> str:
    """Validate ``url`` and return it in normalised form (lower-case host, no fragment)."""
    if not isinstance(url, str) or not url.strip():
        raise UrlNotAllowed("URL is empty")
    if len(url) > 2000:
        raise UrlNotAllowed("URL is too long")
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise UrlNotAllowed(f"Only http/https URLs are allowed (got '{parts.scheme or 'none'}')")
    if parts.username or parts.password:
        raise UrlNotAllowed("URLs containing credentials are not allowed")
    host = (parts.hostname or "").lower()
    if not host:
        raise UrlNotAllowed("URL has no host")
    try:
        port = parts.port
    except ValueError as exc:
        raise UrlNotAllowed("URL has an invalid port") from exc
    default_port = 443 if scheme == "https" else 80

    is_ip_literal = True
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        is_ip_literal = False

    if not allow_private:
        if port not in (None, default_port):
            raise UrlNotAllowed(f"Non-standard port {port} is not allowed")
        if is_ip_literal:
            raise UrlNotAllowed("IP-address URLs are not allowed; use the site's domain name")

    allowed = list(allowed_domains)
    if not allowed:
        raise UrlNotAllowed("No allowed domains are configured for this manufacturer/dealership")
    if not host_in_domains(host, allowed) and not (allow_private and is_ip_literal):
        raise UrlNotAllowed(f"Host '{host}' is outside the allowed domains: {', '.join(allowed)}")

    if not allow_private and resolver is not None:
        try:
            addrs = resolver(host, port or default_port)
        except (socket.gaierror, OSError):
            addrs = []  # Unresolvable locally: proxy resolves; allow-list still enforced.
        for addr in addrs:
            if not _is_public_ip(addr):
                raise UrlNotAllowed(f"Host '{host}' resolves to a non-public address")

    netloc = host if port in (None, default_port) else f"{host}:{port}"
    path = parts.path or "/"
    return urlunsplit((scheme, netloc, path, parts.query, ""))

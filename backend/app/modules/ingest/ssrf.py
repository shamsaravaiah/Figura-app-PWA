"""SSRF helpers — block private / link-local / metadata IPs."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from app.core.errors import AppError

BLOCKED_NETWORKS = [
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
    # Cloud metadata
    ipaddress.ip_network("169.254.169.254/32"),
]

MAX_REDIRECTS = 5
MAX_PAGE_BYTES = 10 * 1024 * 1024


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
        return True
    for net in BLOCKED_NETWORKS:
        if ip in net:
            return True
    return False


def validate_url_scheme(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise AppError(
            code="invalid_url",
            message="Only http(s) URLs are allowed",
            status_code=400,
        )
    if not parsed.hostname:
        raise AppError(code="invalid_url", message="URL missing host", status_code=400)
    return url


def resolve_and_check_host(hostname: str) -> list[str]:
    """Resolve DNS and reject private/link-local/metadata addresses."""
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise AppError(
            code="dns_failed",
            message=f"Could not resolve host: {hostname}",
            status_code=400,
        ) from exc

    addrs: list[str] = []
    for info in infos:
        ip_str = info[4][0]
        ip = ipaddress.ip_address(ip_str)
        if _is_blocked_ip(ip):
            raise AppError(
                code="ssrf_blocked",
                message="URL resolves to a private or blocked address",
                status_code=400,
            )
        addrs.append(ip_str)
    if not addrs:
        raise AppError(code="dns_failed", message="No addresses for host", status_code=400)
    return addrs


def assert_safe_url(url: str) -> str:
    url = validate_url_scheme(url)
    host = urlparse(url).hostname
    assert host is not None
    resolve_and_check_host(host)
    return url


TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "gclid",
    "fbclid",
    "mc_cid",
    "mc_eid",
    "igshid",
    "si",
}


def normalize_url(url: str) -> str:
    """Strip tracking params; keep scheme/host/path/safe query."""
    from urllib.parse import parse_qsl, urlencode, urlunparse

    validate_url_scheme(url)
    parsed = urlparse(url.strip())
    query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k.lower() not in TRACKING_PARAMS
    ]
    # drop fragment
    cleaned = parsed._replace(query=urlencode(query), fragment="")
    # normalize trailing slash lightly
    path = cleaned.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    cleaned = cleaned._replace(path=path)
    return urlunparse(cleaned)

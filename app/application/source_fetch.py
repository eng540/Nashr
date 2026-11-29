"""Bounded HTTP fetch for source connectors, with an SSRF guard.

Only public http(s) hosts are fetched. Private, loopback, link-local and
reserved addresses are refused, redirects are re-checked, size and time are capped.
"""
import ipaddress
import socket
from urllib.parse import urlparse

import httpx

MAX_BYTES = 5 * 1024 * 1024
TIMEOUT_S = 15.0
MAX_REDIRECTS = 3


def assert_public_url(url: str) -> None:
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("a public http(s) URL is required")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ValueError("host does not resolve") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ValueError("non-public address refused")


def fetch_bytes(url: str) -> bytes:
    current = url
    with httpx.Client(timeout=TIMEOUT_S, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            assert_public_url(current)
            with client.stream("GET", current, headers={"User-Agent": "NashrSourceSync/1"}) as r:
                if r.is_redirect:
                    current = str(httpx.URL(current).join(r.headers["location"]))
                    continue
                r.raise_for_status()
                buf = bytearray()
                for chunk in r.iter_bytes():
                    buf += chunk
                    if len(buf) > MAX_BYTES:
                        raise ValueError("response exceeds size cap")
                return bytes(buf)
    raise ValueError("too many redirects")

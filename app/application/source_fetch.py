"""Bounded HTTP fetch for source connectors, with an SSRF guard.

Only public http(s) hosts are fetched. Private, loopback, link-local and
reserved addresses are refused, redirects are re-checked, size and time are capped.
"""
import ipaddress
import socket
import time
from urllib.parse import urlparse

import httpx

MAX_BYTES = 5 * 1024 * 1024
TIMEOUT_S = 5.0          # per network operation
DEADLINE_S = 20.0        # whole fetch including redirects and slow-drip bodies
MAX_REDIRECTS = 3


def resolve_public(url: str) -> str:
    """Validate the URL and return one vetted public IP to connect to (pinned, defeats DNS rebinding)."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("a public http(s) URL is required")
    if p.username is not None or p.password is not None or "@" in (p.netloc or ""):
        raise ValueError("URL must not contain credentials")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ValueError("host does not resolve") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ValueError("non-public address refused")
    return infos[0][4][0]


def assert_public_url(url: str) -> None:
    resolve_public(url)


def fetch_document(url: str, deadline_s: float = DEADLINE_S) -> tuple[bytes, str | None]:
    """Return (body, content_type). One overall deadline covers every hop and read."""
    deadline = time.monotonic() + deadline_s
    current = url
    timeout = httpx.Timeout(TIMEOUT_S, connect=TIMEOUT_S)
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            ip = resolve_public(current)  # connect to this exact IP; no second DNS lookup
            u = httpx.URL(current)
            pinned = u.copy_with(host=f"[{ip}]" if ":" in ip else ip)
            with client.stream("GET", pinned, headers={"User-Agent": "NashrSourceSync/1", "Host": u.netloc.decode()},
                               extensions={"sni_hostname": u.host}) as r:
                if r.is_redirect:
                    current = str(u.join(r.headers["location"]))
                    if time.monotonic() > deadline:
                        raise ValueError("fetch deadline exceeded")
                    continue
                r.raise_for_status()
                buf = bytearray()
                for chunk in r.iter_bytes():
                    buf += chunk
                    if len(buf) > MAX_BYTES:
                        raise ValueError("response exceeds size cap")
                    if time.monotonic() > deadline:
                        raise ValueError("fetch deadline exceeded")
                return bytes(buf), r.headers.get("content-type")
    raise ValueError("too many redirects")


def fetch_bytes(url: str) -> bytes:
    return fetch_document(url)[0]

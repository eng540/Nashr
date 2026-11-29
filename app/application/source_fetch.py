"""Bounded HTTP fetch for source connectors, with an SSRF guard.

Only public http(s) hosts are fetched. Non-global, NAT64, 6to4 and Teredo addresses
are refused, the vetted IP is pinned for the connection, redirects are re-checked,
and size, per-operation time, DNS time and total time are capped.
"""
import ipaddress
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from urllib.parse import urlparse

import httpx

from app.domain.source_errors import SourceError

MAX_BYTES = 5 * 1024 * 1024
TIMEOUT_S = 5.0          # per network operation
DEADLINE_S = 20.0        # whole fetch including redirects and slow-drip bodies
DNS_TIMEOUT_S = 3.0
MAX_REDIRECTS = 3

# A stuck getaddrinfo cannot be cancelled. A small fixed pool bounds the worst case
# to DNS_POOL_SIZE blocked threads for the resolver's own timeout, never one per request.
DNS_POOL_SIZE = 4
_dns_pool = ThreadPoolExecutor(max_workers=DNS_POOL_SIZE, thread_name_prefix="source-dns")
# Admission control: at most DNS_POOL_SIZE lookups exist at once (running or stuck). A permit is
# released only when the lookup actually completes, so hung lookups cannot pile up queued
# futures; when saturated, new lookups fail immediately instead of queueing.
_dns_slots = threading.BoundedSemaphore(DNS_POOL_SIZE)

_BLOCKED_NETS = [ipaddress.ip_network(n) for n in (
    "64:ff9b::/96",      # NAT64: embeds an arbitrary IPv4
    "64:ff9b:1::/48",    # local-use NAT64
    "2002::/16",         # 6to4: embeds an arbitrary IPv4
    "2001::/32",         # Teredo
    "100.64.0.0/10",     # CGNAT
)]


def _ip_allowed(ip) -> bool:
    if getattr(ip, "ipv4_mapped", None) is not None:
        return _ip_allowed(ip.ipv4_mapped)
    return ip.is_global and not any(ip in n for n in _BLOCKED_NETS if n.version == ip.version)


def _getaddrinfo(host: str, port: int):
    return socket.getaddrinfo(host, port)


def resolve_public(url: str) -> str:
    """Validate the URL and return one vetted public IP to connect to (pinned, defeats DNS rebinding).
    Blocking: call from a worker thread in async code."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise SourceError("URL_NOT_ALLOWED")
    if p.username is not None or p.password is not None or "@" in (p.netloc or ""):
        raise SourceError("URL_NOT_ALLOWED")
    if not _dns_slots.acquire(blocking=False):
        raise SourceError("DNS_FAILED")  # saturated: fail fast, never queue
    try:
        fut = _dns_pool.submit(_getaddrinfo, p.hostname, p.port or (443 if p.scheme == "https" else 80))
    except BaseException:
        _dns_slots.release()
        raise
    fut.add_done_callback(lambda _f: _dns_slots.release())  # released on real completion
    try:
        infos = fut.result(timeout=DNS_TIMEOUT_S)
    except FutureTimeout:
        fut.cancel()
        raise SourceError("DNS_FAILED") from None
    except (socket.gaierror, UnicodeError, OSError):
        raise SourceError("DNS_FAILED") from None
    for info in infos:
        if not _ip_allowed(ipaddress.ip_address(info[4][0].split("%")[0])):
            raise SourceError("URL_NOT_ALLOWED")
    return infos[0][4][0]


def assert_public_url(url: str) -> None:
    resolve_public(url)


def fetch_document(url: str, deadline_s: float = DEADLINE_S) -> tuple[bytes, str | None]:
    """Return (body, content_type). One overall deadline covers every hop and read."""
    deadline = time.monotonic() + deadline_s
    current = url
    timeout = httpx.Timeout(TIMEOUT_S, connect=TIMEOUT_S)
    try:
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
                            raise SourceError("FETCH_TIMEOUT")
                        continue
                    r.raise_for_status()
                    buf = bytearray()
                    for chunk in r.iter_bytes():
                        buf += chunk
                        if len(buf) > MAX_BYTES:
                            raise SourceError("TOO_LARGE")
                        if time.monotonic() > deadline:
                            raise SourceError("FETCH_TIMEOUT")
                    return bytes(buf), r.headers.get("content-type")
    except httpx.TimeoutException:
        raise SourceError("FETCH_TIMEOUT") from None
    except httpx.HTTPStatusError:
        raise SourceError("FETCH_HTTP_ERROR") from None
    except (httpx.RequestError, httpx.InvalidURL, KeyError):
        raise SourceError("FETCH_FAILED") from None
    raise SourceError("TOO_MANY_REDIRECTS")


def fetch_bytes(url: str) -> bytes:
    return fetch_document(url)[0]

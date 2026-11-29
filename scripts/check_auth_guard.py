"""Fail-closed exposure guard. Usage: python scripts/check_auth_guard.py BASE_URL [--timeout S]

Sends anonymous requests (no cookie, Accept: application/json, no redirects followed) to protected endpoints.
PASS only if EVERY protected path answers exactly 401 and /health answers 200. Anything else is a FAILURE (exit 1):
200 or 3xx (exposure or gate off), 403/404/5xx, a timeout, a connection error. "Cannot tell" is never a pass.
Read-only: GET requests only. No credentials are used or needed. Run after each deploy and on a schedule; an alert
is simply this script exiting non-zero (see docs/RELEASE_CANDIDATE_M1_M3.md)."""
import sys
import urllib.error
import urllib.request

PROTECTED = ["/console", "/bank", "/api/source-registrations", "/api/source-units", "/api/source-items?registration_id=00000000-0000-0000-0000-000000000000",
             "/api/connections", "/agent"]
OPEN_OK = {"/health": 200}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _status(url: str, timeout: float) -> int | str:
    req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception as e:   # timeout, DNS, TLS, refused: unknown is a failure
        return f"error:{type(e).__name__}"


def check(base: str, timeout: float = 10.0) -> list[str]:
    base = base.rstrip("/")
    bad = []
    for path, want in OPEN_OK.items():
        got = _status(base + path, timeout)
        if got != want:
            bad.append(f"{path}: expected {want}, got {got}")
    for path in PROTECTED:
        got = _status(base + path, timeout)
        if got != 401:
            bad.append(f"{path.split('?')[0]}: expected 401, got {got}")
    return bad


def main(argv: list[str]) -> int:
    if len(argv) < 2 or not argv[1].startswith(("http://", "https://")):
        print("usage: check_auth_guard.py BASE_URL [--timeout S]", file=sys.stderr)
        return 2
    t = float(argv[argv.index("--timeout") + 1]) if "--timeout" in argv else 10.0
    bad = check(argv[1], t)
    for line in bad:
        print("GUARD FAIL " + line)
    print("GUARD PASS" if not bad else f"GUARD FAILED ({len(bad)})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

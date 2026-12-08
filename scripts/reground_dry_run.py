"""Read-only dry run of content re-grounding. Usage:
python scripts/reground_dry_run.py BASE_URL --session-cookie-file PATH [--sources-file PATH] [--max-items N] [--samples N]

GETs /api/artifacts/library pages (DRAFT by default), runs the offline checker
(app/domain/content_regrounding.py) and prints a JSON report: how many items
carry claim candidates, what the verdicts would be, and a few samples. It never
writes, never prints the session cookie and exits 1 on any non-200 response.
With no --sources-file, sources is empty and every candidate is "unchecked",
which is exactly what a first run should report before the owner names sources.
"""
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.application.content_regrounding import ArtifactView, plan_regrounding

PAGE_SIZE = 100


def to_view(item: dict) -> ArtifactView:
    """Map one /api/artifacts/library item to the runner's view. Key names mirror _payload."""
    return ArtifactView(
        id=item.get("id"),
        content=item.get("content"),
        editorial_status=item.get("review_status"),
        metadata=item.get("metadata") or {},
        updated_at=str(item.get("updated_at") or ""),
    )


def summarize(actions, samples: int) -> dict:
    """Aggregate a plan into the report. Counts per action and per would-be verdict."""
    by_action: dict[str, int] = {}
    by_verdict: dict[str, int] = {}
    sample_claims: list[dict] = []
    for a in actions:
        by_action[a.action] = by_action.get(a.action, 0) + 1
        if a.payload:
            v = a.payload["verdict"]
            by_verdict[v] = by_verdict.get(v, 0) + 1
            for c in a.payload.get("claims", []):
                if len(sample_claims) < samples:
                    sample_claims.append({"artifact_id": a.artifact_id, **c})
    return {
        "items": len(actions),
        "by_action": by_action,
        "by_verdict": by_verdict,
        "samples": sample_claims,
    }


def load_items_file(path: str) -> list[dict]:
    """Offline mode: items from a local snapshot (bare list or {"items": [...]})."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("items") or data.get("artifacts") or []
    if not isinstance(data, list):
        raise SystemExit(f"FAIL {path}: expected a list or an object with items/artifacts")
    return [i for i in data if isinstance(i, dict)]


def _get_json(url: str, cookie: str, timeout: float) -> dict:
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json", "Cookie": cookie})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status != 200:
                raise SystemExit(f"FAIL {url}: expected 200, got {r.status}")
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise SystemExit(f"FAIL {url}: HTTP {e.code}") from e
    except Exception as e:
        raise SystemExit(f"FAIL {url}: {type(e).__name__}") from e


def main(argv: list[str]) -> int:
    if len(argv) < 2 or not argv[1].startswith(("http://", "https://")) and "--items-file" not in argv:
        print("usage: reground_dry_run.py BASE_URL --session-cookie-file PATH [--sources-file PATH] "
              "[--max-items N] [--samples N] [--review-status S]\n"
              "   or: reground_dry_run.py offline --items-file PATH [--sources-file PATH] [--max-items N] [--samples N]",
              file=sys.stderr)
        return 2
    base = argv[1].rstrip("/")
    known = {"--session-cookie-file", "--items-file", "--sources-file", "--max-items", "--samples", "--review-status"}
    args = argv[2:]
    if len(args) % 2:
        print("FAIL: every option needs a value, in --flag VALUE pairs", file=sys.stderr)
        return 2
    opts = dict(zip(args[::2], args[1::2]))
    unknown = [k for k in opts if k not in known]
    if unknown:
        print(f"FAIL: unknown option(s): {', '.join(unknown)}", file=sys.stderr)
        return 2
    if any(k.startswith("--") and not v for k, v in opts.items()):
        print("FAIL: empty option value", file=sys.stderr)
        return 2
    offline = "--items-file" in opts
    if not offline and "--session-cookie-file" not in opts:
        print("live mode needs --session-cookie-file PATH (or use: offline --items-file PATH)", file=sys.stderr)
        return 2
    cookie = Path(opts["--session-cookie-file"]).read_text(encoding="utf-8").strip() if not offline else ""  # never printed
    sources = json.loads(Path(opts["--sources-file"]).read_text(encoding="utf-8")) if "--sources-file" in opts else {}
    try:
        max_items = int(opts.get("--max-items", "1000"))
        samples = int(opts.get("--samples", "5"))
    except ValueError:
        print("FAIL: --max-items and --samples must be integers", file=sys.stderr)
        return 2
    review_status = opts.get("--review-status", "DRAFT")

    if offline:
        views = [to_view(i) for i in load_items_file(opts["--items-file"])][:max_items]
    else:
        views = []
        offset = 0
        while len(views) < max_items:
            page = _get_json(f"{base}/api/artifacts/library?review_status={review_status}"
                             f"&limit={PAGE_SIZE}&offset={offset}&include_items=true", cookie, 30.0)
            items = page.get("items") or []
            views.extend(to_view(i) for i in items)
            total = int(page.get("total") or 0)
            offset += len(items)
            if not items or offset >= total:
                break
        views = views[:max_items]
    checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    actions = plan_regrounding(views, sources, checked_at=checked_at)
    report = {"checked_at": checked_at, "mode": "offline" if offline else "live",
              "review_status": None if offline else review_status,
              "sources": sorted(sources), **summarize(actions, samples)}
    json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

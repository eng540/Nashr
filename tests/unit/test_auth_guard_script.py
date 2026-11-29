"""scripts/check_auth_guard.py against a REAL local server: the real app with the gate on passes; a gate-off app,
a wrong status and an unreachable host fail (fail closed)."""
import importlib
import socket
import sys
import threading
import time

import pytest
import uvicorn

sys.path.insert(0, "scripts")
import check_auth_guard as g  # noqa: E402

import app.api.auth as auth_module  # noqa: E402
import app.main as main_module  # noqa: E402


def _serve(monkeypatch, password):
    for k in ("NASHR_AUTH_PASSWORD", "NASHR_AUTH_USERNAME", "NASHR_SESSION_SECRET", "NASHR_SOURCE_INGEST_ALLOW_OPEN"):
        monkeypatch.delenv(k, raising=False)
    if password:
        monkeypatch.setenv("NASHR_AUTH_PASSWORD", password)
    importlib.reload(auth_module)
    importlib.reload(main_module)
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    srv = uvicorn.Server(uvicorn.Config(main_module.app, host="127.0.0.1", port=port, log_level="error", lifespan="off"))
    th = threading.Thread(target=srv.run, daemon=True); th.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    return srv, th, f"http://127.0.0.1:{port}"


def test_gate_on_passes_gate_off_and_unreachable_fail(monkeypatch):
    srv, th, base = _serve(monkeypatch, "pw-for-test")
    try:
        assert g.check(base, 5) == []
        assert g.main(["x", base]) == 0
    finally:
        srv.should_exit = True; th.join(5)
    srv, th, base = _serve(monkeypatch, None)       # gate OFF: the exposure case
    try:
        bad = g.check(base, 5)
        assert bad and any("/console" in b or "/bank" in b for b in bad)
        assert g.main(["x", base]) == 1
    finally:
        srv.should_exit = True; th.join(5)
    assert g.check("http://127.0.0.1:1", 1)         # unreachable: failure, never a pass
    assert g.main(["x", "ftp://nope"]) == 2


def test_wrong_status_and_redirect_are_failures(monkeypatch):
    seen = {"/health": 200, "/console": 303, "/bank": 200, "/api/source-registrations": 401, "/api/source-units": 403,
            "/api/source-items": 401, "/api/connections": 401, "/agent": 401}
    monkeypatch.setattr(g, "_status", lambda url, t: seen.get(url.split("http://h")[1].split("?")[0], "error:X"))
    bad = g.check("http://h", 1)
    assert {b.split(":")[0] for b in bad} == {"/console", "/bank", "/api/source-units"}


def test_protected_path_that_cannot_be_reached_is_a_failure(monkeypatch):
    ok = {"/health": 200, "/console": 401, "/bank": 401, "/api/source-registrations": 401, "/api/source-units": 401,
          "/api/source-items": 401, "/api/connections": 401, "/agent": "error:TimeoutError"}
    monkeypatch.setattr(g, "_status", lambda url, t: ok[url.split("http://h")[1].split("?")[0]])
    assert g.check("http://h", 1) == ["/agent: expected 401, got error:TimeoutError"]

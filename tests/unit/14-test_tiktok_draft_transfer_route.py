import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from app.api import tiktok_draft_transfer as r
from app.infrastructure.database.session import get_session

FP = 'a' * 64
BODY = dict(artifact_id='11111111-1111-1111-1111-111111111111', copy_version=1, source_fingerprint=FP, confirm_transfer_as_draft=True)

def client(monkeypatch, owner=True, result=None, error=None):
    def mo(request):
        if not owner:
            raise HTTPException(401, 'no')
    calls = []
    async def fake(session, uid, v, fp):
        calls.append((str(uid), v, fp))
        if error:
            raise ValueError(error)
        return result or {'sent': True}
    monkeypatch.setattr(r, 'mutation_owner', mo)
    monkeypatch.setattr(r.service, 'transfer', fake)
    app = FastAPI()
    app.include_router(r.router)
    async def sess():
        yield None
    app.dependency_overrides[get_session] = sess
    return TestClient(app), calls

def test_requires_owner_and_explicit_confirmation(monkeypatch):
    c, calls = client(monkeypatch, owner=False)
    assert c.post('/api/connections/tiktok-inbox/transfers', json=BODY).status_code == 401 and not calls
    c, calls = client(monkeypatch)
    assert c.post('/api/connections/tiktok-inbox/transfers', json={**BODY, 'confirm_transfer_as_draft': False}).status_code == 409 and not calls
    for bad in [{**BODY, 'source_fingerprint': 'x'}, {**BODY, 'copy_version': 0}, {**BODY, 'extra': 1}, {k: v for k, v in BODY.items() if k != 'confirm_transfer_as_draft'}]:
        assert c.post('/api/connections/tiktok-inbox/transfers', json=bad).status_code == 422
    assert not calls

def test_confirmed_call_passes_exact_pins_and_surfaces_errors(monkeypatch):
    c, calls = client(monkeypatch, result={'sent': True, 'publish_id': 'p'})
    resp = c.post('/api/connections/tiktok-inbox/transfers', json=BODY)
    assert resp.status_code == 200 and resp.json()['publish_id'] == 'p' and calls == [(BODY['artifact_id'], 1, FP)]
    assert resp.headers['cache-control'] == 'no-store'
    c, _ = client(monkeypatch, error='x')
    assert c.post('/api/connections/tiktok-inbox/transfers', json=BODY).status_code == 409

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from app.api import youtube_uploads as r
from app.infrastructure.database.session import get_session

A = '11111111-1111-1111-1111-111111111111'
J = '22222222-2222-2222-2222-222222222222'
P = dict(artifact_id=A, category_id='22', made_for_kids=False, contains_synthetic_media=False, confirm_private_upload=True)

def client(monkeypatch, owner=True, err=None):
    calls = []
    def mo(request):
        if not owner:
            raise HTTPException(401, 'no')
    async def prep(session, uid, **kw):
        calls.append(('prepare', kw))
        if err: raise ValueError(err)
        return {'state': 'DRAFT'}
    async def adv(session, jid, **kw):
        calls.append(('advance', str(jid)))
        if err: raise ValueError(err)
        return {'state': 'SESSION_READY'}
    async def st(session, jid):
        calls.append(('status', str(jid)))
        if err: raise ValueError(err)
        return {'state': 'DRAFT'}
    monkeypatch.setattr(r, 'mutation_owner', mo)
    for n, f in [('prepare', prep), ('advance', adv), ('status', st)]:
        monkeypatch.setattr(r.service, n, f)
    app = FastAPI(); app.include_router(r.router)
    async def sess():
        yield None
    app.dependency_overrides[get_session] = sess
    return TestClient(app), calls

def test_owner_and_explicit_confirmation_required_everywhere(monkeypatch):
    c, calls = client(monkeypatch, owner=False)
    assert c.post('/api/connections/youtube/uploads/prepare', json=P).status_code == 401
    assert c.post(f'/api/connections/youtube/uploads/{J}/advance', json={'confirm_private_upload': True}).status_code == 401
    assert c.get(f'/api/connections/youtube/uploads/{J}').status_code == 401 and not calls
    c, calls = client(monkeypatch)
    assert c.post('/api/connections/youtube/uploads/prepare', json={**P, 'confirm_private_upload': False}).status_code == 409
    assert c.post(f'/api/connections/youtube/uploads/{J}/advance', json={'confirm_private_upload': False}).status_code == 409
    assert c.post(f'/api/connections/youtube/uploads/{J}/advance', json={}).status_code == 422
    assert not calls

def test_scheduling_and_unknown_privacy_are_rejected_and_public_needs_confirmation(monkeypatch):
    c, calls = client(monkeypatch)
    for extra in [{'publish_at': '2027-01-01T00:00:00Z'}, {'privacy_status': 'unlisted'}, {'privacy': 'friends'}]:
        assert c.post('/api/connections/youtube/uploads/prepare', json={**P, **extra}).status_code == 422
    assert c.post('/api/connections/youtube/uploads/prepare', json={**P, 'privacy': 'public'}).status_code == 409
    assert not calls
    assert c.post('/api/connections/youtube/uploads/prepare', json={**P, 'privacy': 'public', 'confirm_public_upload': True}).status_code == 200
    assert calls[0][1]['privacy'] == 'public'

def test_confirmed_steps_reach_service_and_errors_are_409(monkeypatch):
    c, calls = client(monkeypatch)
    assert c.post('/api/connections/youtube/uploads/prepare', json=P).status_code == 200
    assert c.post(f'/api/connections/youtube/uploads/{J}/advance', json={'confirm_private_upload': True}).status_code == 200
    assert [x[0] for x in calls] == ['prepare', 'advance'] and calls[0][1]['privacy'] == 'private'
    c, _ = client(monkeypatch, err='x')
    assert c.post('/api/connections/youtube/uploads/prepare', json=P).status_code == 409
    assert c.get(f'/api/connections/youtube/uploads/{J}').status_code == 404

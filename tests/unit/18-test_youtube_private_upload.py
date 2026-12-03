from types import SimpleNamespace as NS
from app.application import youtube_private_upload as s

def test_view_never_exposes_session_or_tokens_and_is_private():
    job = NS(id='j', artifact_id='a', state='SESSION_READY', received_bytes=0, total_bytes=9, video_id=None, error_code=None,
             metadata_snapshot={'privacy': 'private'}, session_ciphertext='SECRET', token='T')
    v = s.view(job)
    assert 'SECRET' not in str(v) and 'T' != v.get('token') and v['privacy'] == 'private' and v['execution_authorized'] is False
    assert set(v) == {'id', 'artifact_id', 'state', 'received_bytes', 'total_bytes', 'video_id', 'error_code', 'privacy', 'execution_authorized'}

def test_chunk_is_aligned_to_256k_and_within_core_limit():
    assert s.CHUNK % (256 * 1024) == 0 and s.CHUNK <= 8 * 1024 * 1024

def test_routes_exist_and_only_private_steps():
    from app.api import youtube_uploads as r
    paths = {(m, x.path) for x in r.router.routes for m in x.methods}
    assert paths == {('POST', '/api/connections/youtube/uploads/prepare'), ('POST', '/api/connections/youtube/uploads/{jid}/advance'), ('GET', '/api/connections/youtube/uploads/{jid}')}


import pytest

@pytest.mark.asyncio
@pytest.mark.parametrize('state,expect', [('DRAFT', 'initiate'), ('UPLOAD_UNKNOWN', 'reconcile'), ('SESSION_READY', 'send_next'), ('INCOMPLETE', 'send_next')])
async def test_advance_dispatch_by_state(monkeypatch, state, expect):
    calls = []
    job = NS(id='j', artifact_id='a', state=state, received_bytes=0, total_bytes=9, video_id=None, error_code=None, metadata_snapshot={'privacy': 'private'})
    async def locked(session, jid): return job
    async def creds(session): return 'tok', 'UC' + 'a' * 22
    async def med(session, uid): return b'x'
    def rec(name):
        async def f(session, jid, **kw):
            calls.append(name)
            return job
        return f
    monkeypatch.setattr(s.core, 'locked', locked)
    monkeypatch.setattr(s, 'credentials', creds)
    monkeypatch.setattr(s, 'media', med)
    for n in ['initiate', 'reconcile', 'send_next']:
        monkeypatch.setattr(s.core, n, rec(n))
    await s.advance(None, 'j')
    assert calls == [expect]

@pytest.mark.asyncio
@pytest.mark.parametrize('state', ['SENDING', 'INITIATING', 'CHECKING', 'COMPLETE', 'FAILED'])
async def test_advance_refuses_in_flight_or_finished_states(monkeypatch, state):
    job = NS(id='j', artifact_id='a', state=state, metadata_snapshot={'privacy': 'private'})
    async def locked(session, jid): return job
    async def creds(session): return 'tok', 'UC' + 'a' * 22
    async def med(session, uid): return b'x'
    monkeypatch.setattr(s.core, 'locked', locked)
    monkeypatch.setattr(s, 'credentials', creds)
    monkeypatch.setattr(s, 'media', med)
    with pytest.raises(ValueError):
        await s.advance(None, 'j')

import httpx
import pytest
from app.application import tiktok_draft_transfer as t

class Sess:
    async def rollback(self): pass

def setup(monkeypatch, handler, size=3 * 1024 ** 2):
    async def cred(s): return 'tok'
    async def snap(s, u, v, f): return ('s3://b/k', 'video/mp4', {'description': 'x'})
    class Store:
        async def get_bytes(self, uri, max_bytes=None): return b'v' * size
    monkeypatch.setattr(t, 'credentials', cred)
    monkeypatch.setattr(t.handoff, 'snapshot', snap)
    monkeypatch.setattr(t.S3ArtifactStorage, 'from_environment', staticmethod(lambda: Store()))
    real = httpx.AsyncClient
    monkeypatch.setattr(t.httpx, 'AsyncClient', lambda **kw: real(transport=httpx.MockTransport(handler), **kw))

@pytest.mark.asyncio
async def test_transfer_draft_only_and_no_post(monkeypatch):
    seen = []
    def h(r):
        seen.append((r.method, r.url.path))
        if r.url.path.endswith('/init/'):
            return httpx.Response(200, json={'data': {'publish_id': 'p9', 'upload_url': 'https://upload.us.tiktokapis.com/video/?x=1'}, 'error': {'code': 'ok'}})
        return httpx.Response(201)
    setup(monkeypatch, h)
    out = await t.transfer(Sess(), 'u', 1, 'f' * 64)
    assert out['sent'] and out['publish_id'] == 'p9' and out['posted'] is False and out['execution_authorized'] is False
    assert seen == [('POST', '/v2/post/publish/inbox/video/init/'), ('PUT', '/video/')]

@pytest.mark.asyncio
async def test_transfer_failure_reports_unknown_and_does_not_retry(monkeypatch):
    seen = []
    def h(r):
        seen.append(r.url.path)
        return httpx.Response(500, json={})
    setup(monkeypatch, h)
    out = await t.transfer(Sess(), 'u', 1, 'f' * 64)
    assert out['sent'] is False and out['outcome_unknown'] is True and len(seen) == 1 and 'publish_id' not in out


@pytest.mark.asyncio
async def test_chunk_failure_after_init_returns_publish_id(monkeypatch):
    def h(r):
        if r.url.path.endswith('/init/'):
            return httpx.Response(200, json={'data': {'publish_id': 'p7', 'upload_url': 'https://upload.us.tiktokapis.com/video/?x=1'}, 'error': {'code': 'ok'}})
        return httpx.Response(500)
    setup(monkeypatch, h)
    out = await t.transfer(Sess(), 'u', 1, 'f' * 64)
    assert out['sent'] is False and out['publish_id'] == 'p7' and out['outcome_unknown'] is True

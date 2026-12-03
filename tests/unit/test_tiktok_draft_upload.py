import httpx
import pytest
from app.adapters.publishing import tiktok_draft_upload as t
MB = 1024 ** 2

def test_chunk_plan_matches_documented_example_and_limits():
    cs, r = t.plan_chunks(50_000_123, 10_000_000)
    assert cs == 10_000_000 and len(r) == 5 and r[-1] == (40_000_000, 50_000_122) and r[0] == (0, 9_999_999)
    assert t.plan_chunks(3 * MB) == (3 * MB, [(0, 3 * MB - 1)])
    assert len(t.plan_chunks(30 * MB)[1]) == 1
    for bad in [0, -1, True, 10 * MB * 0 + 2 * 1024 ** 4]:
        with pytest.raises(t.TikTokDraftError):
            t.plan_chunks(bad)
    with pytest.raises(t.TikTokDraftError):
        t.plan_chunks(100 * MB, 1 * MB)

@pytest.mark.asyncio
async def test_init_and_upload_shapes_and_failures():
    seen = []
    def h(r):
        seen.append(r)
        if r.url.path.endswith('/init/'):
            return httpx.Response(200, json={'data': {'publish_id': 'p1', 'upload_url': 'https://upload.us.tiktokapis.com/video/?upload_id=1'}, 'error': {'code': 'ok'}})
        return httpx.Response(201)
    async with httpx.AsyncClient(transport=httpx.MockTransport(h)) as c:
        i = await t.init_draft(c, 'tok', 3 * MB)
        assert i['publish_id'] == 'p1' and i['ranges'] == [(0, 3 * MB - 1)]
        assert await t.put_chunk(c, i['upload_url'], 'video/mp4', b'x' * 10, 0, 10) is True
    assert b'"FILE_UPLOAD"' in seen[0].content and seen[0].headers['authorization'] == 'Bearer tok'
    assert seen[1].headers['content-range'] == 'bytes 0-9/10'
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={'data': {'publish_id': 'p', 'upload_url': 'https://evil.example/x'}, 'error': {'code': 'ok'}}))) as c:
        with pytest.raises(t.TikTokDraftError):
            await t.init_draft(c, 'tok', MB)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500, json={}))) as c:
        with pytest.raises(t.TikTokDraftError) as e:
            await t.init_draft(c, 'tok', MB)
        assert e.value.outcome_unknown
    with pytest.raises(t.TikTokDraftError):
        await t.put_chunk(None, 'https://evil.example/x', 'video/mp4', b'x', 0, 1)


def test_large_file_always_multi_chunk_and_unparseable_200_is_unknown():
    cs, r = t.plan_chunks(70 * MB)
    assert len(r) >= 2 and r[0][0] == 0 and r[-1][1] == 70 * MB - 1 and all(a[1] + 1 == b[0] for a, b in zip(r, r[1:]))
    with pytest.raises(t.TikTokDraftError):
        t.plan_chunks(70 * MB, 64 * MB)

@pytest.mark.asyncio
async def test_init_200_with_garbage_body_is_outcome_unknown():
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b'not json'))) as c:
        with pytest.raises(t.TikTokDraftError) as e:
            await t.init_draft(c, 'tok', MB)
    assert e.value.outcome_unknown is True

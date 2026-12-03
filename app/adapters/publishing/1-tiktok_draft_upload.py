"""TikTok inbox (draft) upload edge. Dormant: no route, no credentials, no retries.

Source: https://developers.tiktok.com/docs/en/content-posting-api-reference-upload-video
and https://developers.tiktok.com/docs/en/content-posting-api-media-transfer-guide
The video lands in the owner's TikTok inbox as a draft. He must finish and post it
inside TikTok. Nothing here posts, and a transport failure after a mutating call
is reported as outcome unknown, never retried.
"""
import re
import httpx

INIT = 'https://open.tiktokapis.com/v2/post/publish/inbox/video/init/'
MIN_CHUNK, MAX_CHUNK, MAX_LAST, MAX_CHUNKS = 5 * 1024 ** 2, 64 * 1024 ** 2, 128 * 1024 ** 2, 1000
MIMES = {'video/mp4', 'video/quicktime'}
UPLOAD_HOST = re.compile(r'^https://[a-z0-9.-]+\.tiktokapis\.com/')


class TikTokDraftError(RuntimeError):
    def __init__(self, code, *, outcome_unknown=False):
        self.code, self.outcome_unknown = code, outcome_unknown
        super().__init__(code)


def plan_chunks(size, chunk_size=None):
    """Return (chunk_size, [(first, last), ...]) following TikTok's documented rules."""
    if type(size) is not int or size <= 0:
        raise TikTokDraftError('TIKTOK_SIZE_INVALID')
    if size < MIN_CHUNK:
        return size, [(0, size - 1)]
    if size <= MAX_CHUNK and chunk_size is None:
        return size, [(0, size - 1)]
    # Above 64 MiB TikTok requires several chunks, so the default is 32 MiB.
    cs = chunk_size or MAX_CHUNK // 2
    if not MIN_CHUNK <= cs <= MAX_CHUNK:
        raise TikTokDraftError('TIKTOK_CHUNK_INVALID')
    n = size // cs
    last_len = size - cs * (n - 1)
    if n < 1 or n > MAX_CHUNKS or last_len > MAX_LAST or (size > MAX_CHUNK and n < 2):
        raise TikTokDraftError('TIKTOK_CHUNK_INVALID')
    return cs, [(i * cs, (i + 1) * cs - 1 if i < n - 1 else size - 1) for i in range(n)]


async def init_draft(client, token, size, chunk_size=None):
    cs, ranges = plan_chunks(size, chunk_size)
    body = {'source_info': {'source': 'FILE_UPLOAD', 'video_size': size, 'chunk_size': cs, 'total_chunk_count': len(ranges)}}
    try:
        r = await client.post(INIT, json=body, headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json; charset=UTF-8'}, follow_redirects=False)
    except httpx.HTTPError:
        raise TikTokDraftError('TIKTOK_INIT_UNKNOWN', outcome_unknown=True) from None
    try:
        d = r.json()
        data, err = d.get('data') or {}, d.get('error') or {}
    except (ValueError, AttributeError):
        raise TikTokDraftError('TIKTOK_INIT_BAD_RESPONSE', outcome_unknown=r.status_code == 200 or r.status_code >= 500) from None
    if r.status_code != 200 or err.get('code') != 'ok':
        raise TikTokDraftError('TIKTOK_INIT_REFUSED:' + str(err.get('code', r.status_code))[:60], outcome_unknown=r.status_code >= 500)
    pid, url = data.get('publish_id'), data.get('upload_url')
    if not isinstance(pid, str) or not 1 <= len(pid) <= 64 or not isinstance(url, str) or not UPLOAD_HOST.match(url):
        raise TikTokDraftError('TIKTOK_INIT_BAD_RESPONSE', outcome_unknown=True)
    return {'publish_id': pid, 'upload_url': url, 'ranges': ranges, 'chunk_size': cs}


async def put_chunk(client, upload_url, mime, data, first, total):
    if mime not in MIMES or not UPLOAD_HOST.match(upload_url) or not data:
        raise TikTokDraftError('TIKTOK_UPLOAD_INVALID')
    last = first + len(data) - 1
    try:
        r = await client.put(upload_url, content=data, follow_redirects=False, headers={
            'Content-Type': mime, 'Content-Length': str(len(data)),
            'Content-Range': 'bytes %d-%d/%d' % (first, last, total)})
    except httpx.HTTPError:
        raise TikTokDraftError('TIKTOK_UPLOAD_UNKNOWN', outcome_unknown=True) from None
    # 206 = partial chunk accepted, 201 = last chunk received (per the media transfer guide).
    if r.status_code not in {201, 206}:
        raise TikTokDraftError('TIKTOK_UPLOAD_REFUSED:%d' % r.status_code, outcome_unknown=r.status_code >= 500)
    return r.status_code == 201

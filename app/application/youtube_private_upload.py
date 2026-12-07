"""Owner-driven YouTube upload. Privacy is chosen by the owner per video (private by default;
unlisted or public only when explicitly requested and separately confirmed). No route here can
schedule or change privacy afterwards. One owner call per step, so the owner sees each video.
Reuses the pinned lifecycle in youtube_execution (hash, fingerprint and metadata checks)."""
import hashlib
import json
from datetime import datetime, timedelta
import httpx
from cryptography.fernet import InvalidToken
from app.adapters.publishing import youtube_login as login
from app.adapters.publishing.youtube import YouTubeResumablePublisher
from app.application import youtube_execution as core
from app.application import youtube_oauth as oauth
from app.application.managed_connections import key
from app.infrastructure.artifact_storage import S3ArtifactStorage
from app.infrastructure.database.models import ArtifactModel, YouTubeConnectionModel as Connection, YouTubeUploadModel as Job

PRIVACY_VALUES = ('private', 'unlisted', 'public')
MAX_BYTES = 512 * 1024 ** 2
CHUNK = 8 * 1024 ** 2


async def credentials(session):
    """Token for the pinned channel. Requires the stored upload scope; renews an expiring token."""
    await oauth.lock(session)
    c = await oauth.configuration(session, True)
    r = await session.get(Connection, 1, populate_existing=True)
    if not r or not r.enabled or r.config_hash != c['fingerprint']:
        raise ValueError('أعد ربط YouTube.')
    try:
        t = json.loads(key().decrypt(r.token_ciphertext.encode()))
        if login.UPLOAD_SCOPE not in t.get('scope', '').split():
            raise ValueError('إذن الرفع غير ممنوح. أعد الربط بإذن الرفع.')
        if datetime.fromisoformat(t['access_expires_at']) <= oauth.now() + timedelta(seconds=120):
            t = await oauth.renewed(t, c)
            r.token_ciphertext = key().encrypt(json.dumps(t).encode()).decode()
            r.token_expires_at = datetime.fromisoformat(t['access_expires_at'])
            await session.commit()
    except (InvalidToken, TypeError, KeyError):
        raise ValueError('تعذر فتح رمز YouTube. أعد الربط.') from None
    return t['access_token'], r.channel_id


async def media(session, uid):
    row = await session.get(ArtifactModel, uid)
    if row is None or row.kind != 'VIDEO' or not row.storage_uri:
        raise ValueError('اختر فيديو معتمدًا.')
    data = await S3ArtifactStorage.from_environment().get_bytes(row.storage_uri, max_bytes=MAX_BYTES)
    if not data or len(data) > MAX_BYTES:
        raise ValueError('حد الرفع %d MiB.' % (MAX_BYTES // 1024 ** 2))
    return data


async def prepare(session, uid, *, category_id, made_for_kids, contains_synthetic_media, privacy='private'):
    """Creates a local DRAFT job with the owner-chosen privacy (default private). Nothing is sent to Google."""
    if privacy not in PRIVACY_VALUES:
        raise ValueError('خصوصية غير صالحة.')
    _, channel_id = await credentials(session)
    data = await media(session, uid)
    job = await core.prepare(session, uid, channel_id=channel_id, media_sha256=hashlib.sha256(data).hexdigest(),
                             total_bytes=len(data), privacy=privacy, made_for_kids=made_for_kids,
                             contains_synthetic_media=contains_synthetic_media, category_id=category_id)
    return view(job)


async def advance(session, jid, *, public_confirmed=False):
    """One owner-confirmed step: create the resumable session, or send one 8 MiB chunk."""
    job = await core.locked(session, jid)
    privacy = job.metadata_snapshot.get('privacy')
    if privacy not in PRIVACY_VALUES:
        raise ValueError('خصوصية الرفع غير صالحة.')
    if privacy == 'public' and public_confirmed is not True:
        raise ValueError('أكد النشر العلني لهذا الفيديو صراحةً.')
    token, channel_id = await credentials(session)
    content = await media(session, job.artifact_id)
    async with httpx.AsyncClient(timeout=60, follow_redirects=False) as client:
        provider = YouTubeResumablePublisher(client=client, token=token, channel_id=channel_id)
        if job.state == 'DRAFT':
            job = await core.initiate(session, jid, provider=provider, content=content, authorized=True)
        elif job.state == 'UPLOAD_UNKNOWN':
            # A chunk call ended without an answer. Ask Google how many bytes it holds (Content-Range bytes */N)
            # before sending anything, then the next advance continues from that offset.
            job = await core.reconcile(session, jid, provider=provider)
        elif job.state in {'SESSION_READY', 'INCOMPLETE'}:
            job = await core.send_next(session, jid, provider=provider, content=content, authorized=True, chunk_bytes=CHUNK)
        else:
            raise ValueError('حالة الرفع %s لا تقبل خطوة جديدة. راجع الحالة.' % job.state)
    return view(job)


async def status(session, jid):
    job = await session.get(Job, jid, populate_existing=True)
    if job is None:
        raise ValueError('لا يوجد رفع بهذا المعرف.')
    return view(job)


def view(job):
    """No session URL, token or ciphertext."""
    return dict(id=str(job.id), artifact_id=str(job.artifact_id), state=job.state, received_bytes=job.received_bytes,
                total_bytes=job.total_bytes, video_id=job.video_id, error_code=job.error_code,
                privacy=job.metadata_snapshot.get('privacy'), execution_authorized=False)

"""One owner-confirmed transfer of a saved TikTok video to the owner's TikTok inbox as a DRAFT.

Never posts. The owner opens the TikTok notification and publishes (or not) himself. No retry:
a failure after the init call is reported as outcome unknown and the owner decides.
No DB state is written, so a repeat call is a new transfer; the route needs the exact fingerprint and
copy version the owner reviewed, which pins the content.
"""
import json
from datetime import datetime, timedelta
import httpx
from cryptography.fernet import InvalidToken
from app.adapters.publishing import tiktok_draft_upload as up
from app.application import tiktok_inbox_oauth as oauth
from app.application import tiktok_manual_handoff as handoff
from app.application.managed_connections import key
from app.infrastructure.artifact_storage import S3ArtifactStorage
from app.infrastructure.database.models import TikTokInboxConnectionModel as Connection, TikTokConnectionModel as Basic


async def credentials(session):
    c = await oauth.configuration(session, True)
    r = await session.get(Connection, 1, populate_existing=True)
    basic = await session.get(Basic, 1) if r else None
    if not r or not r.enabled or r.config_hash != c['fingerprint'] or not basic or not basic.enabled or basic.open_id != r.open_id:
        raise ValueError('أعد ربط TikTok للمسودات.')
    try:
        t = json.loads(key().decrypt(r.token_ciphertext.encode()))
        if 'video.upload' not in r.scopes or t['open_id'] != r.open_id:
            raise ValueError()
        if datetime.fromisoformat(t['access_expires_at']) <= oauth.now():
            # Only the owner's own saved refresh token, only while it is valid. Rotated pair is saved before use.
            if datetime.fromisoformat(t['refresh_expires_at']) <= oauth.now():
                raise ValueError()
            async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
                new = await oauth.login.refresh(client, c, t['refresh_token'])
            if new['open_id'] != r.open_id:
                raise ValueError()
            t = {**new, 'access_expires_at': (oauth.now() + timedelta(seconds=new['expires_in'])).isoformat(),
                 'refresh_expires_at': (oauth.now() + timedelta(seconds=new['refresh_expires_in'])).isoformat()}
            r.token_ciphertext = key().encrypt(json.dumps(t).encode()).decode()
            r.token_expires_at = datetime.fromisoformat(t['access_expires_at'])
            await session.commit()
    except (InvalidToken, ValueError, TypeError, KeyError, oauth.login.TikTokLoginError):
        raise ValueError('انتهى رمز TikTok أو لا إذن رفع. أعد الربط.') from None
    return t['access_token']


async def transfer(session, uid, version, fingerprint):
    token = await credentials(session)
    uri, mime, fields = await handoff.snapshot(session, uid, version, fingerprint)
    data = await S3ArtifactStorage.from_environment().get_bytes(uri, max_bytes=handoff.MAX_BYTES)
    if not data or len(data) > handoff.MAX_BYTES:
        raise ValueError('حد النقل 50MiB.')
    await session.rollback()
    if (await handoff.snapshot(session, uid, version, fingerprint)) != (uri, mime, fields):
        raise ValueError('تغير الأصل أو النسخة أثناء التجهيز. لم يُرسل شيء.')
    async with httpx.AsyncClient(timeout=120, follow_redirects=False) as client:
        try:
            init = await up.init_draft(client, token, len(data))
        except up.TikTokDraftError as exc:
            return dict(sent=False, code=exc.code, outcome_unknown=exc.outcome_unknown, execution_authorized=False)
        done = False
        try:
            for first, last in init['ranges']:
                done = await up.put_chunk(client, init['upload_url'], mime, data[first:last + 1], first, len(data))
        except up.TikTokDraftError as exc:
            # Init succeeded: the draft id lets the owner find or discard a half-sent draft in TikTok.
            return dict(sent=False, code=exc.code, outcome_unknown=exc.outcome_unknown, publish_id=init['publish_id'], execution_authorized=False)
    return dict(sent=bool(done), publish_id=init['publish_id'], bytes=len(data), posted=False, execution_authorized=False,
                note='وصلت كمسودة إلى إشعارات TikTok. يكمل صاحب الحساب التحرير والنشر بنفسه.')

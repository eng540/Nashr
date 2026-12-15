import json
from datetime import timedelta
from types import SimpleNamespace as NS
import pytest
from cryptography.fernet import Fernet
from app.application import tiktok_draft_transfer as t

F = Fernet(Fernet.generate_key())
CFG = {'fingerprint': 'fp', 'client_key': 'k', 'client_secret': 's'}

def tokens(access_delta, refresh_delta, open_id='id1'):
    n = t.oauth.now()
    return {'access_token': 'old-a', 'refresh_token': 'old-r', 'open_id': open_id,
            'access_expires_at': (n + timedelta(seconds=access_delta)).isoformat(),
            'refresh_expires_at': (n + timedelta(seconds=refresh_delta)).isoformat()}

class Sess:
    def __init__(self, conn, basic):
        self.conn, self.basic, self.commits, self.log = conn, basic, 0, []
    async def get(self, model, _id, populate_existing=False):
        return self.conn if model is t.Connection else self.basic
    async def commit(self):
        self.commits += 1
        self.log.append(('commit', json.loads(F.decrypt(self.conn.token_ciphertext.encode()))['access_token']))

def setup(monkeypatch, tok, refresh_open_id='id1'):
    async def cfg(s, required=False): return CFG
    calls = []
    async def refresh(client, config, rt):
        calls.append(rt)
        return {'access_token': 'new-a', 'refresh_token': 'new-r', 'open_id': refresh_open_id,
                'expires_in': 7200, 'refresh_expires_in': 86400, 'scope': 'user.info.basic,video.upload', 'token_type': 'Bearer'}
    monkeypatch.setattr(t.oauth, 'configuration', cfg)
    monkeypatch.setattr(t, 'key', lambda: F)
    monkeypatch.setattr(t.oauth.login, 'refresh', refresh)
    conn = NS(enabled=True, config_hash='fp', open_id='id1', scopes=['user.info.basic', 'video.upload'],
              token_ciphertext=F.encrypt(json.dumps(tok).encode()).decode(), token_expires_at=None)
    return Sess(conn, NS(enabled=True, open_id='id1')), calls

@pytest.mark.asyncio
async def test_expired_access_valid_refresh_saves_rotated_pair_before_use(monkeypatch):
    s, calls = setup(monkeypatch, tokens(-10, 3600))
    assert await t.credentials(s) == 'new-a'
    assert calls == ['old-r'] and s.commits == 1 and s.log == [('commit', 'new-a')]
    saved = json.loads(F.decrypt(s.conn.token_ciphertext.encode()))
    assert saved['refresh_token'] == 'new-r' and s.conn.token_expires_at is not None

@pytest.mark.asyncio
async def test_valid_access_does_not_refresh(monkeypatch):
    s, calls = setup(monkeypatch, tokens(3600, 3600))
    assert await t.credentials(s) == 'old-a' and calls == [] and s.commits == 0

@pytest.mark.asyncio
async def test_expired_refresh_fails_closed(monkeypatch):
    s, calls = setup(monkeypatch, tokens(-10, -10))
    with pytest.raises(ValueError):
        await t.credentials(s)
    assert calls == [] and s.commits == 0

@pytest.mark.asyncio
async def test_open_id_mismatch_rejected_and_not_saved(monkeypatch):
    s, calls = setup(monkeypatch, tokens(-10, 3600), refresh_open_id='other')
    with pytest.raises(ValueError):
        await t.credentials(s)
    assert calls == ['old-r'] and s.commits == 0

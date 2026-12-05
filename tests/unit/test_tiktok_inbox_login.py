import pytest
from app.adapters.publishing.tiktok_inbox_login import token_payload,TikTokLoginError
from app.adapters.publishing.tiktok_login import token_payload as basic
VALID=dict(access_token='access',refresh_token='refresh',open_id='id',expires_in=7200,refresh_expires_in=86400,scope='user.info.basic,video.upload',token_type='Bearer')
def test_exact_draft_scopes_never_direct_publish_or_basic_only():
    assert token_payload(VALID)['scope']==VALID['scope']
    with pytest.raises(ValueError):basic(VALID)
    for scope in ['user.info.basic','video.upload','user.info.basic,video.upload,video.publish','user.info.basic,video.publish','',None]:
        with pytest.raises(TikTokLoginError):token_payload({**VALID,'scope':scope})
@pytest.mark.parametrize('key,value',[('expires_in',True),('refresh_expires_in',0),('token_type','bearer'),('open_id',''),('access_token',''),('error','denied')])
def test_invalid_token_fails_closed(key,value):
    with pytest.raises(TikTokLoginError):token_payload({**VALID,key:value})
import asyncio,httpx
from app.adapters.publishing.tiktok_inbox_login import refresh
def _client(status,body,seen):
    def h(req):
        seen.append(req.content.decode());return httpx.Response(status,json=body)
    return httpx.AsyncClient(transport=httpx.MockTransport(h))
def test_refresh_sends_refresh_grant_and_validates():
    seen=[]
    async def go():
        async with _client(200,VALID,seen) as c:return await refresh(c,{'client_key':'k','client_secret':'s'},'old')
    assert asyncio.run(go())['access_token']=='access'
    assert 'grant_type=refresh_token' in seen[0] and 'refresh_token=old' in seen[0]
@pytest.mark.parametrize('status,body',[(400,{}),(200,{**VALID,'scope':'user.info.basic'}),(200,{'error':'x'})])
def test_refresh_fails_closed(status,body):
    async def go():
        async with _client(status,body,[]) as c:return await refresh(c,{'client_key':'k','client_secret':'s'},'old')
    with pytest.raises(TikTokLoginError):asyncio.run(go())

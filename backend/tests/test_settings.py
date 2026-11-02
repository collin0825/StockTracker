from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from app.main import app
from app.config import settings
from app.models import AppSetting,Source
from app.connectors import api_key,sync_source
from app.data import upsert_instrument,save_bar,screener
from app.db import now
from sqlalchemy import select
import httpx


def test_telegram_write_only_encryption_check_and_send_gate(db,monkeypatch):
    monkeypatch.setattr(settings(),'credential_encryption_key',Fernet.generate_key().decode())
    token='123456789:'+('a'*30)
    with TestClient(app) as c:
        assert not c.get('/api/v1/settings/telegram').json()['enabled']
        assert c.post('/api/v1/settings/telegram/test').status_code==422
        saved=c.put('/api/v1/settings/telegram',json={'enabled':False,'bot_token':token,'chat_id':'123456'}).json()
        assert saved['token_configured'] and token not in str(saved)
        row=db.get(AppSetting,'telegram')
        assert token not in str(row.value) and 'encrypted_token' in row.value
        calls=[]
        def fake_call(t,method,payload=None):
            assert t==token
            calls.append(method)
            return {'id':987,'username':'fixture_bot','type':'private','message_id':7}
        monkeypatch.setattr('app.telegram.call',fake_call)
        assert c.post('/api/v1/settings/telegram/check').json()['bot_username']=='fixture_bot'
        assert calls==['getMe','getChat']
        assert c.post('/api/v1/settings/telegram/test').status_code==422
        assert calls==['getMe','getChat']
        assert c.put('/api/v1/settings/telegram',json={'enabled':True,'chat_id':'123456'}).json()['enabled']
        assert c.post('/api/v1/settings/telegram/test').json()['message_id']==7
        assert calls[-1]=='sendMessage'
        assert c.put('/api/v1/settings/telegram',json={'enabled':False,'clear_token':True,'chat_id':'123456'}).json()['token_configured'] is False


def test_source_secret_is_encrypted_and_validation_never_echoes_it(db,monkeypatch):
    monkeypatch.setattr(settings(),'credential_encryption_key',Fernet.generate_key().decode())
    value='fixture-source-key'
    with TestClient(app) as c:
        response=c.put('/api/v1/credentials/FRED_API_KEY',json={'value':value})
        assert response.status_code==200 and value not in response.text
        assert api_key('FRED_API_KEY')==value
        assert value not in str(db.get(AppSetting,'credential:FRED_API_KEY').value)
        assert c.put('/api/v1/credentials/APP_TOKEN',json={'value':value}).status_code==422
        long_secret='sensitive-test-'*200
        response=c.put('/api/v1/settings/telegram',json={'bot_token':long_secret})
        assert response.status_code==422 and long_secret not in response.text


def test_official_monthly_history_maps_prices_and_volume(db,monkeypatch):
    upsert_instrument(db,'2330','台積電','TWSE',watched=True)
    db.add(Source(id='history',name='history',group='TW',url='https://www.twse.com.tw/exchangeReport/STOCK_DAY',enabled=True,config={'adapter':'twse_history','months':1}));db.commit()
    row={'stat':'OK','data':[['115/10/30','1,200,000','120,000,000','100','102','99','101']]}
    monkeypatch.setattr('app.connectors.fetch',lambda *a,**kw:httpx.Response(200,json=row))
    monkeypatch.setattr('app.connectors.time.sleep',lambda *a:None)
    assert sync_source(db,'history')['inserted']==1
    assert sync_source(db,'history')['inserted']==0


def test_real_research_candidates_exclude_demo(db):
    from datetime import timedelta
    for market in ['TWSE','DEMO']:
        iid=upsert_instrument(db,'2330','stock',market,watched=True)
        for n in range(61):save_bar(db,iid,(now()-timedelta(days=70-n)).date(),100,102,99,101,100000,'fixture')
    db.flush()
    assert [x['instrument']['market'] for x in screener(db)]==['TWSE']


def test_announcements_accept_official_trailing_space_field(db,monkeypatch):
    monkeypatch.setattr('app.connectors.fetch',lambda *a,**k:httpx.Response(200,json=[{'公司代號':'2330','主旨 ':'正式公告','發言日期':'1151030','發言時間':'130000'}]))
    assert sync_source(db,'twse_announcements')['inserted']==1


def test_schedule_skips_unconfigured_free_api_keys(db):
    from app.models import Schedule,Job
    from app.scheduler import dispatch
    schedule=Schedule(name='free only',time='18:30',action='sync',source_ids=['twse','alpha_vantage'])
    db.add(schedule);db.flush()
    jobs=dispatch(db,schedule,now(),manual=True)
    assert len(jobs)==1
    assert db.get(Job,jobs[0]).payload['source_id']=='twse'

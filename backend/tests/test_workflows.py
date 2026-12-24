from datetime import datetime,timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,func
from app.main import app
from app.config import settings
from app.models import Source,Instrument,Job,Schedule,PaperAccount,PaperOrder,CashEntry,MarketQuote,Event
from app.data import save_bar,upsert_instrument
from app.db import now
from app.connectors import sync_source,validate_source_url
from app.scheduler import tick_scheduler
from app.workflows import process_paper,build_report,monitor_quote
from app.schemas import MarketQuoteInput
from app.market import ingest_quote


def test_generic_json_mapping_and_deduplication(db,monkeypatch):
    source=Source(id='custom',name='Test API',group='TW',enabled=True,url='https://example.com/data',config={'adapter':'json_bars','root_path':'data.items','market':'TWSE','mapping':{'code':'ticker','name':'company','date':'day','open':'o','high':'h','low':'l','close':'c','volume':'v'}})
    db.add(source);db.commit()
    rows={'data':{'items':[{'ticker':'2330','company':'台積電','day':'2026-10-30','o':100,'h':103,'l':99,'c':102,'v':100000}]}}
    monkeypatch.setattr('app.connectors.fetch',lambda *a,**kw:httpx.Response(200,json=rows))
    assert sync_source(db,'custom')['inserted']==1
    assert sync_source(db,'custom')['inserted']==0


def test_editable_schedule_is_persistent_and_idempotent(db):
    item=Schedule(name='驗證排程',time='14:11',timezone='Asia/Taipei',weekdays=[0],trading_days_only=True,action='quality',source_ids=[],enabled=True)
    db.add(item);db.commit()
    stamp=datetime(2026,11,2,14,11,tzinfo=ZoneInfo('Asia/Taipei'))
    tick_scheduler(stamp);tick_scheduler(stamp)
    assert db.scalar(select(func.count()).select_from(Job))==1
    db.refresh(item);item.time='14:12';db.commit()
    tick_scheduler(stamp+timedelta(minutes=1))
    assert db.scalar(select(func.count()).select_from(Job))==2


def test_paper_orders_do_not_fill_into_past_and_ledger_balances(db):
    iid=upsert_instrument(db,'2330','台積電','TWSE')
    account=PaperAccount(name='test',initial_cash=200000,cash=200000);db.add(account);db.flush()
    db.add(CashEntry(account_id=account.id,kind='deposit',amount=200000))
    submitted=(now()-timedelta(days=3)).astimezone(ZoneInfo('Asia/Taipei'))  # the exchange's calendar day, not UTC's
    order=PaperOrder(account_id=account.id,instrument_id=iid,side='buy',quantity=1000,submitted_at=submitted)
    db.add(order)
    save_bar(db,iid,(submitted-timedelta(days=1)).date(),100,103,99,102,1_000_000,'fixture')
    db.commit()
    assert process_paper(db,account.id)['filled']==0
    save_bar(db,iid,(submitted+timedelta(days=1)).date(),100,103,99,102,1_000_000,'fixture')
    assert process_paper(db,account.id)['filled']==1
    db.commit()
    cash=db.scalar(select(func.sum(CashEntry.amount)).where(CashEntry.account_id==account.id))
    assert account.cash==cash
    assert process_paper(db,account.id)['filled']==0


def test_market_bridge_requires_token_and_preserves_mode(db,monkeypatch):
    upsert_instrument(db,'2330','台積電','TWSE');db.commit()
    payload={'instrument_id':'TWSE:2330','source':'test-feed','mode':'live','last_price':100,'event_time':now().isoformat(),'bids':[{'price':99,'volume':1}],'asks':[{'price':101,'volume':2}],'volume_unit':'lots'}
    with TestClient(app) as c:
        assert c.post('/api/v1/market/quotes',json=payload).status_code==403
        monkeypatch.setattr(settings(),'market_ingest_token','fixture-feed-token')
        assert c.post('/api/v1/market/quotes',json=payload,headers={'x-feed-token':'fixture-feed-token'}).status_code==200
        row=c.get('/api/v1/market/quotes/TWSE:2330').json()
        assert row['quote']['mode']=='live' and row['quote']['volume_unit']=='張'
        from starlette.websockets import WebSocketDisconnect
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect('/api/v1/ws/market') as ws:
                ws.send_json({'instrument_id':'TWSE:2330','token':''});ws.receive_json()
        assert c.post('/api/v1/auth/login',json={'username':'owner','password':'owner-test-passphrase'}).status_code==200
        with c.websocket_connect('/api/v1/ws/market') as ws:  # session cookie rides on the handshake
            ws.send_json({'instrument_id':'TWSE:2330'})
            assert ws.receive_json()['quote']['last_price']=='100'


def test_book_validation_and_out_of_order(db):
    upsert_instrument(db,'2330','台積電','TWSE');db.commit()
    value={'instrument_id':'TWSE:2330','source':'fixture','mode':'replay','event_time':now(),'bids':[{'price':100,'volume':1},{'price':99,'volume':2}]}
    q=MarketQuoteInput(**value)
    assert ingest_quote(db,q)['accepted']
    db.commit()
    value['event_time']-=timedelta(seconds=10)
    assert not ingest_quote(db,MarketQuoteInput(**value))['accepted']
    value['bids'].reverse()
    with pytest.raises(ValueError):MarketQuoteInput(**value)


def test_source_and_schedule_management_api(db):
    with TestClient(app) as c:
        body={'name':'自訂 RSS','url':'https://example.com/feed','group':'NEWS','access':'rss','enabled':False,'config':{'adapter':'rss'}}
        r=c.post('/api/v1/sources',json=body);assert r.status_code==200,r.text
        sid=r.json()['id'];body['url']='https://example.com/newfeed'
        assert c.put('/api/v1/sources/'+sid,json=body).status_code==200
        source=next(x for x in c.get('/api/v1/sources').json() if x['id']==sid)
        assert source['url'].endswith('newfeed')
        body={'name':'自訂整理','time':'18:20','action':'sync','source_ids':[sid]}
        r=c.post('/api/v1/schedules',json=body);assert r.status_code==200,r.text
        schedule_id=r.json()['id'];body['time']='19:25'
        assert c.put('/api/v1/schedules/'+schedule_id,json=body).status_code==200
        assert next(x for x in c.get('/api/v1/schedules').json() if x['id']==schedule_id)['time']=='19:25'
        assert c.put('/api/v1/settings/scheduler',json={'enabled':True}).status_code==200
        assert c.get('/api/v1/system').json()['scheduler_enabled'] is True


def test_report_excludes_future_and_unseen_events(db):
    stamp=now()
    db.add_all([Event(source='fixture',external_key='old',title='known',summary='',url='https://example.com/1',first_seen_at=stamp-timedelta(minutes=2),published_at=stamp-timedelta(minutes=5)),Event(source='fixture',external_key='future',title='future',summary='',url='https://example.com/2',first_seen_at=stamp,published_at=stamp+timedelta(hours=1)),Event(source='fixture',external_key='late',title='late-ingest',summary='',url='https://example.com/3',first_seen_at=stamp+timedelta(minutes=2),published_at=stamp-timedelta(minutes=5))]);db.commit()
    report=build_report(db,'report-fixture',stamp,True)
    assert 'known' in report.content and 'future' not in report.content and 'late-ingest' not in report.content
    assert report.llm_result is None


def test_monitor_crossing_deduplicates_and_never_notifies(db):
    from app.models import AlertRule
    iid=upsert_instrument(db,'2330','台積電','TWSE')
    db.add(AlertRule(instrument_id=iid,direction='above',price=100));db.commit()
    q={'instrument_id':iid,'price':101,'event_time':now().isoformat(),'mode':'replay'}
    assert len(monitor_quote(db,q)['triggered'])==1
    assert monitor_quote(db,q)['triggered']==[]
    assert monitor_quote(db,q)['telegram_sent'] is False


def test_private_source_requires_explicit_allowlist():
    with pytest.raises(ValueError):validate_source_url('http://127.0.0.1:9000/private')
    with pytest.raises(ValueError):validate_source_url('http://user:password@example.com/api')

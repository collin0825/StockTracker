from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select,func
from app.db import now
from app.main import app
from app.models import Instrument,Job,Source,AppSetting,Provider,Bar
from app.data import upsert_instrument
from app.history import plan_history,plan_instrument
from app.connectors import sync_source
from app.worker import run_one
from app.scheduler import dispatch
from app.models import Schedule
from app.llm import analyze
from app.manual_refresh import start_refresh
import pytest


def test_new_watch_enqueues_three_years_and_order_can_change(db):
    for code in ['2330','0050']:
        upsert_instrument(db,code,code,'TWSE','etf' if code=='0050' else 'stock')
    db.commit()
    with TestClient(app) as c:
        response=c.patch('/api/v1/instruments/TWSE:2330/watch',json={'watched':True})
        assert response.json()['history']['months']==36
        assert len(response.json()['history']['jobs'])==37
        c.patch('/api/v1/instruments/TWSE:0050/watch',json={'watched':True})
        assert c.put('/api/v1/watchlist/order',json={'ids':['TWSE:0050','TWSE:2330']}).status_code==200
        dashboard=c.get('/api/v1/dashboard').json()
        assert [x['id'] for x in dashboard['watchlist']]==['TWSE:0050','TWSE:2330']
        assert c.put('/api/v1/watchlist/order',json={'ids':['TWSE:0050']}).status_code==422


def test_market_backfill_plan_is_durable_and_idempotent(db):
    db.add(AppSetting(key='history_policy',value={'other_months':1}));db.commit()
    first=plan_history(db);db.commit()
    count=db.scalar(select(func.count()).select_from(Job))
    assert first['market_jobs']>20
    plan_history(db);db.commit()
    assert db.scalar(select(func.count()).select_from(Job))==count


def test_source_quota_wait_does_not_lose_job_or_attempts(db):
    source=db.get(Source,'twse')
    source.config={'adapter':'twse','hourly_limit':1,'_quota':{'start':now().isoformat(),'calls':1}}
    job=Job(kind='source_sync',queue='data',payload={'source_id':'twse'},status='pending')
    db.add(job);db.commit();jid=job.id
    assert run_one('data')
    db.expire_all();job=db.get(Job,jid)
    assert job.status=='pending' and job.attempts==0 and job.scheduled_at>now()


def test_bulk_history_filters_warrants_and_preserves_share_units(db,monkeypatch):
    payload={'date':'20261030','stat':'OK','tables':[{'fields':['證券代號','證券名稱','成交股數','開盤價','最高價','最低價','收盤價'],'data':[['0050','ETF','1,000,000','100','102','99','101'],['00981A','active ETF','200,000','10','11','9','10'],['733221','warrant','200','1','2','1','1']]}]}
    monkeypatch.setattr('app.connectors.fetch',lambda *a,**k:httpx.Response(200,json=payload))
    assert sync_source(db,'twse_bulk_history',{'date':'2026-10-30'})['inserted']==2
    assert db.scalar(select(Bar.volume).where(Bar.instrument_id=='TWSE:0050'))==1_000_000
    assert db.get(Instrument,'TWSE:00981A').kind=='etf'
    assert not db.get(Instrument,'TWSE:733221')


def test_dated_local_schedule_only_runs_on_requested_morning(db):
    schedule=Schedule(name='dated local',time='05:30',action='report',cutoff_time='05:20',deadline_time='06:10',config={'run_date':'2026-11-02','provider_id':'local-profile','local_only':True})
    db.add(schedule);db.flush()
    assert dispatch(db,schedule,datetime(2026,11,1,5,30,tzinfo=ZoneInfo('Asia/Taipei')))==[]
    jobs=dispatch(db,schedule,datetime(2026,11,2,5,30,tzinfo=ZoneInfo('Asia/Taipei')))
    assert len(jobs)==1
    job=db.get(Job,jobs[0]);assert job.payload['local_only'] and job.payload['provider_id']=='local-profile'
    assert job.deadline_at.astimezone(ZoneInfo('Asia/Taipei')).strftime('%H:%M')=='06:10'


def test_local_only_cannot_call_cloud_even_when_free(db):
    from app.models import Agent
    p=Provider(name='cloud',kind='gemini',base_url='https://generativelanguage.googleapis.com',model='fake',enabled=True,is_free=True)
    db.add(p);db.flush();agent=db.get(Agent,'A6');agent.provider_id=p.id;agent.llm_enabled=True;db.commit()
    with pytest.raises(ValueError,match='只允許本機'):analyze('A6',{'items':[]},provider_id=p.id,local_only=True)


def test_manual_pipeline_queues_dependencies_without_sending(db):
    result=start_refresh(db);db.commit()
    assert result['run']['payload']['manual_run']
    assert result['run']['payload']['send_after'] is False
    assert result['run']['payload']['digest_job'] in result['run']['payload']['dependencies']
    assert result['telegram_sent_automatically'] is False


def test_bulk_history_sync_uses_planner_and_daily_sync_skips_undated_history(db):
    with TestClient(app) as c:
        response=c.post('/api/v1/sources/twse_bulk_history/sync')
        assert response.status_code==202
        assert response.json()['kind']=='history_plan'
    schedule=Schedule(name='daily',time='18:30',action='sync',source_ids=['twse','twse_bulk_history','twse_history'])
    db.add(schedule);db.flush()
    jobs=dispatch(db,schedule,datetime(2026,11,2,18,30,tzinfo=ZoneInfo('Asia/Taipei')))
    assert [db.get(Job,jid).payload['source_id'] for jid in jobs]==['twse']

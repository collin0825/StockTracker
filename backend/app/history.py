from datetime import timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select,func,text
from .models import Instrument,Source,Fact,Job,AppSetting
from .db import now
from .data import public,json_value


def month_start(day,offset=0):
    n=day.year*12+day.month-1+offset
    return day.replace(year=n//12,month=n%12+1,day=1)


def settings_state(db):
    row=db.get(AppSetting,'history_policy')
    return {'watch_months':36,'other_months':18,'nightly_enabled':True,**(row.value if row else {})}


def plan_instrument(db,iid,months=None):
    from .workflows import enqueue
    inst=db.get(Instrument,iid)
    if not inst or inst.market not in ('TWSE','TPEX') or inst.kind not in ('stock','etf'):raise ValueError('歷史計畫只接受台股股票與 ETF')
    policy=settings_state(db)
    months=months or (policy['watch_months'] if inst.watched else policy['other_months'])
    source_id='twse_history' if inst.market=='TWSE' else 'tpex_history'
    source=db.get(Source,source_id)
    if not source or not source.enabled:raise ValueError('請啟用對應的免費歷史來源')
    today=now().astimezone(ZoneInfo('Asia/Taipei')).date()
    covered={f.payload.get('month') for f in db.scalars(select(Fact).where(Fact.dataset=='history_month_coverage',Fact.instrument_id==iid,Fact.source==source_id))}
    jobs=[]
    for offset in reversed(range(months+1)):
        day=month_start(today,-offset);month=day.strftime('%Y%m%d')
        if offset>=2 and month in covered:continue
        key=f'history-month:{source_id}:{inst.code}:{month}'+(':'+today.isoformat() if offset<2 else '')
        job=enqueue(db,'source_sync',{'source_id':source_id,'instrument_id':iid,'codes':[inst.code],'month':month},priority=5 if inst.watched else 40,dedup_key=key)
        if job.status in ('failed','cancelled','expired') and job.updated_at.date()<today:job.status='pending';job.attempts=0;job.scheduled_at=now()
        jobs.append(job.id)
    return {'instrument_id':iid,'months':months,'jobs':jobs,'target_start':month_start(today,-months).isoformat()}


def months_waiting(db,iid):
    """How many months of one stock are still being fetched in the background."""
    return db.scalar(select(func.count()).select_from(Job).where(Job.status.in_(['pending','running']),Job.kind=='source_sync',Job.dedup_key.startswith('history-month:'),Job.payload['instrument_id'].astext==iid))


def plan_history(db,include_market=True):
    from .workflows import enqueue
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('stock-history-plan'))"))
    policy=settings_state(db);today=now().astimezone(ZoneInfo('Asia/Taipei')).date()
    watched=list(db.scalars(select(Instrument).where(Instrument.watched.is_(True),Instrument.market.in_(['TWSE','TPEX']),Instrument.kind.in_(['stock','etf']))))
    plans=[plan_instrument(db,i.id,policy['watch_months']) for i in watched]
    jobs=[]
    if include_market:
        end=today-timedelta(days=1)
        for market,sid in [('TWSE','twse_bulk_history'),('TPEX','tpex_bulk_history')]:
            source=db.get(Source,sid)
            if not source or not source.enabled:continue
            covered={f.payload.get('date') for f in db.scalars(select(Fact).where(Fact.source==sid,Fact.dataset=='history_day_coverage'))}
            day=month_start(today,-policy['other_months'])
            while day<=end:
                if day.weekday()<5 and day.isoformat() not in covered:
                    job=enqueue(db,'source_sync',{'source_id':sid,'date':day.isoformat()},queue='data',priority=60,dedup_key=f'history-day:{sid}:{day.isoformat()}')
                    if job.status in ('failed','cancelled','expired') and job.updated_at.date()<today:job.status='pending';job.attempts=0;job.scheduled_at=now()
                    jobs.append(job.id)
                day+=timedelta(days=1)
    from .modules.flows.service import plan as plan_flows
    flows=plan_flows(db) if include_market else []
    return {'watchlist':plans,'market_jobs':len(jobs),'flow_jobs':len(flows),'policy':policy,'message':'自選股三年與其餘市場十八個月已納入背景補抓；來源額度用盡會自動延後，已入庫歷史不刪除。'}

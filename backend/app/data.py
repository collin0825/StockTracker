import hashlib
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
import math
from zoneinfo import ZoneInfo
from sqlalchemy import select,func,case
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.inspection import inspect
from .models import Bar, Instrument, Fact
from .engine import moving_average, rsi
from .db import now


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()


def public(row):
    if row is None:return None
    return {c.key:getattr(row,c.key) for c in inspect(row).mapper.column_attrs}


def json_value(value):
    if isinstance(value,dict):return {k:json_value(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [json_value(v) for v in value]
    if isinstance(value,Decimal):return float(value)
    if isinstance(value,(datetime,date)):return value.isoformat()
    return value


def number(value, default=None):
    try:
        result=float(str(value).replace(',','').strip())
        return result if math.isfinite(result) else default
    except (ValueError,TypeError):return default


def parse_date(value):
    s=str(value).strip().replace('/','').replace('-','')
    if len(s)==7:return date(int(s[:3])+1911,int(s[3:5]),int(s[5:]))
    if len(s)==8:return date(int(s[:4]),int(s[4:6]),int(s[6:]))
    raise ValueError('無法解析資料日期')


def upsert_instrument(db,code,name,market,kind='stock',watched=False):
    iid=f'{market}:{code}'
    stmt=insert(Instrument).values(id=iid,code=code,name=name,market=market,kind=kind,watched=watched)
    db.execute(stmt.on_conflict_do_update(index_elements=['id'],set_={'name':name,'kind':kind}))
    return iid


def save_bar(db,iid,day,op,hi,lo,cl,volume,source):
    if day>now().astimezone(ZoneInfo('Asia/Taipei')).date():raise ValueError('拒絕未來日期的日線資料')
    if any(not math.isfinite(float(x)) for x in [op,hi,lo,cl,volume]):raise ValueError('行情包含非有限數值')
    if min(op,hi,lo,cl)<=0 or not lo<=min(op,cl)<=max(op,cl)<=hi or volume<0:raise ValueError('OHLCV 品質檢查未通過')
    values={'instrument_id':iid,'date':day,'open':op,'high':hi,'low':lo,'close':cl,'volume':int(volume),'source':source}
    values['digest']=digest(values)
    result=db.execute(insert(Bar).values(**values).on_conflict_do_nothing().returning(Bar.id)).scalar_one_or_none()
    return int(result is not None)


def latest_bars(db,iid,cutoff=None,limit=3000):
    q=select(Bar).where(Bar.instrument_id==iid)
    if cutoff:q=q.where(Bar.ingested_at<=cutoff)
    q=q.distinct(Bar.date).order_by(Bar.date,Bar.ingested_at.desc(),Bar.id.desc())
    rows=[json_value(public(x)) for x in db.scalars(q).all()]
    return rows[-limit:] if limit else rows


def aggregate_bars(bars,timeframe='day'):
    if timeframe=='day':return bars
    if timeframe not in {'week','month','year'}:raise ValueError('不支援的 K 線週期')
    groups={}
    for bar in bars:
        day=date.fromisoformat(bar['date'])
        period=day-timedelta(days=day.weekday()) if timeframe=='week' else day.replace(day=1) if timeframe=='month' else day.replace(month=1,day=1)
        key=period.isoformat()
        if key not in groups:
            groups[key]={**bar,'date':key,'first_date':bar['date'],'last_date':bar['date'],'sessions':1}
        else:
            group=groups[key]
            group.update(high=max(group['high'],bar['high']),low=min(group['low'],bar['low']),close=bar['close'],volume=group['volume']+bar['volume'],last_date=bar['date'],sessions=group['sessions']+1)
    return list(groups.values())


def research(db,iid,cutoff=None,timeframe='day'):
    inst=db.get(Instrument,iid)
    if not inst:raise ValueError('找不到商品')
    daily=latest_bars(db,iid,cutoff,limit=None)
    bars=aggregate_bars(daily,timeframe)
    closes=[b['close'] for b in bars]
    indicators={**{f'ma{n}':moving_average(closes,n) for n in [20,60,120,240]},'rsi14':rsi(closes)}
    evidence=[]
    if daily:
        latest=daily[-1]
        evidence.append({'id':f'price:{iid}:{latest["digest"]}','label':'最近收盤','value':latest['close'],'date':latest['date'],'source':latest['source']})
        if len(daily)>1:evidence.append({'id':f'change:{latest["digest"]}','label':'單日變動','value':latest['close']/daily[-2]['close']-1,'date':latest['date'],'source':latest['source']})
    facts=select(Fact).where(Fact.instrument_id==iid).order_by(Fact.ingested_at.desc()).limit(30)
    if cutoff:facts=facts.where(Fact.ingested_at<=cutoff)
    coverage={'daily_bars':len(daily),'display_bars':len(bars),'first_date':daily[0]['date'] if daily else None,'last_date':daily[-1]['date'] if daily else None,'timeframe':timeframe,'price_basis':'raw','retention':'永久保存，沒有自動到期刪除；圖表週期切換不產生額外行情副本'}
    return {'instrument':public(inst),'bars':bars,'indicators':indicators,'coverage':coverage,'evidence':evidence,'facts':[public(x) for x in db.scalars(facts)],'demo':inst.market=='DEMO','limitations':['原始價格，未還原權息；ETF 分割及除權息可能造成跳空。','週／月／年 K 由已入庫日線彙整；目前週期可能尚未完成，資料範圍外不補造 K 棒。','財務及新聞資訊僅作研究，不用於此版價格策略的歷史訊號。']}


def screener(db,min_bars=60,watched_only=False,cutoff=None,include_demo=False,instrument_ids=None):
    """instrument_ids limits to one user's watchlist; watched_only means anyone's (shared jobs)."""
    q=select(Instrument).where(Instrument.kind=='stock')
    if not include_demo:q=q.where(Instrument.market!='DEMO')
    if watched_only:q=q.where(Instrument.watched.is_(True))
    if instrument_ids is not None:q=q.where(Instrument.id.in_(list(instrument_ids) or ['-']))
    instruments=list(db.scalars(q));ids=[x.id for x in instruments]
    if not ids:return []
    versions=select(Bar).where(Bar.instrument_id.in_(ids))
    if cutoff:versions=versions.where(Bar.ingested_at<=cutoff)
    latest=versions.distinct(Bar.instrument_id,Bar.date).order_by(Bar.instrument_id,Bar.date,Bar.ingested_at.desc(),Bar.id.desc()).subquery()
    ranked=select(latest,func.row_number().over(partition_by=latest.c.instrument_id,order_by=latest.c.date.desc()).label('recency')).subquery()
    r=ranked.c
    stats=select(r.instrument_id,func.count().label('count'),func.max(case((r.recency==1,r.close))).label('close'),func.max(case((r.recency==1,r.date))).label('date'),func.max(case((r.recency==1,r.volume))).label('volume'),func.avg(case((r.recency<=20,r.close))).label('ma20'),func.avg(case((r.recency<=60,r.close))).label('ma60'),func.avg(case((r.recency<=20,r.volume))).label('avg_volume')).where(r.recency<=120).group_by(r.instrument_id)
    grouped={x['instrument_id']:x for x in db.execute(stats).mappings()}
    results=[]
    for inst in instruments:
        row=grouped.get(inst.id)
        if not row or row['count']<min_bars:continue
        close,ma20,ma60,avg_volume=map(float,[row['close'],row['ma20'],row['ma60'],row['avg_volume']])
        reasons=[]
        if close>ma20>ma60:reasons.append('收盤 > 20 日均線 > 60 日均線')
        if row['volume']>avg_volume*1.5:reasons.append('成交量高於 20 日均量 1.5 倍')
        results.append({'instrument':public(inst),'date':row['date'],'close':close,'ma20':ma20,'ma60':ma60,'volume_ratio':row['volume']/avg_volume if avg_volume else None,'reasons':reasons,'matched':bool(reasons),'demo':inst.market=='DEMO'})
    return results
